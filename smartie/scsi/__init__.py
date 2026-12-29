__all__ = ("SCSIDevice", "SCSIResponse")

import abc
import ctypes
from dataclasses import replace, dataclass
from typing import Dict, List, Optional, Tuple, Union, Any

from smartie.database import SMARTAttribute, get_drive_entry
from smartie.device import Device
from smartie.scsi.errors import SenseError
from smartie.scsi.structures import (
    ATACommands,
    ATAPICommands,
    ATAProtocol,
    ATASmartFeature,
    Command12,
    Command16,
    CommandFlags,
    DescriptorFormatSense,
    DeviceType,
    Direction,
    FixedFormatSense,
    IdentifyResponse,
    InquiryCommand,
    InquiryResponse,
    OperationCode,
    SenseKey,
    SmartDataResponse,
    SmartThresholdResponse,
    StatusCode,
)
from smartie.structures import swap_bytes


@dataclass
class SCSIResponse:
    """
    Common response object for SCSI commands.

    This object attempts to encapsulate the response from an SCSI command in a
    platform-agnostic way. It contains the sense data, the command that was
    issued, and whether the command succeeded or not.

    For additional platform-specific information, the `platform_header`
    attribute contains the platform-specific header that was used to issue the
    command.
    """

    #: Whether the command succeeded. If None, the status is unknown.
    succeeded: Optional[bool]
    #: The sense data returned by the device.
    sense: Optional[Union[FixedFormatSense, DescriptorFormatSense]]
    #: The command issued to the device.
    command: Union[Command16, Command12]
    #: The actual number of bytes transferred.
    bytes_transferred: Optional[int]

    #: The platform-specific header that was used to issue the command.
    #: For example this may be an :class:`SCSIPassThroughDirectWithBuffer` on
    #: Windows.
    platform_header: Any

    def __bool__(self):
        return self.succeeded


