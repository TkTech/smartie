SMARTie
=======

SMARTie is a pure-python, 0-dependency library for getting basic disk
information such as model, serial number, disk health, temperature,
and SMART data. It supports both SCSI/ATA and NVMe devices.

.. image:: https://img.shields.io/pypi/v/smartie.svg
    :target: https://pypi.org/project/smartie/
    :alt: PyPI version

.. image:: https://img.shields.io/pypi/pyversions/smartie.svg
    :target: https://pypi.org/project/smartie/
    :alt: PyPI supported Python versions

.. image:: https://img.shields.io/pypi/l/smartie.svg
    :target: https://pypi.org/project/smartie/
    :alt: PyPI license


Installation
------------

SMARTie can be installed from PyPI using pip:

.. code-block:: bash

    pip install smartie

If you want the CLI, you can install it with:

.. code-block:: bash

    pip install smartie[cli]

Example Usage
-------------

Use the :doc:`high-level API <guide/high_level>` to read the model, serial
number and temperature of each drive.

.. code-block:: python

    from smartie.device import get_all_devices

    for device in get_all_devices():
        with device:
            print(device.model, device.serial, device.temperature)


Use the :doc:`low-level API <guide/low_level>` to issue a specific command:

.. code-block:: python

    import smartie
    from smartie import nvme

    with smartie.open("/dev/nvme0") as device:
        response = device.execute(nvme.IdentifyController())
        print(bytes(response.data.model_number).decode().strip())


Supported Platforms
-------------------

+------------------+------------------+--------------------+----------------+
| OS               | Device Discovery | SCSI/ATA Supported | NVMe Supported |
+==================+==================+====================+================+
| Linux            | Yes              | Yes                | Yes            |
+------------------+------------------+--------------------+----------------+
| FreeBSD (64-bit) | Yes              | Yes                | Yes            |
+------------------+------------------+--------------------+----------------+
| Windows          | Yes              | Yes                | Yes            |
+------------------+------------------+--------------------+----------------+
| OS X             | No hardware available to developer :(                  |
+------------------+------------------+--------------------+----------------+


.. toctree::
   :hidden:
   :maxdepth: 4
   :caption: Contents:

   guide/high_level
   guide/low_level
   guide/cli
   smartie
   development
