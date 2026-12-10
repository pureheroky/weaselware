"""Read the official PawnIO driver directly; no locally compiled EXE or DLL.

Only bundled, unmodified vendor-signed modules are loaded. The driver performs
its own signature check. CPU register writes are intentionally not exposed.
"""

from __future__ import annotations

import ctypes as ct
import hashlib
import struct
import sys
from contextlib import contextmanager
from importlib.resources import files

MODULE_HASHES = {
    "IntelMSR.bin": "ed41a0d0de082f4668a9caccb9681ebbad97a8ed3452c41918dda1eb454b77a9",
    "AMDFamily17.bin": "099dc01d6db97ea997fec4a461e191cc64b9d7ce47c9d2153c451c56c2adcf50",
    "LpcIO.bin": "3dcf8b2bc80ff642d97c4608511a818642b5bf315ff53df3df393d043e71d101",
}
LOAD_MODULE = (41394 << 16) | (0x821 << 2)
EXECUTE = (41394 << 16) | (0x841 << 2)


def module_bytes(name: str) -> bytes:
    if name not in MODULE_HASHES:
        raise ValueError("Unsupported hardware module.")
    data = files("weaselware").joinpath("assets", "hardware", "pawnio", name).read_bytes()
    if hashlib.sha256(data).hexdigest() != MODULE_HASHES[name]:
        raise ValueError("The bundled hardware module failed its integrity check. Reinstall Weaselware.")
    return data


def kernel_api():
    if sys.platform != "win32":
        raise OSError("Direct hardware sensors require Windows.")
    api = ct.WinDLL("kernel32", use_last_error=True)
    signatures = {
        "CreateFileW": (
            [ct.c_wchar_p, ct.c_uint32, ct.c_uint32, ct.c_void_p, ct.c_uint32, ct.c_uint32, ct.c_void_p],
            ct.c_void_p,
        ),
        "DeviceIoControl": (
            [
                ct.c_void_p,
                ct.c_uint32,
                ct.c_void_p,
                ct.c_uint32,
                ct.c_void_p,
                ct.c_uint32,
                ct.POINTER(ct.c_uint32),
                ct.c_void_p,
            ],
            ct.c_int32,
        ),
        "CloseHandle": ([ct.c_void_p], ct.c_int32),
        "CreateMutexW": ([ct.c_void_p, ct.c_int32, ct.c_wchar_p], ct.c_void_p),
        "WaitForSingleObject": ([ct.c_void_p, ct.c_uint32], ct.c_uint32),
        "ReleaseMutex": ([ct.c_void_p], ct.c_int32),
    }
    for name, (arguments, result) in signatures.items():
        function = getattr(api, name)
        function.argtypes, function.restype = arguments, result
    return api


@contextmanager
def hardware_mutex(api, name: str):
    handle = api.CreateMutexW(None, False, name)
    if not handle:
        raise ct.WinError(ct.get_last_error())
    acquired = False
    try:
        result = api.WaitForSingleObject(handle, 100)
        acquired = result in {0, 0x80}
        if not acquired:
            raise OSError("The hardware sensor bus is busy. This reading will be retried.")
        yield
    finally:
        if acquired:
            api.ReleaseMutex(handle)
        api.CloseHandle(handle)


class PawnModule:
    def __init__(self, name: str, *, api=None):
        data = module_bytes(name)
        self.name = name
        self.api = api if api is not None else kernel_api()
        self.handle = self.api.CreateFileW(r"\\?\GLOBALROOT\Device\PawnIO", 3, 3, None, 3, 0x80, None)
        if self.handle in {None, ct.c_void_p(-1).value}:
            error = ct.WinError(ct.get_last_error())
            error.hardware_stage = "open"
            raise error
        try:
            self._ioctl(LOAD_MODULE, data, 0)
        except Exception:
            self.close()
            raise

    def _ioctl(self, code, data: bytes, count: int):
        request = ct.create_string_buffer(data, len(data))
        output = ct.create_string_buffer(max(1, count))
        returned = ct.c_uint32()
        if not self.api.DeviceIoControl(
            self.handle, code, request, len(data), output, count, ct.byref(returned), None
        ):
            error = ct.WinError(ct.get_last_error())
            error.hardware_stage = "load" if code == LOAD_MODULE else "read"
            raise error
        if returned.value != count:
            raise ValueError("The hardware driver returned an incomplete reading.")
        return output.raw[:count]

    def execute(self, name: str, values=(), *, count=1):
        allowed = {"ioctl_read_msr", "ioctl_read_smn"}
        if self.name == "LpcIO.bin":
            allowed = {
                "ioctl_select_slot",
                "ioctl_find_bars",
                "ioctl_pio_inb",
                "ioctl_pio_outb",
                "ioctl_superio_inb",
                "ioctl_superio_inw",
                "ioctl_superio_outb",
            }
        if name not in allowed or len(name.encode("ascii")) >= 32 or not 0 <= count <= 16:
            raise ValueError("This hardware operation is not allowed by the monitoring interface.")
        payload = name.encode("ascii").ljust(32, b"\0") + b"".join(struct.pack("<Q", v) for v in values)
        data = self._ioctl(EXECUTE, payload, count * 8)
        return struct.unpack("<" + "Q" * count, data)

    def read_msr(self, register: int) -> int:
        allowed = {0x19C, 0x1A2, 0x1B1, 0x606, 0x611, 0xC0010299, 0xC001029B}
        if register not in allowed:
            raise ValueError("This MSR is not part of the read-only sensor interface.")
        return self.execute("ioctl_read_msr", (register,))[0]

    def read_smn(self, register: int) -> int:
        if self.name != "AMDFamily17.bin" or register != 0x59800:
            raise ValueError("This SMN register is not part of the temperature interface.")
        with hardware_mutex(self.api, r"Global\Access_PCI"):
            return self.execute("ioctl_read_smn", (register,))[0]

    def close(self):
        handle, self.handle = getattr(self, "handle", None), None
        if handle is not None:
            self.api.CloseHandle(handle)
