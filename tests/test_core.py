from __future__ import annotations

import csv
import io
import json
import math
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import _support  # noqa: F401

from weaselware.diagnostics import diagnose
from weaselware.formatting import duration, number, percent, size
from weaselware.history import History
from weaselware.models import DiskSample, NetworkSample, ProcessSample
from weaselware.providers.demo import DemoCollector
from weaselware.providers.windows import CounterValue, disk_samples
from weaselware.rates import delta_rate
from weaselware.reports import metrics_csv, processes_csv, report_json, save_atomic


class RateTests(unittest.TestCase):
    def test_rate_uses_elapsed_time(self):
        self.assertEqual(delta_rate(4096, 1024, 1.5), 2048)

    def test_zero_activity_is_valid(self):
        self.assertEqual(delta_rate(1024, 1024, 1), 0)

    def test_counter_reset_is_missing(self):
        self.assertIsNone(delta_rate(10, 1000, 1))

    def test_invalid_baselines_are_missing(self):
        for current, previous, dt in (
            (100, 10, 0),
            (100, 10, -1),
            (-1, -2, 1),
            (10, -1, 1),
            (math.inf, 0, 1),
            (10, 1, math.nan),
        ):
            with self.subTest(current=current, previous=previous, dt=dt):
                self.assertIsNone(delta_rate(current, previous, dt))


class FormattingTests(unittest.TestCase):
    def test_english_binary_units(self):
        self.assertEqual(size(1024), "1.0 KiB")
        self.assertEqual(size(1024**3, rate=True), "1.0 GiB/s")
        self.assertEqual(size(0), "0 B")

    def test_unknown_values_are_not_zero(self):
        self.assertEqual(size(None), "—")
        self.assertEqual(percent(None), "—")
        self.assertEqual(number(None), "—")

    def test_duration(self):
        self.assertEqual(duration(90060), "1d 01:01")


class WindowsMappingTests(unittest.TestCase):
    def test_active_time_inverts_idle_and_latency_converts_to_ms(self):
        disks = disk_samples(
            {
                "idle": {"0 C:": 5},
                "latency": {"0 C:": 0.045},
                "read": {"0 C:": 1048576},
                "queue": {"0 C:": 2.5},
            }
        )
        self.assertEqual(len(disks), 1)
        self.assertEqual(disks[0].active, 95)
        self.assertEqual(disks[0].latency_ms, 45)
        self.assertEqual(disks[0].read_bps, 1048576)
        self.assertEqual(disks[0].queue, 2.5)
        self.assertIsNone(disks[0].write_bps)

    def test_total_is_never_double_counted(self):
        disks = disk_samples({"idle": {"_Total": 30, "0 C:": 10, "1 D:": 90}})
        self.assertEqual([d.key for d in disks], ["0 C:", "1 D:"])

    def test_missing_and_nonfinite_are_not_fabricated(self):
        disks = disk_samples({"read": {"0 C:": math.nan}, "latency": {"0 C:": math.inf}})
        self.assertIsNone(disks[0].active)
        self.assertIsNone(disks[0].read_bps)
        self.assertIsNone(disks[0].latency_ms)
        self.assertEqual(disk_samples({}), ())

    def test_physical_active_time_is_bounded(self):
        disks = disk_samples({"idle": {"0": 101, "1": -1}})
        self.assertEqual([d.active for d in disks], [0, 100])

    def test_ctypes_status_has_correct_width_and_union_alignment(self):
        import ctypes

        self.assertEqual(CounterValue.status.offset, 0)
        self.assertEqual(CounterValue.value.offset, 8)
        self.assertEqual(ctypes.sizeof(CounterValue), 16)


