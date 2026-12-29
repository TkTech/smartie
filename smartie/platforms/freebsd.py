"""FreeBSD CAM pass(4)."""

import ctypes as ct
import errno
import fcntl
import os
import re
import struct
from dataclasses import dataclass
from pathlib import Path

from smartie import ata
from smartie.ata.structures import Command12, Command16
from smartie.commands import Direction
from smartie.nvme import AdminCommand, IdentifyNamespace, NVMeResponse, Status
from smartie.scsi import SCSIResponse, _SCSIInfo
from smartie.scsi.structures import OperationCode

# <cam/cam_ccb.h> and <cam/scsi/scsi_pass.h>, CAM_VERSION 0x1a.
CAMIOCOMMAND = 0xC4E01A02
CAMGETPASSTHRU = 0xC4E01A03
CAM_STATUS_MASK = 0x3F
CAM_REQ_CMP = 1
CAM_SCSI_STATUS_ERROR = 0x0C
CAM_ATA_STATUS_ERROR = 0x1C
CAM_NVME_STATUS_ERROR = 0x20
CAM_AUTOSNS_VALID = 0x80
CAM_DEV_QFRZDIS = 0x400
CAM_PASS_ERR_RECOVER = 0x10000
CAM_CDB_POINTER = 1
PROTO_SCSI = 2
PROTO_ATA = 3
PROTO_ATAPI = 4
PROTO_NVME = 7
CAM_ATAIO_48BIT = 0x01
CAM_ATAIO_FPDMA = 0x02
CAM_ATAIO_NEEDRESULT = 0x08
CAM_ATAIO_DMA = 0x10
XPT_GDEV_TYPE = 2
XPT_SCSI_IO = 0x901
XPT_ATA_IO = 0x918
XPT_NVME_ADMIN = 0x91F
DIRECTIONS = {Direction.READ: 0x40, Direction.WRITE: 0x80, Direction.NONE: 0xC0}


class _Header(ct.Structure):
    _fields_ = [
        ("_queue", ct.c_byte * 80),
        ("func_code", ct.c_uint32),
        ("status", ct.c_uint32),
        ("path", ct.c_void_p),
        ("path_id", ct.c_uint32),
        ("target_id", ct.c_uint32),
        ("target_lun", ct.c_uint64),
        ("flags", ct.c_uint32),
        ("_private", ct.c_byte * 60),
        ("timeout", ct.c_uint32),
        ("_softtimeout", ct.c_long * 2),
    ]


class _CDB(ct.Union):
    _fields_ = [("ptr", ct.c_void_p), ("data", ct.c_ubyte * 16)]


class _SCSI(ct.Structure):
    _fields_ = [
        ("next_ccb", ct.c_void_p),
        ("req_map", ct.c_void_p),
        ("data_ptr", ct.c_void_p),
        ("dxfer_len", ct.c_uint32),
        ("sense_data", ct.c_ubyte * 252),
        ("sense_len", ct.c_ubyte),
        ("cdb_len", ct.c_ubyte),
        ("sglist_cnt", ct.c_uint16),
        ("scsi_status", ct.c_ubyte),
        ("sense_resid", ct.c_ubyte),
        ("resid", ct.c_uint32),
        ("cdb", _CDB),
        ("msg_ptr", ct.c_void_p),
        ("msg_len", ct.c_uint16),
        ("tag_action", ct.c_ubyte),
    ]


class _ATACommand(ct.Structure):
    _fields_ = [
        ("flags", ct.c_ubyte),
        ("command", ct.c_ubyte),
        ("features", ct.c_ubyte),
        ("lba_low", ct.c_ubyte),
        ("lba_mid", ct.c_ubyte),
        ("lba_high", ct.c_ubyte),
        ("device", ct.c_ubyte),
        ("lba_low_exp", ct.c_ubyte),
        ("lba_mid_exp", ct.c_ubyte),
        ("lba_high_exp", ct.c_ubyte),
        ("features_exp", ct.c_ubyte),
        ("sector_count", ct.c_ubyte),
        ("sector_count_exp", ct.c_ubyte),
        ("control", ct.c_ubyte),
    ]


