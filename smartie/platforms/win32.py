"""Windows SCSI pass-through and NVMe storage property queries."""

import ctypes
import re
from ctypes import wintypes
from functools import lru_cache

from smartie.commands import Direction
from smartie.nvme import AdminCommand, NVMeResponse
from smartie.nvme.structures import AdminOpcode
from smartie.scsi import Command, SCSIResponse

IOCTL_SCSI_PASS_THROUGH_DIRECT = 0x4D014
DIRECTIONS = {Direction.WRITE: 0, Direction.READ: 1, Direction.NONE: 2}

IOCTL_STORAGE_QUERY_PROPERTY = 0x2D1400
STORAGE_DEVICE_PROPERTY = 0
BUS_TYPE_NVME = 17


@lru_cache(maxsize=1)
def get_kernel32():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.DeviceIoControl.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
    ]
    return kernel32


class StoragePropertyQuery(ctypes.Structure):
    _fields_ = [
        ("PropertyId", ctypes.c_uint32),
        ("QueryType", ctypes.c_uint32),
    ]


class StorageDeviceDescriptor(ctypes.Structure):
    _fields_ = [
        ("Version", ctypes.c_uint32),
        ("Size", ctypes.c_uint32),
        ("DeviceType", ctypes.c_ubyte),
        ("DeviceTypeModifier", ctypes.c_ubyte),
        ("RemovableMedia", ctypes.c_ubyte),
        ("CommandQueueing", ctypes.c_ubyte),
        ("VendorIdOffset", ctypes.c_uint32),
        ("ProductIdOffset", ctypes.c_uint32),
        ("ProductRevisionOffset", ctypes.c_uint32),
        ("SerialNumberOffset", ctypes.c_uint32),
        ("BusType", ctypes.c_uint32),
        ("RawPropertiesLength", ctypes.c_uint32),
    ]


class SCSIPassThroughDirect(ctypes.Structure):
    """
    Corresponds to the SCSI_PASS_THROUGH_DIRECT structure in <ntddscsi.h> on
    Windows.
    """

    _fields_ = [
        ("length", ctypes.c_ushort),
        ("scsi_status", ctypes.c_ubyte),
        ("path_id", ctypes.c_ubyte),
        ("target_id", ctypes.c_ubyte),
        ("lun", ctypes.c_ubyte),
        ("cdb_length", ctypes.c_ubyte),
        ("sense_info_length", ctypes.c_ubyte),
        ("data_in", ctypes.c_ubyte),
        ("data_transfer_length", ctypes.c_uint32),
        ("timeout_value", ctypes.c_uint32),
        ("data_buffer", ctypes.c_void_p),
        ("sense_info_offset", ctypes.c_uint32),
        ("cdb", ctypes.c_ubyte * 16),
    ]


class SCSIPassThroughDirectWithBuffer(ctypes.Structure):
    """
    Corresponds to the SCSI_PASS_THROUGH_DIRECT_WITH_BUFFER structure in
    <ntddscsi.h> on Windows.
    """

    _fields_ = [
        ("sptd", SCSIPassThroughDirect),
        ("filler", ctypes.c_uint32),
        ("sense", ctypes.c_ubyte * 255),
    ]


class StorageProtocolSpecificData(ctypes.Structure):
    _fields_ = [
        ("ProtocolType", ctypes.c_uint32),
        ("DataType", ctypes.c_uint32),
        ("ProtocolDataRequestValue", ctypes.c_uint32),
        ("ProtocolDataRequestSubValue", ctypes.c_uint32),
        ("ProtocolDataOffset", ctypes.c_uint32),
        ("ProtocolDataLength", ctypes.c_uint32),
        ("FixedProtocolReturnData", ctypes.c_uint32),
        ("ProtocolDataRequestSubValue2", ctypes.c_uint32),
        ("ProtocolDataRequestSubValue3", ctypes.c_uint32),
        ("ProtocolDataRequestSubValue4", ctypes.c_uint32),
    ]


class StorageProtocolDataDescriptor(ctypes.Structure):
    _fields_ = [
        ("Version", ctypes.c_uint32),
        ("Size", ctypes.c_uint32),
        ("ProtocolSpecificData", StorageProtocolSpecificData),
    ]


