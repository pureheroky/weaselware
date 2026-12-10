from __future__ import annotations

import multiprocessing
import os
import time
from dataclasses import replace

from .background import LatestWorker, finish_process
from .providers.disk_usage import local_roots, scan_directories


def usage_main(connection, roots, cancel, paused):
    try:
        # Background priority belongs to this process, never to the live monitor.
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            api = ctypes.WinDLL("kernel32", use_last_error=True)
            api.GetCurrentProcess.restype = wintypes.HANDLE
            api.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            api.SetPriorityClass(api.GetCurrentProcess(), 0x00100000)
        else:
            os.nice(10)
        scan_directories(
            local_roots() if roots is None else roots,
            lambda value: connection.send(("snapshot", value)),
            cancel,
            paused,
        )
    except Exception as error:
        connection.send(("error", f"{type(error).__name__}: {error}"))
    finally:
        connection.close()


class UsageWorker(LatestWorker):
    def __init__(self, roots=None, parent=None):
        super().__init__(parent)
        context = multiprocessing.get_context("spawn")
        self.roots = roots
        self._cancel = context.Event()
        self._paused = context.Event()

    def stop(self):
        self._cancel.set()
        self._paused.clear()

    def set_paused(self, paused):
        self._paused.set() if paused else self._paused.clear()

    def run(self):
        context = multiprocessing.get_context("spawn")
        connection, child = context.Pipe(duplex=False)
        process = context.Process(
            target=usage_main, args=(child, self.roots, self._cancel, self._paused), daemon=True
        )
        started = False
        latest = None
        stopped_at = None
        try:
            process.start()
            started = True
            child.close()
            while True:
                if self._cancel.is_set():
                    stopped_at = stopped_at or time.monotonic()
                    if time.monotonic() - stopped_at > 2:
                        break  # Bounded shutdown even if a filesystem call stalls.
                if connection.poll(0.05):
                    try:
                        kind, value = connection.recv()
                    except EOFError:
                        break
                    if kind == "snapshot":
                        latest = value
                        self._publish(value)
                        if value.state in ("completed", "partial", "cancelled"):
                            # Windows can raise ERROR_BROKEN_PIPE from the next
                            # poll as the child exits. Its final result is complete.
                            break
                    elif kind == "error":
                        raise RuntimeError(value)
                elif not process.is_alive():
                    if process.exitcode and not self._cancel.is_set():
                        raise RuntimeError(f"Folder scanner exited with code {process.exitcode}")
                    break
            if self._cancel.is_set() and latest and latest.state in ("scanning", "paused"):
                self._publish(replace(latest, state="cancelled"))
        except Exception as error:
            if not self._cancel.is_set():
                if latest:
                    self._publish(replace(latest, state="failed"))
                self.failed.emit(str(error))
        finally:
            if started:
                finish_process(process, grace=0.2)
            connection.close()
            child.close()
