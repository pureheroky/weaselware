from __future__ import annotations

import importlib.util
import io
import json
import os
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import _support  # noqa: F401

SPEC = importlib.util.spec_from_file_location(
    "windows_launcher", Path(__file__).resolve().parents[1] / "launch_windows.py"
)
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


def result(base, prefix=None, **overrides):
    info = {
        "platform": "win32",
        "version": [3, 13],
        "bits": 64,
        "base": str(base),
        "prefix": str(base if prefix is None else prefix),
    }
    info.update(overrides)
    return types.SimpleNamespace(returncode=0, stdout=json.dumps(info), stderr="")


class WindowsLauncherTests(unittest.TestCase):
    def test_selects_pythoncore_registration_not_python_on_path(self):
        registry = Mock()
        registry.HKEY_CURRENT_USER, registry.HKEY_LOCAL_MACHINE = 1, 2
        registry.KEY_READ, registry.KEY_WOW64_64KEY = 0x20019, 0x100
        with tempfile.TemporaryDirectory() as temporary:
            executable = Path(temporary) / "Python 3.13" / "python.exe"
            executable.parent.mkdir()
            executable.touch()
            key = Mock()
            key.__enter__ = Mock(return_value=key)
            key.__exit__ = Mock(return_value=False)
            registry.OpenKey.return_value = key
            registry.QueryValueEx.return_value = (str(executable), 1)
            with patch.dict("sys.modules", winreg=registry):
                self.assertEqual(launcher.registered_python(), executable.resolve())
            registry.OpenKey.assert_called_once_with(
                1, r"Software\Python\PythonCore\3.13\InstallPath", 0, 0x20119
            )

    def test_missing_python_does_not_download_a_managed_runtime(self):
        registry = Mock()
        registry.KEY_READ, registry.KEY_WOW64_64KEY = 0x20019, 0x100
        registry.OpenKey.side_effect = FileNotFoundError()
        with (
            patch.dict("sys.modules", winreg=registry),
            self.assertRaisesRegex(launcher.LaunchError, "Python.org"),
        ):
            launcher.registered_python()

    def test_process_settings_override_inherited_managed_python_and_shared_venv(self):
        dirty = {
            "UV_PYTHON": "uv-python",
            "UV_PROJECT_ENVIRONMENT": "shared/.venv",
            "UV_PYTHON_PREFERENCE": "managed",
            "UV_PYTHON_DOWNLOADS": "automatic",
            "UV_MANAGED_PYTHON": "1",
            "UV_NO_MANAGED_PYTHON": "1",
            "VIRTUAL_ENV": "shared/.venv",
            "PYTHONHOME": "other-python",
            "PYTHONPATH": "other-packages",
        }
        with patch.dict(os.environ, dirty):
            env = launcher.process_environment(Path("chosen-python"), Path("local-windows-env"))
            self.assertEqual(os.environ["UV_PROJECT_ENVIRONMENT"], "shared/.venv")
        self.assertEqual(env["UV_PYTHON"], "chosen-python")
        self.assertEqual(env["UV_PROJECT_ENVIRONMENT"], "local-windows-env")
        self.assertEqual(env["UV_PYTHON_PREFERENCE"], "only-system")
        self.assertEqual(env["UV_PYTHON_DOWNLOADS"], "never")
        for key in ("UV_MANAGED_PYTHON", "UV_NO_MANAGED_PYTHON", "VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH"):
            self.assertNotIn(key, env)

    def test_environment_is_under_localappdata_instead_of_project(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, LOCALAPPDATA=temporary):
            self.assertEqual(
                launcher.windows_environment(), Path(temporary).resolve() / "Weaselware" / ".venv-psf313"
            )
        for value in ("", "relative-dir"):
            with patch.dict(os.environ, LOCALAPPDATA=value), self.assertRaises(launcher.LaunchError):
                launcher.windows_environment()

    def test_base_policy_block_stops_before_environment_or_dependency_changes(self):
        blocked = types.SimpleNamespace(
            returncode=1, stdout="", stderr="[WinError 4551] libffi-8.dll was blocked"
        )
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "new-environment"
            with (
                patch.object(launcher.subprocess, "run", return_value=blocked),
                patch.object(launcher.subprocess, "call") as run,
            ):
                with self.assertRaisesRegex(launcher.LaunchError, "4551") as caught:
                    launcher.launch(Path(temporary), Path("PythonCore/python.exe"), target, "uv.exe", [])
            run.assert_not_called()
            self.assertFalse(target.exists())
            self.assertIn("libffi-8.dll", str(caught.exception))

    def test_successful_launch_preserves_shared_linux_environment_and_passes_exact_arguments(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "Project with spaces"
            shared = project / ".venv" / "bin"
            shared.mkdir(parents=True)
            marker = shared / "keep-linux-python"
            marker.write_text("do not delete")
            base = root / "PythonCore"
            target = root / "LocalAppData" / "Weaselware" / ".venv-psf313"
            python = base / "python.exe"
            args = ["--page", "sensors", "--screenshot", "a path with spaces.png"]
            with (
                patch.object(
                    launcher.subprocess, "run", side_effect=[result(base), result(base, target)]
                ) as check,
                patch.object(launcher.subprocess, "call", side_effect=[0, 0, 0]) as run,
            ):
                self.assertEqual(launcher.launch(project, python, target, "uv.exe", args), 0)
            self.assertEqual(marker.read_text(), "do not delete")
            calls = run.call_args_list
            self.assertEqual(
                calls[0].args[0], [str(python), "-I", "-m", "venv", "--without-pip", str(target)]
            )
            self.assertEqual(
                calls[1].args[0],
                [
                    "uv.exe",
                    "sync",
                    "--project",
                    str(project),
                    "--locked",
                    "--no-dev",
                    "--python",
                    str(python),
                ],
            )
            self.assertEqual(
                calls[2].args[0], [str(target / "Scripts" / "python.exe"), "-m", "weaselware", *args]
            )
            self.assertEqual(check.call_count, 2)
            for call in calls:
                self.assertEqual(call.kwargs["env"]["UV_PROJECT_ENVIRONMENT"], str(target))
                self.assertEqual(call.kwargs["cwd"], project)
                self.assertNotIn("shell", call.kwargs)

    def test_existing_environment_is_reused_and_validated_before_sync(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target, base = root / "windows-env", root / "PythonCore"
            (target / "Scripts").mkdir(parents=True)
            (target / "Scripts" / "python.exe").touch()
            (target / "pyvenv.cfg").write_text("home = PythonCore")
            with (
                patch.object(launcher.subprocess, "run", side_effect=[result(base), result(base, target)]),
                patch.object(launcher.subprocess, "call", side_effect=[0, 0]) as run,
            ):
                self.assertEqual(launcher.launch(root, base / "python.exe", target, "uv.exe", []), 0)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args_list[0].args[0][1], "sync")

    def test_unc_project_path_and_spaces_are_passed_without_shell_quoting(self):
        project = Path(r"\\wsl.localhost\Ubuntu\home\user\Project with spaces")
        with tempfile.TemporaryDirectory() as temporary:
            base, target = Path(temporary) / "PythonCore", Path(temporary) / "Windows environment"
            with (
                patch.object(launcher.subprocess, "run", side_effect=[result(base), result(base, target)]),
                patch.object(launcher.subprocess, "call", side_effect=[0, 0, 17]) as run,
            ):
                self.assertEqual(
                    launcher.launch(project, base / "python.exe", target, "uv.exe", ["--page", "sensors"]), 17
                )
            self.assertIn(str(project), run.call_args_list[1].args[0])
            self.assertEqual(run.call_args.kwargs["cwd"], project)

    def test_blocked_environment_interpreter_stops_before_sync(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            base, target = root / "PythonCore", root / "Windows environment"
            blocked = types.SimpleNamespace(
                returncode=1, stdout="", stderr="[WinError 4551] Python was blocked"
            )
            with (
                patch.object(launcher.subprocess, "run", side_effect=[result(base), blocked]),
                patch.object(launcher.subprocess, "call", return_value=0) as run,
            ):
                with self.assertRaisesRegex(launcher.LaunchError, "4551"):
                    launcher.launch(root, base / "python.exe", target, "uv.exe", [])
            self.assertEqual(run.call_count, 1)  # Only standard-library venv creation.

    def test_partial_or_wrong_environment_is_preserved_instead_of_recreated(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target, base = root / "windows-env", root / "PythonCore"
            target.mkdir()
            marker = target / "keep-file"
            marker.write_text("preserved")
            with (
                patch.object(launcher.subprocess, "run", return_value=result(base)),
                patch.object(launcher.subprocess, "call") as run,
            ):
                with self.assertRaisesRegex(launcher.LaunchError, "incomplete"):
                    launcher.launch(root, base / "python.exe", target, "uv.exe", [])
            run.assert_not_called()
            (target / "Scripts").mkdir()
            (target / "Scripts" / "python.exe").touch()
            (target / "pyvenv.cfg").touch()
            with (
                patch.object(
                    launcher.subprocess, "run", side_effect=[result(base), result(root / "uv-python", target)]
                ),
                patch.object(launcher.subprocess, "call") as run,
            ):
                with self.assertRaisesRegex(launcher.LaunchError, "different Python"):
                    launcher.launch(root, base / "python.exe", target, "uv.exe", [])
            run.assert_not_called()
            self.assertEqual(marker.read_text(), "preserved")

    def test_sync_failure_never_starts_the_application(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            base, target = root / "PythonCore", root / "windows-env"
            with (
                patch.object(launcher.subprocess, "run", side_effect=[result(base), result(base, target)]),
                patch.object(launcher.subprocess, "call", side_effect=[0, 1]) as run,
            ):
                with self.assertRaisesRegex(launcher.LaunchError, "Dependency installation stopped"):
                    launcher.launch(root, base / "python.exe", target, "uv.exe", [])
            self.assertEqual(run.call_count, 2)

    def test_runtime_requires_windows_64_bit_python313_and_valid_json(self):
        with tempfile.TemporaryDirectory() as temporary:
            for overrides in ({"bits": 32}, {"platform": "linux"}, {"version": [3, 14]}):
                with (
                    patch.object(launcher.subprocess, "run", return_value=result(temporary, **overrides)),
                    self.assertRaises(launcher.LaunchError),
                ):
                    launcher.runtime_info(Path("python.exe"), {})
            for stdout in ("garbage", "null", "{}"):
                response = types.SimpleNamespace(returncode=0, stdout=stdout, stderr="")
                with (
                    patch.object(launcher.subprocess, "run", return_value=response),
                    self.assertRaises(launcher.LaunchError),
                ):
                    launcher.runtime_info(Path("python.exe"), {})

    def test_non_windows_main_does_not_probe_or_launch_anything(self):
        with (
            patch.object(launcher.sys, "platform", "linux"),
            patch.object(launcher, "registered_python") as select,
            redirect_stderr(io.StringIO()),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(launcher.main([]), 1)
        select.assert_not_called()
