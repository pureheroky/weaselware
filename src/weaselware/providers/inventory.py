"""Read-only, bounded background Windows inventory and event-log queries."""

from __future__ import annotations

import platform
import sys
import threading
import time
from datetime import datetime

import psutil

from ..formatting import size
from ..initialization import report_check
from ..models import InfoSection, SystemEvent, SystemInfo
from .windows_query import WindowsQuery

INVENTORY_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$notes = @()
function Read-Cim($name, $properties, $filter) {
    try {
        $options = @{ClassName=$name; ErrorAction='Stop'}
        if ($filter) { $options.Filter=$filter }
        @(Get-CimInstance @options | Select-Object -Property $properties)
    } catch { $script:notes += "$name could not be read: $($_.Exception.Message)"; @() }
}
$result = @{
    os = @(Read-Cim 'Win32_OperatingSystem' @('Caption','Version','BuildNumber','OSArchitecture') '')
    computer = @(Read-Cim 'Win32_ComputerSystem' @('Manufacturer','Model','TotalPhysicalMemory') '')
    cpu = @(Read-Cim 'Win32_Processor' @('Name','NumberOfCores','NumberOfLogicalProcessors','MaxClockSpeed','SocketDesignation') '')
    board = @(Read-Cim 'Win32_BaseBoard' @('Manufacturer','Product','Version') '')
    bios = @(Read-Cim 'Win32_BIOS' @('Manufacturer','SMBIOSBIOSVersion') '')
    memory = @(Read-Cim 'Win32_PhysicalMemory' @('DeviceLocator','Capacity','ConfiguredClockSpeed','Manufacturer','PartNumber') '')
    graphics = @(Read-Cim 'Win32_VideoController' @('Name','DriverVersion') '')
    disks = @(Read-Cim 'Win32_DiskDrive' @('Index','Model','Size','InterfaceType','FirmwareRevision') '')
    network = @(Read-Cim 'Win32_NetworkAdapterConfiguration' @('Description','IPAddress','DHCPEnabled') 'IPEnabled=True')
}
$result.notes = @($notes)
ConvertTo-Json -InputObject $result -Depth 6 -Compress
"""

EVENTS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$rows = @()
$notes = @()
$failedLogs = @()
foreach ($log in @('System','Application')) {
    try {
        $entries = @(Get-WinEvent -FilterHashtable @{LogName=$log; Level=1,2,3; StartTime=(Get-Date).AddHours(-24)} -MaxEvents 40 -ErrorAction Stop)
        foreach ($entry in $entries) {
            $message = ''
            try { $message = [string]$entry.Message } catch {}
            if ($message.Length -gt 6000) { $message = $message.Substring(0,6000) }
            $rows += @{record_id=$entry.RecordId; time=$entry.TimeCreated.ToUniversalTime().ToString('o');
                log=$log; provider=$entry.ProviderName; id=$entry.Id; level=$entry.Level; message=$message}
        }
    } catch {
        if ($_.FullyQualifiedErrorId -notlike 'NoMatchingEventsFound*') {
            $failedLogs += $log
            $notes += "$log log could not be read: $($_.Exception.Message)"
        }
    }
}
ConvertTo-Json -InputObject @{events=@($rows); notes=@($notes); failed_logs=@($failedLogs)} -Depth 5 -Compress
"""


def clean(value) -> str:
    text = str(value).strip() if value is not None else ""
    if text.casefold() in {
        "",
        "0",
        "none",
        "unknown",
        "default string",
        "to be filled by o.e.m.",
        "system product name",
    }:
        return "—"
    return text


def rows(payload, name):
    value = payload.get(name)
    return [row for row in (value if isinstance(value, list) else [value]) if isinstance(row, dict)]


def capacity(value) -> str:
    try:
        return size(int(value)) if int(value) > 0 else "—"
    except (ValueError, TypeError):
        return "—"


def basic_info() -> SystemInfo:
    return SystemInfo(
        time.time(),
        "Operating system / psutil",
        (
            InfoSection(
                "os",
                "Operating system",
                (
                    ("System", platform.system()),
                    ("Version", platform.version()),
                    ("Architecture", platform.machine()),
                    ("Computer", platform.node()),
                ),
            ),
            InfoSection(
                "cpu",
                "Processor",
                (
                    ("Model", clean(platform.processor())),
                    ("Physical cores", clean(psutil.cpu_count(logical=False))),
                    ("Logical processors", clean(psutil.cpu_count())),
                ),
            ),
            InfoSection("memory", "Memory", (("Usable RAM", size(psutil.virtual_memory().total)),)),
        ),
        (
            "Detailed Windows inventory is loading."
            if sys.platform == "win32"
            else "Detailed hardware inventory and Windows event logs require Windows.",
        ),
    )


