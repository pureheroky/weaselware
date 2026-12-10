"""Windows integration for taskbar grouping and installer upgrade detection."""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
from pathlib import Path

APP_ID = "Weaselware.Monitor"
INSTALL_MUTEX = "Local\\Weaselware.Monitor"
logger = logging.getLogger(__name__)


def sensor_driver_command() -> list[str]:
    """Official signed driver, installed only after the user clicks its action."""
    if sys.platform != "win32":
        raise OSError("Sensor driver installation is available on Windows.")
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        raise OSError("Windows App Installer is unavailable. Download PawnIO from its official website.")
    executable = Path(local) / "Microsoft" / "WindowsApps" / "winget.exe"
    if not executable.is_file():
        raise OSError("Windows App Installer is unavailable. Download PawnIO from its official website.")
    return [
        str(executable),
        "install",
        "--id",
        "namazso.PawnIO",
        "--exact",
        "--version",
        "2.2.0",
        "--source",
        "winget",
        "--accept-package-agreements",
        "--accept-source-agreements",
        "--disable-interactivity",
    ]


def is_administrator() -> bool:
    if sys.platform != "win32":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (OSError, AttributeError):
        return False


def restart_elevated() -> bool:
    if sys.platform != "win32":
        raise OSError("Administrator restart is available on Windows.")
    arguments = (
        ["--page", "sensors"] if getattr(sys, "frozen", False) else ["-m", "weaselware", "--page", "sensors"]
    )
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    shell.ShellExecuteW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_int,
    ]
    shell.ShellExecuteW.restype = ctypes.c_void_p
    result = shell.ShellExecuteW(
        None, "runas", sys.executable, subprocess.list2cmdline(arguments), os.getcwd(), 1
    )
    if not result or result <= 32:
        raise OSError("Windows did not start an administrator session. The current session is still running.")
    return True


class WindowsIntegration:
    def __init__(self) -> None:
        self._kernel = None
        self._mutex = None
        if sys.platform != "win32":
            return
        try:
            shell = ctypes.WinDLL("shell32", use_last_error=True)
            shell.SetCurrentProcessExplicitAppUserModelID.argtypes = [ctypes.c_wchar_p]
            shell.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
            shell.SetCurrentProcessExplicitAppUserModelID(APP_ID)
            self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            self._kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
            self._kernel.CreateMutexW.restype = ctypes.c_void_p
            self._kernel.CloseHandle.argtypes = [ctypes.c_void_p]
            self._kernel.CloseHandle.restype = ctypes.c_int
            self._mutex = self._kernel.CreateMutexW(None, False, INSTALL_MUTEX)
            if not self._mutex:
                logger.warning("Could not register the installer mutex: %s", ctypes.get_last_error())
        except OSError:
            logger.exception("Windows integration could not initialize")

    def close(self) -> None:
        if self._mutex:
            self._kernel.CloseHandle(self._mutex)
            self._mutex = None
