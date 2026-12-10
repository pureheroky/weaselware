from __future__ import annotations

import ipaddress
import logging
import socket
import sys
import time
from pathlib import Path
from typing import Any

import psutil

from ..models import BatteryState, DiskSample, NetworkSample, ProcessSample, Snapshot, VolumeSample
from ..rates import delta_rate
from .inventory import SystemDetails
from .sensors import HardwareTelemetry
from .windows import WindowsCounters

log = logging.getLogger(__name__)


class SystemCollector:
    def __init__(self, *, on_startup=None) -> None:
        self.pdh: WindowsCounters | None = None
        self.warnings: list[str] = []
        if sys.platform == "win32":
            try:
                self.pdh = WindowsCounters()
                if self.pdh.errors:
                    self.warnings.append(
                        "Some Windows performance counters are unavailable. See disk metrics for gaps."
                    )
            except OSError as exc:
                log.warning("PDH initialization: %s", exc)
                self.warnings.append(
                    "Windows disk counters are unavailable. Active time, latency and queue may be missing."
                )
        else:
            self.warnings.append("Compatibility mode · Windows PDH diagnostics require Windows 10/11.")
        self.logical_cpus = psutil.cpu_count() or 1
        self.previous_processes: dict[tuple[int, float], tuple[float, float | None, Any]] = {}
        self.metadata: dict[tuple[int, float], tuple[float, str, str, str]] = {}
        self.previous_disk = psutil.disk_io_counters(perdisk=True) or {}
        self.previous_network = psutil.net_io_counters(pernic=True) or {}
        self.previous_time = time.monotonic()
        self.boot_time = psutil.boot_time()
        self.volumes: tuple[VolumeSample, ...] = ()
        self.cpu_mhz: float | None = None
        self.loopback_interfaces: set[str] = set()
        self.last_slow_poll = -float("inf")
        psutil.cpu_percent(percpu=True)
        self._processes()
        self.details = SystemDetails(on_startup=on_startup)
        self.hardware = HardwareTelemetry(on_startup=on_startup)

    def _processes(self) -> tuple[tuple[ProcessSample, ...], int]:
        result: list[ProcessSample] = []
        previous: dict[tuple[int, float], tuple[float, float | None, Any]] = {}
        restricted = 0
        # psutil >= 6 caches Process objects without checking PID reuse. Fresh objects
        # ensure create_time is read again, rather than reusing its cached old value.
        psutil.process_iter.cache_clear()
        for process in psutil.process_iter():
            # The idle process accounts for unused capacity, not CPU load.
            if sys.platform == "win32" and process.pid == 0:
                continue
            try:
                with process.oneshot():

                    def available(getter, default=None):
                        try:
                            return getter()
                        except (psutil.AccessDenied, AttributeError, NotImplementedError):
                            return default

                    created = available(process.create_time)
                    identity = (process.pid, created or 0)
                    name = available(process.name, f"Protected process ({process.pid})")
                    cpu_times = available(process.cpu_times)
                    cpu_total = cpu_times.user + cpu_times.system if cpu_times else None
                    memory = available(process.memory_info)
                    mem = memory.rss if memory else None
                    threads = available(process.num_threads)
                    status = available(process.status, "unavailable")
                    io = available(process.io_counters)
                    now = time.monotonic()
                    old = self.previous_processes.get(identity) if created is not None else None
                    cpu = read = write = None
                    if old:
                        dt = now - old[0]
                        if cpu_total is not None and old[1] is not None:
                            cpu_rate = delta_rate(cpu_total, old[1], dt)
                            cpu = None if cpu_rate is None else min(100, cpu_rate * 100 / self.logical_cpus)
                        if io is not None and old[2] is not None:
                            read = delta_rate(io.read_bytes, old[2].read_bytes, dt)
                            write = delta_rate(io.write_bytes, old[2].write_bytes, dt)
                    if created is not None:
                        previous[identity] = (now, cpu_total, io)
                    metadata = self.metadata.get(identity)
                    if metadata is None or now - metadata[0] > 60:
                        metadata = (
                            now,
                            available(process.username, ""),
                            available(process.exe, ""),
                            " ".join(available(process.cmdline, [])),
                        )
                        self.metadata[identity] = metadata
                    result.append(
                        ProcessSample(
                            process.pid,
                            created or 0,
                            name,
                            cpu,
                            mem,
                            read,
                            write,
                            threads,
                            metadata[1],
                            metadata[2],
                            metadata[3],
                            status,
                        )
                    )
                    if io is None or created is None or cpu_total is None or mem is None:
                        restricted += 1
            except psutil.AccessDenied:
                restricted += 1
                result.append(ProcessSample(process.pid, 0, f"Protected process ({process.pid})"))
            except (psutil.NoSuchProcess, psutil.ZombieProcess):
                continue
        self.previous_processes = previous
        self.metadata = {key: value for key, value in self.metadata.items() if key in previous}
        return tuple(result), restricted

    def _disks(self, now: float) -> tuple[DiskSample, ...]:
        current = psutil.disk_io_counters(perdisk=True) or {}
        disks = []
        dt = now - self.previous_time
        for name, value in current.items():
            if sys.platform.startswith("linux"):
                # Do not count partitions and the underlying device twice.
                if Path(f"/sys/class/block/{name}/partition").exists() or name.startswith(("loop", "ram")):
                    continue
            old = self.previous_disk.get(name)
            if old is None:
                disks.append(DiskSample(name, name))
                continue

            def rate(key: str) -> float | None:
                return delta_rate(getattr(value, key), getattr(old, key), dt)

            read, write = rate("read_bytes"), rate("write_bytes")
            operations = (value.read_count - old.read_count) + (value.write_count - old.write_count)
            latency = None
            if operations > 0 and hasattr(value, "read_time") and hasattr(value, "write_time"):
                elapsed = (value.read_time - old.read_time) + (value.write_time - old.write_time)
                if elapsed >= 0:
                    latency = elapsed / operations
            active = None
            if hasattr(value, "busy_time"):
                busy = rate("busy_time")
                active = min(100, busy / 10) if busy is not None else None
            disks.append(
                DiskSample(
                    name,
                    name,
                    active,
                    read,
                    write,
                    latency,
                    None,
                    max(0, operations) / dt if dt > 0 else None,
                )
            )
        self.previous_disk = current
        return tuple(disks)

    def _slow_metrics(self, now: float) -> None:
        if now - self.last_slow_poll < 15:
            return
        self.last_slow_poll = now
        try:
            self.loopback_interfaces = {
                name
                for name, addresses in psutil.net_if_addrs().items()
                if (
                    ips := [
                        ipaddress.ip_address(a.address.split("%")[0])
                        for a in addresses
                        if a.family in (socket.AF_INET, socket.AF_INET6)
                    ]
                )
                and all(address.is_loopback for address in ips)
            }
        except (OSError, ValueError):
            pass
        try:
            frequency = psutil.cpu_freq()
            self.cpu_mhz = frequency.current if frequency else None
        except (OSError, NotImplementedError):
            self.cpu_mhz = None
        volumes = []
        for partition in psutil.disk_partitions(all=False):
            if "cdrom" in partition.opts or not partition.fstype:
                continue
            try:
                usage = psutil.disk_usage(partition.mountpoint)
                volumes.append(VolumeSample(partition.mountpoint, usage.total, usage.used, usage.free))
            except (OSError, PermissionError):
                continue
        self.volumes = tuple(volumes)

    def sample(self) -> Snapshot:
        now, wall = time.monotonic(), time.time()
        dt = now - self.previous_time
        cores = tuple(psutil.cpu_percent(percpu=True))
        memory, swap = psutil.virtual_memory(), psutil.swap_memory()
        processes, restricted = self._processes()
        self._slow_metrics(now)
        pages = None
        disks = self._disks(now)
        warnings = list(self.warnings)
        if self.pdh:
            try:
                physical_disks, pages = self.pdh.sample()
                if physical_disks:
                    disks = physical_disks
                    if not any(d.active is not None for d in disks):
                        warnings.append(
                            "Disk active time is unavailable; Windows counters may still be warming up."
                        )
                else:
                    warnings.append(
                        "Windows returned no physical disk counters. Showing available I/O counters."
                    )
            except OSError as exc:
                log.warning("PDH sampling: %s", exc)
                warnings.append(
                    "Windows disk counters failed for this interval. Showing available I/O counters."
                )
        current_network = psutil.net_io_counters(pernic=True) or {}
        networks = []
        for name, value in current_network.items():
            if (
                name in self.loopback_interfaces
                or name.lower() in ("lo", "lo0")
                or name.lower().startswith("loopback")
            ):
                continue
            old = self.previous_network.get(name)
            networks.append(
                NetworkSample(
                    name,
                    delta_rate(value.bytes_recv, old.bytes_recv, dt) if old else None,
                    delta_rate(value.bytes_sent, old.bytes_sent, dt) if old else None,
                )
            )
        self.previous_network = current_network
        self.previous_time = now
        # Capture readiness before values to avoid announcing a newly finished
        # reader while the snapshot still contains its previous loading state.
        startup_pending = (
            getattr(self.details, "pending", lambda: ())() + getattr(self.hardware, "pending", lambda: ())()
        )
        info, info_error, events, events_checked, events_error = self.details.snapshot()
        sensors, sensors_checked, sensors_error, drives, drives_checked, drives_error = (
            self.hardware.snapshot()
        )
        battery = None
        try:
            state = psutil.sensors_battery()
            if state is not None:
                battery = BatteryState(
                    state.percent, state.power_plugged, state.secsleft if state.secsleft >= 0 else None
                )
        except (OSError, AttributeError, NotImplementedError):
            pass
        return Snapshot(
            wall,
            now,
            sum(cores) / len(cores) if cores else 0,
            cores,
            self.cpu_mhz,
            memory.total,
            memory.total - memory.available,
            memory.available,
            memory.percent,
            swap.total,
            swap.used,
            pages,
            disks,
            processes,
            tuple(networks),
            self.volumes,
            wall - self.boot_time,
            restricted,
            tuple(warnings),
            system_info=info,
            system_info_error=info_error,
            system_events=events,
            system_events_checked=events_checked,
            system_events_error=events_error,
            sensors=sensors,
            sensors_checked=sensors_checked,
            sensors_error=sensors_error,
            drive_health=drives,
            drive_health_checked=drives_checked,
            drive_health_error=drives_error,
            battery=battery,
            drive_health_diagnostics=getattr(self.hardware, "storage_diagnostics", lambda: "")(),
            startup_pending=startup_pending,
        )

    def close(self) -> None:
        self.hardware.close()
        self.details.close()
        if self.pdh:
            self.pdh.close()
