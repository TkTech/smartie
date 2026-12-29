"""Protocol errors retain the response that describes the failure."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from smartie.nvme import NVMeResponse
    from smartie.scsi import SCSIResponse


class SmartieError(Exception):
    """Base class for errors reported by a device."""

    def __init__(self, response, message: str):
        super().__init__(message)
        #: The failed command's full response.
        self.response = response


class SCSIError(SmartieError):
    """A SCSI status, sense or transport failure."""

    def __init__(self, response: "SCSIResponse", message: str):
        self.status = response.status
        self.sense = response.sense
        super().__init__(response, message)


class NVMeError(SmartieError):
    """A nonzero NVMe completion status."""

    def __init__(self, response: "NVMeResponse"):
        from smartie.nvme.constants import NVMe_STATUS_FIELD

        self.status = response.status
        assert self.status is not None
        key = self.status.status_code_type, self.status.status_code
        message = NVMe_STATUS_FIELD.get(key, "Unknown NVMe status")
        super().__init__(
            response, f"NVMe status {key[0]:#x}/{key[1]:#04x}: {message}"
        )