STORAGE_ADAPTER_PROTOCOL_SPECIFIC_PROPERTY = 49
STORAGE_DEVICE_PROTOCOL_SPECIFIC_PROPERTY = 50
PROTOCOL_TYPE_NVME = 3
NVME_DATA_TYPE_IDENTIFY = 1
NVME_DATA_TYPE_LOG_PAGE = 2
NVME_DATA_TYPE_FEATURE = 3


def _prepare_query(command: AdminCommand, timeout):
    if timeout or command.write is not None:
        raise NotImplementedError(
            "Windows NVMe queries cannot set timeouts or write data"
        )
    if command.nsid and not (
        command.opcode == AdminOpcode.GET_LOG_PAGE
        and command.nsid == 0xFFFFFFFF
    ):
        raise NotImplementedError(
            "Windows selects the namespace by device path"
        )
    if (
        command.expected_length is not None
        and command.length != command.expected_length
    ):
        raise NotImplementedError(
            "Windows derives the transfer length from the buffer"
        )
    if command.cdw2 or command.cdw3 or command.cdw14 or command.cdw15:
        raise NotImplementedError("Unsupported Windows NVMe command fields")
    if command.opcode != AdminOpcode.GET_LOG_PAGE and (
        command.cdw10 > 0xFF or command.cdw12 or command.cdw13
    ):
        raise NotImplementedError("Unsupported Windows NVMe query parameters")
    property_id = STORAGE_DEVICE_PROTOCOL_SPECIFIC_PROPERTY
    data = StorageProtocolSpecificData(
        ProtocolType=PROTOCOL_TYPE_NVME,
        ProtocolDataRequestValue=command.cdw10 & 0xFF,
    )
    if command.opcode == AdminOpcode.GET_FEATURES:
        data.DataType = NVME_DATA_TYPE_FEATURE
        data.ProtocolDataRequestSubValue = command.cdw11
    elif command.opcode == AdminOpcode.IDENTIFY:
        if command.cdw11:
            raise NotImplementedError("Windows Identify does not support CDW11")
        data.DataType = NVME_DATA_TYPE_IDENTIFY
        if data.ProtocolDataRequestValue == 1:
            property_id = STORAGE_ADAPTER_PROTOCOL_SPECIFIC_PROPERTY
    elif command.opcode == AdminOpcode.GET_LOG_PAGE:
        if command.cdw10 & 0x7000:
            raise NotImplementedError("Unsupported Windows log page flags")
        data.DataType = NVME_DATA_TYPE_LOG_PAGE
        data.ProtocolDataRequestSubValue = command.cdw12
        data.ProtocolDataRequestSubValue2 = command.cdw13
        data.ProtocolDataRequestSubValue3 = command.cdw11 >> 16
        retain_events = (command.cdw10 >> 15) & 1
        log_specific = (command.cdw10 >> 8) & 0xF
        data.ProtocolDataRequestSubValue4 = retain_events | (log_specific << 1)
    else:
        raise NotImplementedError(
            f"Unsupported NVMe opcode {command.opcode:#x}"
        )

    if command.length:
        if command.length % 4:
            raise ValueError(
                "NVMe data requires a buffer sized in whole DWORDs"
            )
        data.ProtocolDataOffset = ctypes.sizeof(data)
        data.ProtocolDataLength = command.length
    elif command.opcode != AdminOpcode.GET_FEATURES:
        raise ValueError("Missing NVMe data buffer")
    return property_id, data


