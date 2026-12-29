"""NVMe administrative commands and device information."""

from dataclasses import dataclass
from typing import Optional

from smartie.commands import Response, T
from smartie.device import Device
from smartie.errors import NVMeError
from smartie.nvme.commands import (
    AdminCommand,
    GetFeatures,
    GetLogPage,
    IdentifyController,
    IdentifyNamespace,
    SmartLog,
)
from smartie.nvme.structures import Status
from smartie.structures import structure_to_dict

__all__ = (
    "NVMeDevice",
    "NVMeResponse",
    "AdminCommand",
    "IdentifyController",
    "IdentifyNamespace",
    "GetLogPage",
    "GetFeatures",
    "SmartLog",
    "Status",
)


@dataclass
class NVMeResponse(Response[T]):
    """NVMe result DWORD and status when available."""

    #: Completion status, or ``None`` if the backend supplies no status.
    status: Optional[Status] = None
    #: Completion DWORD 0, independent of the data buffer.
    result: Optional[int] = None

    def __post_init__(self):
        if self.status is not None and (
            self.status.status_code or self.status.status_code_type
        ):
            self.error = NVMeError(self)


class NVMeDevice(Device[AdminCommand]):
    _command_type = AdminCommand
    _response_type = NVMeResponse

    def _execute(self, command, timeout):
        return self._backend.nvme(self.fd, command, timeout or 0)

    @property
    def serial(self) -> str:
        data = self.execute(IdentifyController()).data
        return bytes(data.serial_number).strip(b" \x00").decode()

    @property
    def model(self) -> str:
        data = self.execute(IdentifyController()).data
        return bytes(data.model_number).strip(b" \x00").decode()

    @property
    def temperature(self) -> int:
        return self.execute(SmartLog()).data.temperature - 273

    @property
    def smart_table(self) -> dict:
        return structure_to_dict(self.execute(SmartLog()).data)
