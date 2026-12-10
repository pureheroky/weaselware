"""Explicit developer build of the sensor bridge; never used automatically by the GUI.

Frozen releases use their signed, bundled helper and never download executable code.
An opt-in developer build can fetch verified libraries and compile our C# bridge.
Local compilation does not produce trusted code signatures for Application Control.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from importlib.resources import files
from pathlib import Path, PurePosixPath

from .windows_security import PolicyBlockedError, is_policy_block

VERSION = "0.9.6"
ARCHIVE_URL = f"https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases/download/v{VERSION}/LibreHardwareMonitor.zip"
# Published on the upstream v0.9.6 release's expanded assets page.
ARCHIVE_SHA256 = "086d9f1b5a99e643edc2cfaaac16051685b551e4c5ac0b32a57c58c0e529c001"
HELPER_NAME = "Weaselware.Sensors.exe"
MISSING_READER = (
    "The full hardware sensor reader is not installed. Use a Weaselware build with a trusted, "
    "bundled sensor component. Automatic local compilation is disabled because Windows "
    "Application Control can reject locally generated executables. Available Windows and "
    "GPU-driver readings are still collected."
)


def bridge_source() -> bytes:
    return files("weaselware").joinpath("assets", "hardware", "Program.cs").read_bytes()


def helper_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "hardware" / HELPER_NAME
    built = Path(__file__).resolve().parents[3] / "build" / "hardware" / HELPER_NAME
    if built.is_file():
        return built
    root = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".cache")))
    revision = hashlib.sha256(bridge_source()).hexdigest()[:12]
    return root / "Weaselware" / "hardware" / f"lhm-{VERSION}-{revision}" / HELPER_NAME


class HardwareRuntime:
    def __init__(self, stop: threading.Event):
        self.stop = stop
        self._lock = threading.Lock()
        self._process = None

    def _check_stopped(self):
        if self.stop.is_set():
            raise OSError("Sensor preparation was cancelled.")

    def _download(self, target: Path):
        self._check_stopped()
        request = urllib.request.Request(ARCHIVE_URL, headers={"User-Agent": "Weaselware/0.1"})
        digest = hashlib.sha256()
        deadline = time.monotonic() + 90
        total = 0
        with urllib.request.urlopen(request, timeout=10) as response, target.open("wb") as stream:
            while True:
                self._check_stopped()
                if time.monotonic() > deadline:
                    raise OSError("Sensor library download timed out. Check your internet connection.")
                data = response.read(64 * 1024)
                if not data:
                    break
                total += len(data)
                if total > 32 * 1024 * 1024:
                    raise OSError("Sensor library download exceeded its size limit.")
                digest.update(data)
                stream.write(data)
        if digest.hexdigest() != ARCHIVE_SHA256:
            raise OSError("Sensor library checksum did not match. The downloaded file was not used.")

    @staticmethod
    def _extract(archive: Path, destination: Path):
        try:
            with zipfile.ZipFile(archive) as source:
                entries = source.infolist()
                if len(entries) > 2000 or sum(e.file_size for e in entries) > 128 * 1024 * 1024:
                    raise OSError("Sensor library archive exceeded its extraction limit.")
                for entry in entries:
                    path = PurePosixPath(entry.filename.replace("\\", "/"))
                    if path.is_absolute() or ".." in path.parts or ":" in str(path):
                        raise OSError("Sensor library archive contains an unsafe path.")
                    if entry.is_dir():
                        continue
                    # Do not unpack upstream applications, installers or kernel drivers.
                    if path.suffix.lower() not in {".dll", ".config", ".json", ".txt", ".bin"} and not any(
                        token in path.name.upper() for token in ("LICENSE", "COPYING", "NOTICE")
                    ):
                        continue
                    target = destination.joinpath(*path.parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with source.open(entry) as reader, target.open("wb") as writer:
                        shutil.copyfileobj(reader, writer)
        except zipfile.BadZipFile as error:
            raise OSError("The sensor library download is not a valid archive.") from error

    def _run(self, arguments: list[str], timeout: float):
        with self._lock:
            self._check_stopped()
            try:
                process = subprocess.Popen(
                    arguments,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError as error:
                if is_policy_block(error):
                    raise PolicyBlockedError(arguments[0], error.winerror) from error
                raise
            self._process = process
        try:
            try:
                output, _ = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                raise OSError("Sensor component preparation timed out.") from None
            self._check_stopped()
            if process.returncode:
                detail = output.decode("utf-8", errors="replace").strip()[-1500:]
                raise OSError(f"Sensor component preparation failed: {detail or process.returncode}")
            return output
        finally:
            with self._lock:
                self._process = None

    def ensure(self, progress, *, allow_build: bool = False) -> Path:
        self._check_stopped()
        target = helper_path()
        if target.is_file():
            return target
        if getattr(sys, "frozen", False):
            raise OSError("The sensor component is missing from this installation. Reinstall Weaselware.")
        if not allow_build:
            raise OSError(MISSING_READER)
        windows = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        compiler = windows / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
        if not compiler.is_file():
            raise OSError("Sensor preparation requires Windows .NET Framework 4.7.2 or newer.")
        target.parent.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".prepare-", dir=target.parent.parent) as temporary:
            work = Path(temporary)
            archive = work / "libraries.zip"
            progress("Preparing sensors: downloading the verified hardware library (first launch only)…")
            self._download(archive)
            self._check_stopped()
            extracted = work / "libraries"
            self._extract(archive, extracted)
            libraries = list(extracted.rglob("LibreHardwareMonitorLib.dll"))
            if len(libraries) != 1:
                raise OSError("Sensor archive does not contain the expected hardware library.")
            runtime = libraries[0].parent
            source = work / "Program.cs"
            source.write_bytes(bridge_source())
            app_icon = work / "weaselware.ico"
            app_icon.write_bytes(files("weaselware").joinpath("assets", "weaselware.ico").read_bytes())
            executable = runtime / HELPER_NAME
            progress("Preparing sensors: building the local reader…")
            self._run(
                [
                    str(compiler),
                    "/nologo",
                    "/target:exe",
                    "/platform:x64",
                    "/optimize+",
                    "/codepage:65001",
                    f"/out:{executable}",
                    f"/win32icon:{app_icon}",
                    f"/reference:{libraries[0]}",
                    "/reference:System.Web.Extensions.dll",
                    "/reference:System.Core.dll",
                    str(source),
                ],
                45,
            )
            upstream_config = runtime / "LibreHardwareMonitor.exe.config"
            config = runtime / f"{HELPER_NAME}.config"
            if upstream_config.is_file():
                shutil.copyfile(upstream_config, config)
            else:
                config.write_text(
                    '<configuration><startup><supportedRuntime version="v4.0" '
                    'sku=".NETFramework,Version=v4.7.2"/></startup></configuration>',
                    encoding="utf-8",
                )
            progress("Preparing sensors: checking the reader…")
            payload = json.loads(self._run([str(executable), "--self-test"], 15).decode("utf-8-sig"))
            if not isinstance(payload, dict) or payload.get("protocol") != 1:
                raise OSError("The sensor component failed its protocol check.")
            (runtime / "weaselware-runtime.json").write_text(
                json.dumps({"library": VERSION, "url": ARCHIVE_URL, "sha256": ARCHIVE_SHA256}),
                encoding="utf-8",
            )
            self._check_stopped()
            try:
                runtime.rename(target.parent)
            except OSError:
                if not target.is_file():
                    raise
        return target

    def close(self):
        with self._lock:
            if self._process is not None:
                try:
                    self._process.kill()
                except OSError:
                    pass


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Check the reader or explicitly build an unsigned developer copy."
    )
    parser.add_argument(
        "--build",
        action="store_true",
        help="Build an unsigned reader for a development machine; Windows may block it",
    )
    args = parser.parse_args()
    if sys.platform != "win32":
        raise SystemExit("Hardware reader preparation requires Windows.")
    runtime = HardwareRuntime(threading.Event())
    try:
        print(f"Sensor reader located: {runtime.ensure(print, allow_build=args.build)}")
    except (OSError, ValueError) as error:
        raise SystemExit(f"Sensor setup failed: {error}") from error
    finally:
        runtime.close()
