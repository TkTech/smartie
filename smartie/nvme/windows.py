import ctypes

from smartie.nvme import NVMeDevice, NVMeResponse
from smartie.nvme.structures import (
    NVMeAdminCommand,
    NVMeAdminCommands,
    StorageProtocolDataDescriptor,
    StorageProtocolSpecificData,
)
from smartie.platforms.win32 import WindowsDevice

STORAGE_ADAPTER_PROTOCOL_SPECIFIC_PROPERTY = 49
STORAGE_DEVICE_PROTOCOL_SPECIFIC_PROPERTY = 50
PROTOCOL_TYPE_NVME = 3
NVME_DATA_TYPE_IDENTIFY = 1
NVME_DATA_TYPE_LOG_PAGE = 2
NVME_DATA_TYPE_FEATURE = 3


def _prepare_query(command: NVMeAdminCommand):
    property_id = STORAGE_DEVICE_PROTOCOL_SPECIFIC_PROPERTY
    data = StorageProtocolSpecificData(
        ProtocolType=PROTOCOL_TYPE_NVME,
        ProtocolDataRequestValue=command.cdw10 & 0xFF,
    )
    if command.opcode == NVMeAdminCommands.GET_FEATURES:
        data.DataType = NVME_DATA_TYPE_FEATURE
        data.ProtocolDataRequestSubValue = command.cdw11
    elif command.opcode == NVMeAdminCommands.IDENTIFY:
        data.DataType = NVME_DATA_TYPE_IDENTIFY
        if data.ProtocolDataRequestValue == 1:
            property_id = STORAGE_ADAPTER_PROTOCOL_SPECIFIC_PROPERTY
    elif command.opcode == NVMeAdminCommands.GET_LOG_PAGE:
        data.DataType = NVME_DATA_TYPE_LOG_PAGE
        data.ProtocolDataRequestSubValue = command.cdw12
        data.ProtocolDataRequestSubValue2 = command.cdw13
        data.ProtocolDataRequestSubValue3 = command.cdw11 >> 16
        retain_events = (command.cdw10 >> 15) & 1
        log_specific = (command.cdw10 >> 8) & 0xF
        data.ProtocolDataRequestSubValue4 = retain_events | (log_specific << 1)
    else:
        raise NotImplementedError(
            f"Unsupported NVMe opcode {command.opcode:#x}"
        )

    if command.data_len:
        if not command.addr or command.data_len % 4:
            raise ValueError(
                "NVMe data requires a buffer sized in whole DWORDs"
            )
        data.ProtocolDataOffset = ctypes.sizeof(data)
        data.ProtocolDataLength = command.data_len
    elif command.opcode != NVMeAdminCommands.GET_FEATURES:
        raise ValueError("Missing NVMe data buffer")
    return property_id, data


class WindowsNVMeDevice(WindowsDevice, NVMeDevice):
    """An NVMe device accessed through Windows storage property queries."""

    def issue_admin_command(self, command: NVMeAdminCommand) -> NVMeResponse:
        property_id, request = _prepare_query(command)
        size = ctypes.sizeof(StorageProtocolDataDescriptor)
        if command.data_len > 0xFFFFFFFF - size:
            raise ValueError("NVMe query exceeds the Windows IOCTL size limit")
        buffer = ctypes.create_string_buffer(size + command.data_len)
        descriptor = StorageProtocolDataDescriptor.from_buffer(buffer)
        descriptor.ProtocolSpecificData = request
        returned = self.query_property(property_id, buffer)
        data = descriptor.ProtocolSpecificData
        if (
            not size <= returned <= ctypes.sizeof(buffer)
            or descriptor.Version != size
            or descriptor.Size != size
            or data.ProtocolType != PROTOCOL_TYPE_NVME
            or data.DataType != request.DataType
        ):
            raise OSError("Invalid NVMe protocol descriptor")

        if command.data_len:
            start = StorageProtocolDataDescriptor.ProtocolSpecificData.offset
            start += data.ProtocolDataOffset
            if (
                start < size
                or data.ProtocolDataLength < command.data_len
                or start + data.ProtocolDataLength > returned
            ):
                raise OSError("Invalid NVMe payload offset or length")
            ctypes.memmove(
                command.addr, ctypes.addressof(buffer) + start, command.data_len
            )

        return NVMeResponse(
            succeeded=True,
            command_spec=data.FixedProtocolReturnData,
            status_field=None,
            command=command,
            bytes_transferred=command.data_len,
            platform_header=descriptor,
        )
