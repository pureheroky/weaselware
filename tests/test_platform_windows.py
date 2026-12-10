from __future__ import annotations

import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock, patch

import _support  # noqa: F401

from weaselware import platform_windows


class WindowsIntegrationTests(unittest.TestCase):
    def test_driver_command_uses_official_pinned_package_without_a_shell(self):
        with (
            patch.object(platform_windows.sys, "platform", "win32"),
            patch.dict(platform_windows.os.environ, {"LOCALAPPDATA": "C:/Users/Test/AppData/Local"}),
            patch.object(platform_windows.Path, "is_file", return_value=True),
        ):
            command = platform_windows.sensor_driver_command()
        self.assertEqual(Path(command[0]).parts[-3:], ("Microsoft", "WindowsApps", "winget.exe"))
        self.assertEqual(command[command.index("--id") + 1], "namazso.PawnIO")
        self.assertEqual(command[command.index("--source") + 1], "winget")
        self.assertEqual(command[command.index("--version") + 1], "2.2.0")

    def test_missing_app_installer_has_an_explicit_fallback(self):
        with (
            patch.object(platform_windows.sys, "platform", "win32"),
            patch.dict(platform_windows.os.environ, {"LOCALAPPDATA": "C:/Users/Test/AppData/Local"}),
            patch.object(platform_windows.Path, "is_file", return_value=False),
        ):
            with self.assertRaisesRegex(OSError, "official website"):
                platform_windows.sensor_driver_command()

    def test_other_platforms_do_not_load_windows_libraries(self):
        with (
            patch.object(platform_windows.sys, "platform", "linux"),
            patch.object(platform_windows.ctypes, "WinDLL", create=True) as load,
        ):
            integration = platform_windows.WindowsIntegration()
            integration.close()
            load.assert_not_called()

    def test_registers_taskbar_identity_and_holds_installer_mutex_until_close(self):
        shell, kernel = Mock(), Mock()
        kernel.CreateMutexW.return_value = 123
        with (
            patch.object(platform_windows.sys, "platform", "win32"),
            patch.object(platform_windows.ctypes, "WinDLL", side_effect=[shell, kernel], create=True),
        ):
            integration = platform_windows.WindowsIntegration()
            shell.SetCurrentProcessExplicitAppUserModelID.assert_called_once_with(platform_windows.APP_ID)
            kernel.CreateMutexW.assert_called_once_with(None, False, platform_windows.INSTALL_MUTEX)
            kernel.CloseHandle.assert_not_called()
            integration.close()
            integration.close()
            kernel.CloseHandle.assert_called_once_with(123)

    def test_missing_windows_library_does_not_prevent_app_startup(self):
        with (
            patch.object(platform_windows.sys, "platform", "win32"),
            patch.object(platform_windows.ctypes, "WinDLL", side_effect=OSError("unavailable"), create=True),
            self.assertLogs(platform_windows.logger, level="ERROR"),
        ):
            integration = platform_windows.WindowsIntegration()
            integration.close()

    @unittest.skipUnless(sys.platform == "win32", "Native mutex lifetime requires Windows")
    def test_native_mutex_is_visible_to_installer_until_handle_is_released(self):
        import ctypes

        name = f"Local\\Weaselware-test-{uuid.uuid4()}"
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenMutexW.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_wchar_p]
        kernel.OpenMutexW.restype = ctypes.c_void_p
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.CloseHandle.restype = ctypes.c_int
        with patch.object(platform_windows, "INSTALL_MUTEX", name):
            integration = platform_windows.WindowsIntegration()
        try:
            handle = kernel.OpenMutexW(0x00100000, False, name)
            self.assertTrue(handle)
            if handle:
                kernel.CloseHandle(handle)
        finally:
            integration.close()
        self.assertFalse(kernel.OpenMutexW(0x00100000, False, name))
