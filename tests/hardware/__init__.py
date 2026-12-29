import platform

import pytest

from smartie.scsi.errors import SenseError

NO_WINDOWS_NVME = pytest.mark.xfail(
    platform.system() == "Windows",
    strict=True,
    raises=(AssertionError, AttributeError, SenseError),
    reason="smartie only supports NVMe on Linux",
)
