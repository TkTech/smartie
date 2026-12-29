"""Provision FreeBSD once, then boot a disposable snapshot without networking."""

import hashlib
import lzma
import shutil
import subprocess
import tempfile
from pathlib import Path

from tests.vm import machine

RELEASE = "15.2-RELEASE"
URL = (
    f"https://download.freebsd.org/releases/VM-IMAGES/{RELEASE}/amd64/Latest/"
    f"FreeBSD-{RELEASE}-amd64-BASIC-CLOUDINIT-ufs.qcow2.xz"
)
SHA256 = "e07479cac65f61f44623b3251aeae53223887e0fc2347d84ed190f01e9d1425b"
SETUP = Path(__file__).parent / "guest/freebsd/setup.sh"
IMAGE_KEY = hashlib.sha256(
    bytes.fromhex(SHA256) + SETUP.read_bytes()
).hexdigest()[:16]
IMAGE = machine.CACHE / f"freebsd-{RELEASE}-{IMAGE_KEY}.qcow2"


def boot_args(disk: Path, *, snapshot: bool) -> list[str]:
    return [
        *machine.base_args("2G"),
        "-no-reboot",
        *("-smp", "2"),
        "-drive",
        (
            f"file={disk},if=none,id=system,format=qcow2,"
            f"snapshot={'on' if snapshot else 'off'}"
        ),
        *("-device", "virtio-blk-pci,drive=system,bootindex=0"),
    ]


def build():
    archive = machine.download(URL, SHA256)
    with tempfile.TemporaryDirectory(dir=machine.CACHE) as tmp:
        work = Path(tmp)
        disk = work / "freebsd.qcow2"
        with lzma.open(archive) as src, disk.open("wb") as dst:
            shutil.copyfileobj(src, dst, 1024 * 1024)
        subprocess.run(["qemu-img", "resize", str(disk), "10G"], check=True)
        seed = work / "seed"
        seed.mkdir()
        (seed / "meta-data").write_text("instance-id: smartie\n")
        shutil.copy(SETUP, seed / "user-data")
        iso = work / "seed.iso"
        machine.make_iso(seed, iso, "cidata")
        status = machine.run_guest(
            [
                *boot_args(disk, snapshot=False),
                *("-nic", "user,model=virtio-net-pci"),
                *("-cdrom", str(iso)),
            ],
            work / "status",
            1200,
        )
        if status:
            raise SystemExit("FreeBSD provisioning failed")
        disk.replace(IMAGE)


def run(pytest_args: list[str], timeout: int) -> int:
    machine.require_pycdlib()
    if not IMAGE.exists():
        print(f"Provisioning FreeBSD {RELEASE}", flush=True)
        build()
    print(f"Booting FreeBSD {RELEASE}", flush=True)
    with tempfile.TemporaryDirectory(dir=machine.CACHE) as tmp:
        work = Path(tmp)
        payload = work / "payload"
        machine.prepare_app(payload / "app", machine.FREEBSD, pytest_args)
        machine.install_packages(payload / "site", "3.11")
        iso = work / "payload.iso"
        machine.make_iso(payload, iso)
        return machine.run_guest(
            [
                *boot_args(IMAGE, snapshot=True),
                *("-nic", "none"),
                *machine.drive_args(machine.FREEBSD, work, iso),
            ],
            work / "status",
            timeout,
        )
