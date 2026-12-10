from __future__ import annotations

import subprocess
import sys
import threading
import unittest
from unittest.mock import Mock, patch

import _support  # noqa: F401

from weaselware.models import InfoSection, SystemInfo
from weaselware.providers import inventory


def fallback():
    return SystemInfo(
        1,
        "Test OS",
        (
            InfoSection("os", "Operating system", (("System", "Fallback OS"),)),
            InfoSection("cpu", "Processor", (("Model", "Fallback CPU"),)),
            InfoSection("memory", "Memory", (("Usable RAM", "32.0 GiB"),)),
        ),
    )


def payload():
    return {
        "os": [
            {
                "Caption": "Windows 11 Pro",
                "Version": "10.0",
                "BuildNumber": "26100",
                "OSArchitecture": "64-bit",
            }
        ],
        "cpu": [
            {"Name": "CPU A", "NumberOfCores": 8, "NumberOfLogicalProcessors": 16},
            {"Name": "CPU B", "NumberOfCores": 8, "NumberOfLogicalProcessors": 16},
        ],
        "memory": [
            {
                "DeviceLocator": "DIMM A2",
                "Capacity": 17179869184,
                "ConfiguredClockSpeed": 3200,
                "PartNumber": "MOD-16",
            }
        ],
        "board": {"Manufacturer": "To Be Filled By O.E.M.", "Product": None},
        "graphics": [{"Name": "GPU A", "DriverVersion": "1.2.3"}],
        "disks": [{"Index": 0, "Model": "SSD", "Size": "1099511627776", "InterfaceType": "SCSI"}],
        "notes": ["One class unavailable"],
    }


def event_row(record_id=1, log="System", hour=12, **changes):
    row = {
        "record_id": record_id,
        "log": log,
        "time": f"2026-12-09T{hour:02}:00:00.1234567Z",
        "provider": "disk",
        "id": 153,
        "level": 3,
        "message": "Original message",
    }
    row.update(changes)
    return row


