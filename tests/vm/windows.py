"""Install Windows Server once and run each suite on a disposable overlay."""

import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from tests.vm import machine

GUEST = Path(__file__).parent / "guest/windows"
CACHE = machine.CACHE
IMAGE = CACHE / "windows.qcow2"

EVALUATION_DAYS = 180
INSTALL_TIMEOUT = 3600
LICENSE_URL = "https://aka.ms/useterms"

ISO_URL = (
    "https://software-static.download.prss.microsoft.com/sg/download/"
    "888969d5-f34g-4e03-ac9d-1f9786c66749/SERVER_EVAL_x64FRE_en-us.iso"
)
ISO_SHA256 = "3e4fa6d8507b554856fc9ca6079cc402df11a8b79344871669f0251535255325"

PYTHON_VERSION = "3.14.11"
PYTHON_URL = (
    f"https://www.python.org/ftp/python/{PYTHON_VERSION}/"
    f"python-{PYTHON_VERSION}-embed-amd64.zip"
)
PYTHON_SHA256 = (
    "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
)


def windows_args(disk: Path, bus: str, workdir: Path) -> list[str]:
    return [
        *("-smp", "4"),
        *("-drive", f"file={disk},if=none,id=system,format=qcow2"),
        *("-device", f"ide-hd,drive=system,bus={bus},bootindex=0"),
        *("-monitor", f"unix:{workdir}/monitor,server=on,wait=off"),
    ]


def build():
    iso = machine.download(ISO_URL, ISO_SHA256)
    with tempfile.TemporaryDirectory(prefix="build-", dir=CACHE) as tmp:
        workdir = Path(tmp)
        disk = workdir / "windows.qcow2"
        subprocess.run(
            ["qemu-img", "create", "-q", "-f", "qcow2", str(disk), "32G"],
            check=True,
        )
        answers = workdir / "answers"
        answers.mkdir()
        for name in ("autounattend.xml", "setup.cmd", "agent.cmd"):
            copy_for_windows(GUEST / name, answers / name)
        machine.make_iso(answers, workdir / "answers.iso")

        print("Installing Windows. This takes a while, and is quiet.")
        started = time.monotonic()
        status = machine.run_guest(
            [
                *machine.base_args("4G"),
                *windows_args(disk, "ide.0", workdir),
                *("-drive", f"file={iso},if=none,id=install,media=cdrom"),
                *("-device", "ide-cd,drive=install,bus=ide.1,bootindex=1"),
                "-drive",
                f"file={workdir}/answers.iso,if=none,id=answers,media=cdrom",
                *("-device", "ide-cd,drive=answers,bus=ide.2"),
                *("-nic", "user,model=e1000e"),
            ],
            workdir / "status",
            INSTALL_TIMEOUT,
        )
        if status != 0:
            raise SystemExit("Windows failed to install.")
        disk.replace(IMAGE)
        minutes = (time.monotonic() - started) / 60
        print(f"Built {IMAGE} in {minutes:.0f} minutes.")


def copy_for_windows(source: Path, dest: Path):
    # cmd.exe can misparse batch files with Unix line endings.
    dest.write_text(source.read_text(), newline="\r\n")


def ensure_image(accept_eula: bool):
    reason = "There's no Windows image yet."
    if IMAGE.exists():
        # Overlays never change the image, so this is when it was installed.
        age = (time.time() - IMAGE.stat().st_mtime) / 86400
        if age < EVALUATION_DAYS:
            return
        reason = "The evaluation of Windows has expired, and needs replacing."

    if not accept_eula:
        raise SystemExit(
            f"{reason}\n\n"
            "Installing it downloads 5GB from Microsoft, and is subject to "
            f"their license terms: {LICENSE_URL}\n"
            "You can use an evaluation for testing, but not in production, "
            f"not after {EVALUATION_DAYS} days,\nand you can't share the "
            "image.\n\n"
            "If you've read and accept them, add --accept-eula."
        )
    print(reason)
    build()


def make_payload(dest: Path, pytest_args: list[str]):
    root = dest / "smartie"
    machine.prepare_app(root / "app", machine.WINDOWS, pytest_args)

    with zipfile.ZipFile(machine.download(PYTHON_URL, PYTHON_SHA256)) as z:
        z.extractall(root / "python")
    # The embedded interpreter ignores PYTHONPATH when a ._pth file exists.
    for path in (root / "python").glob("*._pth"):
        path.unlink()

    machine.install_packages(
        root / "site", PYTHON_VERSION, "--python-platform", "windows"
    )
    copy_for_windows(GUEST / "run.cmd", root / "run.cmd")


def run(pytest_args: list[str], timeout: int, accept_eula: bool) -> int:
    machine.require_pycdlib()
    ensure_image(accept_eula)
    with tempfile.TemporaryDirectory(prefix="run-", dir=CACHE) as tmp:
        workdir = Path(tmp)
        make_payload(workdir / "payload", pytest_args)
        cdrom = workdir / "payload.iso"
        machine.make_iso(workdir / "payload", cdrom)

        overlay = workdir / "overlay.qcow2"
        subprocess.run(
            ["qemu-img", "create", "-q", "-f", "qcow2"]
            + ["-b", str(IMAGE), "-F", "qcow2", str(overlay)],
            check=True,
        )
        print("Booting Windows Server 2022", file=sys.stderr)
        return machine.run_guest(
            [
                *machine.base_args("2G"),
                *("-no-reboot", "-nic", "none"),
                *windows_args(overlay, "ide.5", workdir),
                *machine.drive_args(machine.WINDOWS, workdir, cdrom),
                "-drive",
                "if=none,id=empty,media=cdrom,readonly=on",
                "-device",
                "usb-storage,drive=empty,bus=xhci.0,serial=SN-EMPTY",
            ],
            workdir / "status",
            timeout,
        )
