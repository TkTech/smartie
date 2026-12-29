"""The same drive definitions configure QEMU and the guest's test manifest."""

import hashlib
import json
import os
import shutil
import subprocess
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
MIB = 1024 * 1024
CACHE = (
    Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    / "smartie-vm"
)

LINUX = "linux"
WINDOWS = "windows"
FREEBSD = "freebsd"


@dataclass(frozen=True)
class Drive:
    id: str
    kind: str
    # The guest identifies disks by capacity, independently of smartie.
    size_mib: int
    expect: dict[str, Any]
    # Empty for disks supplied by the guest kernel, such as scsi_debug.
    devices: tuple[str, ...] = ()
    guests: tuple[str, ...] = (LINUX, WINDOWS, FREEBSD)


def _nvme(name: str, size_mib: int, warning: int = 0) -> Drive:
    serial = f"SN-{name.upper()}"
    return Drive(
        id=name,
        kind="nvme",
        size_mib=size_mib,
        expect={
            "model": "QEMU NVMe Ctrl",
            "serial": serial,
            "critical_warning": warning,
            "blocks": size_mib * MIB // 512,
        },
        devices=(
            f"nvme,drive={name},serial={serial},smart_critical_warning={warning}",
        ),
    )


def _sata(
    name: str, size_mib: int, port: int, model: str, serial: str, rpm: int
) -> Drive:
    return Drive(
        id=name,
        kind="ata",
        size_mib=size_mib,
        expect={"model": model, "serial": serial.strip()},
        devices=(
            (
                f"ide-hd,drive={name},bus=ide.{port},serial={serial},"
                f"model={model},rotation_rate={rpm}"
            ),
        ),
    )


def _scsi(
    name: str,
    size_mib: int,
    controller: str,
    bus: str,
    *,
    guests: tuple[str, ...] = (LINUX,),
    **expect,
) -> Drive:
    # Linux ignores disks on a SAS controller if they have no WWN.
    wwn = 0x5000C50000000000 + size_mib
    model = name.upper()
    serial = f"SN-{model}"
    return Drive(
        id=name,
        kind="scsi",
        size_mib=size_mib,
        devices=(
            controller,
            (
                f"scsi-hd,drive={name},bus={bus},vendor=SMARTIE,"
                f"product={model},serial={serial},wwn={wwn:#x}"
            ),
        ),
        expect={
            "vendor": "SMARTIE",
            "model": model,
            "serial": serial,
            **expect,
        },
        guests=guests,
    )


DRIVES = [
    _nvme("nvme", 64),
    # Low spare capacity (bit 0) and degraded reliability (bit 2).
    _nvme("nvme-failing", 65, warning=5),
    _sata("sata-hdd", 66, 0, "SMARTIE SATA HDD", " ", rpm=7200),
    # Model and serial fill their fields, so there's no padding to strip.
    _sata("sata-ssd", 67, 1, "M" * 40, "S" * 20, rpm=1),
    _scsi(
        "virtio",
        68,
        "virtio-scsi-pci,id=vscsi",
        "vscsi.0",
        guests=(LINUX, FREEBSD),
    ),
    # QEMU drops sense data from this controller.
    _scsi(
        "sas",
        69,
        "mptsas1068,id=mpt",
        "mpt.0",
        guests=(LINUX, WINDOWS),
        transport_error=True,
    ),
    _scsi("megaraid", 70, "megasas,id=mega,use_jbod=on", "mega.0"),
    # The Windows UAS driver fails to start with QEMU.
    _scsi("uas", 71, "usb-uas,id=uas,bus=xhci.0", "uas.0"),
    Drive(
        id="usb",
        kind="scsi",
        size_mib=72,
        devices=("usb-storage,drive=usb,bus=xhci.0,serial=SN-USB",),
        expect={"vendor": "QEMU", "model": "QEMU HARDDISK", "serial": "SN-USB"},
    ),
    Drive(
        id="scsi-debug",
        kind="scsi",
        size_mib=16,
        expect={"vendor": "Linux", "model": "scsi_debug", "descriptor": True},
        guests=(LINUX,),
    ),
    Drive(
        id="cdrom",
        kind="atapi",
        size_mib=0,
        devices=(
            "ide-cd,drive=cdrom,bus=ide.2,serial=SN-CDROM,model=SMARTIE CDROM",
        ),
        expect={"model": "SMARTIE CDROM", "serial": "SN-CDROM"},
    ),
]


