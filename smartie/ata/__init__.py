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
    "identify",
    "PassThrough16",
    "SmartReadData",
    "SmartReadThresholds",
    "SmartReturnStatus",
    "Opcode",
    "PacketOpcode",
    "Protocol",
    "SmartFeature",
    "SmartStatus",
    "Registers",
)


def identify(device, *, check=True):
    """Try ATA IDENTIFY, then IDENTIFY PACKET DEVICE if the drive rejects it."""
    from smartie.scsi import SenseKey

    response = device.execute(Identify(), check=False)
    if not response.transport_error and getattr(
        response.sense, "sense_key", None
    ) in (
        SenseKey.ILLEGAL_REQUEST,
        SenseKey.ABORTED_COMMAND,
    ):
        return device.execute(Identify(packet=True), check=check)
    if check:
        response.raise_for_status()
    return response
