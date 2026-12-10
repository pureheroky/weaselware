"""Cancellable, time-bounded read-only system PowerShell invocation."""

from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path

from .windows_security import PolicyBlockedError, is_policy_block


class WindowsQueryError(OSError):
    def __init__(self, executable, code, diagnostics):
        self.exit_code = code
        self.diagnostics = diagnostics[-12000:]
        self.category = (
            "policy"
            if any(
                token in diagnostics.casefold()
                for token in (
                    "constrainedlanguage",
                    "application control",
                    "authorizationmanagercheckfailed",
                    "scriptsdisabled",
                )
            )
            else "query"
        )
        title = (
            "Windows restricted this system query"
            if self.category == "policy"
            else "Windows system query failed"
        )
        super().__init__(
            f"{title} (exit code {code}).\n{self.diagnostics or 'Windows returned no diagnostic output.'}\nQuery process: {executable}"
        )


class WindowsQuery:
    def __init__(self):
        self._process_lock = threading.Lock()
        self._stop = threading.Event()
        self._process = None
        self._blocked = None

    def run(self, script):
        executable = (
            Path(os.environ.get("SystemRoot", r"C:\Windows"))
            / "System32/WindowsPowerShell/v1.0/powershell.exe"
        )
        preamble = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
        with self._process_lock:
            if self._stop.is_set():
                raise OSError("System details reader is stopping.")
            if self._blocked:
                raise self._blocked.fresh()
            try:
                process = subprocess.Popen(
                    [
                        str(executable),
                        "-NoLogo",
                        "-NoProfile",
                        "-NonInteractive",
                        "-Command",
                        preamble + script,
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError as error:
                if is_policy_block(error):
                    self._blocked = PolicyBlockedError(
                        str(executable), error.winerror, component="Windows system query process"
                    )
                    raise self._blocked.fresh() from error
                raise
            self._process = process
        try:
            try:
                output, error = process.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                raise OSError("Windows system query timed out.") from None
            if process.returncode:
                diagnostics = (
                    error.decode("utf-8-sig", errors="replace").strip()
                    or output.decode("utf-8-sig", errors="replace").strip()
                )
                raise WindowsQueryError(str(executable), process.returncode, diagnostics)
            try:
                return json.loads(output.decode("utf-8-sig").strip())
            except (UnicodeError, ValueError) as failure:
                diagnostics = error.decode("utf-8-sig", errors="replace").strip()
                raise WindowsQueryError(
                    str(executable), 0, "Windows returned invalid JSON or text encoding.\n" + diagnostics
                ) from failure
        finally:
            with self._process_lock:
                if self._process is process:
                    self._process = None

    def close(self):
        self._stop.set()
        with self._process_lock:
            if self._process is not None:
                try:
                    self._process.kill()
                except OSError:
                    pass
