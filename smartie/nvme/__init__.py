"""NVMe administrative commands and device information."""

from dataclasses import dataclass
from functools import cached_property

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
    "AdminCommand",
    "GetFeatures",
    "GetLogPage",
    "IdentifyController",
    "IdentifyNamespace",
    "NVMeDevice",
    "NVMeResponse",
    "SmartLog",
    "Status",
)


@dataclass
class NVMeResponse(Response[T]):
    """NVMe result DWORD and status when available."""

    #: Completion status, or ``None`` if the backend supplies no status.
    status: Status | None = None
    #: Completion DWORD 0, independent of the data buffer.
    result: int | None = None

    def __post_init__(self):
        if self.status is not None and (
            self.status.status_code or self.status.status_code_type
        ):
            self.error = NVMeError(self)

    def _complete_admin(self, data):
        # Neither Linux nor FreeBSD supplies an NVMe residual count.
        command = self.command
        assert isinstance(command, AdminCommand)
        known = self and command.expected_length == command.length
        self._complete(
            data, command.length if known or not command.length else None
        )


class NVMeDevice(Device[AdminCommand]):
    _command_type = AdminCommand
    _response_type = NVMeResponse

    def _execute(self, command, timeout):
        return self._backend.nvme(self.fd, command, timeout or 0)

    def _readings(self) -> "_NVMeReadings":
        return _NVMeReadings(self)

    @property
    def temperature(self) -> int:
        return self._readings().temperature


class _NVMeReadings:
    def __init__(self, device: NVMeDevice):
        self.device = device

    @cached_property
    def _identify(self):
        return self.device.execute(IdentifyController()).data

    @cached_property
    def smart_log(self):
        return self.device.execute(SmartLog()).data

    @property
    def serial(self) -> str:
        return bytes(self._identify.serial_number).strip(b" \x00").decode()

    @property
    def model(self) -> str:
        return bytes(self._identify.model_number).strip(b" \x00").decode()

    @property
    def temperature(self) -> int:
        return self.smart_log.temperature - 273

    @property
    def smart_table(self) -> dict:
        return structure_to_dict(self.smart_log)
