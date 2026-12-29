import ctypes
import re
from ctypes import wintypes
from functools import cache

from smartie.device import Device

IOCTL_STORAGE_QUERY_PROPERTY = 0x2D1400
STORAGE_DEVICE_PROPERTY = 0
BUS_TYPE_NVME = 17


@cache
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


class WindowsDevice(Device):
    access = 0

    def __enter__(self):
        if self.fd is not None:
            raise IOError("Device is already open.")

        path = self.path
        if re.fullmatch(r"[A-Za-z]:", path):
            path = rf"\\.\{path}"

        handle = get_kernel32().CreateFileW(
            path,
            self.access,
            0x01 | 0x02,  # FILE_SHARE_READ | FILE_SHARE_WRITE
            None,
            3,  # OPEN_EXISTING
            0,
            None,
        )
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        self.fd = handle
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.fd is not None:
            get_kernel32().CloseHandle(self.fd)
            self.fd = None

    def query_property(self, property_id, buffer) -> int:
        query = StoragePropertyQuery.from_buffer(buffer)
        query.PropertyId = property_id
        query.QueryType = 0  # PropertyStandardQuery
        returned = wintypes.DWORD()
        if not get_kernel32().DeviceIoControl(
            self.fd,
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

    def is_nvme(self) -> bool:
        buffer = ctypes.create_string_buffer(1024)
        try:
            size = self.query_property(STORAGE_DEVICE_PROPERTY, buffer)
        except OSError as error:
            if error.winerror in (1, 50):  # Invalid function or not supported
                return False
            raise
        if size < ctypes.sizeof(StorageDeviceDescriptor):
            raise OSError("Incomplete storage device descriptor")
        return (
            StorageDeviceDescriptor.from_buffer(buffer).BusType == BUS_TYPE_NVME
        )
