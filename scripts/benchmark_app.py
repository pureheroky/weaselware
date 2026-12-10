"""Reproducible UI workloads and externally sampled process-tree CPU / memory."""

from __future__ import annotations

import argparse
import cProfile
import json
import math
import multiprocessing
import os
import platform
import queue
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import replace
from pathlib import Path

import psutil


def distribution(values):
    ordered = sorted(values)
    return (
        {
            "mean_ms": statistics.mean(ordered),
            "p95_ms": ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))],
            "max_ms": ordered[-1],
        }
        if ordered
        else None
    )


def runtime_child(args):
    from PySide6.QtCore import QSettings, QTimer
    from PySide6.QtWidgets import QApplication

    from weaselware.ui.theme import apply_theme
    from weaselware.ui.window import MainWindow

    app = QApplication([])
    app.setApplicationName("Weaselware benchmark")
    # Benchmark geometry/interval must not overwrite normal user preferences.
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(args.scratch))
    apply_theme(app)
    window = MainWindow(demo=args.demo, startup=True, enable_tray=False)
    window.resize(1460, 960)
    window.worker.set_interval(500)
    window.show()
    lag = {"visible": [], "hidden": []}
    phase = "starting"
    previous = time.perf_counter()
    timer = QTimer()
    timer.setInterval(20)

    def heartbeat():
        nonlocal previous
        now = time.perf_counter()
        if phase in lag:
            lag[phase].append(max(0, now - previous - 0.02) * 1000)
        previous = now

    timer.timeout.connect(heartbeat)
    timer.start()

    def send(value):
        print(json.dumps(value), flush=True)

    def begin():
        nonlocal phase
        phase = "visible"
        send({"phase": phase})
        QTimer.singleShot(round(args.seconds * 1000), hidden)

    def hidden():
        nonlocal phase
        phase = "hidden"
        window.hide()
        send({"phase": phase})
        QTimer.singleShot(round(args.seconds * 1000), finish)

    def finish():
        nonlocal phase
        phase = "closing"
        send({"phase": phase, "event_loop_delay": {key: distribution(values) for key, values in lag.items()}})
        window.close()

    def ready():
        send({"phase": "warming", "ready_ms": (time.perf_counter() - args.started) * 1000})
        QTimer.singleShot(1000, begin)

    window.initialized.connect(ready)
    QTimer.singleShot(90000 + round(args.seconds * 2000), window.close)
    app.setQuitOnLastWindowClosed(False)
    original_close = window.closeEvent

    def close(event):
        original_close(event)
        if event.isAccepted():
            app.quit()

    window.closeEvent = close
    return app.exec()


def runtime(args):
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--runtime-child",
        "--seconds",
        str(args.seconds),
        "--scratch",
        str(args.scratch),
    ]
    if args.demo:
        command.append("--demo")
    started = time.perf_counter()
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    messages = queue.Queue()
    errors = []

    def read_output():
        for line in process.stdout:
            try:
                messages.put(json.loads(line))
            except ValueError:
                errors.append(line.rstrip())

    reader = threading.Thread(target=read_output, daemon=True)
    stderr_reader = threading.Thread(
        target=lambda: errors.extend(process.stderr.read().splitlines()), daemon=True
    )
    reader.start()
    stderr_reader.start()
    root = psutil.Process(process.pid)
    phase = "starting"
    samples = {key: [] for key in ("visible", "hidden")}
    last_cpu = {}
    last_time = time.perf_counter()
    result = {}
    try:
        while process.poll() is None:
            while not messages.empty():
                message = messages.get_nowait()
                phase = message["phase"]
                if "ready_ms" in message:
                    result["launch_to_ready_ms"] = (time.perf_counter() - started) * 1000
                if "event_loop_delay" in message:
                    result["event_loop_delay"] = message["event_loop_delay"]
            now = time.perf_counter()
            cpu_delta = 0
            rss = uss = 0
            uss_available = True
            identities = set()
            for child in [root, *root.children(recursive=True)]:
                try:
                    identity = (child.pid, child.create_time())
                    identities.add(identity)
                    cpu = child.cpu_times()
                    total = cpu.user + cpu.system
                    cpu_delta += max(0, total - last_cpu.get(identity, total))
                    last_cpu[identity] = total
                    rss += child.memory_info().rss
                    try:
                        uss += child.memory_full_info().uss
                    except (psutil.Error, AttributeError):
                        uss_available = False
                except psutil.Error:
                    continue
            last_cpu = {key: value for key, value in last_cpu.items() if key in identities}
            if phase in samples:
                samples[phase].append(
                    (
                        cpu_delta / max(0.001, now - last_time) * 100,
                        rss / 1024**2,
                        uss / 1024**2 if uss_available else None,
                    )
                )
            last_time = now
            if now - started > 110 + args.seconds * 2:
                raise TimeoutError("Application benchmark did not complete")
            time.sleep(0.25)
        reader.join(1)
        stderr_reader.join(1)
        while not messages.empty():
            message = messages.get_nowait()
            if "event_loop_delay" in message:
                result["event_loop_delay"] = message["event_loop_delay"]
        if process.returncode or not all(samples.values()) or "event_loop_delay" not in result:
            raise RuntimeError(f"Benchmark failed ({process.returncode}): " + "\n".join(errors))
    finally:
        if process.poll() is None:
            for child in root.children(recursive=True):
                child.kill()
            process.kill()
            process.wait(5)
        process.stdout.close()
        process.stderr.close()
    for key, values in samples.items():
        result[key] = {
            "cpu_percent_one_core": statistics.mean(row[0] for row in values),
            "rss_peak_mib": max(row[1] for row in values),
            "uss_peak_mib": max((row[2] for row in values if row[2] is not None), default=None),
            "samples": len(values),
        }
    return result


