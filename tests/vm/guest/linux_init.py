# PID 1 of the Linux guest. The shebang is added when the image is built.
import ctypes
import os
import subprocess
import sys
import time
import traceback

MODULE_ARGS = {
    # dsense=1 selects descriptor format sense data.
    "scsi_debug": b"dsense=1 dev_size_mb=16",
}

libc = ctypes.CDLL("libc.so.6", use_errno=True)


def load_modules():
    for name in sorted(os.listdir("/modules")):
        module = name[4:-3]
        with open(f"/modules/{name}", "rb") as f:
            image = f.read()
        args = MODULE_ARGS.get(module, b"")
        # init_module(2), which has no libc wrapper.
        if libc.syscall(175, image, ctypes.c_ulong(len(image)), args) != 0:
            print(f"{module}: {os.strerror(ctypes.get_errno())}")


def main():
    for kind, target in (
        ("proc", "/proc"),
        ("sysfs", "/sys"),
        ("devtmpfs", "/dev"),
    ):
        libc.mount(kind.encode(), target.encode(), kind.encode(), 0, None)

    console = os.open("/dev/ttyS0", os.O_RDWR | os.O_NOCTTY)
    for fd in range(3):
        os.dup2(console, fd)

    status = 1
    try:
        load_modules()
        status = subprocess.call(
            [sys.executable, "run.py"],
            cwd="/app",
            env={
                "HOME": "/root",
                "PATH": "/usr/sbin:/usr/bin",
                "PYTHONPATH": "/app:/site",
                "TERM": "dumb",
            },
        )
    except BaseException:  # noqa: BLE001 - PID 1 must report failure and power off.
        traceback.print_exc()

    sys.stdout.flush()
    with open("/dev/ttyS1", "w") as f:
        f.write(str(status))
    time.sleep(0.2)
    libc.reboot(0x4321FEDC)  # RB_POWER_OFF


main()