class InventoryTests(unittest.TestCase):
    def test_multiple_cpus_large_capacities_and_unknown_fields(self):
        info = inventory.parse_inventory(payload(), fallback(), 10)
        sections = {section.key: dict(section.values) for section in info.sections}
        self.assertEqual(sections["cpu"]["1 · Model"], "CPU A")
        self.assertEqual(sections["cpu"]["2 · Model"], "CPU B")
        self.assertIn("16.0 GiB", sections["memory"]["DIMM A2"])
        self.assertEqual(sections["memory"]["DIMM A2 · configured clock"], "3200 MHz (reported)")
        self.assertEqual(sections["storage"]["Disk 0 · capacity"], "1.0 TiB")
        self.assertEqual(sections["board"]["Manufacturer"], "—")
        self.assertNotIn("AdapterRAM", repr(info))
        self.assertEqual(info.notes, ("One class unavailable",))

    def test_refresh_accepts_previous_inventory_without_duplicating_manufacturer_rows(self):
        first = inventory.parse_inventory(payload(), fallback(), 10)
        second = inventory.parse_inventory(payload(), first, 20)
        self.assertEqual(first.sections, second.sections)
        self.assertEqual(second.checked_at, 20)

    def test_missing_classes_keep_os_fallback_and_expose_unknown_hardware(self):
        info = inventory.parse_inventory({}, fallback(), 2)
        sections = {section.key: dict(section.values) for section in info.sections}
        self.assertEqual(sections["os"]["System"], "Fallback OS")
        self.assertEqual(sections["graphics"]["Details"], "Not reported by Windows")
        self.assertEqual(sections["memory"]["Usable RAM"], "32.0 GiB")

    def test_event_log_records_are_bounded_sorted_and_provider_message_preserved(self):
        rows = [event_row(i, hour=i % 24, message="x" * 7000) for i in range(60)]
        rows += [event_row(0, log="Application", hour=23), event_row(0, hour=23), {"time": None}]
        events = inventory.parse_events({"events": rows})
        self.assertEqual(len(events), 40)
        self.assertEqual(len({event.identity for event in events}), 40)
        self.assertEqual(list(events), sorted(events, key=lambda e: e.timestamp, reverse=True))
        self.assertTrue(all(len(e.message) <= 6000 for e in events))
        self.assertIn(("Application", 0), {e.identity for e in events})
        self.assertIn(("System", 0), {e.identity for e in events})

    def test_empty_logs_are_valid_but_invalid_payload_is_not_success(self):
        self.assertEqual(inventory.parse_events({"events": []}), ())
        with self.assertRaises(ValueError):
            inventory.parse_events([])

    def test_query_timeout_kills_process_and_clears_active_handle(self):
        with patch.object(inventory, "basic_info", return_value=fallback()):
            details = inventory.SystemDetails(start=False)
        process = Mock(returncode=0)
        process.communicate.side_effect = [subprocess.TimeoutExpired("powershell", 15), (b"", b"")]
        with patch("weaselware.providers.windows_query.subprocess.Popen", return_value=process) as popen:
            with self.assertRaisesRegex(OSError, "timed out"):
                details._query(inventory.INVENTORY_SCRIPT)
            process.kill.assert_called_once()
            self.assertIsNone(details._queries._process)
            arguments = popen.call_args.args[0]
            self.assertNotIn("-ExecutionPolicy", arguments)
            self.assertIn("-NoProfile", arguments)

    def test_blocked_query_does_not_hold_snapshot_lock(self):
        entered, release = threading.Event(), threading.Event()

        def query(script):
            entered.set()
            release.wait(5)
            return payload() if script == inventory.INVENTORY_SCRIPT else {"events": [], "notes": []}

        with (
            patch.object(inventory.sys, "platform", "win32"),
            patch.object(inventory, "basic_info", return_value=fallback()),
            patch.object(inventory.SystemDetails, "_query", side_effect=query),
        ):
            details = inventory.SystemDetails()
            try:
                self.assertTrue(entered.wait(2))
                values = []
                reader = threading.Thread(target=lambda: values.append(details.snapshot()))
                reader.start()
                reader.join(1)
                self.assertFalse(reader.is_alive(), "Snapshot blocked on the slow system query")
                self.assertEqual(values[0][0], fallback())
            finally:
                release.set()
                details.close()

    def test_query_failure_keeps_previous_results_and_reports_failure(self):
        with (
            patch.object(inventory, "basic_info", return_value=fallback()),
            patch.object(inventory.SystemDetails, "_query", side_effect=OSError("Blocked by policy")),
        ):
            details = inventory.SystemDetails(start=False)
            # Run one iteration without sleeping or launching a real Windows process.
            with patch.object(details._stop, "wait", side_effect=lambda seconds: details._stop.set()):
                details._run()
            info, info_error, events, checked, error = details.snapshot()
            self.assertEqual(info, fallback())
            self.assertIn("Blocked", info_error)
            self.assertIn("Blocked", error)
            self.assertIsNone(checked)
            details.close()

    def test_partial_log_failure_preserves_previous_records_for_the_inaccessible_log(self):
        old = inventory.parse_events({"events": [event_row(1), event_row(2, log="Application")]})
        events = {
            "events": [event_row(3, hour=14)],
            "failed_logs": ["Application"],
            "notes": ["Application log could not be read."],
        }
        with (
            patch.object(inventory, "basic_info", return_value=fallback()),
            patch.object(inventory.SystemDetails, "_query", side_effect=[payload(), events]),
        ):
            details = inventory.SystemDetails(start=False)
            details._events = old
            with patch.object(details._stop, "wait", side_effect=lambda seconds: details._stop.set()):
                details._run()
            records = details.snapshot()[2]
            self.assertEqual({event.identity for event in records}, {("System", 3), ("Application", 2)})
            self.assertIn("could not be read", details.snapshot()[4])

    @unittest.skipUnless(sys.platform == "win32", "Native Windows CIM and event queries require Windows")
    def test_native_windows_queries_return_parseable_inventory_and_events(self):
        details = inventory.SystemDetails(start=False)
        try:
            raw = details._query(inventory.INVENTORY_SCRIPT)
            self.assertTrue(raw["os"], "Windows OS inventory was unavailable")
            parsed = inventory.parse_inventory(raw, details.snapshot()[0], 10)
            self.assertTrue(any(section.key == "graphics" for section in parsed.sections))
            raw_events = details._query(inventory.EVENTS_SCRIPT)
            self.assertIn("events", raw_events)
            inventory.parse_events(raw_events)
        finally:
            details.close()
