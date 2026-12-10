"""Intel DTS and AMD Zen temperatures through vendor-signed PawnIO modules."""

from __future__ import annotations

import ctypes as ct
import re
import struct
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass

from ..models import SensorReading
from .pawnio import PawnModule


@dataclass(frozen=True)
class CpuIdentity:
    name: str
    vendor: str
    family: int


@dataclass(frozen=True)
class Core:
    group: int
    mask: int
    package: int


class GroupAffinity(ct.Structure):
    _fields_ = [("Mask", ct.c_size_t), ("Group", ct.c_uint16), ("Reserved", ct.c_uint16 * 3)]


def cpu_identity():
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        name = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        vendor = winreg.QueryValueEx(key, "VendorIdentifier")[0]
        identifier = winreg.QueryValueEx(key, "Identifier")[0]
    family = re.search(r"Family\s+(\d+)", identifier)
    return CpuIdentity(name, vendor, int(family[1]) if family else -1)


def parse_topology(data: bytes) -> tuple[Core, ...]:
    cores, packages = [], []
    offset = 0
    affinity_size = ct.sizeof(GroupAffinity)
    while offset < len(data):
        if offset + 8 > len(data):
            raise ValueError("CPU topology is incomplete.")
        kind, length = struct.unpack_from("<II", data, offset)
        if length < 8 or offset + length > len(data):
            raise ValueError("CPU topology has invalid bounds.")
        if kind in {0, 3}:
            if length < 32:
                raise ValueError("CPU affinity information is incomplete.")
            count = struct.unpack_from("<H", data, offset + 30)[0]
            if not count or count > 128 or 32 + count * affinity_size > length:
                raise ValueError("CPU affinity group bounds are invalid.")
            masks = []
            for i in range(count):
                item = offset + 32 + i * affinity_size
                affinity = GroupAffinity.from_buffer_copy(data[item : item + affinity_size])
                if affinity.Mask:
                    masks.append((affinity.Group, affinity.Mask))
            (cores if kind == 0 else packages).append(masks)
        offset += length
    result = []
    for masks in cores:
        if not masks:
            continue
        group, bits = masks[0]
        mask = bits & -bits  # One hardware thread per physical core.
        package = next((i for i, p in enumerate(packages) if any(g == group and m & mask for g, m in p)), 0)
        result.append(Core(group, mask, package))
    if not result:
        raise ValueError("Windows did not return physical-core topology.")
    return tuple(sorted(result, key=lambda core: (core.package, core.group, core.mask)))


def topology(api):
    function = api.GetLogicalProcessorInformationEx
    function.argtypes = [ct.c_int32, ct.c_void_p, ct.POINTER(ct.c_uint32)]
    function.restype = ct.c_int32
    size = ct.c_uint32()
    function(0xFFFF, None, ct.byref(size))
    if not 8 <= size.value <= 4 * 1024 * 1024:
        raise OSError("Windows did not provide CPU topology.")
    data = ct.create_string_buffer(size.value)
    if not function(0xFFFF, data, ct.byref(size)):
        raise ct.WinError(ct.get_last_error())
    return parse_topology(data.raw[: size.value])


@contextmanager
def on_core(api, core):
    function = api.SetThreadGroupAffinity
    function.argtypes = [ct.c_void_p, ct.POINTER(GroupAffinity), ct.POINTER(GroupAffinity)]
    function.restype = ct.c_int32
    target, previous = GroupAffinity(), GroupAffinity()
    target.Mask, target.Group = core.mask, core.group
    if not function(ct.c_void_p(-2), ct.byref(target), ct.byref(previous)):
        raise ct.WinError(ct.get_last_error())
    try:
        yield
    finally:
        if not function(ct.c_void_p(-2), ct.byref(previous), None):
            raise ct.WinError(ct.get_last_error())


def intel_temperature(target: int, status: int):
    limit = (target >> 16) & 255
    if not status & (1 << 31) or not 50 <= limit <= 125:
        return None
    value = limit - ((status >> 16) & 127)
    return (float(value), float(limit)) if -50 <= value <= limit else None


