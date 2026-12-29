import argparse
from typing import Any

import pytest

OPTIONS: dict[str, dict[str, Any]] = {
    "--vm": {
        "choices": ["linux", "windows", "freebsd"],
        "default": "linux",
        "help": "guest OS for the emulated drives (default: linux)",
    },
    "--vm-kernel": {
        "metavar": "RELEASE",
        "help": "another installed kernel for --vm linux, as in /lib/modules",
    },
    "--vm-debug": {
        "action": "store_true",
        "help": "show kernel messages with --vm linux",
    },
    "--vm-timeout": {
        "type": int,
        "default": 600,
        "metavar": "SECONDS",
        "help": "give up on the tests after this long (default: 600)",
    },
    "--accept-eula": {
        "action": "store_true",
        "help": "accept Microsoft's license terms, to let --vm windows install "
        "an evaluation copy of Windows Server",
    },
}


def pytest_addoption(parser):
    group = parser.getgroup("vm", "emulated drives")
    for name, kwargs in OPTIONS.items():
        group.addoption(name, **kwargs)


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config):
    options = config.option
    if options.help or options.version:
        return None
    if options.vm_timeout <= 0:
        raise pytest.UsageError("--vm-timeout must be positive")

    # Preserve pytest's argument order, including selectors and plugin options.
    parser = argparse.ArgumentParser(allow_abbrev=False, add_help=False)
    for name, kwargs in OPTIONS.items():
        parser.add_argument(name, **kwargs)
    _, guest_args = parser.parse_known_args(config.invocation_params.args)

    if options.vm == "freebsd":
        from tests.vm import freebsd

        return freebsd.run(guest_args, options.vm_timeout)

    if options.vm == "windows":
        from tests.vm import windows

        return windows.run(guest_args, options.vm_timeout, options.accept_eula)

    from tests.vm import linux

    return linux.run(
        options.vm_kernel, guest_args, options.vm_timeout, options.vm_debug
    )
