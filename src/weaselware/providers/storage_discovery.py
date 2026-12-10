"""Physical-drive names and descriptor metadata through read-only Windows APIs."""

from __future__ import annotations

import ctypes as ct
import re
import struct
import sys

from .storage_io import PhysicalDrive


def physical_indices():
    if sys.platform != "win32":
        raise OSError("Native storage discovery requires Windows.")
    api = ct.WinDLL("kernel32", use_last_error=True)
    api.QueryDosDeviceW.argtypes = [ct.c_wchar_p, ct.c_void_p, ct.c_uint32]
    api.QueryDosDeviceW.restype = ct.c_uint32
    capacity = 4096
    while capacity <= 1024 * 1024:
        buffer = ct.create_unicode_buffer(capacity)
        count = api.QueryDosDeviceW(None, buffer, capacity)
        if count:
            if count > capacity:
                raise ValueError("Windows returned invalid device-name bounds.")
            names = buffer[:count].split("\0")
            return sorted(
                {
                    int(match[1])
                    for name in names
                    if (match := re.fullmatch(r"PhysicalDrive(\d+)", name, re.I))
                }
            )[:32]
        error = ct.get_last_error()
        if error != 122:
            raise ct.WinError(error)
        capacity *= 2
    raise OSError("Windows storage device names exceeded the discovery buffer limit.")


def parse_descriptor(data):
    if len(data) < 36:
        raise ValueError("The Windows storage descriptor is incomplete.")
    version, size = struct.unpack_from("<II", data)
    if version < 36 or not 36 <= size <= len(data):
        raise ValueError("The Windows storage descriptor has invalid bounds.")
    vendor, product, revision, serial, bus = struct.unpack_from("<IIIII", data, 12)

    def text(offset):
        if not offset:
            return ""
        if not 36 <= offset < size:
            raise ValueError("A storage descriptor string is outside the returned buffer.")
        end = data.find(b"\0", offset, size)
        if end < 0:
            raise ValueError("A storage descriptor string is not terminated.")
        return data[offset:end].decode("ascii", errors="replace").strip()

    return {
        "Model": " ".join(filter(None, (text(vendor), text(product)))),
        "SerialNumber": text(serial),
        "Firmware": text(revision),
        "BusType": bus,
    }


def discover_storage():
    disks = []
    for index in physical_indices():
        row = {"Index": index, "DeviceID": rf"\\.\PhysicalDrive{index}", "Model": "Physical drive"}
        try:
            with PhysicalDrive(index) as drive:
                request = struct.pack("<II", 0, 0) + bytes(4096 - 8)
                data = drive.query(0x2D1400, request, input_size=12)
                if len(data) >= 8:
                    size = struct.unpack_from("<I", data, 4)[0]
                    if 4096 < size <= 65536:
                        data = drive.query(
                            0x2D1400, struct.pack("<II", 0, 0) + bytes(size - 8), input_size=12
                        )
                row.update(parse_descriptor(data))
        except (OSError, ValueError) as error:
            row["ReaderError"] = str(error)
        disks.append(row)
    if not disks:
        raise OSError("Windows exposed no physical drives through native discovery.")
    return {"disks": disks, "notes": []}
