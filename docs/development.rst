Development
===========

Testing with QEMU
-----------------

All tests run in QEMU. Install ``smartmontools`` for the default Linux guest
or ``qemu-img`` for Windows.

.. code-block:: bash

    uv run pytest
    uv run --group vm pytest --vm windows

See ``uv run pytest --help`` for options.
