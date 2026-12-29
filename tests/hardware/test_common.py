import ast
import ctypes
import errno
import json
import os
import platform
import subprocess
import sys

import pytest

import smartie
from smartie import ata, nvme, scsi
from smartie.device import get_all_devices
from smartie.scsi.structures import DeviceType

linux_only = pytest.mark.skipif(
    platform.system() != "Linux", reason="only applies to Linux"
)


def run_cli(*args, binary=False):
    result = subprocess.run(
        [sys.executable, "-c", "from smartie.cli import cli; cli()", *args],
        capture_output=True,
        check=False,
        encoding=None if binary else "utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_enumerates_every_drive(drives):
    # Optical drives are only listed on Windows.
    expected = {d.path for d in drives if d.kind != "atapi"}
    assert expected <= {d.path for d in get_all_devices()}


@pytest.mark.skipif(platform.system() == "Windows", reason="POSIX symlinks")
@pytest.mark.parametrize(
    "kind,alias",
    [("nvme", "disk"), ("ata", "nvme0")],
    ids=["neutral", "misleading"],
)
def test_device_alias(drives, tmp_path, kind, alias):
    drive = next(d for d in drives if d.kind == kind)
    path = tmp_path / alias
    path.symlink_to(drive.path)
    with smartie.open(path) as device:
        assert device.model == drive.expect["model"]


def test_model(drive):
    with drive.open() as device:
        assert device.model == drive.expect["model"]


def test_serial(drive):
    serial = drive.expect.get("serial")
    if serial is None:
        serial = drive.smartctl["serial_number"]
    with drive.open() as device:
        assert device.serial == serial


def test_temperature_matches_smartctl(drive):
    expected = drive.smartctl.get("temperature", {}).get("current")
    # smartctl uses 0 for SCSI and optical drives without a reading.
    if drive.kind in ("scsi", "atapi") and expected == 0:
        expected = None
    with drive.open() as device:
        assert device.temperature == expected


def test_can_be_reopened(drive):
    device = drive.open()
    for _ in range(2):
        with device:
            assert device.model
            with pytest.raises(IOError):
                device.__enter__()
        assert device.fd is None


def test_missing_device():
    path = (
        r"\\.\PhysicalDrive999"
        if platform.system() == "Windows"
        else "/dev/sd-missing"
    )
    with pytest.raises(FileNotFoundError), smartie.open(path):
        pass


@pytest.mark.skipif(
    platform.system() != "Windows", reason="Windows drive letters"
)
def test_empty_cdrom_by_letter():
    (root,) = (
        path
        for path in os.listdrives()
        if ctypes.windll.kernel32.GetDriveTypeW(path) == 5
        and not os.path.exists(path)
    )
    with smartie.open(root[:2]) as device:
        assert isinstance(device, scsi.SCSIDevice)
        assert device.device_type == DeviceType.CDROM
        assert device.model == "QEMU CD-ROM"
        assert device.smart_table == {}


@linux_only
@pytest.mark.parametrize("path", ["/dev/null", "nvme"])
def test_not_a_drive(path, tmp_path):
    if path == "nvme":
        path = tmp_path / "nvme"
        path.touch()
    with smartie.open(path) as device:
        command = (
            nvme.IdentifyController()
            if isinstance(device, nvme.NVMeDevice)
            else ata.Identify()
        )
        with pytest.raises(OSError) as error:
            device.execute(command)
        response = device.execute(command, check=False)
    assert not response
    assert isinstance(response.error, OSError)
    assert response.error.errno == errno.ENOTTY
    assert response.error.filename == str(path)
    assert error.value.errno == errno.ENOTTY


@pytest.mark.skipif(platform.system() == "Windows", reason="POSIX permissions")
def test_without_root(drive):
    script = (
        "import os, sys; os.setgid(65534); os.setuid(65534)\n"
        "import smartie\n"
        "try: smartie.open(sys.argv[1]).__enter__()\n"
        "except PermissionError: sys.exit(42)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script, drive.path], check=False
    )
    assert result.returncode == 42


def test_cli_lists_every_drive(drives):
    listed = {d["path"]: d for d in json.loads(run_cli("api", "list"))}
    output = run_cli("enumerate")
    if platform.system() == "Windows":
        (empty,) = (d for d in listed.values() if d["model"] == "QEMU CD-ROM")
        assert empty["temperature"] is None
        assert empty["path"] in output
    for drive in drives:
        if drive.kind != "atapi":
            assert listed[drive.path]["model"]
            assert drive.path in output


def test_cli_details(drive):
    with drive.open() as device:
        model = device.model
    assert model in run_cli("details", drive.path)
    assert json.loads(run_cli("api", "get", drive.path))["model"] == model


@pytest.mark.skipif(platform.system() == "Windows", reason="needs smartctl")
def test_disabled_smart(drives):
    disk = next(d for d in drives if d.kind == "ata")
    try:
        subprocess.run(["smartctl", "-s", "off", disk.path], check=True)
        with disk.open() as device:
            for command in (ata.SmartReadData(), ata.SmartReturnStatus()):
                response = device.execute(command, check=False)
                assert response._ata_aborted
        listed = json.loads(run_cli("api", "list"))
        entry = next(d for d in listed if d["path"] == disk.path)
        assert entry["temperature"] is None
        assert disk.path in run_cli("enumerate")
    finally:
        subprocess.run(["smartctl", "-s", "on", disk.path], check=True)


@pytest.mark.skipif(platform.system() != "FreeBSD", reason="native ATA")
def test_native_ata_inquiry(ata):
    from click.testing import CliRunner

    from smartie.cli import cli

    result = CliRunner().invoke(cli, ["dump", ata.path, "inquiry"])
    assert result.exit_code == 1
    assert result.output == "Error: Command unsupported by this device.\n"


def test_cli_dump(drive):
    if drive.kind == "scsi":
        command = scsi.Inquiry()
    elif drive.kind == "nvme":
        command = nvme.IdentifyController()
    else:
        command = ata.Identify(packet=drive.kind == "atapi")
    with drive.open() as device:
        expected = device.execute(command).raw
    name = "inquiry" if drive.kind == "scsi" else "identify"
    raw = run_cli("dump", drive.path, name, "--display", "raw", binary=True)
    assert raw == expected


def test_bytearray_dump(drives):
    drive = next(d for d in drives if d.kind == "nvme")
    source = run_cli("dump", drive.path, "identify", "--display", "bytearray")
    with drive.open() as device:
        expected = device.execute(nvme.IdentifyController()).raw
    call = ast.parse(source, mode="eval").body
    assert call.func.id == "bytearray"
    assert bytes(ast.literal_eval(call.args[0])) == expected
