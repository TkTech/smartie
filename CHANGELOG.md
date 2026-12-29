# Changelog

## 5.1.0

SMARTie now supports ATA, SCSI and NVMe drives on 64-bit FreeBSD. [#1][1]

On Linux and FreeBSD, `smartie enumerate` and `smartie api list` include
drives with SMART disabled. Device faults and busy drives still raise
`SCSIError` when reading SMART thresholds.

### Upgrading from 5.0.0

- `ata.PassThrough16` now requires `EXTEND` for FPDMA. For queued reads and
  writes, pass the count in `sectors` and omit `features`.

## 5.0.0

SMARTie now detects NVMe drives on Windows and reads their model, serial
number, temperature, and SMART health data through the same API and CLI
used on Linux. The Windows backend supports Identify, Get Log Page, and
Get Features. Windows reports query failures as `OSError` and leaves
`NVMeResponse.status` set to `None`. [#17][17]

Use `device.execute()` to send SCSI, ATA, and NVMe commands. SMARTie owns
the transfer buffers. [The low-level guide](docs/guide/low_level.rst) covers named
commands, custom requests, and inspecting failures with `check=False`.

### Upgrading from 4.x

- SMARTie requires Python 3.11 or later. The internal
  `smartie.util.grouper_it` helper has been removed.
- Use `with smartie.open(path) as device:` and `device.execute(command)`.
  The protocol classes replace the per-platform device subclasses.
  Use `scsi.Command` and `nvme.AdminCommand` for raw requests in place of
  `issue_command()` and `issue_admin_command()`. Pass timeouts in milliseconds
  to `execute()`. Replace `device.inquiry()[0]` with
  `device.execute(scsi.Inquiry()).data`.
- Catch `smartie.SCSIError` or `smartie.NVMeError` for device failures.
  These replace `SenseError` and `NVMeStatusFieldError`. Both retain the
  response. Use `response.status` for device status and `response.result`
  for NVMe completion DWORD 0.
- `smartie dump` in raw and bytearray modes now emits the bytes transferred.
  ATA IDENTIFY dumps contain all 512 bytes, including unparsed fields.
- ATA structures moved to `smartie.ata.structures`. Replace `set_lba()` with
  assignment to `command.lba` on the register structure. The new command
  objects are immutable.
- Use `ata.Opcode`, `ata.PacketOpcode` and `ata.SmartFeature` in place of
  `ATACommands`, `ATAPICommands` and `ATASmartFeature`. The NVMe equivalents
  of `NVMeAdminCommands` and `NVMeCQEStatusField` are
  `nvme.structures.AdminOpcode` and `nvme.Status`.
- Use `nvme.IdentifyNamespace()` on a namespace path. Only Linux accepts an
  explicit namespace ID. If the transfer count is unknown, the response
  reports `bytes_transferred=None`.
- Pass `ata.Protocol` values directly to `Command12` and `Command16`.
  For example, change `protocol=ATAProtocol.PIO_DATA_IN << 1` to
  `protocol=ata.Protocol.PIO_DATA_IN`. [#24][24]
- Remove manual byte swaps for `Command16.features` and
  `Command16.sector_count`. Both fields now use big-endian encoding.
  SMARTie no longer provides `smartie.structures.swap_int`. [#23][23]
- `StatusCode` values now match the raw SCSI status byte. If you compare
  numeric values, `CHECK_CONDITION` is `0x02` and `CONDITION_MET` is `0x04`.
  Replace `CONDITION_GOOD` with `CONDITION_MET`. [#19][19]
- On Windows, `smartie.open()` now opens the device to identify its bus type.
  The call can raise `OSError` before you enter the device context manager.

### Fixes

- Linux detects the drive protocol through symlinks. Multiline
  `dump --display bytearray` output is valid Python. Empty ATA SMART
  slots no longer hide later attributes.
- Windows accepts bare drive letters such as `E:`. Empty optical drives
  remain visible in `smartie enumerate` and `smartie api list`. Discovery
  continues for other drives. [#20][20] [#21][21]
- SMARTie falls back to SCSI INQUIRY when a drive rejects ATA IDENTIFY.
  For native SCSI drives, it reads the serial number from VPD page `0x80`
  and the current temperature from LOG SENSE page `0x0D`. [#8][8]
  The `smart_table` property returns an empty dictionary for drives that
  do not support ATA SMART thresholds. Transport errors propagate.
- Linux and Windows no longer treat every SCSI `CHECK CONDITION` as success.
  Successful ATA commands can still request register data with `CK_COND`.
  Linux also checks for transport errors, and Windows checks for I/O
  failures before parsing sense data. [#19][19] [#22][22]
- Fixed the ATA SMART checksum and self-test offsets and the SCSI INQUIRY
  device type, qualifier and version descriptors.
- Fixed the layout and byte order of fixed-format SCSI sense data so
  callers can read the additional sense code and qualifier correctly.
- `Command12` now preserves all eight bits of the sector count and each
  LBA byte. Both command types expose an `lba` property. `Command16` sets
  `EXTEND` automatically for addresses above `0xFFFFFF`. [#24][24]
- Linux now reads NVMe command status separately from the command result,
  so a successful command can return a nonzero value in `result`.
  SCSI and NVMe ioctl errors now include the OS error number and device path.
- The API and CLI now report NVMe temperatures consistently in whole
  degrees Celsius, correcting readings that were one degree too low.

### Development

The test suite now runs against emulated drives in QEMU. CI runs the Linux
guest on Python 3.11–3.15 and checks code with Ruff and Pyrefly via `make lint`.
See the [development guide](docs/development.rst) for local Linux and Windows
test runs.

[1]: https://github.com/TkTech/smartie/issues/1
[8]: https://github.com/TkTech/smartie/issues/8
[17]: https://github.com/TkTech/smartie/pull/17
[19]: https://github.com/TkTech/smartie/issues/19
[20]: https://github.com/TkTech/smartie/issues/20
[21]: https://github.com/TkTech/smartie/issues/21
[22]: https://github.com/TkTech/smartie/pull/22
[23]: https://github.com/TkTech/smartie/pull/23
[24]: https://github.com/TkTech/smartie/pull/24
