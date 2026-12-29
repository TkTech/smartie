"""ATA commands sent through SCSI ATA PASS-THROUGH (16)."""

from smartie.ata.structures import (
    Command16,
    CommandFlags,
    IdentifyResponse,
    Opcode,
    PacketOpcode,
    Protocol,
    SmartDataResponse,
    SmartFeature,
    SmartStatus,
    SmartThresholdResponse,
)
from smartie.commands import Read, T, Write, uint
from smartie.scsi.commands import Command
from smartie.scsi.structures import OperationCode


class PassThrough16(Command[T]):
    """Pack ATA registers, inferring transfer flags from the protocol and data.

    For READ and WRITE FPDMA QUEUED, use ``protocol=Protocol.FPDMA`` and pass
    the count in ``sectors``. SMARTie writes it to the Features register and
    sets EXTEND.
    """

    def __init__(
        self,
        command: int,
        *,
        protocol: int = Protocol.NON_DATA,
        features: int = 0,
        sectors: int = 0,
        sector_size: int = 512,
        lba: int = 0,
        device: int = 0,
        extend: bool | None = None,
        ck_cond: bool = False,
        read: Read = None,
        write: Write = None,
    ):
        protocol = Protocol(protocol)
        uint(sectors, 16, "sectors")
        transfer_size = sectors * uint(sector_size, 32, "sector_size")
        fpdma = protocol == Protocol.FPDMA
        queued_read = fpdma and command == Opcode.READ_FPDMA_QUEUED
        queued_write = fpdma and command == Opcode.WRITE_FPDMA_QUEUED
        queued = queued_read or queued_write
        if queued:
            if features not in (0, sectors):
                raise ValueError("FPDMA features must match the sector count")
            features = sectors
            device |= 0x40
        if queued_read or protocol in (
            Protocol.PIO_DATA_IN,
            Protocol.UDMA_DATA_IN,
        ):
            if write is not None:
                raise ValueError("Data-in protocols cannot write")
            if read is None:
                read = transfer_size
        elif queued_write or protocol in (
            Protocol.PIO_DATA_OUT,
            Protocol.UDMA_DATA_OUT,
        ):
            if write is None:
                raise ValueError("Data-out protocols require write")
        elif protocol == Protocol.NON_DATA and (
            read is not None or write is not None
        ):
            raise ValueError("NON_DATA cannot transfer data")

        transfer = read is not None or write is not None
        if transfer and not sectors:
            raise ValueError("Specify the sector count for a data transfer")
        length = (
            CommandFlags.Length.IN_FEATURE
            if queued
            else CommandFlags.Length.IN_SECTOR_COUNT
        )
        cdb = Command16(
            operation_code=OperationCode.COMMAND_16,
            protocol=protocol,
            command=uint(command, 8, "command"),
            features=uint(features, 16, "features"),
            sector_count=0 if queued else sectors,
            lba=uint(lba, 48, "lba"),
            device=uint(device, 8, "device"),
            flags=CommandFlags(
                t_length=length if transfer else 0,
                byt_blok=transfer,
                t_dir=read is not None,
                t_type=transfer and sector_size != 512,
                ck_cond=ck_cond,
            ),
        )
        extended = fpdma or cdb.extend or features > 255 or sectors > 255
        if extended and extend is False:
            raise ValueError("Register values require EXTEND")
        cdb.extend = extended or bool(extend)
        super().__init__(cdb, read=read, write=write)
        if transfer and self.length != transfer_size:
            raise ValueError("Buffer size must match sectors * sector_size")


class Identify(PassThrough16[IdentifyResponse]):
    """Read the ATA device or ATAPI packet device identification block."""

    def __init__(self, *, packet=False):
        super().__init__(
            PacketOpcode.IDENTIFY if packet else Opcode.IDENTIFY,
            protocol=Protocol.PIO_DATA_IN,
            sectors=1,
            read=IdentifyResponse,
        )


class SmartReadData(PassThrough16[SmartDataResponse]):
    """Read the SMART attribute table."""

    def __init__(self):
        super().__init__(
            Opcode.SMART,
            protocol=Protocol.PIO_DATA_IN,
            features=SmartFeature.SMART_READ_DATA,
            lba=0xC24F00,
            sectors=1,
            read=SmartDataResponse,
        )


class SmartReadThresholds(PassThrough16[SmartThresholdResponse]):
    """Read the SMART attribute thresholds."""

    def __init__(self):
        super().__init__(
            Opcode.SMART,
            protocol=Protocol.PIO_DATA_IN,
            features=SmartFeature.SMART_READ_THRESHOLDS,
            lba=0xC24F00,
            sectors=1,
            read=SmartThresholdResponse,
        )


class SmartReturnStatus(PassThrough16[SmartStatus]):
    """Read the SMART threshold verdict from the returned ATA registers."""

    def __init__(self):
        super().__init__(
            Opcode.SMART,
            features=SmartFeature.SMART_RETURN_STATUS,
            lba=0xC24F00,
            ck_cond=True,
        )
