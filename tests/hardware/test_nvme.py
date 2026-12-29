import ctypes
import platform

import pytest

from smartie.nvme.errors import NVMeStatusFieldError
from smartie.nvme.structures import (
    NVMeAdminCommand,
    NVMeAdminCommands,
    SMARTPageResponse,
)

WINDOWS = platform.system() == "Windows"


def test_smart_matches_smartctl(nvme):
    expected = nvme.smartctl["nvme_smart_health_information_log"]
    with nvme.open() as device:
        smart, response = device.smart()
    assert response.succeeded

    for ours, theirs in {
        "available_spare": "available_spare",
        "available_spare_threshold": "available_spare_threshold",
        "percent_used": "percentage_used",
        "power_cycles": "power_cycles",
        "power_on_hours": "power_on_hours",
        "unsafe_shutdowns": "unsafe_shutdowns",
        "media_errors": "media_errors",
        "num_err_log_entries": "num_err_log_entries",
        "warning_temp_time": "warning_temp_time",
        "critical_temp_time": "critical_comp_time",
    }.items():
        assert int(getattr(smart, ours)) == expected[theirs], ours
    assert bytes(smart.critical_warning)[0] == expected["critical_warning"]


def test_critical_warning(nvme):
    with nvme.open() as device:
        smart, response = device.smart()
    assert response.succeeded
    if WINDOWS:
        assert response.status_field is None
        assert response.bytes_transferred == ctypes.sizeof(smart)
    assert bytes(smart.critical_warning)[0] == nvme.expect["critical_warning"]


def test_unsupported_log_page(nvme):
    expected = OSError if WINDOWS else NVMeStatusFieldError
    with nvme.open() as device:
        with pytest.raises(expected) as error:
            device.read_log_page(0x6F, SMARTPageResponse())
    if WINDOWS:
        assert error.value.winerror == 1117  # ERROR_IO_DEVICE
        return
    # Invalid Log Page, or Invalid Field in Command.
    assert (error.value.status_code_type, error.value.status_code) in (
        (1, 0x09),
        (0, 0x02),
    )


def test_result_is_not_the_status(nvme):
    # Windows rejects Number of Queues, so read Temperature Threshold there.
    command = NVMeAdminCommand(
        opcode=NVMeAdminCommands.GET_FEATURES, cdw10=0x04 if WINDOWS else 0x07
    )
    with nvme.open() as device:
        response = device.issue_admin_command(command)
    assert response.succeeded
    assert response.command is command
    if WINDOWS:
        assert response.command_spec == 343  # QEMU default, in Kelvin
    else:
        assert response.command_spec > 0xFFFF


def test_identify_size(nvme):
    with nvme.open() as device:
        identify, response = device.identify()
    assert response.succeeded
    assert ctypes.sizeof(identify) == 4096
    assert identify.vendor_id != 0
