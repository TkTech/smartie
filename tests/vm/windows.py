"""Install Windows Server once and run each suite on a disposable overlay."""

import hashlib
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import List

from tests.vm import machine

GUEST = Path(__file__).parent / "guest/windows"
CACHE = (
    Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    / "smartie-vm"
)
IMAGE = CACHE / "windows.qcow2"

EVALUATION_DAYS = 180
INSTALL_TIMEOUT = 3600
LICENSE_URL = "https://aka.ms/useterms"

ISO_URL = (
    "https://software-static.download.prss.microsoft.com/sg/download/"
    "888969d5-f34g-4e03-ac9d-1f9786c66749/SERVER_EVAL_x64FRE_en-us.iso"
)
ISO_SHA256 = "3e4fa6d8507b554856fc9ca6079cc402df11a8b79344871669f0251535255325"

PYTHON_VERSION = "3.13.0"
PYTHON_URL = (
    f"https://www.python.org/ftp/python/{PYTHON_VERSION}/"
    f"python-{PYTHON_VERSION}-embed-amd64.zip"
)
PYTHON_SHA256 = (
    "01c32d0737432240adcf0bbc1d32327f0976d3a1e1427774bc8febc8f1c03111"
)


def download(url: str, sha256: str) -> Path:
    path = CACHE / url.rsplit("/", 1)[1]
    if path.exists():
        return path

    CACHE.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    digest = hashlib.sha256()
    with urllib.request.urlopen(url) as response, partial.open("wb") as f:
        total = int(response.headers["Content-Length"])
        done = 0
        reported = -1
        while chunk := response.read(1024 * 1024):
            f.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            if done * 10 // total != reported:
                reported = done * 10 // total
                print(f"Downloading {path.name}: {reported * 10}%", flush=True)
    if digest.hexdigest() != sha256:
        partial.unlink()
        raise SystemExit(f"{url} doesn't have the expected SHA-256.")
    partial.rename(path)
    return path


def require_pycdlib():
    try:
        import pycdlib
    except ImportError:
        raise SystemExit("pycdlib is missing: uv sync --all-extras --group vm")
    return pycdlib


def make_iso(source: Path, dest: Path):
    pycdlib = require_pycdlib()
    iso = pycdlib.PyCdlib()
    iso.new(joliet=3, vol_ident="SMARTIE")
    iso_dirs = {source: ""}
    # Windows uses the Joliet names. ISO 9660 names only need to be unique.
    for i, path in enumerate(sorted(source.rglob("*"))):
        name = "/" + path.relative_to(source).as_posix()
        short = f"{iso_dirs[path.parent]}/{i:07}"
        if path.is_dir():
            iso_dirs[path] = short
            iso.add_directory(short, joliet_path=name)
        else:
            iso.add_file(str(path), f"{short}.;1", joliet_path=name)
    iso.write(str(dest))
    iso.close()


def windows_args(disk: Path, bus: str, workdir: Path) -> List[str]:
    return [
        *("-smp", "4"),
        *("-drive", f"file={disk},if=none,id=system,format=qcow2"),
        *("-device", f"ide-hd,drive=system,bus={bus},bootindex=0"),
        *("-monitor", f"unix:{workdir}/monitor,server=on,wait=off"),
    ]


def build():
    iso = download(ISO_URL, ISO_SHA256)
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
        make_iso(answers, workdir / "answers.iso")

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


def make_payload(dest: Path, pytest_args: List[str]):
    root = dest / "smartie"
    machine.prepare_app(root / "app", machine.WINDOWS, pytest_args)

    with zipfile.ZipFile(download(PYTHON_URL, PYTHON_SHA256)) as z:
        z.extractall(root / "python")
    # The embedded interpreter ignores PYTHONPATH when a ._pth file exists.
    for path in (root / "python").glob("*._pth"):
        path.unlink()

    machine.install_packages(
        root / "site", PYTHON_VERSION, "--python-platform", "windows"
    )
    copy_for_windows(GUEST / "run.cmd", root / "run.cmd")


def run(pytest_args: List[str], timeout: int, accept_eula: bool) -> int:
    require_pycdlib()
    ensure_image(accept_eula)
    with tempfile.TemporaryDirectory(prefix="run-", dir=CACHE) as tmp:
        workdir = Path(tmp)
        make_payload(workdir / "payload", pytest_args)
        cdrom = workdir / "payload.iso"
        make_iso(workdir / "payload", cdrom)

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
