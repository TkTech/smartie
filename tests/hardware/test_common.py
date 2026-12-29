import errno
import json
import os
import platform
import subprocess
import sys

import pytest

from smartie.device import get_all_devices, get_device
from tests.hardware import NO_WINDOWS_NVME

linux_only = pytest.mark.skipif(
    platform.system() != "Linux", reason="only applies to Linux"
)


def smartie(*args) -> str:
    result = subprocess.run(
        [sys.executable, "-c", "from smartie.cli import cli; cli()", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_enumerates_every_drive(drives):
    # Optical drives are only listed on Windows.
    expected = {d.path for d in drives if d.kind != "atapi"}
    assert expected <= {d.path for d in get_all_devices()}


def test_model(drive):
    with drive.open() as device:
        assert device.model == drive.expect["model"]


def test_serial(drive, request):
    if drive.kind == "nvme":
        request.applymarker(NO_WINDOWS_NVME)
    if drive.kind == "scsi":
        request.applymarker(
            pytest.mark.xfail(
                strict=True,
                raises=AssertionError,
                reason="needs INQUIRY's Unit Serial Number page (0x80)",
            )
        )
    serial = drive.expect.get("serial")
    if serial is None:
        serial = drive.smartctl["serial_number"]
    with drive.open() as device:
        assert device.serial == serial


def test_temperature_matches_smartctl(drive, request):
    expected = drive.smartctl.get("temperature", {}).get("current")
    # smartctl uses 0 for SCSI and optical drives without a reading.
    if drive.kind in ("scsi", "atapi") and expected == 0:
        expected = None
    if drive.kind == "scsi" and expected:
        request.applymarker(
            pytest.mark.xfail(
                strict=True,
                raises=AssertionError,
                reason="needs LOG SENSE's Temperature page (0x0D)",
            )
        )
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
    with pytest.raises(FileNotFoundError):
        with get_device(path):
            pass


@linux_only
@pytest.mark.parametrize("path", ["/dev/null", "nvme"])
def test_not_a_drive(path, tmp_path):
    if path == "nvme":
        path = tmp_path / "nvme"
        path.touch()
    with get_device(path) as device:
        with pytest.raises(OSError) as error:
            device.identify()
    assert error.value.errno == errno.ENOTTY


@linux_only
def test_without_root(drive):
    script = (
        "import os, sys; os.setgid(65534); os.setuid(65534)\n"
        "from smartie.device import get_device\n"
        "try: get_device(sys.argv[1]).__enter__()\n"
        "except PermissionError: sys.exit(42)\n"
    )
    result = subprocess.run([sys.executable, "-c", script, drive.path])
    assert result.returncode == 42


def test_cli_lists_every_drive(drives):
    listed = {d["path"]: d for d in json.loads(smartie("api", "list"))}
    output = smartie("enumerate")
    for drive in drives:
        if drive.kind != "atapi":
            assert listed[drive.path]["model"]
            assert drive.path in output


def test_cli_details(drive):
    with drive.open() as device:
        model = device.model
    assert model in smartie("details", drive.path)
    assert json.loads(smartie("api", "get", drive.path))["model"] == model
