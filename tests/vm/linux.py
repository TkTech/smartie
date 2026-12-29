"""Boot the host kernel with a temporary initramfs built from host files."""

import gzip
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import sysconfig
import tempfile
from collections.abc import Iterable
from pathlib import Path

from tests.vm import machine

MODULES = [
    "nvme",
    "ahci",
    "sd_mod",
    "sr_mod",
    "virtio_pci",
    "virtio_scsi",
    "mptsas",
    "megaraid_sas",
    "xhci_pci",
    "usb_storage",
    "uas",
    "scsi_debug",
]

DECOMPRESS = {".zst": "zstd", ".xz": "xz", ".gz": "gzip"}

STDLIB_SKIP = {
    "ensurepip",
    "idlelib",
    "site-packages",
    "dist-packages",
    "test",
    "tkinter",
    "turtledemo",
}


class Initramfs:
    """Minimal writer for the kernel's newc archive format."""

    def __init__(self):
        self._entries: dict[str, tuple] = {}

    def _add(self, path: str, mode: int, data: bytes, mtime: int = 0):
        path = os.path.normpath(path).strip("/")
        parent = os.path.dirname(path)
        if parent and parent not in self._entries:
            self._add(parent, stat.S_IFDIR | 0o755, b"")
        self._entries[path] = (mode, data, mtime)

    def mkdir(self, path: str):
        if path.strip("/") not in self._entries:
            self._add(path, stat.S_IFDIR | 0o755, b"")

    def write(self, path: str, data: bytes, mode: int = 0o644, mtime: int = 0):
        self._add(path, stat.S_IFREG | mode, data, mtime)

    def copy(self, source: Path, dest: str):
        info = source.stat()
        self.write(
            dest,
            source.read_bytes(),
            0o755 if info.st_mode & 0o111 else 0o644,
            # Kept so that the .pyc files we copy stay valid.
            int(info.st_mtime),
        )

    def copy_tree(self, source: Path, dest: str, skip: Iterable[str] = ()):
        for root, dirs, files in os.walk(source):
            dirs[:] = [d for d in dirs if d not in skip]
            relative = Path(root).relative_to(source)
            for name in files:
                path = Path(root) / name
                if path.is_file():
                    self.copy(path, str(Path(dest) / relative / name))

    def save(self, path: Path):
        with gzip.open(path, "wb", compresslevel=1) as f:
            for inode, (name, entry) in enumerate(self._entries.items(), 1):
                self._write_entry(f, inode, name, *entry)
            self._write_entry(f, 0, "TRAILER!!!", 0, b"", 0)

    @staticmethod
    def _write_entry(f, inode, name, mode, data, mtime):
        encoded = name.encode() + b"\x00"
        header = "070701" + "".join(
            f"{value:08X}"
            for value in (
                inode,
                mode,
                0,  # uid
                0,  # gid
                1,  # nlink
                mtime & 0xFFFFFFFF,
                len(data),
                *(0, 0, 0, 0),  # device numbers
                len(encoded),
                0,  # checksum, unused in this variant
            )
        )
        f.write(header.encode() + encoded)
        f.write(b"\x00" * (-(len(header) + len(encoded)) % 4))
        f.write(data)
        f.write(b"\x00" * (-len(data) % 4))


def shared_libraries(binaries: list[Path]) -> set[Path]:
    output = subprocess.run(
        ["ldd", *map(str, binaries)], capture_output=True, text=True, check=True
    ).stdout
    # Keep both paths in ldd output. ELF binaries may name the loader by an alias.
    return {
        Path(path)
        for line in output.splitlines()
        if line.startswith("\t")
        for path in re.findall(r"/\S+", line)
    }


def module_files(release: str) -> list[Path]:
    """Return kernel modules in dependency order."""
    root = Path("/lib/modules") / release

    def name_of(path: str) -> str:
        return os.path.basename(path).split(".ko")[0].replace("-", "_")

    dependencies = {}
    paths = {}
    for line in (root / "modules.dep").read_text().splitlines():
        path, _, needs = line.partition(":")
        dependencies[path] = needs.split()
        paths[name_of(path)] = path
    builtin = {
        name_of(line)
        for line in (root / "modules.builtin").read_text().splitlines()
    }

    ordered: dict[str, None] = {}

    def visit(path: str):
        if path in ordered:
            return
        for needed in dependencies[path]:
            visit(needed)
        ordered[path] = None

    for module in MODULES:
        if module in paths:
            visit(paths[module])
        elif module not in builtin:
            raise SystemExit(
                f"Kernel {release} has no {module} module. Try another "
                "installed kernel with --vm-kernel."
            )
    return [root / path for path in ordered]


