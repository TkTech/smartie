Low-level API
=============

.. currentmodule:: smartie

:class:`Commands <commands.Command>` are immutable and reusable. Inspect the
encoding with ``bytes(command)`` before calling :meth:`~device.Device.execute`.
Each call uses a separate buffer and accepts a ``timeout`` in milliseconds.

.. warning::

   Raw commands can erase data or damage the drive. Check the device path,
   command bytes and transfer direction before submission.

.. code-block:: python

   import smartie
   from smartie import scsi

   with smartie.open("/dev/sda") as device:
       response = device.execute(scsi.Inquiry(), check=False)
       if response:
           print(bytes(response.data.product_identification).strip())
       else:
           print(response.error, response.sense)

Responses and errors
--------------------

:attr:`response.raw <commands.Response.raw>` preserves any available read
bytes. On success, :attr:`response.data <commands.Response.data>` holds
the decoded structure or the raw bytes. Short reads of fixed-size
structures raise OSError_. Standard :class:`scsi.Inquiry` accepts short
replies and zero-fills missing fields in ``data`` only.

By default, :meth:`~device.Device.execute` raises
:exc:`smartie.SCSIError <errors.SCSIError>` or
:exc:`smartie.NVMeError <errors.NVMeError>` on command failure.
Both inherit from :exc:`smartie.SmartieError <errors.SmartieError>` and
expose :attr:`.response <errors.SmartieError.response>`.
Failed system calls raise OSError_.

With ``check=False``, a failed command returns a response that evaluates to
false. Inspect :attr:`response.error <commands.Response.error>` or call
:meth:`response.raise_for_status() <commands.Response.raise_for_status>`.
Invalid arguments and unsupported requests still raise.

Custom commands
---------------

Set ``read`` to a byte count or a ctypes.Structure_ class, or pass a
bytes-like payload as ``write``. Omit both for commands without a payload.

.. code-block:: python

   from smartie import ata, nvme, scsi

   inquiry = scsi.Command(bytes.fromhex("12 00 00 00 60 00"), read=96)
   attributes = ata.PassThrough16(
       command=0xB0, features=0xD0, lba=0xC24F00,
       protocol=ata.Protocol.PIO_DATA_IN, sectors=1,
   )
   health = nvme.AdminCommand(
       opcode=0x02, nsid=0xFFFFFFFF, cdw10=0x007F0002, read=512
   )

SCSI and ATA
------------

:class:`ata.PassThrough16` uses 512-byte blocks by default. For commands that
count logical sectors, set ``sector_size`` to the drive's logical sector size.
Use :class:`scsi.Command` for arbitrary CDBs, including custom ATA pass-through.

:class:`ata.Identify` issues a single request. Use
:func:`ata.identify(device) <ata.identify>` for automatic ATAPI fallback.

:class:`ata.SmartReturnStatus` can succeed even when the drive reports a
SMART failure. Check :attr:`response.data <commands.Response.data>` for
the :class:`ata.SmartStatus` verdict.
:attr:`response.ata_registers <scsi.SCSIResponse.ata_registers>` exposes
the ATA Return Descriptor when present.
:attr:`response.raw_sense <scsi.SCSIResponse.raw_sense>` preserves the
original sense bytes.

.. note::

   Windows limits CDBs to 16 bytes and rounds SCSI timeouts up to whole
   seconds, with a minimum of one second.

.. note::

   **FreeBSD** sends native ATA commands through CAM and exposes the returned
   registers in :attr:`response.ata_registers <scsi.SCSIResponse.ata_registers>`.

   On ATAPI drives, pass a :class:`ata.structures.Command12` or
   :class:`ata.structures.Command16` directly to :class:`scsi.Command` for ATA
   pass-through. Raw bytes go to the packet device, where opcode ``0xA1``
   means BLANK.

NVMe
----

:attr:`response.result <nvme.NVMeResponse.result>` holds completion DWORD 0,
including the feature value for :class:`nvme.GetFeatures`.

For nonstandard requests, pass ``validate=False`` to :class:`nvme.AdminCommand`
to skip direction and encoded length checks. Field widths, buffer bounds
and backend limits still apply.

On Linux and FreeBSD, NVMe admin commands report no residual byte count.
When the transfer size is unknown,
:attr:`response.bytes_transferred <commands.Response.bytes_transferred>`
is ``None`` and :attr:`response.raw <commands.Response.raw>` contains the
full read buffer.

.. note::

   **Linux** supports vendor admin opcodes and explicit namespace IDs,
   such as :class:`nvme.IdentifyNamespace(nsid=1) <nvme.IdentifyNamespace>`
   on ``/dev/nvme0``.

.. note::

   **FreeBSD** accepts explicit namespace IDs on CAM namespace devices.
   The driver controls timeouts, so SMARTie rejects custom NVMe timeouts.

.. note::

   **Windows** supports read-only queries for
   :class:`Identify Controller <nvme.IdentifyController>`,
   :class:`Identify Namespace <nvme.IdentifyNamespace>`,
   :class:`Get Log Page <nvme.GetLogPage>` and
   :class:`Get Features <nvme.GetFeatures>`. It selects the namespace by
   device path and rejects explicit namespace IDs and custom timeouts.
   Query failures raise OSError_ by default.
   :attr:`response.status <nvme.NVMeResponse.status>` is always ``None``.

.. _OSError: https://docs.python.org/3/library/exceptions.html#OSError
.. _ctypes.Structure: https://docs.python.org/3/library/ctypes.html#ctypes.Structure
