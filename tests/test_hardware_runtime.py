from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

import _support  # noqa: F401

from weaselware.providers import hardware_runtime as runtime
from weaselware.providers.sensors import HardwareTelemetry, parse_sensors
from weaselware.providers.windows_security import PolicyBlockedError


def library_archive():
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("LibreHardwareMonitorLib.dll", b"library fixture")
        archive.writestr("dependency.dll", b"dependency fixture")
        archive.writestr("LibreHardwareMonitor.exe.config", "<configuration/>")
        archive.writestr("LibreHardwareMonitor.exe", b"must not be extracted")
        archive.writestr("driver.sys", b"must not be extracted")
        archive.writestr("Licenses/LICENSE", "license fixture")
    return data.getvalue()


class HardwareRuntimeTests(unittest.TestCase):
    def test_download_checks_pinned_checksum(self):
        with tempfile.TemporaryDirectory() as temporary:
            reader = runtime.HardwareRuntime(threading.Event())
            payload = library_archive()
            with (
                patch.object(runtime.urllib.request, "urlopen", return_value=io.BytesIO(payload)),
                patch.object(runtime, "ARCHIVE_SHA256", hashlib.sha256(payload).hexdigest()),
            ):
                reader._download(Path(temporary) / "good.zip")
            with patch.object(runtime.urllib.request, "urlopen", return_value=io.BytesIO(payload)):
                with self.assertRaisesRegex(OSError, "checksum"):
                    reader._download(Path(temporary) / "bad.zip")

    def test_extraction_rejects_parent_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with zipfile.ZipFile(root / "bad.zip", "w") as archive:
                archive.writestr("../escape.dll", "bad")
            with self.assertRaisesRegex(OSError, "unsafe path"):
                runtime.HardwareRuntime._extract(root / "bad.zip", root / "runtime")
            self.assertFalse((root / "escape.dll").exists())

    def test_prepares_locally_checks_protocol_and_reuses_without_another_download(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            compiler = root / "Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe"
            compiler.parent.mkdir(parents=True)
            compiler.touch()
            target = root / "local/hardware/version" / runtime.HELPER_NAME
            reader = runtime.HardwareRuntime(threading.Event())

            def run(arguments, timeout):
                if arguments[-1] == "--self-test":
                    return b'{"protocol":1}'
                output = next(a.removeprefix("/out:") for a in arguments if a.startswith("/out:"))
                Path(output).write_bytes(b"compiled bridge fixture")
                self.assertIn("/platform:x64", arguments)
                self.assertIn("/codepage:65001", arguments)
                return b""

            with (
                patch.dict(os.environ, {"SystemRoot": str(root / "Windows")}),
                patch.object(runtime, "helper_path", return_value=target),
                patch.object(
                    reader, "_download", side_effect=lambda p: p.write_bytes(library_archive())
                ) as download,
                patch.object(reader, "_run", side_effect=run),
            ):
                self.assertEqual(reader.ensure(Mock(), allow_build=True), target)
                self.assertEqual(reader.ensure(Mock()), target)
                download.assert_called_once()
            self.assertTrue(target.is_file())
            self.assertTrue((target.parent / "dependency.dll").is_file())
            self.assertTrue((target.parent / "Licenses/LICENSE").is_file())
            self.assertEqual(
                (target.parent / f"{runtime.HELPER_NAME}.config").read_text(), "<configuration/>"
            )
            self.assertFalse((target.parent / "LibreHardwareMonitor.exe").exists())
            self.assertFalse((target.parent / "driver.sys").exists())
            notice = json.loads((target.parent / "weaselware-runtime.json").read_text())
            self.assertEqual(notice["sha256"], runtime.ARCHIVE_SHA256)

    def test_bad_protocol_does_not_publish_incomplete_runtime(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            compiler = root / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
            compiler.parent.mkdir(parents=True)
            compiler.touch()
            target = root / "cache/version" / runtime.HELPER_NAME
            reader = runtime.HardwareRuntime(threading.Event())
            with (
                patch.dict(os.environ, {"SystemRoot": str(root)}),
                patch.object(runtime, "helper_path", return_value=target),
                patch.object(reader, "_download", side_effect=lambda p: p.write_bytes(library_archive())),
                patch.object(reader, "_run", return_value=b'{"protocol":99}'),
            ):
                with self.assertRaisesRegex(OSError, "protocol"):
                    reader.ensure(Mock(), allow_build=True)
            self.assertFalse(target.parent.exists())
            self.assertEqual(list(target.parent.parent.glob(".prepare-*")), [])

    def test_frozen_installation_never_downloads_a_missing_component(self):
        reader = runtime.HardwareRuntime(threading.Event())
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch.object(runtime, "helper_path", return_value=Path(temporary) / runtime.HELPER_NAME),
            patch.object(runtime.sys, "frozen", True, create=True),
            patch.object(reader, "_download") as download,
        ):
            with self.assertRaisesRegex(OSError, "Reinstall"):
                reader.ensure(Mock())
            download.assert_not_called()

    def test_cancelled_preparation_does_not_download(self):
        stop = threading.Event()
        stop.set()
        reader = runtime.HardwareRuntime(stop)
        with patch.object(reader, "_download") as download:
            with self.assertRaisesRegex(OSError, "cancelled"):
                reader.ensure(Mock())
            download.assert_not_called()

    def test_compiler_timeout_terminates_process(self):
        reader = runtime.HardwareRuntime(threading.Event())
        with self.assertRaisesRegex(OSError, "timed out"):
            reader._run([sys.executable, "-c", "import time; time.sleep(20)"], 0.05)
        self.assertIsNone(reader._process)

    def test_normal_source_launch_never_builds_or_downloads_a_missing_reader(self):
        telemetry = HardwareTelemetry(start=False)
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / runtime.HELPER_NAME
            payload = {"sensors": [{"key": "/intelcpu/0/temperature/0", "kind": "temperature", "value": 55}]}

            def read():
                telemetry._stop.set()
                return payload

            try:
                with (
                    patch("weaselware.providers.sensors.sys.platform", "win32"),
                    patch("weaselware.providers.sensors.helper_path", return_value=target),
                    patch.object(runtime.HardwareRuntime, "ensure") as prepare,
                    patch.object(telemetry, "_read_helper") as helper,
                    patch.object(
                        telemetry._sensor_queries, "run", side_effect=lambda script: read()
                    ) as fallback,
                    patch.object(telemetry._nvidia, "read", return_value=()),
                    patch.object(
                        telemetry._cpu, "read", side_effect=OSError("Direct reader access unavailable")
                    ),
                    patch.object(telemetry._board, "read", return_value=((), ())),
                    patch.object(telemetry._gpu, "read", return_value=()),
                ):
                    telemetry._sensor_loop()
                    prepare.assert_not_called()
                    helper.assert_not_called()
                    fallback.assert_called_once()
                self.assertEqual(telemetry.snapshot()[0][0].value, 55)
                self.assertTrue(telemetry.snapshot()[2])  # Missing direct-reader access remains explicit.
            finally:
                telemetry.close()

    def test_helper_error_is_preserved_if_windows_fallback_also_fails(self):
        telemetry = HardwareTelemetry(start=False)

        def fail_fallback(script):
            telemetry._stop.set()
            raise OSError("Compatibility query blocked")

        try:
            with (
                tempfile.TemporaryDirectory() as temporary,
                patch("weaselware.providers.sensors.sys.platform", "win32"),
                patch(
                    "weaselware.providers.sensors.helper_path",
                    return_value=Path(temporary) / runtime.HELPER_NAME,
                ),
                patch.object(Path, "is_file", return_value=True),
                patch.object(telemetry, "_read_helper", side_effect=OSError("Reader failed")),
                patch.object(telemetry._sensor_queries, "run", side_effect=fail_fallback),
                patch.object(telemetry._nvidia, "read", return_value=()),
                patch.object(telemetry._cpu, "read", return_value=((), ())),
                patch.object(telemetry._board, "read", return_value=((), ())),
                patch.object(telemetry._gpu, "read", return_value=()),
            ):
                telemetry._sensor_loop()
            self.assertIn("Reader failed", telemetry.snapshot()[2])
            self.assertIn("Compatibility query blocked", telemetry.snapshot()[2])
        finally:
            telemetry.close()

    def test_default_preparation_requires_explicit_developer_opt_in(self):
        reader = runtime.HardwareRuntime(threading.Event())
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch.object(runtime, "helper_path", return_value=Path(temporary) / runtime.HELPER_NAME),
            patch.object(reader, "_download") as download,
            patch.object(reader, "_run") as compile_reader,
        ):
            with self.assertRaisesRegex(OSError, "Automatic local compilation is disabled"):
                reader.ensure(Mock())
            download.assert_not_called()
            compile_reader.assert_not_called()

    def test_policy_error_identifies_the_actual_attempted_launch(self):
        reader = runtime.HardwareRuntime(threading.Event())
        error = OSError("Blocked")
        error.winerror = 4551
        for executable in (r"C:\Windows\Microsoft.NET\csc.exe", r"C:\Weaselware\Weaselware.Sensors.exe"):
            with patch.object(runtime.subprocess, "Popen", side_effect=error):
                with self.assertRaises(PolicyBlockedError) as caught:
                    reader._run([executable], 1)
            self.assertEqual(caught.exception.executable, executable)
            self.assertIn("Automatic retries have stopped", str(caught.exception))

    def test_policy_block_stops_helper_retries_but_gpu_readings_keep_updating(self):
        telemetry = HardwareTelemetry(start=False)
        frames = 0

        def finish_after_three_frames(timeout):
            nonlocal frames
            frames += 1
            if frames == 3:
                telemetry._stop.set()

        gpu = parse_sensors(
            {"sensors": [{"key": "/gpu-nvidia/0/temperature/0", "kind": "temperature", "value": 61}]}
        )
        try:
            with (
                patch("weaselware.providers.sensors.sys.platform", "win32"),
                patch.object(Path, "is_file", return_value=True),
                patch.object(
                    telemetry, "_read_helper", side_effect=PolicyBlockedError("reader.exe", 4551)
                ) as helper,
                patch.object(telemetry._sensor_queries, "run", return_value={"sensors": []}),
                patch.object(telemetry._nvidia, "read", return_value=gpu) as vendor,
                patch.object(telemetry._cpu, "read", return_value=((), ())),
                patch.object(telemetry._board, "read", return_value=((), ())),
                patch.object(telemetry._gpu, "read", return_value=()),
                patch.object(telemetry._stop, "wait", side_effect=finish_after_three_frames),
            ):
                telemetry._sensor_loop()
            helper.assert_called_once()
            self.assertEqual(vendor.call_count, 3)
            self.assertEqual(telemetry.snapshot()[0][0].value, 61)
            self.assertIn("4551", telemetry.snapshot()[2])
            self.assertNotIn("retry automatically", telemetry.snapshot()[2])
        finally:
            telemetry.close()

    def test_wmi_sensor_groups_feed_cpu_and_gpu_temperature_summaries(self):
        sensors = parse_sensors(
            {
                "sensors": [
                    {
                        "key": "root/LibreHardwareMonitor//intelcpu/0/temperature/0",
                        "kind": "temperature",
                        "value": 55,
                    },
                    {
                        "key": "root/LibreHardwareMonitor//gpu-nvidia/0/temperature/0",
                        "kind": "temperature",
                        "value": 65,
                    },
                ]
            }
        )
        self.assertEqual([s.group for s in sensors], ["Cpu", "Gpu"])
