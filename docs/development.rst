Development
===========

Testing with QEMU
-----------------

All tests run in QEMU. Install ``smartmontools`` for the default Linux guest
or ``qemu-img`` for FreeBSD and Windows.

.. code-block:: bash

    uv run pytest
    uv run --group vm pytest --vm freebsd
    uv run --group vm pytest --vm windows

See ``uv run pytest --help`` for options.

Releases
--------

Use ``uv version --bump patch``, ``minor`` or ``major`` to update
``pyproject.toml``. Commit and tag the change separately. Publishing the
GitHub release uploads the package to PyPI and then deploys the documentation
to GitHub Pages.

To redeploy only the documentation for an existing release, run
``gh workflow run docs.yml --ref main -f tag=v5.0.0`` with the desired tag.
