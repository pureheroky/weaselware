"""Metric collection isolated from Qt and its Python interpreter lock."""

from __future__ import annotations

import time
import traceback

from .initialization import CollectorChannel, report_check


def collector_main(connection, demo: bool, interval: float) -> None:
    collector = None
    channel = CollectorChannel(connection)
    try:
        report_check(channel.startup, "core", loading=True)
        if demo:
            from .providers.demo import DemoCollector

            collector = DemoCollector()
            for key in ("inventory", "sensors", "storage", "events"):
                report_check(channel.startup, key)
        else:
            from .providers.system import SystemCollector

            collector = SystemCollector(on_startup=channel.startup)
        deadline = time.monotonic() + interval
        last_slow_sample = -float("inf")
        core_ready = False
        while True:
            if connection.poll(max(0, deadline - time.monotonic())):
                command, value = connection.recv()
                if command == "stop":
                    return
                if command == "interval":
                    interval = value
                    deadline = min(deadline, time.monotonic() + interval)
                elif command == "refresh":
                    deadline = time.monotonic()
                continue
            started = time.monotonic()
            try:
                channel.send(("sample", collector.sample()))
                if not core_ready:
                    report_check(channel.startup, "core")
                    core_ready = True
            except Exception:
                channel.send(("error", traceback.format_exc()))
            elapsed = time.monotonic() - started
            if elapsed > interval and started - last_slow_sample > 30:
                channel.send(("slow", elapsed * 1000))
                last_slow_sample = started
            deadline = max(started + interval, time.monotonic() + 0.05)
    except (BrokenPipeError, EOFError, OSError):
        pass
    except Exception:
        channel.send(("error", traceback.format_exc()))
    finally:
        channel.close()
        if collector is not None:
            collector.close()
        connection.close()
