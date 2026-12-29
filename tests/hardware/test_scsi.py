import ctypes
import platform

import pytest

from smartie.scsi import SCSIDevice
from smartie.scsi.errors import SenseError
from smartie.scsi.structures import (
    ATACommands,
    ATAProtocol,
    ATASmartFeature,
    Command16,
    CommandFlags,
    DescriptorFormatSense,
    DeviceType,
    Direction,
    FixedFormatSense,
    InquiryCommand,
    OperationCode,
    StatusCode,
)


def test_scsi_status_without_sense():
    assert SCSIDevice._command_succeeded(0x00, None)
    assert not SCSIDevice._command_succeeded(0x02, None)
    assert SCSIDevice._command_succeeded(0x04, None)
    assert not SCSIDevice._command_succeeded(0x08, None)


def test_ata_return_status(ata):
    command = Command16(
        operation_code=OperationCode.COMMAND_16,
        protocol=ATAProtocol.NON_DATA,
        flags=CommandFlags(ck_cond=True),
        command=ATACommands.SMART,
        features=ATASmartFeature.SMART_RETURN_STATUS,
        lba=0xC24F00,
    )
    with ata.open() as device:
        response = device.issue_command(Direction.NONE, command, None)
    assert response.succeeded
    if platform.system() == "Linux":
        assert response.platform_header.status == StatusCode.CHECK_CONDITION
        assert response.sense.additional_sense_code_qualifier == 0x1D


def test_ata_smart_matches_smartctl(ata):
    expected = {
        entry["id"]: (
            entry["value"],
            entry["worst"],
            entry["thresh"],
            entry["flags"]["value"],
        )
        for entry in ata.smartctl["ata_smart_attributes"]["table"]
    }
    with ata.open() as device:
        table = device.smart_table
    assert {
        id_: (a.current_value, a.worst_value, a.threshold, a.flags)
        for id_, a in table.items()
    } == expected


def test_ata_smart_table(ata):
    with ata.open() as device:
        table = device.smart_table
        temperature = device.temperature
    assert table
    assert all(a.current_value and a.worst_value for a in table.values())
    assert temperature is None or 0 < temperature < 100


def test_ata_inquiry(ata):
    with ata.open() as device:
        assert device.device_type == DeviceType.DIRECT_ACCESS_BLOCK_DEVICE


def test_cdrom_inquiry(atapi):
    with atapi.open() as device:
        assert device.device_type == DeviceType.CDROM


def test_scsi_inquiry(scsi):
    with scsi.open() as device:
        inquiry, response = device.inquiry()
        assert device.device_type == DeviceType.DIRECT_ACCESS_BLOCK_DEVICE
    assert response.succeeded
    vendor = bytes(inquiry.t10_vendor_identification).strip(b" \x00").decode()
    assert vendor == scsi.expect["vendor"]


def test_scsi_has_no_ata_smart(scsi):
    with scsi.open() as device:
        assert device.smart_table == {}


def unknown_command():
    return (
        Direction.FROM,
        InquiryCommand(operation_code=0x1F),
        ctypes.create_string_buffer(64),
    )


def test_transport_error(scsi):
    if not scsi.expect.get("transport_error"):
        pytest.skip("this one reports errors properly")
    if platform.system() == "Windows":
        pytest.skip("Windows says that the command worked")
    with scsi.open() as device:
        response = device.issue_command(*unknown_command())
    assert response.succeeded is False


def test_sense_is_parsed(scsi):
    if scsi.expect.get("transport_error"):
        pytest.skip("never gets any sense data")
    with scsi.open() as device:
        with pytest.raises(SenseError) as error:
            device.issue_command(*unknown_command())

    sense = error.value.sense
    assert error.value.error_code == 0x05  # Illegal Request
    assert isinstance(
        sense,
        DescriptorFormatSense
        if scsi.expect.get("descriptor")
        else FixedFormatSense,
    )
    assert sense.additional_sense_code == 0x20  # Invalid Command Operation Code
    assert sense.additional_sense_code_qualifier == 0x00
