import ctypes
import platform
from types import SimpleNamespace

import pytest

import smartie.ata
import smartie.nvme
import smartie.scsi
from smartie import Direction
from smartie.scsi.structures import InquiryResponse

WINDOWS = platform.system() == "Windows"


def test_execute_validation(nvme):
    device = nvme.open()
    command = smartie.nvme.IdentifyController()
    with pytest.raises(OSError):
        device.execute(command, check=False)
    with device:
        with pytest.raises(TypeError):
            device.execute(smartie.scsi.Inquiry(), check=False)
        with pytest.raises(ValueError):
            device.execute(command, timeout=-1, check=False)


def test_inquiry(scsi):
    cdb = bytes.fromhex("12 00 00 00 60 00")
    assert bytes(smartie.scsi.Inquiry()) == cdb
    with scsi.open() as device:
        raw = device.execute(smartie.scsi.Command(cdb, read=96))
        typed = device.execute(smartie.scsi.Command(cdb, read=InquiryResponse))
    assert typed.raw == raw.data
    assert bytes(typed.data.product_identification) == raw.data[16:32]


def test_ready(scsi):
    with scsi.open() as device:
        ready = device.execute(smartie.scsi.TestUnitReady(), check=False)
    if scsi.id == "megaraid":
        assert not ready and ready.sense.additional_sense_code == 0x44
    else:
        assert ready and ready.data is None and ready.raw == b""


def test_capacity(scsi):
    with scsi.open() as device:
        capacity = device.execute(smartie.scsi.ReadCapacity16(), check=False)
    if WINDOWS and scsi.id == "usb":
        assert not capacity and capacity.sense.sense_key == 0x05
    else:
        assert capacity.data.last_lba > 0
        assert capacity.data.block_length == 512


@pytest.fixture
def scsi_debug(drives):
    if platform.system() != "Linux":
        pytest.skip("requires Linux scsi_debug")
    drive = next(d for d in drives if d.id == "scsi-debug")
    with drive.open() as device:
        yield device


def test_scsi_pages(scsi_debug):
    serial = scsi_debug.execute(smartie.scsi.Inquiry(evpd=True, page_code=0x80))
    temperature = scsi_debug.execute(smartie.scsi.LogSense(page_code=0x0D))
    assert serial.data[1] == 0x80
    assert temperature.data[0] & 0x3F == 0x0D


def test_short_inquiry(scsi_debug):
    command = smartie.scsi.Inquiry(allocation_length=4)
    inquiry = scsi_debug.execute(command)
    strict = scsi_debug.execute(
        smartie.scsi.Command(bytes(command), read=InquiryResponse), check=False
    )
    assert len(inquiry.raw) == 4 and inquiry.data.version == inquiry.raw[2]
    assert isinstance(strict.error, OSError) and strict.raw == inquiry.raw


def test_ata_smart(ata):
    with ata.open() as device:
        smart = device.execute(smartie.ata.SmartReadData())
    assert len(smart.raw) == 512
    assert smart.data.checksum == smart.raw[511]
    assert sum(smart.raw) % 256 == 0


@pytest.mark.skipif(
    platform.system() != "FreeBSD", reason="CAM ATA translation"
)
def test_cam_queued_read(ata):
    command = smartie.ata.PassThrough16(
        smartie.ata.Opcode.READ_FPDMA_QUEUED,
        protocol=smartie.ata.Protocol.FPDMA,
        sectors=1,
    )
    with ata.open() as device:
        response = device.execute(command, timeout=0)
    assert response.platform_header.header.timeout == 3000
    assert response.raw == bytes(512)


@pytest.mark.skipif(platform.system() != "FreeBSD", reason="CAM ATAPI routing")
def test_cam_optical_opcode(atapi):
    from smartie.ata.structures import Command12

    cdb = Command12(operation_code=0xA1)
    typed = smartie.scsi.Command(cdb)
    raw = smartie.scsi.Command(bytes(cdb))
    assert typed == raw
    with atapi.open() as device:
        info = device._info
        assert info.uses_ata(typed)
        assert not info.uses_ata(raw)
        inquiry = device.execute(smartie.scsi.Inquiry(), timeout=0)
        assert inquiry.platform_header.header.timeout == 3000


def test_identify_wrapper(ata):
    with ata.open() as device:
        response = smartie.ata.identify(SimpleNamespace(execute=device.execute))
    assert len(response.raw) == 512


@pytest.mark.skipif(platform.system() != "FreeBSD", reason="CAM ATA abort")
def test_cam_packet_identify(atapi):
    with atapi.open() as device:
        response = smartie.ata.identify(SimpleNamespace(execute=device.execute))
    assert response.data.device_type == 1


def test_reuse_command(nvme):
    command = smartie.nvme.IdentifyController()
    with nvme.open() as device:
        first = device.execute(command)
        second = device.execute(command)
    assert first.bytes_transferred == len(first.raw) == 4096
    assert first.data is not second.data
    assert first.data.vendor_id == second.data.vendor_id != 0


def test_nvme_log(nvme):
    class Health(ctypes.Structure):
        _fields_ = [
            ("warnings", ctypes.c_ubyte),
            ("rest", ctypes.c_ubyte * 511),
        ]

    with nvme.open() as device:
        raw = device.execute(smartie.nvme.GetLogPage(0x02, length=512))
        custom = device.execute(
            smartie.nvme.AdminCommand(
                opcode=2, nsid=0xFFFFFFFF, cdw10=0x7F0002, read=Health
            )
        )
    assert (
        raw.data[0] == custom.data.warnings == nvme.expect["critical_warning"]
    )


def test_transfer_buffers():
    payload = bytearray(b"data")
    cmd = smartie.scsi.Command(bytes(6), write=payload)
    payload.clear()
    assert cmd.direction == Direction.WRITE
    assert cmd.write == b"data"
    with pytest.raises(AttributeError):
        cmd.length = 1  # pyrefly: ignore[read-only]
    vendor = smartie.nvme.AdminCommand(0xC1, cdw15=0x12345678, write=b"a\0b")
    assert bytes(vendor)[60:] == bytes.fromhex("78 56 34 12")
    assert vendor.length == 3
    with pytest.raises(ValueError):
        smartie.scsi.Command(bytes(6), read=1, write=b"x")
    with pytest.raises(ValueError):
        smartie.nvme.GetLogPage(2, length=513)
    with pytest.raises(ValueError):
        smartie.nvme.AdminCommand(0x100)


def test_command_encoding():
    queued = smartie.ata.PassThrough16(
        smartie.ata.Opcode.WRITE_FPDMA_QUEUED,
        protocol=smartie.ata.Protocol.FPDMA,
        sectors=1,
        write=bytes(512),
    )
    assert bytes(queued) == bytes.fromhex(
        "85 19 05 00 01 00 00 00 00 00 00 00 00 40 61 00"
    )
    command = smartie.ata.PassThrough16(
        command=0x24,
        lba=0x010203040506,
        sectors=1,
        sector_size=4096,
        protocol=smartie.ata.Protocol.PIO_DATA_IN,
    )
    assert command.length == 4096
    assert bytes(command) == bytes.fromhex(
        "85 09 1e 00 00 00 01 03 06 02 05 01 04 00 24 00"
    )
    log = smartie.nvme.GetLogPage(2, length=0x40004, offset=0x100000004)
    assert bytes(log)[40:56] == bytes.fromhex(
        "02 00 00 00 01 00 00 00 04 00 00 00 01 00 00 00"
    )
