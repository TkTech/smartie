"""NVMe administrative commands."""

import ctypes
import struct
from dataclasses import dataclass
from typing import Optional

from smartie.commands import Command, Read, T, Write, uint
from smartie.nvme.structures import (
    AdminOpcode,
    NVMeIdentifyResponse,
    NVMeNamespaceResponse,
    SMARTPageResponse,
)


@dataclass(frozen=True, init=False, repr=False)
class AdminCommand(Command[T]):
    """An NVMe admin command with caller-supplied command DWORDs."""

    opcode: int
    nsid: int
    cdw2: int
    cdw3: int
    cdw10: int
    cdw11: int
    cdw12: int
    cdw13: int
    cdw14: int
    cdw15: int

    def __init__(
        self,
        opcode: int,
        *,
        nsid: int = 0,
        cdw2: int = 0,
        cdw3: int = 0,
        cdw10: int = 0,
        cdw11: int = 0,
        cdw12: int = 0,
        cdw13: int = 0,
        cdw14: int = 0,
        cdw15: int = 0,
        read: Read = None,
        write: Write = None,
        validate: bool = True,
    ):
        super().__init__(read, write)
        object.__setattr__(self, "opcode", uint(opcode, 8, "opcode"))
        object.__setattr__(self, "nsid", uint(nsid, 32, "nsid"))
        object.__setattr__(self, "cdw2", uint(cdw2, 32, "cdw2"))
        object.__setattr__(self, "cdw3", uint(cdw3, 32, "cdw3"))
        object.__setattr__(self, "cdw10", uint(cdw10, 32, "cdw10"))
        object.__setattr__(self, "cdw11", uint(cdw11, 32, "cdw11"))
        object.__setattr__(self, "cdw12", uint(cdw12, 32, "cdw12"))
        object.__setattr__(self, "cdw13", uint(cdw13, 32, "cdw13"))
        object.__setattr__(self, "cdw14", uint(cdw14, 32, "cdw14"))
        object.__setattr__(self, "cdw15", uint(cdw15, 32, "cdw15"))

        if not validate:
            return
        if read is not None and opcode & 3 == 1:
            raise ValueError("Host-to-controller opcodes require write")
        if write is not None and opcode & 3 == 2:
            raise ValueError("Controller-to-host opcodes require read")
        size = self.expected_length
        if size is not None and self.length != size:
            raise ValueError(f"Command requires a {size}-byte buffer")

    @property
    def expected_length(self) -> Optional[int]:
        """Transfer size encoded in a known command, if available."""
        if self.opcode == AdminOpcode.IDENTIFY:
            return 4096
        if self.opcode == AdminOpcode.GET_LOG_PAGE:
            numd = ((self.cdw11 & 0xFFFF) << 16) | (self.cdw10 >> 16)
            return (numd + 1) * 4
        return None

    def __bytes__(self):
        return struct.pack(
            "<B3xIII24x6I",
            self.opcode,
            self.nsid,
            self.cdw2,
            self.cdw3,
            self.cdw10,
            self.cdw11,
            self.cdw12,
            self.cdw13,
            self.cdw14,
            self.cdw15,
        )

    def __repr__(self):
        return (
            f"{type(self).__name__}(opcode={self.opcode:#04x}, "
            f"nsid={self.nsid}, length={self.length})"
        )


class IdentifyController(AdminCommand[NVMeIdentifyResponse]):
    """Read controller identification and capabilities."""

    def __init__(self):
        super().__init__(
            AdminOpcode.IDENTIFY, cdw10=1, read=NVMeIdentifyResponse
        )


class IdentifyNamespace(AdminCommand[NVMeNamespaceResponse]):
    """Identify the namespace at the device path.

    .. note::

        Only Linux accepts an explicit ``nsid``.
    """

    def __init__(self, nsid: Optional[int] = None):
        if nsid == 0:
            raise ValueError("Identify Namespace requires a namespace ID")
        super().__init__(
            AdminOpcode.IDENTIFY,
            nsid=0 if nsid is None else nsid,
            read=NVMeNamespaceResponse,
        )


class _LogPage(AdminCommand[T]):
    def __init__(self, page_id, nsid, offset, read):
        length = ctypes.sizeof(read) if isinstance(read, type) else read
        uint(offset, 64, "offset")
        if not uint(length, 32, "length") or length % 4 or offset % 4:
            raise ValueError("Log length and offset must be DWORD-aligned")
        numd = length // 4 - 1
        super().__init__(
            AdminOpcode.GET_LOG_PAGE,
            nsid=nsid,
            cdw10=uint(page_id, 8, "page_id") | ((numd & 0xFFFF) << 16),
            cdw11=numd >> 16,
            cdw12=offset & 0xFFFFFFFF,
            cdw13=offset >> 32,
            read=read,
        )


class GetLogPage(_LogPage[bytes]):
    """Read a DWORD-aligned range of a log page."""

    def __init__(
        self,
        page_id: int,
        *,
        length: int = 512,
        nsid: int = 0xFFFFFFFF,
        offset: int = 0,
    ):
        super().__init__(page_id, nsid, offset, length)


class SmartLog(_LogPage[SMARTPageResponse]):
    """Read the SMART / Health Information log."""

    def __init__(self, *, nsid=0xFFFFFFFF):
        super().__init__(0x02, nsid, 0, SMARTPageResponse)


class GetFeatures(AdminCommand[T]):
    """Read a feature value from completion DWORD 0 and optional data."""

    def __init__(
        self,
        feature_id: int,
        *,
        nsid: int = 0,
        cdw11: int = 0,
        read: Read = None,
    ):
        super().__init__(
            AdminOpcode.GET_FEATURES,
            nsid=nsid,
            cdw10=uint(feature_id, 8, "feature_id"),
            cdw11=cdw11,
            read=read,
        )
