"""ATA register layouts and SMART data structures."""

import ctypes
import enum


class Protocol(enum.IntEnum):
    """
    The possible values for `Command16.protocol`.
    """

    HARD_RESET = 0
    SRST = 1
    NON_DATA = 3
    PIO_DATA_IN = 4
    PIO_DATA_OUT = 5
    DMA = 6
    DMA_QUEUED = 7
    DEVICE_DIAGNOSTIC = 8
    DEVICE_RESET = 9
    UDMA_DATA_IN = 10
    UDMA_DATA_OUT = 11
    FPDMA = 12
    RETURN_RESPONSE_INFORMATION = 15


class Opcode(enum.IntEnum):
    """
    The possible values for `Command16.command`.
    """

    SMART = 0xB0
    IDENTIFY = 0xEC


class PacketOpcode(enum.IntEnum):
    """
    The possible values for `Command16.command` when targeting an ATAPI device.
    """

    IDENTIFY = 0xA1


class SmartFeature(enum.IntEnum):
    """
    The possible values for the `feature` field on an ATA SMART command.
    """

    SMART_READ_DATA = 0xD0
    SMART_READ_THRESHOLDS = 0xD1
    SMART_TOGGLE_ATTRIBUTE_AUTOSAVE = 0xD2
    SMART_EXECUTE_OFF_LINE_IMMEDIATE = 0xD4
    SMART_READ_LOG = 0xD5
    SMART_WRITE_LOG = 0xD6
    SMART_ENABLE_OPERATIONS = 0xD8
    SMART_DISABLE_OPERATIONS = 0xD9
    SMART_RETURN_STATUS = 0xDA


class SmartStatus(enum.Enum):
    """The threshold verdict returned by SMART RETURN STATUS."""

    PASSED = (0x4F, 0xC2)
    FAILED = (0xF4, 0x2C)
    UNKNOWN = None


class Registers(ctypes.Structure):
    """ATA registers in a SCSI ATA Return Descriptor."""

    _fields_ = [
        ("extend", ctypes.c_ubyte, 1),
        ("reserved", ctypes.c_ubyte, 7),
        ("error", ctypes.c_ubyte),
        ("sector_count_exp", ctypes.c_ubyte),
        ("sector_count", ctypes.c_ubyte),
        ("lba_low_exp", ctypes.c_ubyte),
        ("lba_low", ctypes.c_ubyte),
        ("lba_mid_exp", ctypes.c_ubyte),
        ("lba_mid", ctypes.c_ubyte),
        ("lba_high_exp", ctypes.c_ubyte),
        ("lba_high", ctypes.c_ubyte),
        ("device", ctypes.c_ubyte),
        ("status", ctypes.c_ubyte),
    ]

    @property
    def smart_status(self) -> SmartStatus:
        try:
            return SmartStatus((self.lba_mid, self.lba_high))
        except ValueError:
            return SmartStatus.UNKNOWN


class CommandFlags(ctypes.Structure):
    """
    The flags used in the SCSI Command16 and Command12 structures.
    """

    class Length(enum.IntEnum):
        """
        Possible values for the `t_length` field.
        """

        #: The transfer length is in the FEATURE field.
        IN_FEATURE = 0b01
        #: The transfer length is in the SECTOR_COUNT field.
        IN_SECTOR_COUNT = 0b10
        #: The transfer length is in the STPIU.
        IN_STPSIU = 0b11

    class OffLine(enum.IntFlag):
        """
        Possible values for the `off_line` field.
        """

        ZERO_SECONDS = 0b00
        TWO_SECONDS = 0b01
        SIX_SECONDS = 0b10
        FOURTEEN_SECONDS = 0b11

    _layout_ = "ms"
    _pack_ = 1
    _fields_ = [
        # If set, determines how the transfer length is specified.
        ("t_length", ctypes.c_ubyte, 2),
        # 0 if the t_length is in bytes, 1 if the t_length is in blocks.
        # Ignored if t_length is 0.
        ("byt_blok", ctypes.c_ubyte, 1),
        # If set to 0, the transfer is from the client to the ATA device.
        # If set to 1, the transfer is from the ATA device to the client.
        ("t_dir", ctypes.c_ubyte, 1),
        ("t_type", ctypes.c_ubyte, 1),
        # If set, the ATA device will copy the ATA register information to the
        # sense data even when no error occurs.
        ("ck_cond", ctypes.c_ubyte, 1),
        # The number of seconds to wait for the device to become ready after
        # issuing an ATA command to a PATA device that may cause it to be in
        # an unusable state.
        ("off_line", ctypes.c_ubyte, 2),
    ]


class Command12(ctypes.BigEndianStructure):
    """
    A 12-byte SCSI/ATA passthrough command.

    .. note::

        The contents of this structure are documented in 04-262r8.pdf, section
        13.2.2.
    """

    _layout_ = "ms"
    _pack_ = 1
    _fields_ = [
        ("operation_code", ctypes.c_ubyte),
        ("multiple_count", ctypes.c_ubyte, 3),
        ("protocol", ctypes.c_ubyte, 4),
        ("reserved_1", ctypes.c_ubyte, 1),
        ("flags", CommandFlags),
        ("features", ctypes.c_ubyte),
        ("sector_count", ctypes.c_ubyte),
        ("lba_low", ctypes.c_ubyte),
        ("lba_mid", ctypes.c_ubyte),
        ("lba_high", ctypes.c_ubyte),
        ("device", ctypes.c_ubyte),
        ("command", ctypes.c_ubyte),
        ("reserved_2", ctypes.c_ubyte),
        ("control", ctypes.c_ubyte),
    ]

    @property
    def lba(self) -> int:
        return self.lba_low | (self.lba_mid << 8) | (self.lba_high << 16)

    @lba.setter
    def lba(self, lba: int):
        self.lba_low, self.lba_mid, self.lba_high = lba.to_bytes(3, "little")