def parse_inventory(payload: dict, fallback: SystemInfo, checked_at: float) -> SystemInfo:
    if not isinstance(payload, dict):
        raise ValueError("Windows inventory returned an unexpected response.")
    sections = []
    systems = rows(payload, "os")
    computers = rows(payload, "computer")
    os_rows = list(fallback.sections[0].values)
    if systems:
        o = systems[0]
        os_rows = [
            ("System", clean(o.get("Caption"))),
            ("Version", clean(o.get("Version"))),
            ("Build", clean(o.get("BuildNumber"))),
            ("Architecture", clean(o.get("OSArchitecture"))),
            ("Computer", platform.node()),
        ]
    if computers:
        c = computers[0]
        os_rows = [(name, value) for name, value in os_rows if name not in {"Manufacturer", "Model"}]
        os_rows += [("Manufacturer", clean(c.get("Manufacturer"))), ("Model", clean(c.get("Model")))]
    sections.append(InfoSection("os", "Operating system", tuple(os_rows)))
    specs = (
        (
            "cpu",
            "Processor",
            (
                ("Name", "Model"),
                ("NumberOfCores", "Physical cores"),
                ("NumberOfLogicalProcessors", "Logical processors"),
                ("SocketDesignation", "Socket"),
            ),
        ),
        (
            "board",
            "Motherboard",
            (("Manufacturer", "Manufacturer"), ("Product", "Model"), ("Version", "Revision")),
        ),
        ("bios", "BIOS / UEFI firmware", (("Manufacturer", "Vendor"), ("SMBIOSBIOSVersion", "Version"))),
        ("graphics", "Graphics", (("Name", "Adapter"), ("DriverVersion", "Driver"))),
    )
    for key, title, properties in specs:
        values = []
        for i, record in enumerate(rows(payload, key)):
            prefix = f"{i + 1} · " if len(rows(payload, key)) > 1 else ""
            values += [(prefix + label, clean(record.get(prop))) for prop, label in properties]
        sections.append(InfoSection(key, title, tuple(values) or (("Details", "Not reported by Windows"),)))
    memory_section = next(section for section in fallback.sections if section.key == "memory")
    values = [("Usable RAM", dict(memory_section.values)["Usable RAM"])]
    if computers:
        values.append(("System RAM (reported)", capacity(computers[0].get("TotalPhysicalMemory"))))
    for i, record in enumerate(rows(payload, "memory")):
        slot = clean(record.get("DeviceLocator"))
        if slot == "—":
            slot = f"Module {i + 1}"
        values.append(
            (
                slot,
                " · ".join(
                    (
                        capacity(record.get("Capacity")),
                        clean(record.get("Manufacturer")),
                        clean(record.get("PartNumber")),
                    )
                ),
            )
        )
        speed = clean(record.get("ConfiguredClockSpeed"))
        values.append((f"{slot} · configured clock", f"{speed} MHz (reported)" if speed != "—" else "—"))
    sections.append(InfoSection("memory", "Memory", tuple(values)))
    values = []
    for record in rows(payload, "disks"):
        name = f"Disk {record.get('Index', '?')}"
        values.extend(
            (
                (name, clean(record.get("Model"))),
                (name + " · capacity", capacity(record.get("Size"))),
                (name + " · interface (reported)", clean(record.get("InterfaceType"))),
                (name + " · firmware", clean(record.get("FirmwareRevision"))),
            )
        )
    sections.append(
        InfoSection("storage", "Physical storage", tuple(values) or (("Details", "Not reported by Windows"),))
    )
    values = []
    for record in rows(payload, "network"):
        addresses = record.get("IPAddress") or []
        if isinstance(addresses, str):
            addresses = [addresses]
        values.append((clean(record.get("Description")), ", ".join(map(str, addresses)) or "—"))
    sections.append(
        InfoSection(
            "network",
            "Network addresses",
            tuple(values) or (("Adapters", "No IP-enabled adapters reported"),),
        )
    )
    notes = tuple(str(note) for note in payload.get("notes", []) if note)
    return SystemInfo(checked_at, "Windows CIM / psutil", tuple(sections), notes)


