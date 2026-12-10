"""Shared, bounded handoff and process cleanup for background readers."""

from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QThread, Signal


class LatestWorker(QThread):
    ready = Signal()
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lock = threading.Lock()
        self._latest = None

    def take_latest(self):
        with self._lock:
            value, self._latest = self._latest, None
            return value

    def _publish(self, value):
        with self._lock:
            notify = self._latest is None
            self._latest = value
        if notify:
            self.ready.emit()


def finish_process(process, grace=1.0):
    """Allow graceful exit, then terminate/kill without an unbounded join."""
    process.join(grace)
    if process.is_alive():
        process.terminate()
        process.join(0.5)
    if process.is_alive():
        process.kill()
        process.join(0.5)
    if process.is_alive():
        logging.error("Background process %s did not exit after termination", process.pid)
    else:
        process.close()
