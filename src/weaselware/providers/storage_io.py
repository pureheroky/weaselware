"""Bounded, read-only ATA commands through the standard Windows storage driver."""

from __future__ import annotations

import ctypes as ct
import sys


class AtaPassThrough(ct.Structure):
    _fields_ = [
        ("Length", ct.c_uint16),
        ("AtaFlags", ct.c_uint16),
        ("PathId", ct.c_uint8),
        ("TargetId", ct.c_uint8),
        ("Lun", ct.c_uint8),
        ("ReservedAsUchar", ct.c_uint8),
        ("DataTransferLength", ct.c_uint32),
        ("TimeOutValue", ct.c_uint32),
        ("ReservedAsUlong", ct.c_uint32),
        ("DataBufferOffset", ct.c_size_t),
        ("PreviousTaskFile", ct.c_uint8 * 8),
        ("CurrentTaskFile", ct.c_uint8 * 8),
    ]


class PhysicalDrive:
    def __init__(self, index: int, *, ata_access: bool = False):
        if sys.platform != "win32" or isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise OSError("Storage queries require a Windows physical drive index.")
        self.kernel = ct.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateFileW.argtypes = [
            ct.c_wchar_p,
            ct.c_uint32,
            ct.c_uint32,
            ct.c_void_p,
            ct.c_uint32,
            ct.c_uint32,
            ct.c_void_p,
        ]
        self.kernel.CreateFileW.restype = ct.c_void_p
        self.kernel.DeviceIoControl.argtypes = [
            ct.c_void_p,
            ct.c_uint32,
            ct.c_void_p,
            ct.c_uint32,
            ct.c_void_p,
            ct.c_uint32,
            ct.POINTER(ct.c_uint32),
            ct.c_void_p,
        ]
        self.kernel.DeviceIoControl.restype = ct.c_int
        self.kernel.CloseHandle.argtypes = [ct.c_void_p]
        self.kernel.CloseHandle.restype = ct.c_int
        # Windows requires both access rights for ATA pass-through. The only
        # commands issued below read SMART data/thresholds/status; none writes data.
        access = 0xC0000000 if ata_access else 0
        self.handle = self.kernel.CreateFileW(f"\\\\.\\PhysicalDrive{index}", access, 3, None, 3, 0, None)
        if self.handle == ct.c_void_p(-1).value:
            raise ct.WinError(ct.get_last_error())

    def query(self, code: int, request: bytes, *, input_size: int | None = None) -> bytes:
        buffer = ct.create_string_buffer(request, len(request))
        returned = ct.c_uint32()
        if not self.kernel.DeviceIoControl(
            self.handle,
            code,
            buffer,
            len(request) if input_size is None else input_size,
            buffer,
            len(request),
            ct.byref(returned),
            None,
        ):
            raise ct.WinError(ct.get_last_error())
        if returned.value > len(request):
            raise ValueError("The storage driver returned an invalid buffer length.")
        return bytes(buffer.raw[: returned.value])

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.kernel.CloseHandle(self.handle)


def ata_smart_request(feature: int) -> bytes:
    # Explicit allowlist prevents this interface from issuing SMART enable,
    # self-test, erase, firmware or device-setting commands.
    if feature not in {0xD0, 0xD1, 0xDA}:
        raise ValueError("Only ATA SMART read data, read thresholds and return status are allowed.")
    size = 0 if feature == 0xDA else 512
    header = AtaPassThrough()
    header.Length = ct.sizeof(header)
    header.AtaFlags = 1 | (2 if size else 0)  # DRDY_REQUIRED, DATA_IN
    header.DataTransferLength = size
    header.TimeOutValue = 3
    header.DataBufferOffset = ct.sizeof(header) if size else 0
    header.CurrentTaskFile[:] = (feature, 1 if size else 0, 1 if size else 0, 0x4F, 0xC2, 0, 0xB0, 0)
    return bytes(header) + bytes(size)


def decode_ata_response(data: bytes, *, with_data: bool):
    header_size = ct.sizeof(AtaPassThrough)
    if len(data) < header_size:
        raise ValueError("The ATA response header is incomplete.")
    header = AtaPassThrough.from_buffer_copy(data[:header_size])
    # ERR, DF, BSY or DRQ means completion/data transfer is not confirmed.
    if header.Length != header_size or header.CurrentTaskFile[6] & 0xA9:
        raise ValueError("The drive did not complete the ATA SMART read command.")
    if not with_data:
        signature = tuple(header.CurrentTaskFile[3:5])
        return True if signature == (0x4F, 0xC2) else False if signature == (0xF4, 0x2C) else None
    offset = header.DataBufferOffset
    if header.DataTransferLength != 512 or offset < header_size or offset + 512 > len(data):
        raise ValueError("The ATA SMART data buffer is incomplete.")
    page = data[offset : offset + 512]
    if not any(page) or all(v == 255 for v in page):
        raise ValueError("The drive returned an empty ATA SMART page.")
    return page


def read_ata_pages(index: int):
    """Return attributes, optional thresholds/status, and per-command diagnostics."""
    with PhysicalDrive(index, ata_access=True) as drive:
        header_size = ct.sizeof(AtaPassThrough)
        data = decode_ata_response(
            drive.query(0x4D02C, ata_smart_request(0xD0), input_size=header_size), with_data=True
        )
        thresholds, passed, errors = b"", None, []
        try:
            thresholds = decode_ata_response(
                drive.query(0x4D02C, ata_smart_request(0xD1), input_size=header_size), with_data=True
            )
        except (OSError, ValueError) as error:
            errors.append(("ATA thresholds", error))
        try:
            passed = decode_ata_response(drive.query(0x4D02C, ata_smart_request(0xDA)), with_data=False)
        except (OSError, ValueError) as error:
            errors.append(("ATA return status", error))
        return data, thresholds, passed, errors