class _ATAResult(ct.Structure):
    _fields_ = [
        ("flags", ct.c_ubyte),
        ("status", ct.c_ubyte),
        ("error", ct.c_ubyte),
        ("lba_low", ct.c_ubyte),
        ("lba_mid", ct.c_ubyte),
        ("lba_high", ct.c_ubyte),
        ("device", ct.c_ubyte),
        ("lba_low_exp", ct.c_ubyte),
        ("lba_mid_exp", ct.c_ubyte),
        ("lba_high_exp", ct.c_ubyte),
        ("sector_count", ct.c_ubyte),
        ("sector_count_exp", ct.c_ubyte),
    ]

    def registers(self):
        return ata.Registers(
            extend=self.flags & CAM_ATAIO_48BIT,
            status=self.status,
            error=self.error,
            device=self.device,
            sector_count=self.sector_count,
            sector_count_exp=self.sector_count_exp,
            lba_low=self.lba_low,
            lba_mid=self.lba_mid,
            lba_high=self.lba_high,
            lba_low_exp=self.lba_low_exp,
            lba_mid_exp=self.lba_mid_exp,
            lba_high_exp=self.lba_high_exp,
        )


class _ATA(ct.Structure):
    _fields_ = [
        ("next_ccb", ct.c_void_p),
        ("cmd", _ATACommand),
        ("res", _ATAResult),
        ("data_ptr", ct.c_void_p),
        ("dxfer_len", ct.c_uint32),
        ("resid", ct.c_uint32),
    ]


class _NVMe(ct.Structure):
    _fields_ = [
        ("next_ccb", ct.c_void_p),
        ("cmd", ct.c_ubyte * 64),
        ("result", ct.c_uint32),
        ("_reserved", ct.c_byte * 10),
        ("status", ct.c_uint16),
        ("data_ptr", ct.c_void_p),
        ("dxfer_len", ct.c_uint32),
    ]


class _DeviceInfo(ct.Structure):
    _fields_ = [
        ("protocol", ct.c_uint32),
        ("inquiry", ct.c_ubyte * 256),
        ("identify", ct.c_uint16 * 256),
        ("serial", ct.c_ubyte * 252),
        ("inq_flags", ct.c_ubyte),
        ("serial_len", ct.c_ubyte),
    ]


class _DeviceList(ct.Structure):
    _fields_ = [("name", ct.c_char * 16), ("unit", ct.c_uint32)]


class _Request(ct.Union):
    _fields_ = [
        ("info", _DeviceInfo),
        ("device", _DeviceList),
        ("scsi", _SCSI),
        ("ata", _ATA),
        ("nvme", _NVMe),
        ("_space", ct.c_byte * 1048),
    ]


class _CCB(ct.Structure):
    _fields_ = [("header", _Header), ("request", _Request)]

    def send(self, fd, func, io, command, timeout):
        self.header.func_code = func
        self.header.flags |= CAM_DEV_QFRZDIS | DIRECTIONS[command.direction]
        self.header.timeout = timeout
        data = command._buffer()
        io.dxfer_len = command.length
        if data is not None:
            io.data_ptr = ct.addressof(data)
        self._data = data
        fcntl.ioctl(fd, CAMIOCOMMAND, self)
        return self.header.status & CAM_STATUS_MASK


@dataclass(frozen=True, kw_only=True)
class _CAMInfo(_SCSIInfo):
    lun: int
    protocol: int

    def uses_ata(self, command) -> bool:
        # MMC BLANK and ATA PASS-THROUGH (12) share opcode 0xA1.
        return (
            self.native_ata or (self.atapi and command._ata_passthrough)
        ) and command.cdb[0] in (
            OperationCode.COMMAND_16,
            OperationCode.COMMAND_12,
        )


