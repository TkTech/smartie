"""SCSI status, sense and response structures."""

import ctypes
import enum


class DeviceType(enum.IntEnum):
    """
    Common device types returned by the SCSI INQUIRY command.

    .. note::

        Not all possible values are defined here due to lack of testable
        hardware.
    """

    #: Direct access block device (ex: disk)
    DIRECT_ACCESS_BLOCK_DEVICE = 0x00
    #: Sequential access device (ex: tape drive)
    SEQUENTIAL_ACCESS_DEVICE = 0x01
    #: CD/DVD/BLU-RAY
    CDROM = 0x05
    #: Some types of optical disks
    OPTICAL_MEMORY_DEVICE = 0x07
    #: Storage array controller device
    RAID_CONTROLLER = 0x0C
    #: Optical card reader/writer device
    OPTICAL_CARD_RW = 0x0F


class OperationCode(enum.IntEnum):
    #: SCSI INQUIRY command.
    INQUIRY = 0x12
    #: 16-byte ATA passthrough command.
    COMMAND_16 = 0x85
    #: 12-byte ATA passthrough command.
    COMMAND_12 = 0xA1


class StatusCode(enum.IntEnum):
    """Raw SCSI status bytes returned by SG_IO and Windows pass-through."""

    GOOD = 0x00
    CHECK_CONDITION = 0x02
    CONDITION_MET = 0x04
    BUSY = 0x08
    INTERMEDIATE_GOOD = 0x10
    INTERMEDIATE_C_GOOD = 0x14
    RESERVATION_CONFLICT = 0x18


class SenseKey(enum.IntEnum):
    NO_SENSE = 0x00
    RECOVERED_ERROR = 0x01
    NOT_READY = 0x02
    MEDIUM_ERROR = 0x03
    HARDWARE_ERROR = 0x04
    ILLEGAL_REQUEST = 0x05
    UNIT_ATTENTION = 0x06
    DATA_PROTECT = 0x07
    BLANK_CHECK = 0x08
    VENDOR_SPECIFIC = 0x09
    COPY_ABORTED = 0x0A
    ABORTED_COMMAND = 0x0B
    VOLUME_OVERFLOW = 0x0D
    MISCOMPARE = 0x0E
    COMPLETED = 0x0F


class InquiryResponse(ctypes.Structure):
    """
    The response to an SCSI INQUIRY command.
    """

    _layout_ = "ms"
    _pack_ = 1
    _fields_ = [
        ("peripheral_device_type", ctypes.c_ubyte, 5),
        ("peripheral_qualifier", ctypes.c_ubyte, 3),
        ("reserved_1", ctypes.c_ubyte, 4),
        ("hot_pluggable", ctypes.c_ubyte, 2),
        ("lu_cong", ctypes.c_ubyte, 1),
        ("rmb", ctypes.c_ubyte, 1),
        ("version", ctypes.c_ubyte),
        ("response_data_format", ctypes.c_ubyte, 4),
        ("hi_sup", ctypes.c_ubyte, 1),
        ("norm_aca", ctypes.c_ubyte, 1),
        ("reserved_2", ctypes.c_ubyte, 1),
        ("reserved_3", ctypes.c_ubyte, 1),
        ("additional_length", ctypes.c_ubyte),
        ("protect", ctypes.c_ubyte, 1),
        ("reserved_4", ctypes.c_ubyte, 2),
        ("three_pc", ctypes.c_ubyte, 1),
        ("tpgs", ctypes.c_ubyte, 1),
        ("obsolete_1", ctypes.c_ubyte, 1),
        ("sccs", ctypes.c_ubyte, 1),
        ("obsolete_2", ctypes.c_ubyte, 1),
        ("reserved_5", ctypes.c_ubyte, 1),
        ("reserved_6", ctypes.c_ubyte, 1),
        ("obsolete_3", ctypes.c_ubyte, 1),
        ("multi_p", ctypes.c_ubyte, 1),
        ("vs_1", ctypes.c_ubyte, 1),
        ("enc_serv", ctypes.c_ubyte, 1),
        ("obsolete_4", ctypes.c_ubyte, 1),
        ("vs_2", ctypes.c_ubyte, 1),
        ("cmd_que", ctypes.c_ubyte, 1),
        ("reserved_7", ctypes.c_ubyte, 1),
        ("obsolete_5", ctypes.c_ubyte, 1),
        ("obsolete_6", ctypes.c_ubyte, 2),
        ("reserved_8", ctypes.c_ubyte, 1),
        ("obsolete_7", ctypes.c_ubyte, 1),
        ("t10_vendor_identification", ctypes.c_ubyte * 8),
        ("product_identification", ctypes.c_ubyte * 16),
        ("product_revision_level", ctypes.c_ubyte * 4),
        ("vendor_specific_1", ctypes.c_ubyte * 20),
        ("obsolete_8", ctypes.c_ubyte, 4),
        ("reserved_9", ctypes.c_ubyte, 4),
        ("reserved_10", ctypes.c_ubyte),
        ("version_descriptors", ctypes.c_uint16.__ctype_be__ * 8),
        ("reserved_11", ctypes.c_ubyte * 22),
    ]


class FixedFormatSense(ctypes.Structure):
    """
    The SENSE response may be in of two formats - this one, or
    :class:`DescriptorFormatSense`. The exact format depends on the value of
    the first byte, `error_code`.
    """

    _layout_ = "ms"
    _pack_ = 1
    _fields_ = [
        ("error_code", ctypes.c_ubyte, 7),
        ("valid", ctypes.c_ubyte, 1),
        ("segment_number", ctypes.c_ubyte),
        ("sense_key", ctypes.c_ubyte, 4),
        ("reserved_1", ctypes.c_ubyte, 1),
        ("ili", ctypes.c_ubyte, 1),
        ("eom", ctypes.c_ubyte, 1),
        ("filemark", ctypes.c_ubyte, 1),
        ("information", ctypes.c_uint32.__ctype_be__),
        ("additional_sense_length", ctypes.c_ubyte),
        ("command_specific_information", ctypes.c_uint32.__ctype_be__),
        ("additional_sense_code", ctypes.c_ubyte),
        ("additional_sense_code_qualifier", ctypes.c_ubyte),
        ("field_replaceable_unit_code", ctypes.c_ubyte),
        ("sense_key_specific", ctypes.c_ubyte * 3),
    ]


class DescriptorFormatSense(ctypes.Structure):
    """
    The SENSE response may be in of two formats - this one, or
    :class:`FixedFormatSense`. The exact format depends on the value of
    the first byte, `error_code`.
    """

    _fields_ = [
        ("error_code", ctypes.c_ubyte, 7),
        ("valid", ctypes.c_ubyte, 1),
        ("sense_key", ctypes.c_ubyte, 4),
        ("reserved_1", ctypes.c_ubyte, 4),
        ("additional_sense_code", ctypes.c_ubyte),
        ("additional_sense_code_qualifier", ctypes.c_ubyte),
    ]


class ReadCapacity16Response(ctypes.BigEndianStructure):
    _fields_ = [
        ("last_lba", ctypes.c_uint64),
        ("block_length", ctypes.c_uint32),
        ("remaining", ctypes.c_ubyte * 20),
    ]
