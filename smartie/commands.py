"""Commands and responses shared by the storage protocols."""

import ctypes
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import TYPE_CHECKING, Any, Generic, Optional, Type, Union, cast

from smartie.errors import SmartieError

if TYPE_CHECKING:
    from typing_extensions import TypeVar

    T = TypeVar("T", default=Any)
else:
    from typing import TypeVar

    T = TypeVar("T")

Read = Union[int, Type[ctypes.Structure], None]
Write = Union[
    bytes, bytearray, memoryview, ctypes.Array, ctypes.Structure, None
]


class Direction(Enum):
    NONE = auto()
    READ = auto()
    WRITE = auto()


def uint(value: int, bits: int, name: str) -> int:
    if not isinstance(value, int) or not 0 <= value < 1 << bits:
        raise ValueError(f"{name} must be an unsigned {bits}-bit integer")
    return value


@dataclass(frozen=True, repr=False, init=False)
class Command(Generic[T]):
    """A reusable request. Each execution allocates its own transfer buffer."""

    response_type: Optional[Type[ctypes.Structure]]
    write: Optional[bytes]
    length: int

    def __init__(self, read: Read = None, write: Write = None):
        if read is not None and write is not None:
            raise ValueError("Specify either read or write")
        structure = None
        if isinstance(read, type):
            if not issubclass(read, ctypes.Structure):
                raise TypeError("Expected a ctypes.Structure class")
            structure = read
            read = ctypes.sizeof(structure)
        payload = None if write is None else bytes(memoryview(write))
        length = len(payload) if payload is not None else read
        if length == 0:
            raise ValueError("Transfer length must be positive")
        object.__setattr__(self, "write", payload)
        object.__setattr__(self, "response_type", structure)
        object.__setattr__(
            self, "length", 0 if length is None else uint(length, 32, "length")
        )

    def _decode(self, raw: bytes):
        if self.response_type is None:
            return raw
        if len(raw) < self.length:
            raise OSError(
                f"Short response: expected {self.length} bytes, received {len(raw)}"
            )
        return self.response_type.from_buffer_copy(raw)

    @property
    def direction(self) -> Direction:
        if self.write is not None:
            return Direction.WRITE
        return Direction.READ if self.length else Direction.NONE

    def _buffer(self):
        if self.length:
            return ctypes.create_string_buffer(self.write or b"", self.length)
        return None


@dataclass
class Response(Generic[T]):
    """The result of one execution, including any device or OS error."""

    command: Command[T]
    #: Decoded result, or ``None`` on failure.
    data: T = field(default=cast(T, None), init=False, repr=False)
    #: Read buffer before decoding or padding.
    raw: bytes = field(default=b"", repr=False)
    #: Transfer size in bytes, or ``None`` when unknown.
    bytes_transferred: Optional[int] = 0
    platform_header: Any = field(default=None, repr=False)
    #: Exception raised by :meth:`raise_for_status`, or ``None`` on success.
    error: Optional[Union[SmartieError, OSError]] = None

    @property
    def succeeded(self) -> bool:
        return self.error is None

    def __bool__(self) -> bool:
        return self.succeeded

    def raise_for_status(self) -> None:
        """Raise the original error if this command failed."""
        if self.error is not None:
            raise self.error

    def _complete(self, buffer, transferred: Optional[int]) -> None:
        if (
            transferred is not None
            and not 0 <= transferred <= self.command.length
        ):
            raise OSError("Invalid transfer length returned by device")
        self.bytes_transferred = transferred
        if self.command.direction != Direction.READ:
            return
        self.raw = buffer[:transferred]
        if not self.succeeded:
            return
        try:
            self.data = self.command._decode(self.raw)
        except OSError as error:
            self.error = error.with_traceback(None)
