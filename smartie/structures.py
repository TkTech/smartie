import ctypes
from typing import Any


class c_uint128(ctypes.Structure):
    """Little-endian 128-bit counter."""

    _layout_ = "ms"
    _pack_ = 1
    _fields_ = [("low", ctypes.c_uint64), ("high", ctypes.c_uint64)]

    def __init__(self, value: int = 0):
        super().__init__()
        self.low = value & 0xFFFFFFFFFFFFFFFF
        self.high = (value >> 64) & 0xFFFFFFFFFFFFFFFF

    @property
    def value(self) -> int:
        return (self.high << 64) | self.low

    def __int__(self):
        return self.value

    def __format__(self, format_spec):
        return self.value.__format__(format_spec)


def swap_bytes(src):
    """Swap the bytes in each ATA IDENTIFY word."""
    src = bytearray(src)
    for i in range(0, len(src) - 1, 2):
        src[i], src[i + 1] = src[i + 1], src[i]
    return src


def embed_bytes(data: bytes, *, indent=0, char="    ", max_width=80) -> str:
    """Format a bytearray as a Python expression."""
    prefix = char * indent
    width = max(1, (max_width - len(prefix + char) + 1) // 6)
    lines = "\n".join(
        prefix + char + " ".join(f"0x{b:02X}," for b in data[i : i + width])
        for i in range(0, len(data), width)
    )
    return f"{prefix}bytearray([\n{lines}\n{prefix}])"


def structure_to_dict(s: ctypes.Structure) -> dict[str, Any]:
    """Convert nested ctypes structures to dictionaries."""
    result: dict[str, Any] = {}

    for field in s._fields_:
        name = field[0]
        value = getattr(s, name)

        if isinstance(value, ctypes.Array):
            result[name] = list(value)
        elif isinstance(value, c_uint128):
            result[name] = int(value)
        elif isinstance(value, ctypes.Structure):
            result[name] = structure_to_dict(value)
        else:
            result[name] = value

    return result
