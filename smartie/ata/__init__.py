"""ATA and ATAPI commands sent over SCSI pass-through."""

from smartie.ata.commands import (
    Identify,
    PassThrough16,
    SmartReadData,
    SmartReadThresholds,
    SmartReturnStatus,
)
from smartie.ata.structures import (
    Opcode,
    PacketOpcode,
    Protocol,
    Registers,
    SmartFeature,
    SmartStatus,
)

__all__ = (
    "Identify",
    "Opcode",
    "PacketOpcode",
    "PassThrough16",
    "Protocol",
    "Registers",
    "SmartFeature",
    "SmartReadData",
    "SmartReadThresholds",
    "SmartReturnStatus",
    "SmartStatus",
    "identify",
)


def identify(device, *, check=True):
    """Try ATA IDENTIFY, then IDENTIFY PACKET DEVICE if the drive rejects it."""
    from smartie.scsi import SenseKey, _SCSIInfo

    info = getattr(device, "_info", None)
    if isinstance(info, _SCSIInfo) and info.atapi:
        return device.execute(Identify(packet=True), check=check)
    response = device.execute(Identify(), check=False)
    if response._ata_aborted or (
        not response.transport_error
        and getattr(response.sense, "sense_key", None)
        in (SenseKey.ILLEGAL_REQUEST, SenseKey.ABORTED_COMMAND)
    ):
        return device.execute(Identify(packet=True), check=check)
    if check:
        response.raise_for_status()
    return response
