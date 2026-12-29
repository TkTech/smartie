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
    _registers: "ata.Registers | None" = field(default=None, repr=False)

    def __post_init__(self):
        if self.error is not None:
            return
        sense = self.sense = _parse_sense(self.raw_sense)
        if self.transport_error:
            message = "SCSI transport failure"
        elif self._registers is not None and self.status is None:
            message = (
                f"ATA command failed: status {self._registers.status:#04x}, "
                f"error {self._registers.error:#04x}"
            )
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
        """ATA registers returned by a SCSI bridge or native ATA transport."""
        if self._registers is not None:
            return self._registers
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
    def _ata_aborted(self) -> bool:
        if self.transport_error:
            return False
        registers = self.ata_registers
        sense = self.sense
        if registers is not None:
            error, status = registers.error, registers.status
        elif (
            isinstance(sense, FixedFormatSense)
            and sense.valid
            and sense.sense_key == SenseKey.ABORTED_COMMAND
            and sense.additional_sense_code == 0
            and sense.additional_sense_code_qualifier == 0
        ):
            # libata stores ATA error and status in the information field.
            error, status = self.raw_sense[3:5]
        else:
            return False
        # Require ERR and ABRT without BSY or DF.
        return status & 0xA1 == 0x01 and error == 0x04

    @property
    def _unavailable(self) -> bool:
        sense = self.sense
        if self.transport_error or sense is None or isinstance(sense, bytes):
            return False
        return sense.sense_key == SenseKey.ILLEGAL_REQUEST or (
            sense.sense_key == SenseKey.NOT_READY
            and sense.additional_sense_code == 0x3A
        )


@dataclass(frozen=True)
class _SCSIInfo:
    native_ata: bool = False
    atapi: bool = False
    serial: str = ""


class SCSIDevice(Device[Command]):
    _command_type = Command
    _response_type = SCSIResponse

    @property
    def _info(self) -> _SCSIInfo:
        probe = getattr(self._backend, "scsi_info", None)
        return probe(self.fd) if probe and self.fd is not None else _SCSIInfo()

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
        if self._info.native_ata:
            return DeviceType.DIRECT_ACCESS_BLOCK_DEVICE
        return DeviceType(self.execute(Inquiry()).data.peripheral_device_type)

    def get_filters(self) -> list[str]:
        return self._readings().filters


class _SCSIReadings:
    def __init__(self, device: SCSIDevice):
        self.device = device

    @cached_property
    def _identify(self):
        response = ata.identify(self.device, check=False)
        if response._unavailable:
            return None
        response.raise_for_status()
        return response.data

    @cached_property
    def _inquiry(self):
        return self.device.execute(Inquiry()).data

    def _ata_string(self, field: str) -> str:
        if self._identify is None:
            return ""
        return (
            swap_bytes(getattr(self._identify, field)).strip(b" \x00").decode()
        )

    def _page(self, command: Command[bytes]) -> bytes:
        response = self.device.execute(command, check=False)
        if response._unavailable:
            return b""
        response.raise_for_status()
        return response.raw

    @cached_property
    def model(self) -> str:
        model = self._ata_string("model_number")
        if model or self.device._info.native_ata:
            return model
        return (
            bytes(self._inquiry.product_identification).strip(b" \x00").decode()
        )

    @property
    def serial(self) -> str:
        info = self.device._info
        serial = self._ata_string("serial_number") or info.serial
        if serial or info.native_ata:
            return serial
        page = self._page(
            Inquiry(evpd=True, page_code=0x80, allocation_length=255)
        )
        if len(page) < 4 or page[1] != 0x80:
            return ""
        end = 4 + int.from_bytes(page[2:4], "big")
        if end > len(page):
            raise OSError("Truncated SCSI unit serial number")
        return page[4:end].strip(b" \x00").decode("ascii", errors="replace")

    @property
    def temperature(self) -> int | None:
        if self.smart_table:
            temp = self.smart_table.get(0xBE) or self.smart_table.get(0xC2)
            return temp.p_value if temp is not None else None
        if self._identify is not None:
            return None
        return _temperature(self._page(LogSense(0x0D)))

    @property
    def filters(self) -> list[str]:
        return ["type:ata", f"model:{self.model}"]

    @cached_property
    def smart_table(self) -> dict[int, SMARTAttribute]:
        if self.device._info.atapi:
            return {}
        thresholds = self.device.execute(ata.SmartReadThresholds(), check=False)
        if (
            thresholds._unavailable
            or thresholds._ata_aborted
            or (
                not thresholds.transport_error
                and getattr(thresholds.sense, "sense_key", None)
                == SenseKey.ABORTED_COMMAND
                and self._inquiry.peripheral_device_type == DeviceType.CDROM
            )
        ):
            return {}
        thresholds.raise_for_status()
        assert thresholds.data is not None
        attributes = get_drive_entry(self.filters).smart_attributes
        smart = self.device.execute(ata.SmartReadData()).data
        return _parse_smart(smart, thresholds.data, attributes)


def _temperature(page: bytes) -> int | None:
    if len(page) < 4 or page[0] & 0x3F != 0x0D or page[1] != 0:
        return None
    end = min(len(page), 4 + int.from_bytes(page[2:4], "big"))
    offset = 4
    while offset + 4 <= end:
        length = page[offset + 3]
        if offset + 4 + length > end:
            return None
        if page[offset : offset + 2] == b"\x00\x00" and length == 2:
            value = page[offset + 5]
            return None if value == 0xFF else value
        offset += 4 + length
    return None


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
