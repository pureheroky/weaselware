"""Read-only GPU fallback using the utility supplied with an installed NVIDIA driver."""

from __future__ import annotations

import csv
import math
import os
import subprocess
import threading
from pathlib import Path

from ..models import SensorReading
from .windows_security import PolicyBlockedError, is_policy_block

FIELDS = (
    "uuid",
    "name",
    "temperature.gpu",
    "utilization.gpu",
    "memory.used",
    "memory.total",
    "power.draw",
    "clocks.current.graphics",
    "fan.speed",
)
METRICS = (
    ("temperature", "GPU core", "temperature", "°C", 1),
    ("load", "GPU load", "load", "%", 1),
    ("memory-used", "GPU memory used", "data", "GiB", 1 / 1024),
    ("memory-total", "GPU memory capacity", "data", "GiB", 1 / 1024),
    ("power", "GPU power", "power", "W", 1),
    ("clock", "Graphics clock", "clock", "MHz", 1),
    ("fan", "Fan duty", "load", "%", 1),
)


def utility_path() -> Path | None:
    # Avoid a program with the same name in the source directory or virtualenv.
    roots = [Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"]
    for key in ("ProgramW6432", "ProgramFiles"):
        if os.environ.get(key):
            roots.append(Path(os.environ[key]) / "NVIDIA Corporation" / "NVSMI")
    return next((root / "nvidia-smi.exe" for root in roots if (root / "nvidia-smi.exe").is_file()), None)


def parse_nvidia(output: str) -> tuple[SensorReading, ...]:
    readings = []
    for row in csv.reader(output.splitlines(), skipinitialspace=True):
        if len(row) != len(FIELDS):
            continue
        identity, name = (value.strip() for value in row[:2])
        if not identity.startswith("GPU-"):
            continue
        for raw, (key, title, kind, unit, factor) in zip(row[2:], METRICS):
            try:
                value = float(raw.strip()) * factor
            except ValueError:
                continue
            if not math.isfinite(value) or value < 0:
                continue
            if kind == "temperature" and value > 250 or kind == "load" and value > 100:
                continue
            readings.append(
                SensorReading(
                    f"nvidia/{identity}/{key}",
                    name,
                    title,
                    kind,
                    value,
                    unit,
                    "NVIDIA driver / nvidia-smi",
                    group="GpuNvidia",
                )
            )
    return tuple(readings)


class NvidiaSensors:
    def __init__(self):
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._process = None
        self._blocked = None

    def read(self) -> tuple[SensorReading, ...]:
        if self._blocked:
            raise self._blocked.fresh()
        executable = utility_path()
        if executable is None:
            return ()
        with self._lock:
            if self._stop.is_set():
                raise OSError("NVIDIA sensor reading is stopping.")
            try:
                process = subprocess.Popen(
                    [str(executable), "--query-gpu=" + ",".join(FIELDS), "--format=csv,noheader,nounits"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError as error:
                if is_policy_block(error):
                    self._blocked = PolicyBlockedError(
                        str(executable),
                        error.winerror,
                        component="NVIDIA sensor utility",
                        remedy="Use an official NVIDIA driver installation approved for this computer.",
                    )
                    raise self._blocked.fresh() from error
                raise
            self._process = process
        try:
            try:
                output, error = process.communicate(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                raise OSError("The NVIDIA driver query timed out.") from None
            if process.returncode:
                raise OSError(
                    "The NVIDIA driver could not return GPU readings: "
                    + error.decode("utf-8", errors="replace")[:400]
                )
            return parse_nvidia(output.decode("utf-8-sig", errors="replace"))
        finally:
            with self._lock:
                self._process = None

    def close(self):
        self._stop.set()
        with self._lock:
            if self._process is not None:
                try:
                    self._process.kill()
                except OSError:
                    pass
