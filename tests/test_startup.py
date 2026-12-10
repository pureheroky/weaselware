from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import _support  # noqa: F401


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 is not installed")
class StartupTests(unittest.TestCase):
    def test_smoke_test_fails_when_collector_never_delivers_a_sample(self):
        # A visible window alone must not make a broken packaged collector pass CI.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = """
import os
from unittest.mock import patch
from PySide6.QtCore import QSettings
from weaselware.app import main
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, os.environ['XDG_CONFIG_HOME'])
with (
    patch('weaselware.app.QStandardPaths.writableLocation', return_value=os.environ['XDG_DATA_HOME']),
    patch('weaselware.worker.MonitorWorker.run', new=lambda self: None),
    patch('weaselware.app.SMOKE_TIMEOUT_MS', 1000),
):
    raise SystemExit(main(['--smoke-test']))
"""
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
            env.update(
                XDG_CONFIG_HOME=str(root / "config"),
                XDG_DATA_HOME=str(root / "data"),
                APPDATA=str(root / "roaming"),
                LOCALAPPDATA=str(root / "local"),
                PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"),
            )
            result = subprocess.run(
                [sys.executable, "-c", script], env=env, capture_output=True, text=True, timeout=30
            )
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
