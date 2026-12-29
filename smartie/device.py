"""Device discovery and command execution."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    Generic,
    Iterable,
    List,
    Literal,
    Optional,
    TypeVar,
    Union,
    overload,
)

from smartie import platforms
from smartie.commands import Command, Response, T, uint

if TYPE_CHECKING:
    from smartie import nvme, scsi


D = TypeVar("D", bound="Device")
C = TypeVar("C", bound=Command)


class Device(ABC, Generic[C]):
    """A device handle. Use ``with smartie.open(path) as device:`` to open it."""

    fd: Optional[int] = None
    _command_type: type
    _response_type: type

    def __init__(self, path: Union[Path, str], backend=None):
        self.path = str(path)
        self._backend = (
            backend if backend is not None else platforms.get_backend()
        )

    def __repr__(self):
        return f"{self.__class__.__name__}(path={self.path!r})"

    def __enter__(self: D) -> D:
        if self.fd is not None:
            raise OSError("Device is already open")
        self.fd = self._backend.open(self.path, self._command_type)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.fd is not None:
            fd, self.fd = self.fd, None
            self._backend.close(fd)

    @overload
    def execute(
        self: Device[scsi.Command],
        command: scsi.Command[T],
        *,
        check: Literal[True] = True,
        timeout: Optional[int] = None,
    ) -> scsi.SCSIResponse[T]: ...

    @overload
    def execute(
        self: Device[nvme.AdminCommand],
        command: nvme.AdminCommand[T],
        *,
        check: Literal[True] = True,
        timeout: Optional[int] = None,
    ) -> nvme.NVMeResponse[T]: ...

    @overload
    def execute(
        self: Device[scsi.Command],
        command: scsi.Command[T],
        *,
        check: bool,
        timeout: Optional[int] = None,
    ) -> Union[scsi.SCSIResponse[T], scsi.SCSIResponse[None]]: ...

    @overload
    def execute(
        self: Device[nvme.AdminCommand],
        command: nvme.AdminCommand[T],
        *,
        check: bool,
        timeout: Optional[int] = None,
    ) -> Union[nvme.NVMeResponse[T], nvme.NVMeResponse[None]]: ...

    def execute(
        self,
        command: Command[T],
        *,
        check: bool = True,
        timeout: Optional[int] = None,
    ) -> Response[Any]:
        """Submit a command with an optional timeout in milliseconds.

        Pass check=False to inspect a failure through the response.
        """
        if not isinstance(command, self._command_type):
            raise TypeError(
                f"{type(command).__name__} cannot run on {type(self).__name__}"
            )
        if self.fd is None:
            raise OSError("Device is not open")
        if timeout is not None:
            uint(timeout, 32, "timeout")
        try:
            response = self._execute(command, timeout)
        except OSError as error:
            if error.filename is None and error.errno is not None:
                error.filename = self.path
            if check:
                raise
            response = self._response_type(
                command, error=error.with_traceback(None)
            )
        if check:
            response.raise_for_status()
        return response

    @abstractmethod
    def _execute(self, command, timeout): ...

    @property
    def model(self) -> Optional[str]:
        """
        Returns the model name of the device.
        """
        return None

    @property
    def serial(self) -> Optional[str]:
        """
        Returns the serial number of the device.
        """
        return None

    @property
    def temperature(self) -> Optional[int]:
        """
        Returns the temperature of the device in degrees Celsius.
        """
        return None

    @property
    def smart_table(self):
        """
        Returns the SMART table for the device, if available.
        """
        return {}

    def get_filters(self) -> List[str]:
        """
        Returns a list of filters that should be used when looking up this
        device in the device database.
        """
        return []


def get_device(path: Union[Path, str]) -> Device:
    """Select the device protocol for a path.

    .. note::

        On Windows, the bus probe can raise ``OSError`` before you enter
        the context.
    """
    from smartie.nvme import NVMeDevice
    from smartie.scsi import SCSIDevice

    backend = platforms.get_backend()
    cls = NVMeDevice if backend.is_nvme(str(path)) else SCSIDevice
    return cls(path, backend)


def get_all_devices() -> Iterable[Device]:
    """Yield devices detected on the host."""
    for path in platforms.paths():
        yield get_device(path)
