from __future__ import annotations

import importlib.util
import sys
import time
import unittest

import _support  # noqa: F401

HAS_PSUTIL = importlib.util.find_spec("psutil") is not None


@unittest.skipUnless(HAS_PSUTIL, "psutil is not installed")
class LiveCollectorTests(unittest.TestCase):
    def test_collects_real_os_metrics(self):
        from weaselware.providers.system import SystemCollector

        collector = SystemCollector()
        try:
            time.sleep(0.1)
            sample = collector.sample()
            self.assertFalse(sample.demo)
            self.assertGreater(sample.memory_total, 0)
            self.assertTrue(0 <= sample.cpu <= 100)
            self.assertTrue(sample.cores)
            self.assertTrue(sample.processes)
            self.assertGreater(sample.uptime, 0)
            self.assertTrue(all(p.cpu is None or 0 <= p.cpu <= 100 for p in sample.processes))
        finally:
            collector.close()


@unittest.skipUnless(sys.platform == "win32", "Windows PDH integration requires Windows")
class NativeWindowsTests(unittest.TestCase):
    def test_pdh_produces_physical_drive_metrics(self):
        from weaselware.providers.windows import WindowsCounters

        counters = WindowsCounters()
        try:
            time.sleep(1.05)
            disks, pages = counters.sample()
            self.assertTrue(disks, "No physical disk instances returned by PDH")
            self.assertTrue(any(d.active is not None for d in disks), "No valid active time counter")
            self.assertTrue(all(d.active is None or 0 <= d.active <= 100 for d in disks))
            self.assertIsNotNone(pages)
        finally:
            counters.close()