class SCSIDevice(Device, abc.ABC):
    @staticmethod
    def _command_succeeded(status: int, sense) -> bool:
        if status != StatusCode.CHECK_CONDITION:
            return status in (StatusCode.GOOD, StatusCode.CONDITION_MET)

        # CK_COND requests ATA register information even on success.
        return (
            sense is not None
            and sense.sense_key == SenseKey.RECOVERED_ERROR
            and sense.additional_sense_code == 0
            and sense.additional_sense_code_qualifier == 0x1D
        )

    @classmethod
    def parse_sense(
        cls, sense_blob
    ) -> Optional[Union[FixedFormatSense, DescriptorFormatSense]]:
        """
        Parses the sense response from an SCSI command, raising a
        :class:`smartie.scsi.errors.SenseError` if an error occurred.

        Will return either a :class:`structures.FixedFormatSense` or a
        :class:`structures.DescriptorFormatSense` depending on the error code.

        :param sense_blob: A bytearray (or similar) object containing the
                           unparsed sense response.
        """
        error_code = sense_blob[0] & 0x7F
        if error_code == 0x00:
            return None
        elif error_code in (0x70, 0x71):
            sense = FixedFormatSense.from_buffer_copy(sense_blob)
        elif error_code in (0x72, 0x73):
            sense = DescriptorFormatSense.from_buffer_copy(sense_blob)
        else:
            raise SenseError(0, sense=sense_blob)

        if sense.sense_key not in (
            SenseKey.NO_SENSE,
            SenseKey.RECOVERED_ERROR,
            SenseKey.COMPLETED,
        ):
            raise SenseError(sense.sense_key, sense=sense)
        return sense

    def issue_command(
        self,
        direction: Direction,
        command: ctypes.Structure,
        data: Union[ctypes.Array, ctypes.Structure, None],
        *,
        timeout: int = 3000,
    ) -> SCSIResponse:
        """
        Issues an SCSI passthrough command to the disk.

        :param direction: Direction for this command.
        :param command: Command to be sent to the device.
        :param data: Command data to be sent/received to/from the device.
        :param timeout: Timeout in milliseconds. Setting this to MAX_INT
                        results in no timeout.
        """
        raise NotImplementedError()

    def inquiry(self) -> Tuple[InquiryResponse, SCSIResponse]:
        """
        Issues a standard SCSI INQUIRY command.
        """
        inquiry = InquiryResponse()

        inquiry_command = InquiryCommand(
            operation_code=OperationCode.INQUIRY, allocation_length=96
        )

        response = self.issue_command(Direction.FROM, inquiry_command, inquiry)

        return inquiry, response

    def identify(
        self, try_atapi_on_failure=True
    ) -> Tuple[IdentifyResponse, SCSIResponse]:
        """
        Issues a standard ATA IDENTIFY command.

        :param try_atapi_on_failure: If True, will try an ATAPI IDENTIFY command
                                        if the ATA IDENTIFY command fails.
        """
        identity = ctypes.create_string_buffer(b"\x00", 512)

        command16 = Command16(
            operation_code=OperationCode.COMMAND_16,
            protocol=ATAProtocol.PIO_DATA_IN,
            flags=CommandFlags(
                t_length=CommandFlags.Length.IN_SECTOR_COUNT,
                byt_blok=True,
                t_dir=True,
            ),
            command=ATACommands.IDENTIFY,
        )

        try:
            response = self.issue_command(Direction.FROM, command16, identity)
        except SenseError:
            # If an error occurred, we try to see if this is really an ATAPI
            # device, such as a CD-ROM. We can handle the response exactly
            # the same, it's just a different command.
            if not try_atapi_on_failure:
                raise

            command16.command = ATAPICommands.IDENTIFY
            response = self.issue_command(Direction.FROM, command16, identity)

        return IdentifyResponse.from_buffer(identity), response

    def _identify_if_supported(self) -> IdentifyResponse:
        try:
            return self.identify()[0]
        except SenseError as e:
            if (
                e.error_code != SenseKey.ILLEGAL_REQUEST
                and not e.medium_not_present
            ):
                raise
            return IdentifyResponse()

    @property
    def model(self) -> Optional[str]:
        """
        Returns the model name of the device.
        """
        identity = self._identify_if_supported()
        v = swap_bytes(identity.model_number).strip(b" \x00").decode()
        # If we didn't get anything at all back from an ATA IDENTIFY, try an
        # old fashion SCSI INQUIRY.
        if not v:
            inquiry, response = self.inquiry()
            v = (
                bytearray(inquiry.product_identification)
                .strip(b" \x00")
                .decode()
            )
        return v

    @property
    def serial(self) -> Optional[str]:
        """
        Returns the serial number of the device.
        """
        identity = self._identify_if_supported()
        v = swap_bytes(identity.serial_number).strip(b" \x00").decode()
        # If we didn't get anything at all back from an ATA IDENTIFY, try an
        # old fashion SCSI INQUIRY.
        if not v:
            inquiry, response = self.inquiry()
            v = bytearray(inquiry.vendor_specific_1).strip(b" \x00").decode()
        return v

    @property
    def temperature(self) -> Optional[int]:
        """
        Returns the temperature of the device in degrees Celsius.
        """
        smart_table = self.smart_table

        temp = smart_table.get(0xBE)
        if temp is not None:
            return temp.p_value

        temp = smart_table.get(0xC2)
        if temp is not None:
            return temp.p_value

    @property
    def device_type(self):
        """
        Get the device's type, if available.
        """
        inquiry, sense = self.inquiry()
        return DeviceType(inquiry.peripheral_device_type)

    def smart_thresholds(self) -> Tuple[SmartThresholdResponse, SCSIResponse]:
        """
        Issues an ATA SMART READ_THRESHOLDS command.
        """
        thresholds = SmartThresholdResponse()

        command16 = Command16(
            operation_code=OperationCode.COMMAND_16,
            protocol=ATAProtocol.PIO_DATA_IN,
            command=ATACommands.SMART,
            flags=CommandFlags(
                t_length=CommandFlags.Length.IN_SECTOR_COUNT,
                byt_blok=True,
                t_dir=True,
            ),
            features=ATASmartFeature.SMART_READ_THRESHOLDS,
        )
        command16.lba = 0xC24F00

        response = self.issue_command(Direction.FROM, command16, thresholds)
        return thresholds, response

    def smart(self) -> Tuple[SmartDataResponse, SCSIResponse]:
        """
        Issues an ATA SMART READ_DATA command.
        """
        smart = SmartDataResponse()

        command16 = Command16(
            operation_code=OperationCode.COMMAND_16,
            protocol=ATAProtocol.PIO_DATA_IN,
            command=ATACommands.SMART,
            flags=CommandFlags(
                t_length=CommandFlags.Length.IN_SECTOR_COUNT,
                byt_blok=True,
                t_dir=True,
            ),
            features=ATASmartFeature.SMART_READ_DATA,
        )
        command16.lba = 0xC24F00

        response = self.issue_command(Direction.FROM, command16, smart)
        return smart, response

    def get_filters(self) -> List[str]:
        return ["type:ata", f"model:{self.model}"]

    @property
    def smart_table(self) -> Dict[int, SMARTAttribute]:
        """
        Returns a parsed and processed dictionary of SMART attributes.
        """
        try:
            thresholds, _ = self.smart_thresholds()
        except SenseError as e:
            if e.medium_not_present or e.error_code in (
                SenseKey.ILLEGAL_REQUEST,
                SenseKey.ABORTED_COMMAND,
            ):
                return {}
            raise

        drive_entry = get_drive_entry(self.get_filters())

        p_thresholds = {}
        for entry in thresholds.entries:
            if entry.attribute_id == 0x00:
                break
            p_thresholds[entry.attribute_id] = entry.value

        smart, _ = self.smart()
        result = {}
        for entry in smart.attributes:
            if entry.id == 0x00:
                break

            result[entry.id] = replace(
                drive_entry.smart_attributes.get(
                    entry.id,
                    SMARTAttribute(
                        "UNKNOWN",
                        id=entry.id,
                        flags=entry.flags,
                        current_value=entry.current,
                        worst_value=entry.worst,
                        threshold=p_thresholds.get(entry.id),
                    ),
                ),
                flags=entry.flags,
                current_value=entry.current,
                worst_value=entry.worst,
                threshold=p_thresholds.get(entry.id),
            )

        return result
