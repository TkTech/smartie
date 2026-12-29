"""NVMe status and response structures."""

import ctypes
import enum

from smartie.structures import c_uint128


class AdminOpcode(enum.IntEnum):
    GET_LOG_PAGE = 0x02
    IDENTIFY = 0x06
    GET_FEATURES = 0x0A


class Status(ctypes.Structure):
    """
    The format of NVMe Completion Queue Entry Status Field
    """

    _fields_ = [
        ("status_code", ctypes.c_ubyte),
        ("status_code_type", ctypes.c_ubyte, 3),
        ("cmd_retry_delay", ctypes.c_ubyte, 2),
        ("more", ctypes.c_ubyte, 1),
        ("do_not_retry", ctypes.c_ubyte, 1),
    ]


class NVMeIdentifyResponse(ctypes.Structure):
    _fields_ = [
        ("vendor_id", ctypes.c_uint16),
        ("ssvid", ctypes.c_uint16),
        ("serial_number", ctypes.c_ubyte * 20),
        ("model_number", ctypes.c_ubyte * 40),
        ("firmware_revision", ctypes.c_ubyte * 8),
        ("unknown", ctypes.c_ubyte * 4024),
    ]


class SMARTCriticalWarning(ctypes.Structure):
    _layout_ = "ms"
    _pack_ = 1
    _fields_ = [
        ("available_spare", ctypes.c_ubyte, 1),
        ("temperature", ctypes.c_ubyte, 1),
        ("degraded_nvm", ctypes.c_ubyte, 1),
        ("read_only", ctypes.c_ubyte, 1),
        ("volatile_memory_backup", ctypes.c_ubyte, 1),
        ("reserved_1", ctypes.c_ubyte, 3),
    ]


class SMARTPageResponse(ctypes.Structure):
    """
    This structure represents the response from the SMART Log Page (0x02).

    .. note::

        Defined in the NVMe 1.4 specification as figure 194.
    """

    _layout_ = "ms"
    _pack_ = 1
    _fields_ = [
        # Flags for any critical warnings.
        ("critical_warning", SMARTCriticalWarning),
        # A composite of the temperature in Kelvin. How this is calculated is
        # not really defined, and may be an average of multiple sensors.
        ("temperature", ctypes.c_ushort),
        ("available_spare", ctypes.c_ubyte),
        ("available_spare_threshold", ctypes.c_ubyte),
        ("percent_used", ctypes.c_ubyte),
        ("endurance_group_critical_warning_summary", ctypes.c_ubyte),
        ("reserved_1", ctypes.c_ubyte * 25),
        # The number of 512-byte data units read, in thousands.
        ("data_units_read", c_uint128),
        # The number of 512-byte data units written, in thousands.
        ("data_units_written", c_uint128),
        ("host_read_commands", c_uint128),
        ("host_write_commands", c_uint128),
        ("controller_busy_time", c_uint128),
        ("power_cycles", c_uint128),
        ("power_on_hours", c_uint128),
        ("unsafe_shutdowns", c_uint128),
        ("media_errors", c_uint128),
        ("num_err_log_entries", c_uint128),
        ("warning_temp_time", ctypes.c_uint32),
        ("critical_temp_time", ctypes.c_uint32),
        ("temperature_sensors", ctypes.c_uint16 * 8),
        ("thermal_transition_counts", ctypes.c_uint32 * 2),
        ("total_time_for_thermal_management", ctypes.c_uint32 * 2),
        ("reserved_2", ctypes.c_ubyte * 280),
    ]


class NVMeNamespaceResponse(ctypes.LittleEndianStructure):
    """Namespace capacity fields in logical blocks."""

    _fields_ = [
        ("namespace_size", ctypes.c_uint64),
        ("namespace_capacity", ctypes.c_uint64),
        ("namespace_utilization", ctypes.c_uint64),
        ("remaining", ctypes.c_ubyte * (4096 - 24)),
    ]
