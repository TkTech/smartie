import json
import platform
import subprocess
import time
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Any

import pytest

import smartie

KINDS = ("nvme", "ata", "atapi", "scsi")


@dataclass
class Drive:
    id: str
    kind: str
    path: str
    expect: dict[str, Any]
    smartctl_path: str | None = None

    def open(self):
        return smartie.open(self.path)

    @cached_property
    def smartctl(self) -> dict[str, Any]:
        if platform.system() == "Windows":
            pytest.skip("The Windows guest has no smartctl")
        options = []
        if platform.system() == "FreeBSD" and self.id == "usb":
            options = ["-d", "scsi"]
        # smartctl also sets exit bits for drive health warnings.
        result = subprocess.run(
            [
                "smartctl",
                "--json",
                "-a",
                *options,
                self.smartctl_path or self.path,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise pytest.UsageError(
                f"Invalid smartctl output for {self.path}: "
                f"{result.stderr or result.stdout}"
            ) from exc


def diskinfo(paths) -> dict[int, str]:
    output = subprocess.check_output(["diskinfo", *paths], text=True)
    return {
        int(size): path
        for path, _, size, *_ in map(str.split, output.splitlines())
    }


def paths_by_size() -> dict[int, str]:
    if platform.system() == "Windows":
        output = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                'Get-Disk | ForEach-Object { "$($_.Number) $($_.Size)" }',
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        return {
            int(size): rf"\\.\PhysicalDrive{number}"
            for number, size in (line.split() for line in output.splitlines())
        }
    if platform.system() == "FreeBSD":
        disks = subprocess.check_output(
            ["sysctl", "-n", "kern.disks"], text=True
        ).split()
        return diskinfo(f"/dev/{disk}" for disk in disks)
    return {
        int((block / "size").read_text()) * 512: f"/dev/{block.name}"
        for block in Path("/sys/block").iterdir()
    }


def wait_for_drives(disks: dict[int, str], timeout: int = 20) -> dict[int, str]:
    # USB disks can appear several seconds after boot.
    deadline = time.monotonic() + timeout
    while True:
        paths = paths_by_size()
        missing = disks.keys() - paths.keys()
        if not missing:
            return paths
        if time.monotonic() >= deadline:
            names = ", ".join(disks[size] for size in sorted(missing))
            raise pytest.UsageError(f"Missing emulated drives: {names}")
        time.sleep(0.25)


@lru_cache(maxsize=1)
def find_drives() -> list[Drive]:
    manifest = Path(__file__).with_name("manifest.json")
    if not manifest.is_file():
        raise pytest.UsageError("Missing guest drive manifest")
    entries = json.loads(manifest.read_text())
    if not entries:
        raise pytest.UsageError("The guest drive manifest is empty")
    paths = wait_for_drives(
        {e["size"]: e["id"] for e in entries if e["kind"] != "atapi"}
    )
    namespaces = {}
    if platform.system() == "FreeBSD":
        # smartctl needs the controller namespace path for each CAM disk.
        namespaces = diskinfo(Path("/dev").glob("nvme*ns*"))
    cdrom = {"Windows": r"\\.\CdRom0", "FreeBSD": "/dev/cd0"}.get(
        platform.system(), "/dev/sr0"
    )
    return [
        Drive(
            id=e["id"],
            kind=e["kind"],
            path=cdrom if e["kind"] == "atapi" else paths[e["size"]],
            expect=e["expect"],
            smartctl_path=namespaces.get(e["size"]),
        )
        for e in entries
    ]


def pytest_generate_tests(metafunc):
    drives = find_drives()
    for name in (*KINDS, "drive"):
        if name in metafunc.fixturenames:
            matching = [d for d in drives if name in (d.kind, "drive")]
            metafunc.parametrize(name, matching, ids=lambda d: d.id)


@pytest.fixture(scope="session")
def drives() -> list[Drive]:
    return find_drives()