def build_initramfs(path: Path, release: str, pytest_args: list[str]):
    fs = Initramfs()
    for directory in ("proc", "sys", "dev", "tmp", "root"):
        fs.mkdir(directory)

    python = Path(sys.executable).resolve()
    stdlib = Path(sysconfig.get_path("stdlib"))
    binaries = [python, *stdlib.glob("lib-dynload/*.so")]
    fs.copy(python, str(python))
    fs.copy_tree(
        stdlib,
        str(stdlib),
        skip={d.name for d in stdlib.glob("config-*")} | STDLIB_SKIP,
    )

    smartctl = shutil.which("smartctl", path=os.defpath + ":/usr/sbin:/sbin")
    if not smartctl:
        raise SystemExit("smartctl not found. Install smartmontools.")
    fs.copy(Path(smartctl), "/usr/sbin/smartctl")
    binaries.append(Path(smartctl))

    for library in shared_libraries(binaries):
        fs.copy(library, str(library))
    fs.write("/etc/ld.so.conf", b"")

    site = path.parent / "site"
    machine.install_packages(site, platform.python_version())
    fs.copy_tree(site, "/site")

    app = path.parent / "app"
    machine.prepare_app(app, machine.LINUX, pytest_args)
    fs.copy_tree(app, "/app")

    for i, module in enumerate(module_files(release)):
        data = module.read_bytes()
        tool = DECOMPRESS.get(module.suffix)
        if tool:
            data = subprocess.run(
                [tool, "-dc"], input=data, stdout=subprocess.PIPE, check=True
            ).stdout
        fs.write(f"/modules/{i:03}-{module.name.split('.ko')[0]}.ko", data)

    init = (Path(__file__).parent / "guest/linux_init.py").read_bytes()
    fs.write("/init", b"#!" + str(python).encode() + b"\n" + init, 0o755)
    fs.save(path)


def find_kernel(release: str) -> Path:
    candidates = [
        Path("/lib/modules") / release / "vmlinuz",
        Path("/boot") / f"vmlinuz-{release}",
    ]
    # Arch doesn't put the version in the name of the file.
    pkgbase = Path("/lib/modules") / release / "pkgbase"
    if pkgbase.exists():
        candidates.append(
            Path("/boot") / f"vmlinuz-{pkgbase.read_text().strip()}"
        )
    for path in candidates:
        if path.exists():
            if not os.access(path, os.R_OK):
                raise SystemExit(
                    f"{path} isn't readable by you. Ubuntu does this by "
                    f"default: sudo chmod +r {path}"
                )
            return path
    raise SystemExit(f"No kernel image found for {release}.")


def kernel_arguments(debug: bool) -> str:
    # PID 1 starts before /dev/urandom exists.
    args = ["console=ttyS0", "panic=-1", "PYTHONHASHSEED=0"]
    args.append("ignore_loglevel" if debug else "quiet")
    # The loader needs /proc to resolve $ORIGIN for uv's libpython.
    # Pass its absolute path to PID 1 until the guest mounts /proc.
    for library in shared_libraries([Path(sys.executable).resolve()]):
        if library.name.startswith("libpython"):
            args.append(f"LD_PRELOAD={os.path.normpath(library)}")
    return " ".join(args)


def run(
    kernel: str, pytest_args: list[str], timeout: int, debug: bool = False
) -> int:
    release = kernel or platform.release()
    image = find_kernel(release)
    print(
        f"Booting Linux {release} with Python {platform.python_version()}",
        flush=True,
    )

    with tempfile.TemporaryDirectory(prefix="smartie-vm-") as tmp:
        workdir = Path(tmp)
        initramfs = workdir / "initramfs.gz"
        build_initramfs(initramfs, release, pytest_args)

        cdrom = workdir / "cdrom.iso"
        with cdrom.open("wb") as f:
            f.truncate(machine.MIB)

        return machine.run_guest(
            [
                *machine.base_args("1G"),
                # The default firmware hangs probing the mptsas1068 controller.
                *("-bios", "qboot.rom", "-nic", "none"),
                *("-no-reboot", "-monitor", "none"),
                *("-kernel", str(image), "-initrd", str(initramfs)),
                *("-append", kernel_arguments(debug)),
                *machine.drive_args(machine.LINUX, workdir, cdrom),
            ],
            workdir / "status",
            timeout,
        )
