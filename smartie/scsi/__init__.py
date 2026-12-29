"""SCSI commands, ATA pass-through and device information."""

from dataclasses import dataclass, field, replace
from functools import cached_property

from smartie import ata
from smartie.commands import Response, T
from smartie.database import SMARTAttribute, get_drive_entry
from smartie.device import Device
from smartie.errors import SCSIError
from smartie.scsi.commands import (
    Command,
    Inquiry,
    LogSense,
    ReadCapacity16,
    TestUnitReady,
)
from smartie.scsi.structures import (
    DescriptorFormatSense,
    DeviceType,
    FixedFormatSense,
    SenseKey,
    StatusCode,
)
from smartie.structures import swap_bytes

__all__ = (
    "Command",
    "DeviceType",
    "Inquiry",
    "LogSense",
    "ReadCapacity16",
    "SCSIDevice",
    "SCSIResponse",
    "SenseKey",
    "StatusCode",
    "TestUnitReady",
)


def _parse_sense(raw):
    if not raw or not raw[0]:
        return None
    code = raw[0] & 0x7F
    if code in (0x70, 0x71) and len(raw) >= 14:
        return FixedFormatSense.from_buffer_copy(raw.ljust(18, b"\0"))
    if code in (0x72, 0x73) and len(raw) >= 4:
        return DescriptorFormatSense.from_buffer_copy(raw)
    return raw


@dataclass
class SCSIResponse(Response[T]):
    """The SCSI status byte and decoded sense data, if supplied."""

    status: int | None = None
    #: Sense bytes as returned by the transport, including unknown formats.
    raw_sense: bytes = field(default=b"", repr=False)
    sense: FixedFormatSense | DescriptorFormatSense | bytes | None = field(
        init=False, default=None
    )
    transport_error: bool = False

    def __post_init__(self):
        if self.error is not None:
            return
        sense = self.sense = _parse_sense(self.raw_sense)
        if self.transport_error:
            message = "SCSI transport failure"
        elif isinstance(sense, bytes):
            message = f"Unknown sense format {sense[0]:#04x}"
        elif sense is not None and sense.sense_key not in (
            SenseKey.NO_SENSE,
            SenseKey.RECOVERED_ERROR,
            SenseKey.COMPLETED,
        ):
            try:
                reason = (
                    SenseKey(sense.sense_key).name.replace("_", " ").lower()
                )
            except ValueError:
                reason = f"sense key {sense.sense_key:#04x}"
            message = (
                f"SCSI {reason}, "
                f"ASC/ASCQ {sense.additional_sense_code:02x}/{sense.additional_sense_code_qualifier:02x}"
            )
        elif self.status in (StatusCode.GOOD, StatusCode.CONDITION_MET):
            return
        elif (
            self.status == StatusCode.CHECK_CONDITION
            and sense is not None
            and sense.sense_key == SenseKey.RECOVERED_ERROR
            and sense.additional_sense_code == 0
            and sense.additional_sense_code_qualifier == 0x1D
        ):
            # CK_COND requests ATA register information even on success.
            return
        else:
            message = f"SCSI command failed with status {self.status}"
        self.error = SCSIError(self, message)

    @property
    def ata_registers(self) -> "ata.Registers | None":
        """ATA Return Descriptor, when supplied by the SCSI bridge."""
        raw = self.raw_sense
        if not isinstance(self.sense, DescriptorFormatSense) or len(raw) < 8:
            return None
        offset = 8
        end = min(len(raw), 8 + raw[7])
        while offset + 2 <= end:
            length = raw[offset + 1]
            if offset + 2 + length > end:
                break
            if raw[offset] == 0x09 and length >= 12:
                return ata.Registers.from_buffer_copy(raw, offset + 2)
            offset += 2 + length
        return None

    @property
    def _ata_unavailable(self) -> bool:
        sense = self.sense
        if self.transport_error or sense is None or isinstance(sense, bytes):
            return False
        return sense.sense_key == SenseKey.ILLEGAL_REQUEST or (
            sense.sense_key == SenseKey.NOT_READY
            and sense.additional_sense_code == 0x3A
        )


class SCSIDevice(Device[Command]):
    _command_type = Command
    _response_type = SCSIResponse

    def _execute(self, command, timeout):
        response = self._backend.scsi(
            self.fd, command, 3000 if timeout is None else timeout
        )

        if response and isinstance(command, ata.SmartReturnStatus):
            registers = response.ata_registers
            response.data = (
                registers.smart_status if registers else ata.SmartStatus.UNKNOWN
            )
        return response

    def _readings(self) -> "_SCSIReadings":
        return _SCSIReadings(self)

    @property
    def smart_table(self) -> dict[int, SMARTAttribute]:
        return self._readings().smart_table

    @property
    def device_type(self) -> DeviceType:
        return DeviceType(self.execute(Inquiry()).data.peripheral_device_type)

    def get_filters(self) -> list[str]:
        return self._readings().filters


class _SCSIReadings:
    def __init__(self, device: SCSIDevice):
        self.device = device

    @cached_property
    def _identify(self):
        response = ata.identify(self.device, check=False)
        if response._ata_unavailable:
            return None
        response.raise_for_status()
        return response.data

    @cached_property
    def _inquiry(self):
        return self.device.execute(Inquiry()).data

    def _identity_field(self, ata_field, scsi_field):
        if self._identify is not None:
            value = swap_bytes(getattr(self._identify, ata_field)).strip(
                b" \x00"
            )
            if value:
                return value.decode()
        return (
            bytes(getattr(self._inquiry, scsi_field)).strip(b" \x00").decode()
        )

    @cached_property
    def model(self) -> str:
        return self._identity_field("model_number", "product_identification")

    @property
    def serial(self) -> str:
        return self._identity_field("serial_number", "vendor_specific_1")

    @property
    def temperature(self) -> int | None:
        temp = self.smart_table.get(0xBE) or self.smart_table.get(0xC2)
        return temp.p_value if temp is not None else None

    @property
    def filters(self) -> list[str]:
        return ["type:ata", f"model:{self.model}"]

    @cached_property
    def smart_table(self) -> dict[int, SMARTAttribute]:
        thresholds = self.device.execute(ata.SmartReadThresholds(), check=False)
        if thresholds._ata_unavailable or (
            not thresholds.transport_error
            and getattr(thresholds.sense, "sense_key", None)
            == SenseKey.ABORTED_COMMAND
            and self._inquiry.peripheral_device_type == DeviceType.CDROM
        ):
            return {}
        thresholds.raise_for_status()
        assert thresholds.data is not None
        attributes = get_drive_entry(self.filters).smart_attributes
        smart = self.device.execute(ata.SmartReadData()).data
        return _parse_smart(smart, thresholds.data, attributes)


def _parse_smart(smart, thresholds, attributes) -> dict[int, SMARTAttribute]:
    values = {
        entry.attribute_id: entry.value
        for entry in thresholds.entries
        if entry.attribute_id
    }
    result = {}
    for entry in smart.attributes:
        if not entry.id:
            continue
        attribute = attributes.get(entry.id) or SMARTAttribute(
            "UNKNOWN", entry.id
        )
        result[entry.id] = replace(
            attribute,
            flags=entry.flags,
            current_value=entry.current,
            worst_value=entry.worst,
            threshold=values.get(entry.id),
        )
    return result
