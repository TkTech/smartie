"""Host device discovery and I/O backends."""

import platform


def get_backend():
    system = platform.system()
    if system == "Linux":
        from smartie.platforms.linux import LinuxBackend

        return LinuxBackend()
    if system == "FreeBSD":
        from smartie.platforms.freebsd import FreeBSDBackend

        return FreeBSDBackend()
    if system == "Windows":
        from smartie.platforms.win32 import WindowsBackend

        return WindowsBackend()
    raise NotImplementedError(f"Unsupported platform: {system}")


def paths():
    if platform.system() == "Darwin":
        from smartie.platforms.osx import paths as osx_paths

        return osx_paths()
    return get_backend().paths()
