"""Linux SG_IO and NVMe admin passthrough."""

import ctypes
import fcntl
import os
from pathlib import Path

from smartie.commands import Direction
from smartie.nvme import IdentifyNamespace, NVMeResponse, Status
from smartie.scsi import SCSIResponse

IOCTL_SG_IO = 0x2285
NVME_IOCTL_ID = 0x4E40
IOCTL_NVME_ADMIN_CMD = 0xC0484E41
DIRECTIONS = {Direction.NONE: -1, Direction.WRITE: -2, Direction.READ: -3}

_libc = ctypes.CDLL("libc.so.6", use_errno=True)


class SGIOHeader(ctypes.Structure):
    """
    Corresponds to the compat_sg_io_hdr structure in <scsi/sg.h> on Linux.
    """

    _fields_ = [
        ("interface_id", ctypes.c_int),
        ("dxfer_direction", ctypes.c_int),
        ("cmd_len", ctypes.c_ubyte),
        ("mx_sb_len", ctypes.c_ubyte),
        ("iovec_count", ctypes.c_ushort),
        ("dxfer_len", ctypes.c_uint),
        ("dxferp", ctypes.c_void_p),
        ("cmdp", ctypes.c_void_p),
        ("sbp", ctypes.c_void_p),
        ("timeout", ctypes.c_uint),
        ("flags", ctypes.c_uint),
        ("pack_id", ctypes.c_int),
        ("usr_ptr", ctypes.c_void_p),
        ("status", ctypes.c_ubyte),
        ("masked_status", ctypes.c_ubyte),
        ("msg_status", ctypes.c_ubyte),
        ("sb_len_wr", ctypes.c_ubyte),
        ("host_status", ctypes.c_ushort),
        ("driver_status", ctypes.c_ushort),
        ("resid", ctypes.c_int),
        ("duration", ctypes.c_uint),
        ("info", ctypes.c_uint),
    ]


class NVMeAdminCommand(ctypes.Structure):
    _fields_ = [
        ("opcode", ctypes.c_ubyte),
        ("flags", ctypes.c_ubyte),
        ("reserved_1", ctypes.c_ushort),
        ("nsid", ctypes.c_uint32),
        ("cdw2", ctypes.c_uint32),
        ("cdw3", ctypes.c_uint32),
        ("metadata", ctypes.c_uint64),
        ("addr", ctypes.c_uint64),
        ("metadata_len", ctypes.c_uint32),
        ("data_len", ctypes.c_uint32),
        ("cdw10", ctypes.c_uint32),
        ("cdw11", ctypes.c_uint32),
        ("cdw12", ctypes.c_uint32),
        ("cdw13", ctypes.c_uint32),
        ("cdw14", ctypes.c_uint32),
        ("cdw15", ctypes.c_uint32),
        ("timeout_ms", ctypes.c_uint32),
        ("result", ctypes.c_uint32),
    ]


def _ioctl(fd, request, header):
    result = _libc.ioctl(fd, request, ctypes.byref(header))
    if result < 0:
        errno = ctypes.get_errno()
        raise OSError(errno, os.strerror(errno))
    return result


class LinuxBackend:
    def paths(self):
        block = Path("/sys/block")
        if block.is_dir():
            for child in block.iterdir():
                path = Path("/dev") / child.name
                if child.name.startswith(("sd", "nvme")) and path.exists():
                    yield path

    def is_nvme(self, path):
        return Path(path).resolve().name.startswith("nvme")

    def open(self, path, command_type):
        return os.open(path, os.O_RDONLY | os.O_NONBLOCK)

    def close(self, fd):
        os.close(fd)

    def scsi(self, fd, command, timeout):
        cdb = ctypes.create_string_buffer(command.cdb, len(command.cdb))
        data = command._buffer()
        sense = ctypes.create_string_buffer(255)
        header = SGIOHeader(
            interface_id=ord("S"),
            dxfer_direction=DIRECTIONS[command.direction],
            cmd_len=len(cdb),
            cmdp=ctypes.addressof(cdb),
            dxfer_len=command.length,
            dxferp=ctypes.addressof(data) if data is not None else 0,
            mx_sb_len=len(sense),
            sbp=ctypes.addressof(sense),
            timeout=timeout,
        )
        # The returned header retains pointers into these buffers.
        header._buffers = cdb, data, sense
        _ioctl(fd, IOCTL_SG_IO, header)
        response = SCSIResponse(
            command,
            platform_header=header,
            status=header.status,
            raw_sense=sense.raw[: header.sb_len_wr],
            transport_error=bool(header.host_status),
        )
        if not response.transport_error:
            response._complete(data, command.length - header.resid)
        return response

    def nvme(self, fd, command, timeout):
        data = command._buffer()
        nsid = command.nsid
        if isinstance(command, IdentifyNamespace) and not nsid:
            nsid = fcntl.ioctl(fd, NVME_IOCTL_ID)
        header = NVMeAdminCommand(
            opcode=command.opcode,
            nsid=nsid,
            cdw2=command.cdw2,
            cdw3=command.cdw3,
            cdw10=command.cdw10,
            cdw11=command.cdw11,
            cdw12=command.cdw12,
            cdw13=command.cdw13,
            cdw14=command.cdw14,
            cdw15=command.cdw15,
            timeout_ms=timeout,
            addr=ctypes.addressof(data) if data is not None else 0,
            data_len=command.length,
        )
        header._data = data
        result = _ioctl(fd, IOCTL_NVME_ADMIN_CMD, header)
        response = NVMeResponse(
            command,
            platform_header=header,
            status=Status.from_buffer_copy(result.to_bytes(2, "little")),
            result=header.result,
        )
        # The admin ioctl returns no residual byte count.
        known = response and command.expected_length == command.length
        response._complete(
            data, command.length if known or not command.length else None
        )
        return response