def _open_cam(path):
    if ct.sizeof(_CCB) != 1248:
        raise NotImplementedError("FreeBSD requires the 64-bit CAM ABI")
    path = Path(path).resolve(strict=True)
    match = re.fullmatch(r"([a-z]+)([0-9]+)", path.name)
    if path.parent != Path("/dev") or not match:
        raise OSError(errno.ENODEV, "Expected a CAM device", str(path))
    name, unit = match.groups()
    ccb = _CCB()
    device = ccb.request.device
    device.name = name.encode()
    device.unit = int(unit)
    with open("/dev/xpt0", "r+b", buffering=0) as xpt:
        fcntl.ioctl(xpt, CAMGETPASSTHRU, ccb)
    if device.name != b"pass":
        raise OSError(errno.ENODEV, "Missing CAM pass device", str(path))
    lun = ccb.header.target_lun
    fd = os.open(f"/dev/pass{device.unit}", os.O_RDWR)
    try:
        ccb = _CCB()
        ccb.header.func_code = XPT_GDEV_TYPE
        fcntl.ioctl(fd, CAMIOCOMMAND, ccb)
        if ccb.header.status & CAM_STATUS_MASK != CAM_REQ_CMP:
            raise OSError(errno.EIO, "CAM device query failed", str(path))
        info = ccb.request.info
        # CAM reports SATA packet devices as SCSI with an IDENTIFY PACKET block.
        atapi = info.protocol == PROTO_ATAPI or (
            info.protocol == PROTO_SCSI and bool(info.identify[0] & 0x8000)
        )
        serial = (
            bytes(info.serial[: info.serial_len])
            .strip(b" \x00")
            .decode("ascii", "replace")
        )
        return fd, _CAMInfo(
            lun=lun,
            protocol=info.protocol,
            native_ata=info.protocol == PROTO_ATA,
            atapi=atapi,
            serial=serial,
        )
    except BaseException:
        os.close(fd)
        raise


class FreeBSDBackend:
    def __init__(self):
        self._devices: dict[int, _CAMInfo] = {}

    def scsi_info(self, fd: int) -> _CAMInfo:
        return self._devices[fd]

    def paths(self):
        for path in Path("/dev").iterdir():
            if re.fullmatch(r"(?:ada|da|nda)[0-9]+", path.name):
                yield path

    def is_nvme(self, path):
        name = Path(path).resolve().name
        if name.startswith("pass"):
            fd, info = _open_cam(path)
            try:
                return info.protocol == PROTO_NVME
            finally:
                os.close(fd)
        return name.startswith("nda")

    def open(self, path, command_type):
        fd, info = _open_cam(path)
        if (command_type is AdminCommand) != (info.protocol == PROTO_NVME):
            os.close(fd)
            raise OSError(errno.ENODEV, "Unexpected CAM protocol", path)
        self._devices[fd] = info
        return fd

    def close(self, fd):
        del self._devices[fd]
        os.close(fd)

    def scsi(self, fd, command, timeout):
        timeout = timeout or 3000
        info = self.scsi_info(fd)
        if info.uses_ata(command):
            return _ata_io(fd, command, timeout)
        if info.native_ata:
            raise NotImplementedError("Native ATA drives require ATA commands")
        ccb = _CCB()
        io = ccb.request.scsi
        io.sense_len = len(io.sense_data)
        io.cdb_len = len(command.cdb)
        if io.cdb_len <= len(io.cdb.data):
            io.cdb.data[: io.cdb_len] = command.cdb
        else:
            ccb.header.flags = CAM_CDB_POINTER
            ccb._cdb = ct.create_string_buffer(command.cdb)
            io.cdb.ptr = ct.addressof(ccb._cdb)
        io.tag_action = 0x20
        status = ccb.send(fd, XPT_SCSI_IO, io, command, timeout)
        sense = b""
        if ccb.header.status & CAM_AUTOSNS_VALID:
            sense = bytes(io.sense_data[: io.sense_len - io.sense_resid])
        response = SCSIResponse(
            command,
            platform_header=ccb,
            status=io.scsi_status,
            raw_sense=sense,
            transport_error=status not in (CAM_REQ_CMP, CAM_SCSI_STATUS_ERROR),
        )
        if not response.transport_error:
            response._complete(ccb._data, command.length - io.resid)
        return response

    def nvme(self, fd, command, timeout):
        if timeout:
            raise NotImplementedError("FreeBSD controls NVMe timeouts")
        ccb = _CCB()
        io = ccb.request.nvme
        io.cmd[:] = bytes(command)
        if isinstance(command, IdentifyNamespace) and not command.nsid:
            struct.pack_into("<I", io.cmd, 4, self._devices[fd].lun)
        status = ccb.send(fd, XPT_NVME_ADMIN, io, command, timeout)
        if status not in (CAM_REQ_CMP, CAM_NVME_STATUS_ERROR):
            raise OSError(errno.EIO, f"CAM status {status:#x}")
        response = NVMeResponse(
            command,
            platform_header=ccb,
            result=io.result,
            status=Status.from_buffer_copy(
                (io.status >> 1).to_bytes(2, "little")
            ),
        )
        response._complete_admin(ccb._data)
        return response


