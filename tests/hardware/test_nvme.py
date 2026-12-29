import platform

import pytest

from smartie import NVMeError
from smartie.nvme import (
    AdminCommand,
    GetFeatures,
    GetLogPage,
    IdentifyController,
    IdentifyNamespace,
    SmartLog,
)

WINDOWS = platform.system() == "Windows"


def test_smart_matches_smartctl(nvme):
    expected = nvme.smartctl["nvme_smart_health_information_log"]
    with nvme.open() as device:
        smart = device.execute(SmartLog()).data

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
        response = device.execute(SmartLog())
    assert response.bytes_transferred == len(response.raw) == 512
    if WINDOWS:
        assert response.status is None
    assert (
        bytes(response.data.critical_warning)[0]
        == nvme.expect["critical_warning"]
    )


def test_unsupported_log_page(nvme):
    expected = OSError if WINDOWS else NVMeError
    command = GetLogPage(0x6F)
    with nvme.open() as device:
        with pytest.raises(expected) as error:
            device.execute(command)
        response = device.execute(command, check=False)
    assert not response and response.command is command
    with pytest.raises(expected) as deferred:
        response.raise_for_status()
    assert deferred.value is response.error
    if WINDOWS:
        assert isinstance(error.value, OSError)
        assert error.value.winerror == response.error.winerror == 1117
    else:
        assert response.error.response is response
        assert (
            response.status.status_code_type,
            response.status.status_code,
        ) in (
            (1, 0x09),
            (0, 0x02),
        )


def test_result_is_not_the_status(nvme):
    command = GetFeatures(0x04 if WINDOWS else 0x07)
    with nvme.open() as device:
        response = device.execute(command)
    assert response.data is None and response.bytes_transferred == 0
    if WINDOWS:
        assert response.result == 343
    else:
        assert response.result > 0xFFFF


def test_namespace_id(nvme):
    with nvme.open() as device:
        namespace = device.execute(IdentifyNamespace())
        assert namespace.data.namespace_size == nvme.expect["blocks"]
        if WINDOWS:
            with pytest.raises(NotImplementedError):
                device.execute(IdentifyNamespace(2))
        else:
            assert device.execute(IdentifyNamespace(1)).raw == namespace.raw


def test_admin_timeout(nvme):
    with nvme.open() as device:
        if platform.system() != "Linux":
            with pytest.raises(NotImplementedError):
                device.execute(IdentifyController(), timeout=5000)
        else:
            response = device.execute(IdentifyController(), timeout=5000)
            assert response.platform_header.timeout_ms == 5000


def test_log_length(nvme):
    with pytest.raises(ValueError, match="4-byte"):
        AdminCommand(2, cdw10=2, read=512)
    raw = AdminCommand(2, nsid=0xFFFFFFFF, cdw10=2, read=512, validate=False)
    with nvme.open() as device:
        if WINDOWS:
            with pytest.raises(NotImplementedError):
                device.execute(raw)
        else:
            response = device.execute(raw)
            assert response.bytes_transferred is None
            assert response.raw[0] == nvme.expect["critical_warning"]
