"""Launch Windows sources without sharing WSL's virtual environment.

Run with: py -V:PythonCore/3.13 launch_windows.py [application arguments]
Only Python's standard library is needed before uv installs the project.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

INSTALL_PYTHON = "winget install --id Python.Python.3.13 -e --source winget"
RUNTIME_PROBE = """
import ctypes, json, struct, sys, unicodedata
print(json.dumps({
    'platform': sys.platform, 'version': list(sys.version_info[:2]),
    'bits': struct.calcsize('P') * 8,
    'base': sys.base_prefix, 'prefix': sys.prefix,
}))
"""


class LaunchError(RuntimeError):
    pass


def registered_python() -> Path:
    """Select the PythonCore 3.13 installation using PEP 514, never uv discovery."""
    import winreg

    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for tag in ("3.13", "3.13-64"):
            try:
                with winreg.OpenKey(
                    hive,
                    rf"Software\Python\PythonCore\{tag}\InstallPath",
                    0,
                    winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
                ) as key:
                    try:
                        candidate = Path(winreg.QueryValueEx(key, "ExecutablePath")[0])
                    except FileNotFoundError:
                        candidate = Path(winreg.QueryValueEx(key, "")[0]) / "python.exe"
                if candidate.is_absolute() and candidate.is_file():
                    return candidate.resolve()
            except OSError:
                continue
    raise LaunchError("Python.org Python 3.13 (64-bit) is required. Install it with:\n" + INSTALL_PYTHON)


def windows_environment() -> Path:
    value = os.environ.get("LOCALAPPDATA", "")
    local = Path(value)
    if not value or not local.is_absolute() or local.drive.startswith("\\\\"):
        raise LaunchError("LOCALAPPDATA must point to a local Windows directory.")
    root = (local / "Weaselware").resolve()
    target = root / ".venv-psf313"
    if target.resolve() != target:
        raise LaunchError(f"The Windows environment is redirected to another directory: {target}")
    return target


def process_environment(python: Path, target: Path) -> dict[str, str]:
    env = dict(os.environ)
    for name in ("UV_MANAGED_PYTHON", "UV_NO_MANAGED_PYTHON", "VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH"):
        env.pop(name, None)
    env.update(
        UV_PYTHON=str(python),
        UV_PYTHON_PREFERENCE="only-system",
        UV_PYTHON_DOWNLOADS="never",
        UV_PROJECT_ENVIRONMENT=str(target),
    )
    return env


def runtime_info(python: Path, env: dict[str, str]) -> dict:
    try:
        result = subprocess.run(
            [str(python), "-I", "-c", RUNTIME_PROBE],
            env=env,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise LaunchError(f"Could not check the Python runtime at {python}:\n{error}") from error
    if result.returncode:
        detail = "\n".join(filter(None, (result.stderr.strip(), result.stdout.strip())))
        raise LaunchError(
            f"Python runtime check failed: {python}\n"
            "ctypes (including libffi-8.dll) and unicodedata must load before setup can continue.\n"
            "No dependency installation or automatic retry was started.\n" + detail
        )
    try:
        info = json.loads(result.stdout)
        valid = info["platform"] == "win32" and info["version"] == [3, 13] and info["bits"] == 64
        valid = valid and isinstance(info["base"], str) and isinstance(info["prefix"], str)
        valid = valid and Path(info["base"]).is_absolute() and Path(info["prefix"]).is_absolute()
    except (ValueError, KeyError, TypeError) as error:
        raise LaunchError(f"Python returned invalid runtime information: {python}") from error
    if not valid:
        raise LaunchError(f"A 64-bit Windows Python 3.13 runtime is required: {python}")
    return info


def checked_run(arguments: list[str], env: dict[str, str], project: Path, stage: str) -> None:
    try:
        code = subprocess.call(arguments, env=env, cwd=project)
    except OSError as error:
        raise LaunchError(f"{stage} could not start:\n{error}") from error
    if code:
        raise LaunchError(f"{stage} stopped with exit code {code}. See the original error above.")


def launch(project: Path, python: Path, target: Path, uv: str, arguments: list[str]) -> int:
    env = process_environment(python, target)
    # Fail before touching any environment if Windows rejects a Python dependency.
    print(f"Windows Python: {python}", flush=True)
    base = runtime_info(python, env)
    print(f"Windows environment: {target}", flush=True)
    if target.exists():
        if not (target / "pyvenv.cfg").is_file() or not (target / "Scripts" / "python.exe").is_file():
            raise LaunchError(
                f"The Windows environment is incomplete: {target}\nExisting files were preserved."
            )
    else:
        checked_run(
            [str(python), "-I", "-m", "venv", "--without-pip", str(target)],
            env,
            project,
            "Windows environment creation",
        )
    executable = target / "Scripts" / "python.exe"
    current = runtime_info(executable, env)
    if Path(current["base"]).resolve() != Path(base["base"]).resolve():
        raise LaunchError(
            f"The Windows environment belongs to a different Python installation: {target}\n"
            f"Expected: {base['base']}\nFound: {current['base']}\nExisting files were preserved."
        )
    if Path(current["prefix"]).resolve() != target.resolve():
        raise LaunchError(f"Python did not activate the expected Windows environment: {target}")
    checked_run(
        [uv, "sync", "--project", str(project), "--locked", "--no-dev", "--python", str(python)],
        env,
        project,
        "Dependency installation",
    )
    # Use the exact validated interpreter; uv run would perform another selection.
    try:
        return subprocess.call([str(executable), "-m", "weaselware", *arguments], env=env, cwd=project)
    except OSError as error:
        raise LaunchError(f"Weaselware could not start using {executable}:\n{error}") from error


def main(arguments: list[str] | None = None) -> int:
    try:
        if sys.platform != "win32":
            raise LaunchError("This launcher is for Windows. On Linux, use uv run python -m weaselware.")
        python = registered_python()
        uv = shutil.which("uv")
        if not uv:
            raise LaunchError("uv is required. Install it with: winget install --id astral-sh.uv -e")
        return launch(
            Path(__file__).resolve().parent,
            python,
            windows_environment(),
            uv,
            list(sys.argv[1:] if arguments is None else arguments),
        )
    except (LaunchError, OSError) as error:
        print(f"Weaselware could not start.\n{error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