def amd_temperature(raw: int, name: str):
    if raw in {0, 0xFFFFFFFF}:
        return None
    value = (raw >> 21) * 0.125 - (49 if raw & (1 << 19) else 0)
    offset = 0
    if re.search(r"\b(1600X|1700X|1800X)\b", name, re.I):
        offset = 20
    elif re.search(r"Threadripper\s+(19|29)", name, re.I):
        offset = 27
    elif re.search(r"\b2700X\b", name, re.I):
        offset = 10
    value -= offset
    return value if -50 <= value <= 150 else None


class CpuSensors:
    def __init__(self):
        self._lock = threading.Lock()
        self._module = None
        self._identity = None
        self._cores = ()
        self._energy = {}

    def _open(self):
        identity = cpu_identity()
        if identity.vendor == "GenuineIntel" and identity.family == 6:
            module_name = "IntelMSR.bin"
        elif identity.vendor == "AuthenticAMD" and 0x17 <= identity.family <= 0x1A:
            module_name = "AMDFamily17.bin"
        else:
            raise OSError("This processor family is not supported by the direct temperature reader.")
        module = PawnModule(module_name)
        try:
            cores = topology(module.api)
        except Exception:
            module.close()
            raise
        self._module, self._identity, self._cores = module, identity, cores

    def _power(self, package, now, unit_register, energy_register):
        try:
            unit = 2 ** -((self._module.read_msr(unit_register) >> 8) & 31)
            energy = self._module.read_msr(energy_register) & 0xFFFFFFFF
        except OSError:
            return None
        previous = self._energy.get(package)
        self._energy[package] = now, energy, unit
        if previous is None or unit != previous[2] or not 0.1 <= now - previous[0] <= 10:
            return None
        watts = ((energy - previous[1]) & 0xFFFFFFFF) * unit / (now - previous[0])
        return watts if 0 <= watts <= 2000 else None

    def read(self):
        with self._lock:
            if self._module is None:
                self._open()
            readings, notes, packages = [], [], set()
            intel = self._identity.vendor == "GenuineIntel"
            now = time.monotonic()
            for index, core in enumerate(self._cores):
                prefix = f"pawnio/cpu/{core.package}"
                source = "PawnIO / Intel DTS" if intel else "PawnIO / AMD Zen"
                try:
                    with on_core(self._module.api, core):
                        if intel:
                            target = self._module.read_msr(0x1A2)
                            value = intel_temperature(target, self._module.read_msr(0x19C))
                            if value:
                                readings.append(
                                    SensorReading(
                                        f"{prefix}/core/{index}/temperature",
                                        self._identity.name,
                                        f"Core {index + 1}",
                                        "temperature",
                                        value[0],
                                        "°C",
                                        source,
                                        value[1],
                                        "Cpu",
                                    )
                                )
                        if core.package not in packages:
                            packages.add(core.package)
                            if intel:
                                value = intel_temperature(target, self._module.read_msr(0x1B1))
                                temperature = value[0] if value else None
                                limit = value[1] if value else None
                            elif core.package == 0:
                                temperature = amd_temperature(
                                    self._module.read_smn(0x59800), self._identity.name
                                )
                                limit = None
                            else:
                                temperature, limit = None, None
                            if temperature is not None:
                                readings.append(
                                    SensorReading(
                                        f"{prefix}/package/temperature",
                                        self._identity.name,
                                        f"Package {core.package + 1}" if intel else "CPU die (Tdie)",
                                        "temperature",
                                        temperature,
                                        "°C",
                                        source,
                                        limit,
                                        "Cpu",
                                    )
                                )
                            watts = self._power(
                                core.package,
                                now,
                                0x606 if intel else 0xC0010299,
                                0x611 if intel else 0xC001029B,
                            )
                            if watts is not None:
                                readings.append(
                                    SensorReading(
                                        f"{prefix}/power",
                                        self._identity.name,
                                        f"Package {core.package + 1} power",
                                        "power",
                                        watts,
                                        "W",
                                        source,
                                        group="Cpu",
                                    )
                                )
                except (OSError, ValueError) as error:
                    notes.append(f"CPU core {index + 1}: {error}")
            if not any(s.kind == "temperature" for s in readings):
                notes.append("The processor did not expose a valid digital temperature reading.")
            if not intel and len(packages) > 1:
                notes.append("Direct AMD die temperature currently covers the first CPU package only.")
            return tuple(readings), tuple(dict.fromkeys(notes))

    def close(self):
        with self._lock:
            if self._module is not None:
                self._module.close()
                self._module = None
