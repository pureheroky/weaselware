"""Background hardware sensors and storage health, isolated from live OS sampling."""

from __future__ import annotations

import json
import math
import queue
import subprocess
import sys
import threading
import time
from dataclasses import replace

import psutil

from ..initialization import report_check
from ..models import SensorReading
from .board_sensors import BoardSensors
from .cpu_sensors import CpuSensors
from .gpu_sensors import GpuSensors
from .hardware_runtime import helper_path
from .inventory import rows
from .nvidia import NvidiaSensors
from .smart import STORAGE_SCRIPT, assemble_drives
from .storage_discovery import discover_storage
from .windows_query import WindowsQuery
from .windows_security import PolicyBlockedError, is_policy_block

SENSORS_SCRIPT = r"""
$ErrorActionPreference='Stop'
$readings=@()
$notes=@()
foreach ($space in @('root/LibreHardwareMonitor','root/OpenHardwareMonitor')) {
    try {
        $devices=@{}
        @(Get-CimInstance -Namespace $space -ClassName Hardware -ErrorAction Stop) | ForEach-Object {$devices[$_.Identifier]=$_.Name}
        foreach ($sensor in @(Get-CimInstance -Namespace $space -ClassName Sensor -ErrorAction Stop)) {
            $units=@{Temperature='°C';Fan='RPM';Power='W';Voltage='V';Load='%';Clock='MHz';Data='GiB';SmallData='MiB'}
            if ($units.ContainsKey([string]$sensor.SensorType)) {
                $device=$devices[$sensor.Parent]
                if (-not $device) {$device=[string]$sensor.Parent}
                $readings += @{key="$space/$($sensor.Identifier)";device=$device;name=$sensor.Name;
                    kind=([string]$sensor.SensorType).ToLowerInvariant();value=$sensor.Value;
                    unit=$units[[string]$sensor.SensorType];source=$space}
            }
        }
        break
    } catch { }
}
try {
    foreach ($zone in @(Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction Stop)) {
        $value=$null; $critical=$null
        if ($zone.CurrentTemperature -gt 0) {$value=$zone.CurrentTemperature/10.0-273.15}
        if ($zone.CriticalTripPoint -gt 0) {$critical=$zone.CriticalTripPoint/10.0-273.15}
        $readings += @{key="acpi/$($zone.InstanceName)";device='ACPI thermal zone';
            name=$zone.InstanceName;kind='temperature';value=$value;critical=$critical;unit='°C';
            source='Windows ACPI (not a CPU package sensor)'}
    }
} catch { }
if ($readings.Count -eq 0) {$notes += 'Windows did not expose any compatibility sensor readings.'}
ConvertTo-Json -InputObject @{sensors=@($readings);notes=@($notes)} -Depth 5 -Compress
"""


def parse_sensors(payload) -> tuple[SensorReading, ...]:
    if not isinstance(payload, dict):
        raise ValueError("Sensor reader returned an invalid response.")
    result = {}
    for row in rows(payload, "sensors")[:512]:
        kind = str(row.get("kind", "")).lower()
        if kind not in {"temperature", "fan", "power", "voltage", "load", "clock", "data", "smalldata"}:
            continue
        name = str(row.get("name") or "")
        unit = str(row.get("unit") or "")
        if kind == "temperature" and any(
            token in name.casefold() for token in ("distance to", "thermal margin", "temperature margin")
        ):
            kind, unit = "temperaturedelta", "°C Δ"
        elif kind == "temperature" and name.casefold().strip() in {
            "tjmax",
            "tj max",
            "critical temperature",
            "temperature limit",
        }:
            kind, unit = "temperaturelimit", "°C limit"

        def finite(value):
            if value is None or isinstance(value, bool):
                return None
            try:
                value = float(value)
                return value if math.isfinite(value) else None
            except (ValueError, TypeError):
                return None

        value = finite(row.get("value"))
        if kind == "temperature" and value is not None and not -50 <= value <= 250:
            value = None
        if kind in {"fan", "clock", "load", "data", "smalldata"} and value is not None and value < 0:
            value = None
        key = str(row.get("key") or "")
        if not key:
            continue
        group = str(row.get("group") or "")
        if not group:
            for prefix, category in (("/intelcpu/", "Cpu"), ("/amdcpu/", "Cpu"), ("/gpu-", "Gpu")):
                if prefix in key.casefold():
                    group = category
                    break
        result[key] = SensorReading(
            key,
            str(row.get("device") or "Unknown device"),
            str(row.get("name") or key),
            kind,
            value,
            unit,
            str(row.get("source") or "Unknown source"),
            finite(row.get("critical")),
            group,
        )
    return tuple(result.values())


