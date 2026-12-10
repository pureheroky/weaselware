from __future__ import annotations

import csv
import io
import json
import os
import tempfile
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from . import __version__
from .history import History
from .models import Snapshot


def metrics_csv(history: History) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "timestamp",
            "demo",
            "cpu_percent",
            "memory_percent",
            "memory_available_bytes",
            "pages_input_per_sec",
            "network_receive_Bps",
            "network_send_Bps",
            "disk",
            "disk_source",
            "disk_active_percent",
            "disk_read_Bps",
            "disk_write_Bps",
            "disk_latency_ms",
            "disk_queue",
            "disk_iops",
        ]
    )
    for sample in history.samples:
        common = [
            datetime.fromtimestamp(sample.timestamp).astimezone().isoformat(),
            sample.demo,
            sample.cpu,
            sample.memory_percent,
            sample.memory_available,
            sample.pages_in,
            sample.receive_bps,
            sample.send_bps,
        ]
        if not sample.disks:
            writer.writerow(common + [None] * 8)
        for disk in sample.disks:
            writer.writerow(
                common
                + [
                    disk.name,
                    disk.source,
                    disk.active,
                    disk.read_bps,
                    disk.write_bps,
                    disk.latency_ms,
                    disk.queue,
                    disk.iops,
                ]
            )
    return buffer.getvalue()


def processes_csv(sample: Snapshot) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "pid",
            "created_epoch",
            "name",
            "cpu_percent_total_capacity",
            "rss_bytes",
            "io_read_Bps",
            "io_write_Bps",
            "threads",
            "user",
            "path",
            "command",
            "status",
            "demo",
        ]
    )
    for process in sample.processes:
        values = [
            process.pid,
            process.created,
            process.name,
            process.cpu,
            process.memory,
            process.read_bps,
            process.write_bps,
            process.threads,
            process.user,
            process.path,
            process.command,
            process.status,
            sample.demo,
        ]
        # A process can control its name/path; prevent formulas on opening CSV in Excel.
        writer.writerow(
            [
                "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
                for v in values
            ]
        )
    return buffer.getvalue()


def report_json(sample: Snapshot, history: History) -> str:
    return json.dumps(
        {
            "application": "Weaselware",
            "version": __version__,
            "captured_at": datetime.now().astimezone().isoformat(),
            "notes": {
                "process_io": "Windows process I/O includes cached, network and device I/O; no per-disk/file attribution.",
                "cpu": "Process CPU normalized to total logical CPU capacity.",
                "missing_values": "null means unavailable, warming up, or a counter reset.",
                "diagnostics": "Threshold-based hypotheses, not a hardware health assessment.",
                "system_information": "Cached OS/hardware inventory with source and check time; unreported properties remain unavailable.",
                "hardware": "Sensor readings include source, units and check time; drive health/SMART attributes are retained in the current snapshot only. A SMART pass is not a guarantee of future reliability.",
                "windows_events": "Up to 40 recent System/Application warnings and errors from the past 24 hours; may be incomplete or stale when access fails. Original messages can contain local paths and device details.",
            },
            "current": asdict(sample),
            "history": [asdict(s) for s in history.samples],
            "events": [asdict(f) for f in history.events],
        },
        ensure_ascii=False,
        indent=2,
        allow_nan=False,
    )


def save_atomic(path: str | Path, text: str, *, csv_file: bool = False) -> None:
    """Keep the old report intact if writing fails."""
    path = Path(path)
    descriptor, temporary = tempfile.mkstemp(prefix=".weaselware-", dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8-sig" if csv_file else "utf-8", newline="") as file:
            file.write(text)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
