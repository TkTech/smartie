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

An empty table means the drive supplied no SMART attributes. A temperature
of ``None`` means SMARTie could not obtain a reading.