def render(args):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from weaselware.history import History
    from weaselware.models import ProcessSample
    from weaselware.providers.demo import DemoCollector
    from weaselware.ui.theme import apply_theme
    from weaselware.ui.window import MainWindow

    app = QApplication.instance() or QApplication([])
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(args.scratch))
    apply_theme(app)
    started = time.perf_counter()
    window = MainWindow(demo=True, start_worker=False, enable_tray=False)
    window.resize(1460, 960)
    window.show()
    app.processEvents()
    result = {"construct_show_ms": (time.perf_counter() - started) * 1000}
    provider = DemoCollector()
    history = History()
    for index in range(args.samples):
        history.append(provider.sample(index * 0.5))
    window.history = history
    base = provider.sample((args.samples - 1) * 0.5)
    processes = tuple(
        ProcessSample(
            1000 + index,
            100 + index,
            f"Application {index}",
            index % 20,
            2**20 * (index + 1),
            index * 100,
            index * 30,
            8,
            "User",
            f"C:\\Apps\\App{index}\\app.exe",
        )
        for index in range(args.processes)
    )
    window.seconds = 1800
    profiler = cProfile.Profile()
    if args.profile:
        profiler.enable()
    sequence = 0
    for page in ("overview", "disk", "cpu", "processes", "sensors", "health"):
        window.navigate(page)
        opened_at = time.perf_counter()
        app.processEvents()
        open_paint_ms = (time.perf_counter() - opened_at) * 1000
        dispatch, full = [], []
        for index in range(args.updates):
            sequence += 1
            live_processes = tuple(
                replace(process, cpu=(sequence + process.pid) % 20, read_bps=sequence * 120 + process.pid)
                if process.pid % 10 == 0
                else process
                for process in processes
            )
            sample = replace(
                base,
                monotonic=base.monotonic + sequence * 0.5,
                timestamp=base.timestamp + sequence * 0.5,
                processes=live_processes,
                cpu=50 + 10 * math.sin(index),
            )
            started = time.perf_counter()
            window.receive_sample(sample)
            dispatch.append((time.perf_counter() - started) * 1000)
            app.processEvents()
            full.append((time.perf_counter() - started) * 1000)
        result[page] = {
            "dispatch": distribution(dispatch),
            "including_paint": distribution(full),
            "first_paint_ms": open_paint_ms,
        }
    if args.profile:
        profiler.disable()
        args.profile.parent.mkdir(parents=True, exist_ok=True)
        profiler.dump_stats(str(args.profile))
    # Cached hover must be exercised separately from live sample invalidation.
    window.navigate("overview")
    app.processEvents()
    chart = window.pages["overview"].activity.chart
    hover = []
    for index in range(120):
        chart.hover_x = 10 + index % max(1, chart.width() - 90)
        started = time.perf_counter()
        chart.repaint()
        app.processEvents()
        hover.append((time.perf_counter() - started) * 1000)
    result["hover"] = distribution(hover)
    result["gui_rss_mib"] = psutil.Process().memory_info().rss / 1024**2
    window.close()
    app.processEvents()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("render", "runtime", "all"), default="all")
    parser.add_argument("--seconds", type=float, default=15)
    parser.add_argument("--updates", type=int, default=30)
    parser.add_argument("--processes", type=int, default=600)
    parser.add_argument("--samples", type=int, default=3600)
    parser.add_argument(
        "--demo", action="store_true", help="Use synthetic instead of native collectors in runtime mode"
    )
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--runtime-child", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--scratch", type=Path, default=Path(tempfile.gettempdir()) / "weaselware-benchmark")
    args = parser.parse_args()
    if (
        not math.isfinite(args.seconds)
        or args.seconds < 2
        or args.updates < 2
        or args.processes < 1
        or args.samples < 2
    ):
        parser.error("seconds/updates/samples must be >= 2; processes must be positive")
    args.started = time.perf_counter()
    if args.runtime_child:
        return runtime_child(args)
    result = {
        "environment": {
            "os": platform.platform(),
            "python": platform.python_version(),
            "logical_cpus": psutil.cpu_count(),
            "qt_platform": os.environ.get("QT_QPA_PLATFORM", "native"),
            "interval_ms": 500,
            "seconds_per_runtime_phase": args.seconds,
            "processes": args.processes,
            "history_samples": args.samples,
            "profiled_ui": bool(args.profile),
        }
    }
    if args.mode in ("runtime", "all"):
        result["runtime"] = runtime(args)
    if args.mode in ("render", "all"):
        result["render"] = render(args)
    text = json.dumps(result, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
