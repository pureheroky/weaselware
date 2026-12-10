"""Exercise the production collector with an explicit OS double; no external dependency needed."""

from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import _support  # noqa: F401


class AccessDenied(Exception):
    pass


class NoSuchProcess(Exception):
    pass


class ZombieProcess(NoSuchProcess):
    pass


class SamplingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = types.ModuleType("psutil")
        cls.fake.AccessDenied = AccessDenied
        cls.fake.NoSuchProcess = NoSuchProcess
        cls.fake.ZombieProcess = ZombieProcess
        cls.fake.process_iter = Mock()
        path = Path(__file__).resolve().parents[1] / "src/weaselware/providers/system.py"
        spec = importlib.util.spec_from_file_location("weaselware.providers._sampling_test", path)
        cls.module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"psutil": cls.fake}):
            spec.loader.exec_module(cls.module)

    def setUp(self):
        self.fake.process_iter.reset_mock()
        self.collector = self.module.SystemCollector.__new__(self.module.SystemCollector)
        self.collector.logical_cpus = 8
        self.collector.previous_processes = {}
        self.collector.metadata = {}
        self.process = Mock(pid=123)
        self.process.oneshot.side_effect = lambda: nullcontext()
        self.process.create_time.return_value = 100.0
        self.process.name.return_value = "test.exe"
        self.process.cpu_times.return_value = SimpleNamespace(user=2.0, system=0.0)
        self.process.memory_info.return_value = SimpleNamespace(rss=1024)
        self.process.num_threads.return_value = 4
        self.process.status.return_value = "running"
        self.process.io_counters.return_value = SimpleNamespace(read_bytes=1024, write_bytes=2048)
        self.process.username.return_value = "user"
        self.process.exe.return_value = "C:\\test.exe"
        self.process.cmdline.return_value = ["test.exe", "--flag"]
        self.fake.process_iter.return_value = [self.process]

    def sample(self, at):
        with patch.object(self.module.time, "monotonic", return_value=at):
            return self.collector._processes()

    def test_new_process_has_unknown_rates_but_known_memory(self):
        processes, restricted = self.sample(10)
        self.assertIsNone(processes[0].cpu)
        self.assertIsNone(processes[0].read_bps)
        self.assertEqual(processes[0].memory, 1024)
        self.assertEqual(restricted, 0)
        self.fake.process_iter.cache_clear.assert_called_once()

    def test_cpu_normalizes_to_total_capacity_and_io_to_elapsed_time(self):
        self.sample(10)
        self.process.cpu_times.return_value = SimpleNamespace(user=4.0, system=0.0)
        self.process.io_counters.return_value = SimpleNamespace(read_bytes=3072, write_bytes=6144)
        processes, _ = self.sample(12)
        self.assertEqual(processes[0].cpu, 12.5)
        self.assertEqual(processes[0].read_bps, 1024)
        self.assertEqual(processes[0].write_bps, 2048)

    def test_reused_pid_does_not_inherit_rate_baselines_or_metadata(self):
        self.sample(10)
        self.process.create_time.return_value = 101.0
        self.process.name.return_value = "new.exe"
        self.process.exe.return_value = "C:\\new.exe"
        processes, _ = self.sample(12)
        self.assertIsNone(processes[0].cpu)
        self.assertIsNone(processes[0].io_bps)
        self.assertEqual(processes[0].path, "C:\\new.exe")
        self.assertNotIn((123, 100), self.collector.metadata)

    def test_partial_access_preserves_other_metrics(self):
        self.sample(10)
        self.process.memory_info.side_effect = AccessDenied()
        self.process.username.side_effect = AccessDenied()
        processes, restricted = self.sample(12)
        self.assertEqual(processes[0].name, "test.exe")
        self.assertEqual(processes[0].cpu, 0)
        self.assertIsNone(processes[0].memory)
        self.assertEqual(restricted, 1)

    def test_metadata_fields_are_read_independently(self):
        self.process.username.side_effect = AccessDenied()
        processes, _ = self.sample(10)
        self.assertEqual(processes[0].path, "C:\\test.exe")
        self.assertEqual(processes[0].command, "test.exe --flag")
        self.assertEqual(processes[0].user, "")

    def test_missing_creation_time_never_establishes_a_rate_baseline(self):
        self.process.create_time.side_effect = AccessDenied()
        self.sample(10)
        self.assertEqual(self.collector.previous_processes, {})
        processes, restricted = self.sample(12)
        self.assertIsNone(processes[0].cpu)
        self.assertEqual(restricted, 1)

    def test_process_exit_during_sampling_cleans_up_metadata(self):
        self.sample(10)
        self.process.cpu_times.side_effect = NoSuchProcess()
        processes, _ = self.sample(12)
        self.assertEqual(processes, ())
        self.assertEqual(self.collector.metadata, {})

    def test_missing_io_does_not_erase_cpu_or_memory(self):
        self.process.io_counters.side_effect = AccessDenied()
        processes, restricted = self.sample(10)
        self.assertEqual(processes[0].memory, 1024)
        self.assertIsNone(processes[0].io_bps)
        self.assertEqual(restricted, 1)
