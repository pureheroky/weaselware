"""Deterministic, explicitly labelled demonstration data for UI previews."""

from __future__ import annotations

import math
import time

from ..models import (
    BatteryState,
    DiskSample,
    DriveHealth,
    InfoSection,
    NetworkSample,
    ProcessSample,
    SensorReading,
    SmartAttribute,
    Snapshot,
    SystemEvent,
    SystemInfo,
    VolumeSample,
)

GiB = 1024**3
MiB = 1024**2


class DemoCollector:
    def __init__(self) -> None:
        self.started = time.monotonic()
        self.wall = time.time()
        self.info = SystemInfo(
            self.wall,
            "Demo inventory",
            (
                InfoSection(
                    "os",
                    "Operating system",
                    (
                        ("System", "Windows 11 Pro"),
                        ("Build", "26100 · example"),
                        ("Architecture", "64-bit"),
                        ("Computer", "WEASEL-DEMO"),
                    ),
                ),
                InfoSection(
                    "cpu",
                    "Processor",
                    (("Model", "AMD Ryzen 7 7700X"), ("Physical cores", "8"), ("Logical processors", "16")),
                ),
                InfoSection(
                    "memory",
                    "Memory",
                    (
                        ("Usable RAM", "32.0 GiB"),
                        ("DIMM A2", "16.0 GiB · Example DDR5 module"),
                        ("DIMM B2", "16.0 GiB · Example DDR5 module"),
                        ("Configured clock", "6000 MHz (reported)"),
                    ),
                ),
                InfoSection(
                    "graphics",
                    "Graphics",
                    (("Adapter", "AMD Radeon RX 7800 XT"), ("Driver", "Example driver version")),
                ),
                InfoSection(
                    "board",
                    "Motherboard",
                    (("Manufacturer", "Example manufacturer"), ("Model", "B650 motherboard")),
                ),
                InfoSection("bios", "BIOS / UEFI firmware", (("Version", "Example firmware version"),)),
                InfoSection(
                    "storage",
                    "Physical storage",
                    (("Disk 0", "Example NVMe SSD · 512 GiB"), ("Disk 1", "Example SATA SSD · 1 TiB")),
                ),
                InfoSection("network", "Network addresses", (("Ethernet", "192.0.2.10 (example)"),)),
            ),
            ("Synthetic inventory for interface previews.",),
        )
        self.events = (
            SystemEvent(
                10,
                self.wall - 240,
                "System",
                "disk",
                153,
                "warning",
                "Demo event: an I/O operation was retried. This is illustrative data.",
            ),
            SystemEvent(
                11,
                self.wall - 1200,
                "Application",
                "Application Error",
                1000,
                "error",
                "Demo event: example.exe stopped working. This is illustrative data.",
            ),
            SystemEvent(
                12,
                self.wall - 3600,
                "System",
                "Microsoft-Windows-Kernel-Power",
                41,
                "critical",
                "Demo event: the computer restarted without a clean shutdown. This is illustrative data.",
            ),
        )

    def sample(self, offset: float | None = None) -> Snapshot:
        t = time.monotonic() - self.started if offset is None else offset
        cpu = 28 + 9 * math.sin(t / 13) + 6 * math.sin(t / 3.1)
        active = min(100, 92 + 7 * math.sin(t / 9) + 2 * math.sin(t))
        read = (2.6 + math.sin(t / 7)) * MiB
        write = (0.8 + 0.6 * math.sin(t / 5)) * MiB
        names = [
            "MsMpEng.exe",
            "chrome.exe",
            "Code.exe",
            "SearchIndexer.exe",
            "System",
            "dwm.exe",
            "explorer.exe",
            "svchost.exe",
            "Discord.exe",
            "Weaselware.exe",
        ]
        processes = tuple(
            ProcessSample(
                1400 + i * 347,
                self.wall - 7200 - i,
                name,
                max(0, (12 - i) * (0.7 + 0.3 * math.sin(t / 6 + i))),
                int((680 if i == 1 else 185 / (i + 1)) * MiB),
                max(0, read / (i + 1) ** 2),
                max(0, write / (i + 1) ** 1.5),
                12 + i * 7,
                "DESKTOP\\Alex",
                f"C:\\Program Files\\{name.removesuffix('.exe')}\\{name}",
                name,
                "running",
            )
            for i, name in enumerate(names)
        )
        used = int((11.2 + 0.2 * math.sin(t / 60)) * GiB)
        return Snapshot(
            self.wall + t,
            self.started + t,
            cpu,
            tuple(min(100, max(0, cpu + 18 * math.sin(t / 5 + i))) for i in range(16)),
            4250,
            32 * GiB,
            used,
            32 * GiB - used,
            used / (32 * GiB) * 100,
            8 * GiB,
            int(0.7 * GiB),
            12,
            (
                DiskSample(
                    "0 C:",
                    "Disk 0 · C:",
                    active,
                    read,
                    write,
                    38 + 9 * math.sin(t / 4),
                    3.4 + math.sin(t / 5),
                    108 + 20 * math.sin(t / 9),
                    "Demo",
                ),
                DiskSample(
                    "1 D:", "Disk 1 · D:", 8 + 3 * math.sin(t / 6), 0.4 * MiB, 0.1 * MiB, 0.8, 0.1, 24, "Demo"
                ),
            ),
            processes,
            (NetworkSample("Ethernet", (1.2 + 0.6 * math.sin(t / 8)) * MiB, 0.08 * MiB),),
            (
                VolumeSample("C:\\", 512 * GiB, 328 * GiB, 184 * GiB),
                VolumeSample("D:\\", 1024 * GiB, 286 * GiB, 738 * GiB),
            ),
            185820 + t,
            0,
            (),
            True,
            system_info=self.info,
            system_events=self.events,
            system_events_checked=self.wall,
            sensors=(
                SensorReading(
                    "/amdcpu/0/temperature/0",
                    "AMD Ryzen 7 7700X",
                    "CPU package",
                    "temperature",
                    62 + 4 * math.sin(t / 12),
                    "°C",
                    "Demo sensors",
                    95,
                    "Cpu",
                ),
                SensorReading(
                    "/gpu/0/temperature/0",
                    "AMD Radeon RX 7800 XT",
                    "GPU core",
                    "temperature",
                    54 + 3 * math.sin(t / 15),
                    "°C",
                    "Demo sensors",
                    None,
                    "GpuAmd",
                ),
                SensorReading(
                    "/gpu/0/temperature/1",
                    "AMD Radeon RX 7800 XT",
                    "GPU hotspot",
                    "temperature",
                    68 + 4 * math.sin(t / 15),
                    "°C",
                    "Demo sensors",
                    None,
                    "GpuAmd",
                ),
                SensorReading(
                    "/board/fan/0",
                    "Motherboard",
                    "CPU fan",
                    "fan",
                    1050 + 80 * math.sin(t / 10),
                    "RPM",
                    "Demo sensors",
                ),
                SensorReading(
                    "/gpu/0/power/0",
                    "AMD Radeon RX 7800 XT",
                    "GPU package power",
                    "power",
                    72 + 5 * math.sin(t / 13),
                    "W",
                    "Demo sensors",
                ),
                SensorReading(
                    "/cpu/0/clock/0", "AMD Ryzen 7 7700X", "Core clock", "clock", 4250, "MHz", "Demo sensors"
                ),
                SensorReading(
                    "/cpu/0/voltage/0", "AMD Ryzen 7 7700X", "CPU core", "voltage", 1.18, "V", "Demo sensors"
                ),
            ),
            sensors_checked=self.wall + t,
            drive_health=(
                DriveHealth(
                    "physical:0",
                    "Disk 0 · Example NVMe SSD",
                    "Demo NVMe SMART",
                    self.wall + t,
                    True,
                    42,
                    0,
                    7,
                    100,
                    2531,
                    0,
                    4,
                    9 * 1024**4,
                    13 * 1024**4,
                    details=(("Critical warning flags", "0x00"), ("Spare threshold", "10%")),
                ),
                DriveHealth(
                    "physical:1",
                    "Disk 1 · Example SATA SSD",
                    "Demo ATA SMART",
                    self.wall + t,
                    True,
                    34,
                    attributes=(
                        SmartAttribute(5, "Reallocated units", 100, 100, 10, 0),
                        SmartAttribute(9, "Power-on time (vendor raw)", 98, 98, 0, 4530),
                        SmartAttribute(197, "Pending units", 100, 100, 0, 0),
                    ),
                ),
            ),
            drive_health_checked=self.wall + t,
            battery=BatteryState(83, True),
        )

    def close(self) -> None:
        pass
