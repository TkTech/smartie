"""SCSI command descriptor blocks."""

import ctypes
import struct
from dataclasses import dataclass, field
from typing import Literal, overload

from smartie.ata.structures import Command12, Command16
from smartie.commands import Command as BaseCommand
from smartie.commands import Read, T, Write, uint
from smartie.scsi.structures import (
    InquiryResponse,
    OperationCode,
    ReadCapacity16Response,
)


@dataclass(frozen=True, init=False, repr=False)
class Command(BaseCommand[T]):
    """A raw SCSI command with an optional input or output buffer."""

    cdb: bytes
    _ata_passthrough: bool = field(compare=False)

    def __init__(self, cdb, *, read: Read = None, write: Write = None):
        super().__init__(read, write)
        object.__setattr__(
            self, "_ata_passthrough", isinstance(cdb, (Command12, Command16))
        )
        object.__setattr__(self, "cdb", bytes(memoryview(cdb)))
        if not 1 <= len(self.cdb) <= 255:
            raise ValueError("A SCSI CDB must contain 1 to 255 bytes")

    def __bytes__(self):
        return self.cdb

    def __repr__(self):
        return f"{type(self).__name__}(cdb={self.cdb.hex(' ')!r})"


class Inquiry(Command[T]):
    """Read standard identification fields or a raw vital product data page."""

    @overload
    def __init__(
        self: "Inquiry[InquiryResponse]",
        *,
        evpd: Literal[False] = False,
        page_code: int = 0,
        allocation_length: int = 96,
    ) -> None: ...

    @overload
    def __init__(
        self: "Inquiry[bytes]",
        *,
        evpd: Literal[True],
        page_code: int = 0,
        allocation_length: int = 96,
    ) -> None: ...

    @overload
    def __init__(
        self: "Inquiry[bytes | InquiryResponse]",
        *,
        evpd: bool,
        page_code: int = 0,
        allocation_length: int = 96,
    ) -> None: ...

    def __init__(self, *, evpd=False, page_code=0, allocation_length=96):
        if page_code and not evpd:
            raise ValueError("A VPD page requires evpd=True")
        cdb = struct.pack(
            ">BBBHB",
            OperationCode.INQUIRY,
            int(evpd),
            uint(page_code, 8, "page_code"),
            uint(allocation_length, 16, "allocation_length"),
            0,
        )
        super().__init__(cdb, read=allocation_length)

    def _decode(self, raw: bytes):
        if self.cdb[1]:
            return raw
        padded = raw.ljust(ctypes.sizeof(InquiryResponse), b"\0")
        return InquiryResponse.from_buffer_copy(padded)

    def __repr__(self):
        return (
            f"Inquiry(evpd={bool(self.cdb[1])}, page_code={self.cdb[2]}, "
            f"allocation_length={self.length})"
        )


class LogSense(Command[bytes]):
    """Read a log page, using current cumulative values by default."""

    def __init__(self, page_code, *, subpage=0, page_control=1, length=512):
        page = uint(page_control, 2, "page_control") << 6
        page |= uint(page_code, 6, "page_code")
        cdb = struct.pack(
            ">BBBB3xHx",
            0x4D,
            0,
            page,
            uint(subpage, 8, "subpage"),
            uint(length, 16, "length"),
        )
        super().__init__(cdb, read=length)


class ReadCapacity16(Command[ReadCapacity16Response]):
    """Read the last logical block address and the logical block size."""

    def __init__(self):
        size = ctypes.sizeof(ReadCapacity16Response)
        super().__init__(
            struct.pack(">BB8xI2x", 0x9E, 0x10, size),
            read=ReadCapacity16Response,
        )


class TestUnitReady(Command[None]):
    """Check whether the logical unit is ready without transferring data."""

    def __init__(self):
        super().__init__(bytes(6))