def parse_events(payload: dict) -> tuple[SystemEvent, ...]:
    if not isinstance(payload, dict):
        raise ValueError("Windows event logs returned an unexpected response.")
    events = {}
    for record in rows(payload, "events"):
        try:
            if not isinstance(record.get("time"), str):
                continue
            event = SystemEvent(
                int(record["record_id"]),
                datetime.fromisoformat(record["time"].replace("Z", "+00:00")).timestamp(),
                str(record["log"]),
                str(record["provider"]),
                int(record["id"]),
                {1: "critical", 2: "error", 3: "warning"}.get(int(record["level"]), "warning"),
                str(record.get("message") or "")[:6000],
            )
            events[event.identity] = event
        except (ValueError, TypeError, KeyError):
            continue
    return tuple(sorted(events.values(), key=lambda event: event.timestamp, reverse=True)[:40])


class SystemDetails:
    """Slow tasks run outside the sampling loop, and never on the GUI process."""

    def __init__(self, *, start: bool = True, on_startup=None) -> None:
        self._on_startup = on_startup
        self._lock = threading.Lock()
        self._queries = WindowsQuery()
        self._stop = threading.Event()
        self._info = basic_info()
        self._info_error = ""
        self._events = ()
        self._checked = None
        self._events_error = (
            "" if sys.platform == "win32" else "Windows event logs are unavailable on this operating system."
        )
        self._thread = None
        self._inventory_attempted = sys.platform != "win32"
        self._events_attempted = sys.platform != "win32"
        if sys.platform != "win32":
            report_check(on_startup, "inventory")
            report_check(on_startup, "events", error=self._events_error, available=False)
        if start and sys.platform == "win32":
            self._thread = threading.Thread(target=self._run, name="Weaselware-system-details", daemon=True)
            self._thread.start()

    def snapshot(self):
        with self._lock:
            return self._info, self._info_error, self._events, self._checked, self._events_error

    def _query(self, script):
        return self._queries.run(script)

    def pending(self):
        with self._lock:
            return tuple(
                key
                for key, done in (
                    ("inventory", self._inventory_attempted),
                    ("events", self._events_attempted),
                )
                if not done
            )

    def _run(self):
        next_inventory = 0
        while not self._stop.is_set():
            if time.monotonic() >= next_inventory:
                if not self._inventory_attempted:
                    report_check(self._on_startup, "inventory", loading=True)
                try:
                    payload = self._query(INVENTORY_SCRIPT)
                    info = parse_inventory(payload, self._info, time.time())
                    with self._lock:
                        self._info, self._info_error = info, ""
                except (OSError, ValueError) as error:
                    with self._lock:
                        self._info_error = str(error)
                with self._lock:
                    first_inventory = not self._inventory_attempted
                    self._inventory_attempted = True
                if first_inventory:
                    report_check(
                        self._on_startup,
                        "inventory",
                        error=self._info_error,
                        available=self._info is not None,
                    )
                next_inventory = time.monotonic() + 300
            if self._stop.is_set():
                break
            if not self._events_attempted:
                report_check(self._on_startup, "events", loading=True)
            try:
                payload = self._query(EVENTS_SCRIPT)
                events = parse_events(payload)
                with self._lock:
                    failed = set(payload.get("failed_logs", []))
                    if failed:
                        retained = tuple(event for event in self._events if event.log in failed)
                        events = tuple(
                            sorted(events + retained, key=lambda event: event.timestamp, reverse=True)[:40]
                        )
                    self._events = events
                    self._checked = time.time()
                    self._events_error = " ".join(map(str, payload.get("notes", [])))
            except (OSError, ValueError) as error:
                with self._lock:
                    self._events_error = str(error)
            with self._lock:
                first_events = not self._events_attempted
                self._events_attempted = True
            if first_events:
                report_check(
                    self._on_startup,
                    "events",
                    error=self._events_error,
                    available=bool(self._events) or not self._events_error,
                )
            self._stop.wait(60)

    def close(self):
        self._stop.set()
        self._queries.close()
        if self._thread is not None:
            self._thread.join(0.5)
