from __future__ import annotations

from collections import deque
from dataclasses import replace

from .diagnostics import diagnose
from .models import Finding, Snapshot


class History:
    """30 minutes of system metrics; process lists are kept only in the latest snapshot."""

    def __init__(self, seconds: int = 1800) -> None:
        self.seconds = seconds
        self.samples: deque[Snapshot] = deque(maxlen=4000)
        self.events: deque[Finding] = deque(maxlen=100)
        self._active_keys: set[str] = set()
        self._sensor_stamp = None
        self._sensor_values = ()
        self._sensor_metadata = {}
        self._windows: dict[int, tuple[Snapshot, ...]] = {}

    def append(self, sample: Snapshot) -> None:
        self._windows.clear()
        # Reuse sensor metadata and repeated sensor frames across faster OS samples.
        if sample.sensors_checked != self._sensor_stamp or (sample.sensors and not self._sensor_values):
            values = []
            for sensor in sample.sensors:
                previous = self._sensor_metadata.get(sensor.key, sensor)
                if (
                    previous.name,
                    previous.device,
                    previous.unit,
                    previous.source,
                    previous.kind,
                    previous.group,
                ) != (
                    sensor.name,
                    sensor.device,
                    sensor.unit,
                    sensor.source,
                    sensor.kind,
                    sensor.group,
                ):
                    previous = sensor
                self._sensor_metadata[sensor.key] = previous
                values.append(replace(previous, value=sensor.value, critical=sensor.critical))
            self._sensor_values = tuple(values)
            self._sensor_stamp = sample.sensors_checked
            self._sensor_metadata = {
                sensor.key: self._sensor_metadata[sensor.key] for sensor in sample.sensors
            }
        self.samples.append(
            replace(
                sample,
                processes=(),
                system_info=None,
                system_info_error="",
                system_events=(),
                system_events_checked=None,
                system_events_error="",
                sensors=self._sensor_values,
                sensors_error="",
                drive_health=(),
                drive_health_checked=None,
                drive_health_error="",
                startup_pending=(),
                drive_health_diagnostics="",
            )
        )
        while self.samples and sample.monotonic - self.samples[0].monotonic > self.seconds:
            self.samples.popleft()
        findings = [f for f in diagnose(sample) if f.level != "ok"]
        for finding in findings:
            if finding.key not in self._active_keys:
                self.events.appendleft(finding)
        self._active_keys = {f.key for f in findings}

    def window(self, seconds: int) -> tuple[Snapshot, ...]:
        if not self.samples:
            return ()
        if seconds not in self._windows:
            start = self.samples[-1].monotonic - seconds
            self._windows[seconds] = tuple(s for s in self.samples if s.monotonic >= start)
        return self._windows[seconds]
