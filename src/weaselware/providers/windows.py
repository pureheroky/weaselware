"""Native language-neutral PDH counters. No PowerShell or localized counter names."""

from __future__ import annotations

import ctypes as ct
import math
import sys

from ..models import DiskSample

DWORD = ct.c_uint32
HANDLE = ct.c_void_p
PDH_MORE_DATA = 0x800007D2
PDH_FMT_DOUBLE = 0x200
PDH_FMT_NOSCALE = 0x1000
PDH_FMT_NOCAP100 = 0x8000
FORMAT = PDH_FMT_DOUBLE | PDH_FMT_NOSCALE | PDH_FMT_NOCAP100


class CounterUnion(ct.Union):
    _fields_ = [
        ("longValue", ct.c_int32),
        ("doubleValue", ct.c_double),
        ("largeValue", ct.c_int64),
        ("stringValue", ct.c_void_p),
    ]


class CounterValue(ct.Structure):
    _anonymous_ = ("value",)
    _fields_ = [("status", DWORD), ("value", CounterUnion)]


class CounterItem(ct.Structure):
    _fields_ = [("name", ct.c_wchar_p), ("value", CounterValue)]


DISK_COUNTERS = {
    "idle": "% Idle Time",
    "read": "Disk Read Bytes/sec",
    "write": "Disk Write Bytes/sec",
    "latency": "Avg. Disk sec/Transfer",
    "queue": "Current Disk Queue Length",
    "iops": "Disk Transfers/sec",
}


def disk_samples(values: dict[str, dict[str, float]]) -> tuple[DiskSample, ...]:
    names = set().union(*(v.keys() for v in values.values())) if values else set()
    disks = []
    for name in sorted(names):
        if name == "_Total":
            continue

        def get(key: str) -> float | None:
            v = values.get(key, {}).get(name)
            return max(0, v) if v is not None and math.isfinite(v) else None

        idle = get("idle")
        latency = get("latency")
        disks.append(
            DiskSample(
                key=name,
                name=f"Disk {name}",
                active=None if idle is None else min(100, max(0, 100 - idle)),
                read_bps=get("read"),
                write_bps=get("write"),
                latency_ms=None if latency is None else latency * 1000,
                queue=get("queue"),
                iops=get("iops"),
                source="Windows PDH",
            )
        )
    return tuple(disks)


class WindowsCounters:
    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError("PDH is available only on Windows")
        self.dll = ct.WinDLL("pdh.dll")
        signatures = {
            "PdhOpenQueryW": [ct.c_wchar_p, ct.c_size_t, ct.POINTER(HANDLE)],
            "PdhAddEnglishCounterW": [HANDLE, ct.c_wchar_p, ct.c_size_t, ct.POINTER(HANDLE)],
            "PdhCollectQueryData": [HANDLE],
            "PdhGetFormattedCounterArrayW": [
                HANDLE,
                DWORD,
                ct.POINTER(DWORD),
                ct.POINTER(DWORD),
                ct.c_void_p,
            ],
            "PdhGetFormattedCounterValue": [HANDLE, DWORD, ct.POINTER(DWORD), ct.POINTER(CounterValue)],
            "PdhCloseQuery": [HANDLE],
        }
        for name, args in signatures.items():
            function = getattr(self.dll, name)
            function.argtypes, function.restype = args, DWORD
        self.query = HANDLE()
        self._check(self.dll.PdhOpenQueryW(None, 0, ct.byref(self.query)))
        self.handles: dict[str, HANDLE] = {}
        self.errors: list[str] = []
        try:
            for key, name in DISK_COUNTERS.items():
                self._add(key, rf"\PhysicalDisk(*)\{name}")
            self._add("pages", r"\Memory\Pages Input/sec")
            self._check(self.dll.PdhCollectQueryData(self.query))
        except Exception:
            self.close()
            raise

    @staticmethod
    def _check(status: int) -> None:
        if status != 0:
            raise OSError(f"Windows PDH error 0x{status:08X}")

    def _add(self, key: str, path: str) -> None:
        handle = HANDLE()
        status = self.dll.PdhAddEnglishCounterW(self.query, path, 0, ct.byref(handle))
        if status == 0:
            self.handles[key] = handle
        else:
            self.errors.append(f"{path}: 0x{status:08X}")

    def _array(self, handle: HANDLE) -> dict[str, float]:
        # Instance lists can change between calls (hot-plug); retry with a fresh size.
        for _ in range(3):
            length, count = DWORD(), DWORD()
            status = self.dll.PdhGetFormattedCounterArrayW(
                handle,
                FORMAT,
                ct.byref(length),
                ct.byref(count),
                None,
            )
            if status != PDH_MORE_DATA or not length.value:
                return {}
            buffer = ct.create_string_buffer(length.value)
            status = self.dll.PdhGetFormattedCounterArrayW(
                handle,
                FORMAT,
                ct.byref(length),
                ct.byref(count),
                buffer,
            )
            if status == PDH_MORE_DATA:
                continue
            if status:
                return {}
            items = ct.cast(buffer, ct.POINTER(CounterItem))
            return {
                items[i].name: items[i].value.doubleValue
                for i in range(count.value)
                if items[i].name
                and items[i].value.status in (0, 1)
                and math.isfinite(items[i].value.doubleValue)
            }
        return {}

    def sample(self) -> tuple[tuple[DiskSample, ...], float | None]:
        self._check(self.dll.PdhCollectQueryData(self.query))
        disks = disk_samples(
            {key: self._array(handle) for key, handle in self.handles.items() if key != "pages"}
        )
        pages = None
        if "pages" in self.handles:
            value = CounterValue()
            status = self.dll.PdhGetFormattedCounterValue(
                self.handles["pages"],
                FORMAT,
                None,
                ct.byref(value),
            )
            if status == 0 and value.status in (0, 1) and math.isfinite(value.doubleValue):
                pages = max(0, value.doubleValue)
        return disks, pages

    def close(self) -> None:
        if self.query:
            self.dll.PdhCloseQuery(self.query)
            self.query = HANDLE()