class ModelsTests(unittest.TestCase):
    def test_process_io_missing_is_not_zero(self):
        self.assertIsNone(ProcessSample(1, 1, "test", read_bps=5).io_bps)
        self.assertEqual(ProcessSample(1, 1, "test", read_bps=5, write_bps=10).io_bps, 15)

    def test_process_identity_includes_creation_time(self):
        self.assertNotEqual(ProcessSample(1, 1, "a").identity, ProcessSample(1, 2, "b").identity)

    def test_network_missing_and_zero_are_distinct(self):
        sample = replace(DemoCollector().sample(0), networks=())
        self.assertIsNone(sample.receive_bps)
        sample = replace(sample, networks=(NetworkSample("test", 0, 1),))
        self.assertEqual(sample.receive_bps, 0)


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.sample = DemoCollector().sample(0)

    def test_busy_slow_disk_explains_waiting(self):
        finding = next(f for f in diagnose(self.sample) if f.key == "disk:0 C:")
        self.assertEqual(finding.level, "critical")
        self.assertIn("low transfer rate", finding.explanation)
        self.assertIn("38.0 ms", finding.evidence)

    def test_busy_high_throughput_is_distinguished(self):
        disk = DiskSample("0", "Disk 0", 99, 100 * 1024**2, 0, 1, 1, 100)
        findings = diagnose(replace(self.sample, disks=(disk,)))
        self.assertEqual(findings[0].title, "Heavy data transfer")

    def test_missing_latency_is_not_diagnosed_as_slow_response(self):
        disk = DiskSample("0", "Disk 0", 99, 0, 0)
        self.assertEqual(diagnose(replace(self.sample, disks=(disk,)))[0].title, "High disk active time")

    def test_no_io_does_not_trigger_latency_finding(self):
        disk = DiskSample("0", "Disk 0", 0, 0, 0, 100, 0, 0)
        self.assertEqual(diagnose(replace(self.sample, disks=(disk,)))[0].level, "ok")

    def test_memory_pressure_and_page_input(self):
        sample = replace(self.sample, disks=(), memory_percent=96, pages_in=200)
        finding = diagnose(sample)[0]
        self.assertEqual(finding.level, "critical")
        self.assertIn("memory-mapped", finding.explanation)

    def test_cpu_leader_uses_measured_values(self):
        processes = (ProcessSample(1, 1, "lower.exe", cpu=10), ProcessSample(2, 2, "leader.exe", cpu=50))
        sample = replace(self.sample, cpu=90, disks=(), processes=processes)
        self.assertIn("leader.exe (50.0%)", diagnose(sample)[0].evidence)

    def test_unknown_cpu_is_not_presented_as_a_leader(self):
        sample = replace(self.sample, cpu=90, disks=(), processes=(ProcessSample(1, 1, "unknown.exe"),))
        self.assertNotIn("top process", diagnose(sample)[0].evidence)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.provider = DemoCollector()
        # Exact boundary samples must not depend on host uptime: adding offsets
        # across a floating-point exponent boundary can round 60 seconds upward.
        self.provider.started = 1000.0

    def test_time_window_is_independent_of_sampling_rate(self):
        history = History(seconds=60)
        for t in (0, 0.5, 1, 30, 60, 61):
            history.append(self.provider.sample(t))
        self.assertEqual(len(history.samples), 4)
        self.assertEqual(len(history.window(1)), 2)

    def test_process_lists_do_not_accumulate_in_history(self):
        history = History()
        history.append(self.provider.sample(0))
        self.assertEqual(history.samples[-1].processes, ())

    def test_cached_windows_stay_current_after_new_data_and_expiry(self):
        history = History(seconds=1800)
        history.append(self.provider.sample(0))
        first = history.window(60)
        history.append(self.provider.sample(1))
        self.assertEqual(len(history.window(60)), 2)
        self.assertEqual(len(first), 1)
        history.append(self.provider.sample(1801))
        self.assertEqual(history.window(60), (history.samples[-1],))
        self.assertEqual(len(history.samples), 2)

    def test_continuous_condition_deduplicates_and_rearms(self):
        history = History()
        for t in (0, 1, 2):
            sample = replace(self.provider.sample(t), disks=(DiskSample("0", "Disk 0", 99),))
            history.append(sample)
        self.assertEqual(len(history.events), 1)
        history.append(replace(self.provider.sample(3), disks=()))
        history.append(sample)
        self.assertEqual(len(history.events), 2)

    def test_event_history_is_bounded(self):
        history = History()
        for t in range(110):
            history.append(replace(self.provider.sample(t), disks=(DiskSample(str(t), str(t), 99),)))
        self.assertEqual(len(history.events), 100)


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.sample = DemoCollector().sample(0)
        self.history = History()
        self.history.append(self.sample)

    def test_metrics_csv_has_a_row_per_drive(self):
        rows = list(csv.DictReader(io.StringIO(metrics_csv(self.history))))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["disk_source"], "Demo")
        self.assertEqual(rows[0]["demo"], "True")

    def test_metrics_csv_includes_samples_without_disks(self):
        history = History()
        history.append(replace(self.sample, disks=()))
        rows = list(csv.DictReader(io.StringIO(metrics_csv(history))))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["disk_active_percent"], "")

    def test_report_contains_provenance_and_nulls(self):
        sample = replace(self.sample, pages_in=None)
        report = json.loads(report_json(sample, self.history))
        self.assertTrue(report["current"]["demo"])
        self.assertIsNone(report["current"]["pages_in"])
        self.assertEqual(report["history"][0]["processes"], [])
        self.assertEqual(len(report["current"]["processes"]), 10)

    def test_process_csv_round_trip_and_formula_escaping(self):
        process = ProcessSample(1, 2, '=HYPERLINK("test")', command="one\ntwo,three")
        report = processes_csv(replace(self.sample, processes=(process,)))
        row = next(csv.DictReader(io.StringIO(report)))
        self.assertTrue(row["name"].startswith("'="))
        self.assertEqual(row["command"], "one\ntwo,three")
        self.assertEqual(row["io_read_Bps"], "")

    def test_atomic_save_and_excel_encoding(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.csv"
            save_atomic(path, "a,b\n1,2\n", csv_file=True)
            self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf"))
            save_atomic(path, "new")
            self.assertEqual(path.read_text(), "new")

    def test_failed_replace_preserves_previous_report(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            path.write_text("old")
            with patch("weaselware.reports.os.replace", side_effect=OSError("denied")):
                with self.assertRaises(OSError):
                    save_atomic(path, "new")
            self.assertEqual(path.read_text(), "old")
            self.assertEqual(list(Path(directory).iterdir()), [path])


if __name__ == "__main__":
    unittest.main()
