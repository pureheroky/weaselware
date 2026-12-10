from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import _support  # noqa: F401

from weaselware.providers import nvidia
from weaselware.providers.windows_security import PolicyBlockedError


class NvidiaTests(unittest.TestCase):
    def test_multiple_gpus_quoted_names_and_unavailable_fields(self):
        readings = nvidia.parse_nvidia(
            'GPU-aaa, "NVIDIA GPU, example", 61, 43, 4096, 12288, 125.5, 1800, 0\n'
            "GPU-bbb, NVIDIA Laptop, 47, 2, 1024, 8192, [N/A], 300, [Not Supported]\n"
        )
        self.assertEqual(len(readings), 12)
        self.assertEqual(readings[0].device, "NVIDIA GPU, example")
        self.assertEqual(readings[2].value, 4)
        self.assertEqual(readings[3].value, 12)
        self.assertEqual(readings[6].name, "Fan duty")
        self.assertEqual(readings[6].value, 0)
        self.assertEqual(readings[6].unit, "%")
        self.assertTrue(all(s.group == "GpuNvidia" for s in readings))
        self.assertEqual(len({s.key for s in readings}), 12)

    def test_malformed_and_nonfinite_data_do_not_turn_into_fake_zero_values(self):
        self.assertEqual(nvidia.parse_nvidia("bad,row\n"), ())
        self.assertEqual(nvidia.parse_nvidia("GPU-1, Test, nan, 101, N/A, -1, inf, -1, 200"), ())

    def test_missing_vendor_utility_does_not_launch_a_process(self):
        reader = nvidia.NvidiaSensors()
        with (
            patch.object(nvidia, "utility_path", return_value=None),
            patch.object(nvidia.subprocess, "Popen") as launch,
        ):
            self.assertEqual(reader.read(), ())
            launch.assert_not_called()

    def test_only_read_only_query_arguments_are_used(self):
        process = Mock(returncode=0)
        process.communicate.return_value = (b"GPU-1, Example, 50, 20, 1024, 8192, 80, 1200, 30", b"")
        reader = nvidia.NvidiaSensors()
        with (
            patch.object(nvidia, "utility_path", return_value=Path("driver/nvidia-smi.exe")),
            patch.object(nvidia.subprocess, "Popen", return_value=process) as launch,
        ):
            self.assertEqual(reader.read()[0].value, 50)
            arguments = launch.call_args.args[0]
            self.assertEqual(arguments[1], "--query-gpu=" + ",".join(nvidia.FIELDS))
            self.assertEqual(arguments[2], "--format=csv,noheader,nounits")
            self.assertEqual(len(arguments), 3)
        reader.close()

    def test_policy_block_is_not_retried(self):
        reader = nvidia.NvidiaSensors()
        error = OSError("Blocked")
        error.winerror = 4551
        with (
            patch.object(nvidia, "utility_path", return_value=Path("driver/nvidia-smi.exe")),
            patch.object(nvidia.subprocess, "Popen", side_effect=error) as launch,
        ):
            for _ in range(30):
                try:
                    reader.read()
                except PolicyBlockedError as blocked:
                    self.assertIsNot(blocked, reader._blocked)
                    self.assertEqual(str(blocked), str(reader._blocked))
                else:
                    self.fail("The policy block was lost")
                self.assertIsNone(reader._blocked.__traceback__)
            launch.assert_called_once()

    def test_source_directory_and_path_do_not_supply_the_vendor_executable(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "nvidia-smi.exe").touch()
            with patch.dict(
                os.environ,
                {
                    "SystemRoot": str(root / "Windows"),
                    "ProgramW6432": "",
                    "ProgramFiles": "",
                    "PATH": str(root),
                },
            ):
                self.assertIsNone(nvidia.utility_path())

    def test_hung_vendor_query_is_terminated(self):
        process = Mock()
        process.communicate.side_effect = [subprocess.TimeoutExpired("nvidia-smi", 8), (b"", b"")]
        reader = nvidia.NvidiaSensors()
        with (
            patch.object(nvidia, "utility_path", return_value=Path("driver/nvidia-smi.exe")),
            patch.object(nvidia.subprocess, "Popen", return_value=process),
        ):
            with self.assertRaisesRegex(OSError, "timed out"):
                reader.read()
        process.kill.assert_called_once()
        self.assertIsNone(reader._process)