def drives_for(guest: str) -> list[Drive]:
    drives = [d for d in DRIVES if guest in d.guests]
    ids = set()
    sizes = {}
    for drive in drives:
        if drive.id in ids:
            raise ValueError(f"Duplicate drive ID {drive.id!r} on {guest}")
        if drive.size_mib in sizes:
            raise ValueError(
                f"{sizes[drive.size_mib]} and {drive.id} both use "
                f"{drive.size_mib} MiB on {guest}"
            )
        ids.add(drive.id)
        sizes[drive.size_mib] = drive.id
    return drives


def manifest(guest: str) -> list[dict[str, Any]]:
    return [
        {
            "id": d.id,
            "kind": d.kind,
            "size": d.size_mib * MIB,
            "expect": d.expect,
        }
        for d in drives_for(guest)
    ]


def download(url: str, sha256: str) -> Path:
    path = CACHE / url.rsplit("/", 1)[1]
    if path.exists():
        return path

    CACHE.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    digest = hashlib.sha256()
    with urllib.request.urlopen(url) as response, partial.open("wb") as f:
        total = int(response.headers.get("Content-Length", 0))
        done = 0
        reported = -1
        while chunk := response.read(1024 * 1024):
            f.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            if total and done * 10 // total != reported:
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


def make_iso(source: Path, dest: Path, label: str = "SMARTIE"):
    pycdlib = require_pycdlib()
    iso = pycdlib.PyCdlib()
    iso.new(joliet=3, vol_ident=label)
    iso_dirs = {source: ""}
    # Guests use Joliet names. ISO 9660 names only need to be unique.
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


def install_packages(site: Path, version: str, *options: str):
    subprocess.run(
        [
            *("uv", "pip", "install", "-q", "--target", str(site)),
            *("--only-binary", ":all:", "--python-version", version),
            *("-r", "pyproject.toml", "--extra", "cli", "--group", "test"),
            *options,
        ],
        cwd=REPO,
        check=True,
    )


def prepare_app(app: Path, guest: str, pytest_args: list[str]):
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for tree in ("smartie", "tests/hardware"):
        shutil.copytree(REPO / tree, app / tree, ignore=ignore)
    shutil.copy(Path(__file__).parent / "guest/run.py", app)
    (app / "tests/hardware/manifest.json").write_text(
        json.dumps(manifest(guest))
    )
    (app / "args.json").write_text(json.dumps(pytest_args))


def qemu_binary() -> str:
    binary = os.environ.get("QEMU", "qemu-system-x86_64")
    found = shutil.which(binary)
    if not found:
        raise SystemExit(f"{binary} not found. Install QEMU, or set $QEMU.")
    return found


def base_args(memory: str) -> list[str]:
    return [
        qemu_binary(),
        *("-accel", "kvm", "-accel", "tcg"),
        *("-machine", "q35", "-cpu", "max", "-m", memory),
        *("-display", "none"),
    ]


def drive_args(guest: str, workdir: Path, cdrom: Path) -> list[str]:
    args = ["-device", "qemu-xhci,id=xhci"]
    for drive in drives_for(guest):
        if not drive.devices:
            continue
        if drive.kind == "atapi":
            args += [
                "-drive",
                (
                    f"file={cdrom},if=none,id={drive.id},format=raw,media=cdrom,"
                    "readonly=on"
                ),
            ]
        else:
            backing = workdir / f"{drive.id}.img"
            with backing.open("wb") as f:
                f.truncate(drive.size_mib * MIB)
            args += [
                "-drive",
                f"file={backing},if=none,id={drive.id},format=raw",
            ]
        for device in drive.devices:
            args += ["-device", device]
    return args


def run_guest(args: list[str], status_file: Path, timeout: int) -> int:
    """The guest sends logs over COM1 and its exit code over COM2."""
    status_file.write_text("")
    args = [*args, "-serial", "stdio", "-serial", f"file:{status_file}"]
    try:
        result = subprocess.run(
            args, stdin=subprocess.DEVNULL, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        print(f"\nThe guest didn't finish within {timeout} seconds.")
        return 124

    if result.returncode != 0:
        print(f"\nQEMU exited with status {result.returncode}.")
        return 125

    status = status_file.read_bytes().strip()
    if not 1 <= len(status) <= 3 or not status.isdigit() or int(status) > 255:
        print("\nThe guest did not report a valid exit code.")
        return 125
    return int(status)