class HardwareTelemetry:
    def __init__(self, *, start=True, on_startup=None):
        self._on_startup = on_startup
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._helper_lock = threading.Lock()
        self._helper = None
        self._helper_error = ""
        self._helper_blocked = False
        self._compatibility_blocked = ""
        self._nvidia = NvidiaSensors()
        self._cpu = CpuSensors()
        self._board = BoardSensors()
        self._gpu = GpuSensors()
        self._frames = queue.Queue(maxsize=2)
        self._sensor_queries = WindowsQuery()
        self._storage_queries = WindowsQuery()
        self._sensors = ()
        self._sensor_checked = None
        self._sensor_error = "Hardware sensor reading is starting."
        self._drives = ()
        self._drive_checked = None
        self._sensors_attempted = False
        self._storage_attempted = sys.platform != "win32"
        self._storage_query_failure = None
        self._storage_diagnostics = ""
        self._drive_error = (
            "Storage health reading is starting."
            if sys.platform == "win32"
            else "Windows storage health requires Windows."
        )
        self._threads = []
        if sys.platform != "win32":
            report_check(on_startup, "storage", error=self._drive_error, available=False)
        if start:
            targets = [self._sensor_loop] + ([self._storage_loop] if sys.platform == "win32" else [])
            for target in targets:
                thread = threading.Thread(target=target, name="Weaselware-hardware", daemon=True)
                thread.start()
                self._threads.append(thread)

    def snapshot(self):
        with self._lock:
            return (
                self._sensors,
                self._sensor_checked,
                self._sensor_error,
                self._drives,
                self._drive_checked,
                self._drive_error,
            )

    def pending(self):
        with self._lock:
            return tuple(
                key
                for key, done in (("sensors", self._sensors_attempted), ("storage", self._storage_attempted))
                if not done
            )

    def storage_diagnostics(self):
        with self._lock:
            return self._storage_diagnostics

    def _read_helper(self):
        with self._helper_lock:
            if self._helper is None:
                self._frames = queue.Queue(maxsize=2)
                try:
                    self._helper = subprocess.Popen(
                        [str(helper_path())],
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        text=True,
                        encoding="utf-8",
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                except OSError as error:
                    if is_policy_block(error):
                        raise PolicyBlockedError(str(helper_path()), error.winerror) from error
                    raise
                process = self._helper
                frames = self._frames

                def drain():
                    try:
                        for line in process.stdout:
                            try:
                                frames.put_nowait(line)
                            except queue.Full:
                                pass
                    finally:
                        process.stdout.close()
                        try:
                            frames.put_nowait(None)
                        except queue.Full:
                            pass

                threading.Thread(target=drain, daemon=True, name="Weaselware-sensor-pipe").start()
            self._helper.stdin.write("sample\n")
            self._helper.stdin.flush()
        try:
            line = self._frames.get(timeout=10)
        except queue.Empty:
            raise OSError("Hardware sensor helper timed out.") from None
        if line is None:
            raise OSError(
                "Hardware sensor helper stopped. Check Windows security and hardware access permissions."
            )
        payload = json.loads(line)
        if not isinstance(payload, dict) or payload.get("protocol") != 1:
            raise ValueError("Unsupported sensor helper protocol.")
        return payload

    def _kill_helper(self):
        with self._helper_lock:
            process, self._helper = self._helper, None
            if process is not None:
                if process.poll() is None:
                    process.kill()
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    pass
                if process.stdin:
                    try:
                        process.stdin.close()
                    except OSError:
                        pass

    def _sensor_loop(self):
        report_check(self._on_startup, "sensors", loading=True)
        retry_after = 0
        while not self._stop.is_set():
            started = time.monotonic()
            interval = 2
            try:
                if sys.platform == "win32":
                    payload = None
                    if not helper_path().is_file() and not self._helper_blocked:
                        self._helper_error = ""
                    elif not self._helper_blocked and started >= retry_after:
                        try:
                            payload = self._read_helper()
                            self._helper_error = ""
                        except (OSError, ValueError) as error:
                            self._kill_helper()
                            if isinstance(error, OSError) and is_policy_block(error):
                                self._helper_blocked = True
                                self._helper_error = str(
                                    error
                                    if isinstance(error, PolicyBlockedError)
                                    else PolicyBlockedError(str(helper_path()), error.winerror)
                                )
                            else:
                                retry_after = started + 30
                                self._helper_error = str(error)
                    if payload is None:
                        readings, notes = self._compatibility_sensors()
                        interval = 2 if any(s.source.startswith("PawnIO") for s in readings) else 5
                    else:
                        readings = parse_sensors(payload)
                        notes = list(map(str, payload.get("notes", [])))
                    error = "\n".join(filter(None, [self._helper_error, *notes]))
                else:
                    readings = []
                    for group, entries in (
                        psutil.sensors_temperatures() if hasattr(psutil, "sensors_temperatures") else {}
                    ).items():
                        for i, entry in enumerate(entries):
                            readings.append(
                                SensorReading(
                                    f"{group}/{i}",
                                    group,
                                    entry.label or f"Sensor {i + 1}",
                                    "temperature",
                                    entry.current
                                    if entry.current is not None
                                    and math.isfinite(entry.current)
                                    and -50 <= entry.current <= 250
                                    else None,
                                    "°C",
                                    "psutil / OS sensors",
                                    entry.critical,
                                )
                            )
                    readings = tuple(readings)
                    error = "" if readings else "This OS exposes no temperature sensors."
                with self._lock:
                    self._sensors, self._sensor_checked, self._sensor_error = readings, time.time(), error
            except (OSError, ValueError, AttributeError) as error:
                with self._lock:
                    self._sensor_error = (
                        " ".join(filter(None, (self._helper_error, str(error))))
                        + " Previous values may be stale."
                    )
            with self._lock:
                first_sensors = not self._sensors_attempted
                self._sensors_attempted = True
            if first_sensors:
                usable = any(reading.value is not None for reading in self._sensors)
                report_check(
                    self._on_startup,
                    "sensors",
                    error=self._sensor_error or ("No usable sensors were exposed." if not usable else ""),
                    available=usable,
                )
            self._stop.wait(max(0.1, interval - (time.monotonic() - started)))
        self._kill_helper()

    def _compatibility_sensors(self):
        readings, notes = [], []
        driver_unavailable = False
        for reader in (self._cpu, self._board):
            if reader is self._board and driver_unavailable:
                continue
            try:
                native, problems = reader.read()
                readings.extend(native)
                notes.extend(problems)
            except (OSError, ValueError, ImportError, AttributeError) as error:
                code = getattr(error, "winerror", None)
                if code in {5, 577} and getattr(error, "hardware_stage", None) == "load":
                    notes.append(
                        "PawnIO rejected a bundled signed sensor module. Update the official PawnIO driver using Install sensor driver."
                    )
                elif code in {2, 3}:
                    driver_unavailable = True
                    notes.append(
                        "CPU and motherboard sensors need the official signed PawnIO driver. Use Install sensor driver, then Restart as administrator."
                    )
                elif code == 5:
                    driver_unavailable = True
                    notes.append(
                        "Windows denied access to protected CPU/motherboard sensors. Restart Weaselware as administrator."
                    )
                else:
                    notes.append("Direct hardware sensors: " + str(error))
        gpu_error = ""
        try:
            native = self._gpu.read()
        except (OSError, ValueError, AttributeError) as error:
            native, gpu_error = (), str(error)
        try:
            vendor = self._nvidia.read()
            readings.extend(vendor)
        except (OSError, ValueError) as error:
            vendor = ()
            notes.append("GPU driver sensors: " + str(error))
        vendor_temperatures = {s.device.casefold() for s in vendor if s.kind == "temperature"}
        readings.extend(
            s for s in native if s.kind != "temperature" or s.device.casefold() not in vendor_temperatures
        )
        if gpu_error and not any(s.group.casefold().startswith("gpu") for s in readings):
            notes.append("Windows GPU sensors: " + gpu_error)
        # Direct CPU reads avoid repeatedly starting PowerShell on healthy systems.
        if not any(s.group == "Cpu" and s.kind == "temperature" for s in readings):
            if self._compatibility_blocked:
                notes.append(self._compatibility_blocked)
            else:
                try:
                    payload = self._sensor_queries.run(SENSORS_SCRIPT)
                    readings.extend(parse_sensors(payload))
                    notes.extend(map(str, payload.get("notes", [])))
                except (OSError, ValueError) as error:
                    message = "Windows compatibility sensors: " + str(error)
                    if isinstance(error, OSError) and is_policy_block(error):
                        self._compatibility_blocked = (
                            f"Windows Application Control blocked compatibility sensor queries (error {error.winerror}). "
                            "Automatic retries have stopped. This requires an installation approved by your administrator."
                        )
                        message = self._compatibility_blocked
                    notes.append(message)
        return tuple(readings), list(dict.fromkeys(notes))

    def _storage_loop(self):
        report_check(self._on_startup, "storage", loading=True)
        while not self._stop.is_set():
            try:
                query_failure = self._storage_query_failure
                if query_failure is None:
                    try:
                        payload = self._storage_queries.run(STORAGE_SCRIPT)
                    except (OSError, ValueError) as error:
                        query_failure = error
                        if is_policy_block(error) or getattr(error, "category", "") == "policy":
                            self._storage_query_failure = error
                if query_failure is not None:
                    if self._stop.is_set():
                        break
                    try:
                        payload = discover_storage()
                    except (OSError, ValueError) as native_error:
                        raise OSError(
                            f"{query_failure}\nNative storage discovery: {native_error}"
                        ) from native_error
                if not isinstance(payload, dict):
                    raise ValueError("Windows storage reader returned an invalid response.")
                drives = assemble_drives(payload)
                if query_failure is not None:
                    drives = tuple(
                        replace(
                            drive,
                            error="\n".join(
                                filter(
                                    None,
                                    (
                                        drive.error,
                                        "Windows inventory/reliability counters are unavailable. Showing direct device SMART readings.",
                                    ),
                                )
                            ),
                            availability="limited"
                            if drive.availability == "available"
                            else drive.availability,
                            technical_details=drive.technical_details
                            + ("Windows storage query: " + str(query_failure),),
                        )
                        for drive in drives
                    )
                with self._lock:
                    self._drives, self._drive_checked = drives, time.time()
                    self._storage_diagnostics = ""
                    self._drive_error = " ".join(map(str, payload.get("notes", []))) if not drives else ""
            except (OSError, ValueError) as error:
                with self._lock:
                    self._storage_diagnostics = str(error)
                    self._drive_error = (
                        "Storage health could not be refreshed. "
                        + (str(error).splitlines() or ["No diagnostic output was returned."])[0][:400]
                        + (
                            " Previous results may be stale."
                            if self._drives
                            else " Storage health has not been read."
                        )
                    )
            with self._lock:
                first_storage = not self._storage_attempted
                self._storage_attempted = True
            if first_storage:
                error = "\n".join(filter(None, (self._drive_error, *(drive.error for drive in self._drives))))
                usable = any(
                    drive.availability in ("available", "limited")
                    or drive.attributes
                    or drive.passed is not None
                    for drive in self._drives
                )
                report_check(
                    self._on_startup,
                    "storage",
                    error=error or ("No storage health readings were exposed." if not usable else ""),
                    available=usable,
                )
            self._stop.wait(60)

    def close(self):
        self._stop.set()
        self._nvidia.close()
        self._cpu.close()
        self._board.close()
        self._gpu.close()
        self._sensor_queries.close()
        self._storage_queries.close()
        self._kill_helper()
        for thread in self._threads:
            thread.join(0.2)
