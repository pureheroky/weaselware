from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class ProcessSample:
    pid: int
    created: float
    name: str
    cpu: float | None = None
    memory: int | None = None
    read_bps: float | None = None
    write_bps: float | None = None
    threads: int | None = None
    user: str = ""
    path: str = ""
    command: str = ""
    status: str = ""

    @property
    def io_bps(self) -> float | None:
        if self.read_bps is None or self.write_bps is None:
            return None
        return self.read_bps + self.write_bps

    @property
    def identity(self) -> tuple[int, float]:
        return self.pid, self.created


@dataclass(frozen=True, slots=True)
class DiskSample:
    key: str
    name: str
    active: float | None = None
    read_bps: float | None = None
    write_bps: float | None = None
    latency_ms: float | None = None
    queue: float | None = None
    iops: float | None = None
    source: str = "psutil"


@dataclass(frozen=True, slots=True)
class VolumeSample:
    mount: str
    total: int
    used: int
    free: int


@dataclass(frozen=True, slots=True)
class NetworkSample:
    name: str
    receive_bps: float | None
    send_bps: float | None


@dataclass(frozen=True, slots=True)
class InfoSection:
    key: str
    title: str
    values: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class SystemInfo:
    checked_at: float
    source: str
    sections: tuple[InfoSection, ...]
    notes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SystemEvent:
    record_id: int
    timestamp: float
    log: str
    provider: str
    event_id: int
    level: str
    message: str

    @property
    def identity(self) -> tuple[str, int]:
        return self.log, self.record_id


@dataclass(frozen=True, slots=True)
class SensorReading:
    key: str
    device: str
    name: str
    kind: str
    value: float | None
    unit: str
    source: str
    critical: float | None = None
    group: str = ""


@dataclass(frozen=True, slots=True)
class SmartAttribute:
    identifier: int
    name: str
    current: int
    worst: int
    threshold: int | None
    raw: int
    failing: bool = False


@dataclass(frozen=True, slots=True)
class DriveHealth:
    key: str
    name: str
    source: str
    checked_at: float
    passed: bool | None = None
    temperature: float | None = None
    critical_warning: int | None = None
    percentage_used: int | None = None
    available_spare: int | None = None
    power_on_hours: int | None = None
    media_errors: int | None = None
    unsafe_shutdowns: int | None = None
    bytes_read: int | None = None
    bytes_written: int | None = None
    attributes: tuple[SmartAttribute, ...] = ()
    details: tuple[tuple[str, str], ...] = ()
    error: str = ""
    uncorrected_read_errors: int | None = None
    uncorrected_write_errors: int | None = None
    availability: str = ""
    technical_details: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class BatteryState:
    percent: float
    plugged: bool
    seconds_left: int | None = None


@dataclass(frozen=True, slots=True)
class Snapshot:
    timestamp: float
    monotonic: float
    cpu: float
    cores: tuple[float, ...]
    cpu_mhz: float | None
    memory_total: int
    memory_used: int
    memory_available: int
    memory_percent: float
    swap_total: int
    swap_used: int
    pages_in: float | None
    disks: tuple[DiskSample, ...] = ()
    processes: tuple[ProcessSample, ...] = ()
    networks: tuple[NetworkSample, ...] = ()
    volumes: tuple[VolumeSample, ...] = ()
    uptime: float = 0
    restricted: int = 0
    warnings: tuple[str, ...] = ()
    demo: bool = False
    system_info: SystemInfo | None = None
    system_info_error: str = ""
    system_events: tuple[SystemEvent, ...] = ()
    system_events_checked: float | None = None
    system_events_error: str = ""
    sensors: tuple[SensorReading, ...] = ()
    sensors_checked: float | None = None
    sensors_error: str = ""
    drive_health: tuple[DriveHealth, ...] = ()
    drive_health_checked: float | None = None
    drive_health_error: str = ""
    battery: BatteryState | None = None
    startup_pending: tuple[str, ...] = ()
    drive_health_diagnostics: str = ""

    @property
    def busiest_disk(self) -> DiskSample | None:
        return max(self.disks, key=lambda d: d.active if d.active is not None else -1, default=None)

    @property
    def receive_bps(self) -> float | None:
        values = [n.receive_bps for n in self.networks if n.receive_bps is not None]
        return sum(values) if values else None

    @property
    def send_bps(self) -> float | None:
        values = [n.send_bps for n in self.networks if n.send_bps is not None]
        return sum(values) if values else None


@dataclass(frozen=True, slots=True)
class Finding:
    key: str
    level: str
    title: str
    explanation: str
    evidence: str = ""
    timestamp: float = field(default=0)
