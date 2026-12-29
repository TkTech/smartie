import ctypes
import json
import sys

import click
from rich import box
from rich.console import Console
from rich.table import Table

import smartie
from smartie import ata, nvme, scsi
from smartie.database import DRIVE_DATABASE, get_matching_drive_entries
from smartie.device import get_all_devices
from smartie.structures import c_uint128, embed_bytes


def _hex_table(data: bytes) -> Table:
    table = Table(show_header=False)
    table.add_column("Hex", no_wrap=True, style="green")
    table.add_column("ASCII", no_wrap=True, style="white")
    for start in range(0, len(data), 20):
        chunk = data[start : start + 20]
        table.add_row(
            chunk.hex(" ").upper(),
            "".join(chr(b) if 32 <= b <= 126 else "." for b in chunk),
        )
    return table


def print_structure(structure: ctypes.Structure) -> Table:
    """Render fields with their bit offsets."""
    table = Table(show_lines=True)
    table.add_column("Offset", style="white italic")
    table.add_column("Name", style="magenta")
    table.add_column("Value")

    offset = 0
    for name, field_type, *bits in structure._fields_:
        width = bits[0] if bits else ctypes.sizeof(field_type) * 8
        value = getattr(structure, name)
        cell: Table | str
        if isinstance(value, ctypes.Array):
            cell = _hex_table(bytes(value))
        elif isinstance(value, ctypes.Structure) and not isinstance(
            value, c_uint128
        ):
            cell = print_structure(value)
        else:
            cell = "None" if value is None else f"0x{int(value):03X}"
        table.add_row(f"[{offset:03}:{offset + width:03}]", name, cell)
        offset += width
    return table


def _summary(readings) -> dict:
    return {
        "path": readings.device.path,
        "model": readings.model,
        "serial": readings.serial,
        "temperature": readings.temperature,
    }


def _list_devices():
    for device in get_all_devices():
        with device:
            info = _summary(device._readings())
        yield info


@click.group()
def cli():
    """
    Command line interface for SMARTie.
    """


@cli.command("enumerate")
def enumerate_command():
    """
    Enumerate all available devices, displaying basic information.
    """
    table = Table(box=box.SIMPLE)
    table.add_column("Path", style="magenta")
    table.add_column("Model", style="green")
    table.add_column("Serial", style="blue")
    table.add_column("Temperature")

    for info in _list_devices():
        table.add_row(
            info["path"],
            info["model"],
            info["serial"],
            str(info["temperature"]),
        )

    console = Console()
    console.print(table)


@cli.command("details")
@click.argument("path")
def details_command(path: str):
    """
    Show detailed information for a specific device.
    """

    def blocks_to_gb(blocks: int) -> float:
        return blocks * 512 / 1_000_000

    details_table = Table(show_header=False)
    details_table.add_column("Key", style="magenta")
    details_table.add_column("Value", style="green")

    with smartie.open(path) as device:
        readings = device._readings()
        details_table.add_row("Model Number", readings.model)
        details_table.add_row("Serial Number", readings.serial)
        details_table.add_row("Temperature", f"{readings.temperature}C")

        smart_table = Table(title="SMART Attributes", title_style="magenta")
        if isinstance(readings, scsi._SCSIReadings):
            smart_table.add_column("ID", style="white")
            smart_table.add_column("Name", style="magenta")
            smart_table.add_column("Current", style="green", justify="right")
            smart_table.add_column("Worst", style="blue", justify="right")
            smart_table.add_column("Threshold", style="yellow", justify="right")
            smart_table.add_column("Unit", style="italic white")

            for entry in readings.smart_table.values():
                smart_table.add_row(
                    str(entry.id),
                    entry.name,
                    str(entry.current_value),
                    str(entry.worst_value),
                    str(entry.threshold),
                    entry.unit.name,
                )
        else:
            smart_table.add_column("Name", style="magenta")
            smart_table.add_column("Value", style="green", justify="right")

            smart = readings.smart_log
            smart_table.add_row(
                "Critical Warning",
                print_structure(smart.critical_warning),
            )
            smart_table.add_row("Available Spare", f"{smart.available_spare}%")
            smart_table.add_row(
                "Available Spare Threshold",
                f"{smart.available_spare_threshold}%",
            )
            smart_table.add_row("Percentage Used", f"{smart.percent_used}%")
            smart_table.add_row(
                "Data Units Read",
                f"{blocks_to_gb(int(smart.data_units_read)):.2f}GB",
            )
            smart_table.add_row(
                "Data Units Written",
                f"{blocks_to_gb(int(smart.data_units_written)):.2f}GB",
            )
            smart_table.add_row(
                "Host Read Commands", f"{smart.host_read_commands}"
            )
            smart_table.add_row(
                "Host Write Commands", f"{smart.host_write_commands}"
            )
            smart_table.add_row(
                "Controller Busy Time", f"{smart.controller_busy_time}"
            )
            smart_table.add_row("Power Cycles", f"{smart.power_cycles}")
            smart_table.add_row("Power On Hours", f"{smart.power_on_hours}")
            smart_table.add_row("Unsafe Shutdowns", f"{smart.unsafe_shutdowns}")
            smart_table.add_row(
                "Media and Data Integrity Errors", f"{smart.media_errors}"
            )
            smart_table.add_row(
                "Error Information Log Entries", f"{smart.num_err_log_entries}"
            )

            temp_table = Table(expand=True)
            temp_table.add_column("Sensor", style="magenta", justify="center")
            temp_table.add_column(
                "Temperature", style="magenta", justify="center"
            )

            for i, sensor in enumerate(smart.temperature_sensors):
                if sensor != 0x00:
                    temp_table.add_row(str(i), f"{sensor - 273}C")

            smart_table.add_row("Temperature Sensors", temp_table)

        details_table.add_row("", smart_table)

    console = Console()
    console.print(details_table)