class Command16(ctypes.BigEndianStructure):
    """
    A 16-byte SCSI/ATA passthrough command.

    .. note::

        The contents of this structure are documented in 04-262r8.pdf, section
        13.2.3.
    """

    _layout_ = "ms"
    _pack_ = 1
    _fields_ = [
        ("operation_code", ctypes.c_ubyte),
        ("multiple_count", ctypes.c_ubyte, 3),
        ("protocol", ctypes.c_ubyte, 4),
        ("extend", ctypes.c_ubyte, 1),
        ("flags", CommandFlags),
        ("features", ctypes.c_ushort),
        ("sector_count", ctypes.c_ushort),
        ("lba_high_low", ctypes.c_ubyte),
        ("lba_low", ctypes.c_ubyte),
        ("lba_high_mid", ctypes.c_ubyte),
        ("lba_mid", ctypes.c_ubyte),
        ("lba_high_high", ctypes.c_ubyte),
        ("lba_high", ctypes.c_ubyte),
        ("device", ctypes.c_ubyte),
        ("command", ctypes.c_ubyte),
        ("control", ctypes.c_ubyte),
    ]

    @property
    def lba(self) -> int:
        lba = self.lba_low | (self.lba_mid << 8) | (self.lba_high << 16)
        if not self.extend:
            return lba
        return (
            lba
            | (self.lba_high_low << 24)
            | (self.lba_high_mid << 32)
            | (self.lba_high_high << 40)
        )

    @lba.setter
    def lba(self, lba: int):
        (
            self.lba_low,
            self.lba_mid,
            self.lba_high,
            self.lba_high_low,
            self.lba_high_mid,
            self.lba_high_high,
        ) = lba.to_bytes(6, "little")
        self.extend = lba > 0xFFFFFF


class IdentifyResponse(ctypes.Structure):
    """
    The response to an SCSI/ATA IDENTIFY command.

    .. note::

        This is a large structure, and has only been partially implemented. The
        full response is 512 bytes.
    """

    _fields_ = [
        ("reserved_1", ctypes.c_ushort, 1),
        ("retired_3", ctypes.c_ushort, 1),
        ("response_incomplete", ctypes.c_ushort, 1),
        ("retired_2", ctypes.c_ushort, 3),
        ("fixed_device", ctypes.c_ushort, 1),
        ("removable_media", ctypes.c_ushort, 1),
        ("retired_1", ctypes.c_ushort, 7),
        ("device_type", ctypes.c_ushort, 1),
        ("padding_1", ctypes.c_ubyte * 18),
        ("serial_number", ctypes.c_ubyte * 20),
        ("padding_2", ctypes.c_ubyte * 6),
        ("firmware_revision", ctypes.c_ubyte * 8),
        ("model_number", ctypes.c_ubyte * 40),
        ("remaining", ctypes.c_ubyte * 418),
    ]


class SmartDataEntry(ctypes.Structure):
    """
    An entry in the SMART attribute table.

    .. note::

        The specification calls this field vendor specific, but its format is
        very consistent.
    """

    _layout_ = "ms"
    _pack_ = 1
    _fields_ = [
        ("id", ctypes.c_ubyte),
        ("flags", ctypes.c_ushort),
        ("current", ctypes.c_ubyte),
        ("worst", ctypes.c_ubyte),
        ("vendor_specific_1", ctypes.c_ubyte * 6),
        ("reserved", ctypes.c_ubyte),
    ]


class SmartDataResponse(ctypes.Structure):
    """SMART attributes and self-test times in minutes."""

    _layout_ = "ms"
    _pack_ = 1
    _fields_ = [
        ("version", ctypes.c_ushort),
        ("attributes", SmartDataEntry * 30),
        ("offline_data_collection_status", ctypes.c_ubyte),
        ("self_test_execution_status", ctypes.c_ubyte),
        ("offline_data_collection_time", ctypes.c_ushort),
        ("vendor_specific_3", ctypes.c_ubyte),
        ("offline_data_collection_capability", ctypes.c_ubyte),
        ("smart_capability", ctypes.c_ushort),
        ("error_logging_capability", ctypes.c_ubyte),
        ("vendor_specific_4", ctypes.c_ubyte),
        ("short_self_test_recommended_time", ctypes.c_ubyte),
        ("extended_self_test_recommended_time", ctypes.c_ubyte),
        ("conveyance_self_test_recommended_time", ctypes.c_ubyte),
        ("extended_self_test_recommended_time_wide", ctypes.c_ushort),
        ("reserved_1", ctypes.c_ubyte * 9),
        ("vendor_specific_5", ctypes.c_ubyte * 125),
        ("checksum", ctypes.c_ubyte),
    ]


class SmartThresholdEntry(ctypes.Structure):
    """
    A single entry in the SMART READ_THRESHOLDS response.
    """

    _fields_ = [
        ("attribute_id", ctypes.c_ubyte),
        ("value", ctypes.c_ubyte),
        ("reserved_1", ctypes.c_ubyte * 10),
    ]


class SmartThresholdResponse(ctypes.Structure):
    """Thresholds indexed by SMART attribute ID."""

    _fields_ = [
        ("revision_number", ctypes.c_ushort),
        ("entries", SmartThresholdEntry * 30),
        ("reserved_1", ctypes.c_ubyte * 149),
        ("checksum", ctypes.c_ubyte),
    ]
