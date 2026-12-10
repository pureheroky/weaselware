"""Vendor-independent GPU telemetry exposed by Windows WDDM display drivers."""

from __future__ import annotations

import ctypes as ct
import sys

from ..models import SensorReading


class Luid(ct.Structure):
    _fields_ = [("low", ct.c_uint32), ("high", ct.c_int32)]


class Adapter(ct.Structure):
    _fields_ = [
        ("handle", ct.c_uint32),
        ("luid", Luid),
        ("sources", ct.c_uint32),
        ("precise_regions", ct.c_int32),
    ]


class EnumAdapters(ct.Structure):
    _fields_ = [("count", ct.c_uint32), ("adapters", ct.POINTER(Adapter))]


class QueryAdapter(ct.Structure):
    _fields_ = [("handle", ct.c_uint32), ("kind", ct.c_int32), ("data", ct.c_void_p), ("size", ct.c_uint32)]


class CloseAdapter(ct.Structure):
    _fields_ = [("handle", ct.c_uint32)]


class AdapterName(ct.Structure):
    # WCHAR is always 16 bits in this ABI, including when tests run on Linux.
    _fields_ = [
        ("name", ct.c_uint16 * 260),
        ("bios", ct.c_uint16 * 260),
        ("dac", ct.c_uint16 * 260),
        ("chip", ct.c_uint16 * 260),
    ]


class PerfData(ct.Structure):
    _fields_ = [
        ("physical", ct.c_uint32),
        ("memory_hz", ct.c_uint64),
        ("maximum_memory_hz", ct.c_uint64),
        ("overclocked_memory_hz", ct.c_uint64),
        ("memory_bytes", ct.c_uint64),
        ("pcie_bytes", ct.c_uint64),
        ("fan_rpm", ct.c_uint32),
        ("power_tenths_percent", ct.c_uint32),
        ("temperature_tenths", ct.c_uint32),
        ("power_override", ct.c_uint8),
    ]


class PerfCaps(ct.Structure):
    _fields_ = [
        ("physical", ct.c_uint32),
        ("maximum_memory_bandwidth", ct.c_uint64),
        ("maximum_pcie_bandwidth", ct.c_uint64),
        ("maximum_fan_rpm", ct.c_uint32),
        ("temperature_max", ct.c_uint32),
        ("temperature_warning", ct.c_uint32),
    ]


def perf_readings(data: PerfData, caps: PerfCaps | None, key: str, device: str):
    readings = []
    source = "Windows WDDM / display driver"

    def add(suffix, title, kind, value, unit):
        readings.append(
            SensorReading(f"{key}/{suffix}", device, title, kind, value, unit, source, group="Gpu")
        )

    # A zero-filled successful response is common on unsupported drivers. Do not
    # turn it into a fictitious 0 °C / 0 RPM / 0% sensor set.
    active = bool(data.temperature_tenths or data.memory_hz or data.fan_rpm)
    if 0 < data.temperature_tenths <= 2500:
        add("temperature", "GPU temperature", "temperature", data.temperature_tenths / 10, "°C")
    if 0 < data.memory_hz < 100_000_000_000:
        add("memory-clock", "Memory clock (reported)", "clock", data.memory_hz / 1_000_000, "MHz")
    if 0 < data.fan_rpm <= 100_000 or active and caps and caps.maximum_fan_rpm and data.fan_rpm == 0:
        add("fan", "Main fan", "fan", float(data.fan_rpm), "RPM")
    if active and 0 < data.power_tenths_percent <= 10_000:
        add("power-percent", "Power draw (driver percent)", "load", data.power_tenths_percent / 10, "%")
    return tuple(readings)


class GpuSensors:
    def __init__(self):
        self._api = None

    def _open(self):
        if sys.platform != "win32":
            raise OSError("WDDM GPU sensors require Windows.")
        api = ct.WinDLL("gdi32", use_last_error=True)
        for name, argument in (
            ("D3DKMTEnumAdapters2", EnumAdapters),
            ("D3DKMTQueryAdapterInfo", QueryAdapter),
            ("D3DKMTCloseAdapter", CloseAdapter),
        ):
            function = getattr(api, name)
            function.argtypes, function.restype = [ct.POINTER(argument)], ct.c_int32
        self._api = api

    def _query(self, adapter, kind, data):
        request = QueryAdapter(adapter.handle, kind, ct.addressof(data), ct.sizeof(data))
        return self._api.D3DKMTQueryAdapterInfo(ct.byref(request)) == 0

    def read(self):
        if self._api is None:
            self._open()
        request = EnumAdapters()
        status = self._api.D3DKMTEnumAdapters2(ct.byref(request))
        if status != 0:
            raise OSError(f"Windows could not enumerate GPU adapters (NTSTATUS 0x{status & 0xFFFFFFFF:08X}).")
        if not request.count:
            return ()
        if request.count > 256:
            raise ValueError("Windows returned an invalid GPU adapter count.")
        capacity = request.count
        adapters = (Adapter * capacity)()
        request.adapters = adapters
        status = self._api.D3DKMTEnumAdapters2(ct.byref(request))
        result = []
        try:
            if status != 0:
                raise OSError(
                    f"Windows GPU enumeration changed or failed (NTSTATUS 0x{status & 0xFFFFFFFF:08X})."
                )
            if request.count > capacity:
                raise ValueError("Windows GPU adapter bounds changed unexpectedly.")
            for adapter in adapters[: request.count]:
                name = AdapterName()
                if self._query(adapter, 8, name):
                    device = bytes(name.name).decode("utf-16-le", errors="replace").split("\0", 1)[0]
                    device = device.strip() or "Display adapter"
                else:
                    device = "Display adapter"
                data, caps = PerfData(), PerfCaps()
                if not self._query(adapter, 62, data):
                    continue
                if not self._query(adapter, 63, caps):
                    caps = None
                luid = f"{adapter.luid.high & 0xFFFFFFFF:08x}-{adapter.luid.low:08x}"
                result.extend(perf_readings(data, caps, f"wddm/{luid}/0", device))
            return tuple(result)
        finally:
            for adapter in adapters:
                if adapter.handle:
                    self._api.D3DKMTCloseAdapter(ct.byref(CloseAdapter(adapter.handle)))

    def close(self):
        pass  # Enumeration handles are closed after each sample, including failures.