@cli.command("dump")
@click.argument("path")
@click.argument(
    "command", type=click.Choice(["inquiry", "identify", "smart", "thresholds"])
)
@click.option(
    "--display",
    default="pretty",
    type=click.Choice(["pretty", "raw", "bytearray"]),
)
def dump_command(path: str, command: str, display: str = "pretty"):
    """
    Dump raw responses from an NVMe or ATA device.

    This command can pretty-print rich structures, write raw bytes to stdout,
    or write a bytearray ready for embedding in Python to stdout. Control the
    output with the --display option.
    """
    console = Console()

    with smartie.open(path) as device:
        if isinstance(device, scsi.SCSIDevice):
            commands = {
                "inquiry": None if device._info.native_ata else scsi.Inquiry,
                "identify": ata.Identify,
                "smart": ata.SmartReadData,
                "thresholds": ata.SmartReadThresholds,
            }
        else:
            commands = {
                "identify": nvme.IdentifyController,
                "smart": nvme.SmartLog,
            }

        request = commands.get(command)
        if request is None:
            raise click.ClickException("Command unsupported by this device.")
        if request is ata.Identify:
            response = ata.identify(device)
        else:
            response = device.execute(request())

    if display == "pretty":
        console.print(print_structure(response.data))
    elif display == "raw":
        sys.stdout.buffer.write(response.raw)
    else:
        print(embed_bytes(response.raw))


@cli.group("db")
def db_group():
    """
    Commands for querying the disk database.
    """


@db_group.command("export")
def db_export_command():
    """
    Export the disk database as JSON to stdout.

    This is useful for embedding the database in other applications.
    """
    print(
        json.dumps(
            [
                {
                    "name": entry.name,
                    "filters": [
                        f if isinstance(f, str) else f.pattern
                        for f in entry.filters
                    ],
                    "smart_attributes": [
                        {
                            "id": attr.id,
                            "name": attr.name,
                            "unit": attr.unit.name,
                        }
                        for attr in entry.smart_attributes.values()
                    ],
                }
                for entry in DRIVE_DATABASE
            ],
            indent=4,
            sort_keys=True,
        )
    )


@db_group.command("matches")
@click.argument("path")
def db_matches_command(path: str):
    """
    Show all matching entries in the disk database for a specific device.
    """
    console = Console()

    t = Table(box=box.SIMPLE)
    t.add_column("Name", style="magenta", vertical="middle")
    t.add_column("Filters", style="green")

    with smartie.open(path) as device:
        matches = get_matching_drive_entries(device.get_filters())
        for match in matches:
            filter_table = Table(show_header=False)
            filter_table.add_column("Type", style="white")
            filter_table.add_column("Filter", style="green")

            for f in match.filters:
                filter_table.add_row(
                    f.__class__.__name__,
                    f if isinstance(f, str) else f.pattern,
                )

            t.add_row(match.name, filter_table)

    console.print(t)


@cli.group("api")
def api_group():
    """
    Commands for interacting with SMARTie from other applications, such as
    shell scripts.
    """


@api_group.command("list")
def api_list_command():
    """
    List all devices in the system.
    """
    print(json.dumps(list(_list_devices()), indent=4, sort_keys=True))


@api_group.command("get")
@click.argument("path")
def api_get_command(path: str):
    """
    Get detailed information about a specific device.
    """
    with smartie.open(path) as device:
        readings = device._readings()
        result = _summary(readings)
        if isinstance(readings, scsi._SCSIReadings):
            result["smart"] = {
                entry.id: {
                    "id": entry.id,
                    "current": entry.current_value,
                    "worst": entry.worst_value,
                    "threshold": entry.threshold,
                    "unit": entry.unit.name,
                    "flags": entry.flags,
                }
                for entry in readings.smart_table.values()
            }
        else:
            result["smart"] = readings.smart_table

    print(json.dumps(result, indent=4, sort_keys=True))
