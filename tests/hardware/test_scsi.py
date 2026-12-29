import platform

import pytest

from smartie import SCSIError, scsi
from smartie.ata import (
    Registers,
    SmartReadData,
    SmartReadThresholds,
    SmartReturnStatus,
    SmartStatus,
)
from smartie.scsi import Command, Inquiry, SCSIResponse
from smartie.scsi import TestUnitReady as Ready
from smartie.scsi.structures import (
    DescriptorFormatSense,
    DeviceType,
    FixedFormatSense,
    StatusCode,
)


def test_scsi_status_without_sense():
    command = Ready()
    assert SCSIResponse(command, status=0x00)
    assert not SCSIResponse(command, status=0x02)
    assert SCSIResponse(command, status=0x04)
    assert not SCSIResponse(command, status=0x08)


@pytest.mark.parametrize("status", [0x41, 0x71, 0x80, 0x81])
def test_ata_abort(status):
    command = SmartReadThresholds()
    registers = Registers(error=4, status=status)
    native = SCSIResponse(command, _registers=registers)
    raw = bytes([0xF0, 0, 0x0B, 4, status, 0, 1, 10]) + bytes(10)
    fixed = SCSIResponse(command, raw_sense=raw)
    assert native._ata_aborted == fixed._ata_aborted == (status == 0x41)


def test_abort_without_registers():
    for raw in ("70000b044100010a00000000000000000000", "720b000000000000"):
        response = SCSIResponse(
            SmartReadThresholds(), raw_sense=bytes.fromhex(raw)
        )
        assert not response._ata_aborted


def test_ata_return_status(ata):
    with ata.open() as device:
        response = device.execute(SmartReturnStatus())
    assert response.data is SmartStatus.PASSED
    assert (
        response.ata_registers.lba_mid,
        response.ata_registers.lba_high,
    ) == (0x4F, 0xC2)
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


def test_sparse_smart_table(ata):
    with ata.open() as device:
        data = device.execute(SmartReadData()).data
        thresholds = device.execute(SmartReadThresholds()).data
    data.attributes[0].id = 0
    table = scsi._parse_smart(data, thresholds, {})
    assert 0 not in table and data.attributes[1].id in table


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
        response = device.execute(Inquiry())
        assert device.device_type == DeviceType.DIRECT_ACCESS_BLOCK_DEVICE
    vendor = (
        bytes(response.data.t10_vendor_identification).strip(b" \x00").decode()
    )
    assert vendor == scsi.expect["vendor"]


def test_scsi_has_no_ata_smart(scsi):
    with scsi.open() as device:
        assert device.smart_table == {}


def test_command_error(scsi):
    transport = scsi.expect.get("transport_error", False)
    if transport and platform.system() == "Windows":
        pytest.skip("Windows reports success for this controller")
    command = Command(bytes.fromhex("1f 00 00 00 00 00"), read=64)
    with scsi.open() as device:
        with pytest.raises(SCSIError) as error:
            device.execute(command)
        response = device.execute(command, check=False)
    assert error.value.response.command is command
    assert not response and response.platform_header is not None
    with pytest.raises(SCSIError) as deferred:
        response.raise_for_status()
    assert deferred.value is response.error
    assert deferred.value.response is response
    if transport:
        assert response.transport_error
        assert not response._unavailable
        return
    sense = response.sense
    assert response.error.sense is sense
    assert sense.sense_key == 0x05
    assert isinstance(
        sense,
        DescriptorFormatSense
        if scsi.expect.get("descriptor")
        else FixedFormatSense,
    )
    assert sense.additional_sense_code == 0x20  # Invalid Command Operation Code
    assert sense.additional_sense_code_qualifier == 0x00