class WindowsBackend:
    def paths(self):
        devices = ctypes.create_unicode_buffer(65536)
        count = get_kernel32().QueryDosDeviceW(None, devices, len(devices))
        if not count:
            raise ctypes.WinError(ctypes.get_last_error())
        for name in ctypes.wstring_at(devices, count).split("\0"):
            if name.startswith(("PhysicalDrive", "CdRom")):
                yield rf"\\.\{name}"

    def open(self, path, command_type=None):
        access = 0x80000000 | 0x40000000 if command_type is Command else 0
        if re.fullmatch(r"[A-Za-z]:", path):
            path = rf"\\.\{path}"

        handle = get_kernel32().CreateFileW(
            path,
            access,
            0x01 | 0x02,  # FILE_SHARE_READ | FILE_SHARE_WRITE
            None,
            3,  # OPEN_EXISTING
            0,
            None,
        )
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        return handle

    def close(self, fd):
        get_kernel32().CloseHandle(fd)

    def query_property(self, fd, property_id, buffer) -> int:
        query = StoragePropertyQuery.from_buffer(buffer)
        query.PropertyId = property_id
        query.QueryType = 0  # PropertyStandardQuery
        returned = wintypes.DWORD()
        if not get_kernel32().DeviceIoControl(
            fd,
            IOCTL_STORAGE_QUERY_PROPERTY,
            buffer,
            ctypes.sizeof(buffer),
            buffer,
            ctypes.sizeof(buffer),
            ctypes.byref(returned),
            None,
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return returned.value

    def is_nvme(self, path) -> bool:
        buffer = ctypes.create_string_buffer(1024)
        fd = self.open(path)
        try:
            size = self.query_property(fd, STORAGE_DEVICE_PROPERTY, buffer)
        except OSError as error:
            if error.winerror in (1, 50):  # Invalid function or not supported
                return False
            raise
        finally:
            self.close(fd)
        if size < ctypes.sizeof(StorageDeviceDescriptor):
            raise OSError("Incomplete storage device descriptor")
        return (
            StorageDeviceDescriptor.from_buffer(buffer).BusType == BUS_TYPE_NVME
        )

    def scsi(self, fd, command, timeout):
        if len(command.cdb) > 16:
            raise ValueError("Windows supports CDBs up to 16 bytes")
        data = command._buffer()
        header = SCSIPassThroughDirectWithBuffer(
            sptd=SCSIPassThroughDirect(
                length=ctypes.sizeof(SCSIPassThroughDirect),
                data_in=DIRECTIONS[command.direction],
                data_transfer_length=command.length,
                data_buffer=ctypes.addressof(data) if data is not None else 0,
                cdb_length=len(command.cdb),
                cdb=(ctypes.c_ubyte * 16).from_buffer_copy(
                    command.cdb.ljust(16, b"\0")
                ),
                timeout_value=max((timeout + 999) // 1000, 1),
                sense_info_length=SCSIPassThroughDirectWithBuffer.sense.size,
                sense_info_offset=SCSIPassThroughDirectWithBuffer.sense.offset,
            )
        )
        header._data = data
        returned = wintypes.DWORD()
        if not get_kernel32().DeviceIoControl(
            fd,
            IOCTL_SCSI_PASS_THROUGH_DIRECT,
            ctypes.byref(header),
            ctypes.sizeof(header),
            ctypes.byref(header),
            ctypes.sizeof(header),
            ctypes.byref(returned),
            None,
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        response = SCSIResponse(
            command,
            platform_header=header,
            status=header.sptd.scsi_status,
            raw_sense=bytes(header.sense[: header.sptd.sense_info_length]),
        )
        response._complete(data, header.sptd.data_transfer_length)
        return response

    def nvme(self, fd, command, timeout):
        property_id, request = _prepare_query(command, timeout)
        size = ctypes.sizeof(StorageProtocolDataDescriptor)
        if command.length > 0xFFFFFFFF - size:
            raise ValueError("NVMe query exceeds the Windows IOCTL size limit")
        buffer = ctypes.create_string_buffer(size + command.length)
        descriptor = StorageProtocolDataDescriptor.from_buffer(buffer)
        descriptor.ProtocolSpecificData = request
        returned = self.query_property(fd, property_id, buffer)
        data = descriptor.ProtocolSpecificData
        if (
            not size <= returned <= ctypes.sizeof(buffer)
            or descriptor.Version != size
            or descriptor.Size != size
            or data.ProtocolType != PROTOCOL_TYPE_NVME
            or data.DataType != request.DataType
        ):
            raise OSError("Invalid NVMe protocol descriptor")

        start = size
        if command.length:
            start = StorageProtocolDataDescriptor.ProtocolSpecificData.offset
            start += data.ProtocolDataOffset
            if (
                start < size
                or data.ProtocolDataLength < command.length
                or start + data.ProtocolDataLength > returned
            ):
                raise OSError("Invalid NVMe payload offset or length")

        response = NVMeResponse(
            command,
            result=data.FixedProtocolReturnData,
            platform_header=descriptor,
        )
        response._complete(
            buffer[start : start + command.length], command.length
        )
        return response
