High-level API
==============

Device discovery
----------------

Use :func:`smartie.device.get_all_devices` to list physical drives.

.. code-block:: python

    from smartie.device import get_all_devices

    for device in get_all_devices():
        print(device.path)

If you know the path, :func:`smartie.open` selects the SCSI or NVMe interface.
In either case, use ``with`` to open the device and close it automatically.

.. note::

    On Windows, :func:`smartie.open` probes the bus type and can raise
    ``OSError`` before you enter the context.

.. note::

    On FreeBSD, use CAM device paths such as ``/dev/ada0`` for ATA,
    ``/dev/da0`` for SCSI and ``/dev/nda0`` for NVMe. Opening a
    ``/dev/pass*`` path probes the protocol immediately.

Device properties
-----------------

Read the drive's :attr:`model <smartie.device.Device.model>`,
:attr:`serial number <smartie.device.Device.serial>`,
:attr:`temperature <smartie.device.Device.temperature>` in degrees Celsius
and :attr:`SMART data <smartie.device.Device.smart_table>`.

.. code-block:: python

    import smartie
    from smartie import nvme

    with smartie.open("/dev/sdc") as device:
        print(device.model, device.serial, device.temperature)
        if isinstance(device, nvme.NVMeDevice):
            for name, value in device.smart_table.items():
                print(name, value)
        else:
            for attribute in device.smart_table.values():
                print(attribute.name, attribute.current_value)

SCSI drives can report a temperature even when the SMART table is empty.
If the drive omits the serial number, ``serial`` is an empty string.
An unavailable temperature is ``None``.