def _ata_io(fd, command, timeout):
    cdb = command.cdb
    layout = Command16 if cdb[0] == OperationCode.COMMAND_16 else Command12
    if len(cdb) != ct.sizeof(layout):
        raise ValueError("Invalid ATA pass-through CDB")
    task = layout.from_buffer_copy(cdb)
    protocol = ata.Protocol(task.protocol)
    flags = CAM_ATAIO_NEEDRESULT
    if isinstance(task, Command16) and task.extend:
        flags |= CAM_ATAIO_48BIT
    if protocol in (
        ata.Protocol.DMA,
        ata.Protocol.UDMA_DATA_IN,
        ata.Protocol.UDMA_DATA_OUT,
    ):
        flags |= CAM_ATAIO_DMA
    elif protocol == ata.Protocol.FPDMA:
        flags |= CAM_ATAIO_48BIT | CAM_ATAIO_FPDMA
    elif protocol not in (
        ata.Protocol.NON_DATA,
        ata.Protocol.PIO_DATA_IN,
        ata.Protocol.PIO_DATA_OUT,
    ):
        raise NotImplementedError(
            f"Unsupported CAM ATA protocol: {protocol.name}"
        )
    ccb = _CCB()
    if isinstance(
        command,
        (
            ata.Identify,
            ata.SmartReadThresholds,
            ata.SmartReadData,
            ata.SmartReturnStatus,
        ),
    ):
        # Let CAM resolve requeues before interpreting ATA status.
        ccb.header.flags |= CAM_PASS_ERR_RECOVER
    io = ccb.request.ata
    lba = task.lba
    io.cmd = _ATACommand(
        flags=flags,
        command=task.command,
        features=task.features & 0xFF,
        features_exp=task.features >> 8,
        sector_count=task.sector_count & 0xFF,
        sector_count_exp=task.sector_count >> 8,
        lba_low=task.lba_low,
        lba_mid=task.lba_mid,
        lba_high=task.lba_high,
        lba_low_exp=lba >> 24 & 0xFF,
        lba_mid_exp=lba >> 32 & 0xFF,
        lba_high_exp=lba >> 40,
        device=task.device,
    )
    status = ccb.send(fd, XPT_ATA_IO, io, command, timeout)
    registers = None
    if status in (CAM_REQ_CMP, CAM_ATA_STATUS_ERROR):
        registers = io.res.registers()
    response = SCSIResponse(
        command,
        platform_header=ccb,
        status=0 if status == CAM_REQ_CMP else None,
        transport_error=registers is None,
        _registers=registers,
    )
    if not response.transport_error:
        response._complete(ccb._data, command.length - io.resid)
    return response
