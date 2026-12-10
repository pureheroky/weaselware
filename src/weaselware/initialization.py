"""First reader attempts, independent of the cadence of live metric snapshots."""

from __future__ import annotations

import threading
from dataclasses import dataclass

TERMINAL_STATES = frozenset(("ready", "partial", "unavailable"))


@dataclass(frozen=True, slots=True)
class StartupCheck:
    key: str
    state: str
    detail: str = ""


def report_check(callback, key, *, loading=False, error="", available=True):
    if callback is not None:
        state = (
            "loading"
            if loading
            else "partial"
            if error and available
            else "unavailable"
            if error or not available
            else "ready"
        )
        callback(StartupCheck(key, state, error))


class CollectorChannel:
    """Serialize pipe writes from the sampler and independent startup readers."""

    def __init__(self, connection):
        self.connection = connection
        self._lock = threading.Lock()
        self._checks = {}
        self._closed = False

    def send(self, message):
        with self._lock:
            if not self._closed:
                self.connection.send(message)

    def startup(self, check):
        with self._lock:
            previous = self._checks.get(check.key)
            if self._closed or previous == check or previous and previous.state in TERMINAL_STATES:
                return
            self._checks[check.key] = check
            self.connection.send(("startup", check))

    def close(self):
        with self._lock:
            self._closed = True
