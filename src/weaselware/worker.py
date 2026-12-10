from __future__ import annotations

import logging
import multiprocessing
import threading

from PySide6.QtCore import Signal

from .background import LatestWorker, finish_process
from .collector_process import collector_main
from .initialization import TERMINAL_STATES


class MonitorWorker(LatestWorker):
    """Drain the collector pipe outside Qt; retain only the latest unpublished sample."""

    startup_changed = Signal(object)

    def __init__(self, *, demo: bool = False, interval_ms: int = 1000, parent=None) -> None:
        super().__init__(parent)
        self.demo = demo
        self._interval = interval_ms / 1000
        self._stop = threading.Event()

    def set_interval(self, milliseconds: int) -> None:
        with self._lock:
            self._interval = milliseconds / 1000

    def stop(self) -> None:
        self._stop.set()

    def restart(self) -> bool:
        if self.isRunning():
            return False
        self._stop.clear()
        with self._lock:
            self._latest = None
        self.start()
        return True

    def run(self) -> None:
        context = multiprocessing.get_context("spawn")
        connection, child = context.Pipe()
        with self._lock:
            sent_interval = self._interval
        process = context.Process(target=collector_main, args=(child, self.demo, sent_interval), daemon=True)
        started = False
        initial_pending = None
        completed_checks = set()
        refreshed_startup = False
        try:
            process.start()
            started = True
            child.close()
            while not self._stop.is_set():
                with self._lock:
                    interval = self._interval
                if interval != sent_interval:
                    connection.send(("interval", interval))
                    sent_interval = interval
                if not connection.poll(0.05):
                    if not process.is_alive():
                        raise RuntimeError(f"Collector exited: {process.exitcode}")
                    continue
                kind, value = connection.recv()
                if kind == "sample":
                    initial_pending = value.startup_pending
                    self._publish(value)
                elif kind == "startup":
                    self.startup_changed.emit(value)
                    if value.state in TERMINAL_STATES:
                        completed_checks.add(value.key)
                    if (
                        not refreshed_startup
                        and initial_pending
                        and {"core", "inventory", "sensors", "storage", "events"} <= completed_checks
                    ):
                        # Do not keep a finished loader waiting for a 2-second tick.
                        connection.send(("refresh", None))
                        refreshed_startup = True
                elif kind == "error":
                    logging.error("Metric collector: %s", value)
                    cause = (
                        str(value).strip().splitlines()[-1]
                        if str(value).strip()
                        else "No diagnostic details were returned."
                    )
                    self.failed.emit("Could not read system metrics.\n" + cause)
                elif kind == "slow":
                    logging.warning("Slow collection: duration_ms=%.0f", value)
        except Exception as error:
            if not self._stop.is_set():
                logging.exception("Collector bridge failed")
                self.failed.emit("The monitor could not start.\n" + str(error))
        finally:
            if started:
                try:
                    connection.send(("stop", None))
                except (BrokenPipeError, EOFError, OSError):
                    pass
                finish_process(process)
            child.close()
            connection.close()
