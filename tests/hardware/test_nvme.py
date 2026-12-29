import ctypes

import pytest

from smartie.nvme.errors import NVMeStatusFieldError
from smartie.nvme.structures import NVMeAdminCommand, SMARTPageResponse
from tests.hardware import NO_WINDOWS_NVME

pytestmark = NO_WINDOWS_NVME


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
        smart, _ = device.smart()
    assert bytes(smart.critical_warning)[0] == nvme.expect["critical_warning"]


def test_unsupported_log_page(nvme):
    with nvme.open() as device:
        with pytest.raises(NVMeStatusFieldError) as error:
            # Reserved log page.
            device.read_log_page(0x6F, SMARTPageResponse())
    # Invalid Log Page, or Invalid Field in Command.
    assert (error.value.status_code_type, error.value.status_code) in (
        (1, 0x09),
        (0, 0x02),
    )


def test_result_is_not_the_status(nvme):
    # Get Features returns data in DW0 even on success.
    with nvme.open() as device:
        response = device.issue_admin_command(
            # Number of Queues, which is a pair of 16-bit counts.
            NVMeAdminCommand(opcode=0x0A, cdw10=0x07)
        )
    assert response.succeeded
    assert response.command_spec > 0xFFFF


def test_identify_size(nvme):
    with nvme.open() as device:
        identify, _ = device.identify()
    assert ctypes.sizeof(identify) == 4096
    assert identify.vendor_id != 0
