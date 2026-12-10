from __future__ import annotations

import ctypes as ct
import struct
import unittest
from unittest.mock import MagicMock, Mock, patch

import _support  # noqa: F401

from weaselware.providers import storage_discovery as discovery
from weaselware.providers.demo import DemoCollector
from weaselware.providers.sensors import HardwareTelemetry
from weaselware.providers.windows_query import WindowsQuery, WindowsQueryError


def descriptor(bus=11):
    data = bytearray(40)
    offsets = []
    for text in (b"ATA", b"Example SATA SSD", b"FW1", b"SERIAL"):
        offsets.append(len(data))
        data.extend(text + b"\0")
    struct.pack_into("<II", data, 0, 40, len(data))
    struct.pack_into("<6I", data, 12, *offsets, bus, 0)
    return bytes(data)


class StorageDiscoveryTests(unittest.TestCase):
    def test_device_names_are_enumerated_with_buffer_growth_and_exact_indices(self):
        api = Mock()
        payload = "PhysicalDrive12\0C:\0PhysicalDrive2\0physicaldrive2\0PhysicalDriveX\0\0"
        calls = 0

        def query(name, target, capacity):
            nonlocal calls
            calls += 1
            if calls == 1:
                return 0
            source = ct.create_unicode_buffer(payload)
            ct.memmove(target, source, ct.sizeof(source))
            return len(payload)

        api.QueryDosDeviceW.side_effect = query
        with (
            patch.object(discovery.sys, "platform", "win32"),
            patch.object(discovery.ct, "WinDLL", return_value=api, create=True),
            patch.object(discovery.ct, "get_last_error", return_value=122, create=True),
        ):
            self.assertEqual(discovery.physical_indices(), [2, 12])
        self.assertEqual(api.QueryDosDeviceW.call_args_list[1].args[2], 8192)

    def test_descriptor_bus_and_ascii_offsets_are_validated(self):
        result = discovery.parse_descriptor(descriptor())
        self.assertEqual(
            result,
            {"Model": "ATA Example SATA SSD", "SerialNumber": "SERIAL", "Firmware": "FW1", "BusType": 11},
        )
        self.assertEqual(discovery.parse_descriptor(descriptor(17))["BusType"], 17)
        for data in (b"", descriptor()[:-1]):
            with self.assertRaises(ValueError):
                discovery.parse_descriptor(data)
        bad = bytearray(descriptor())
        struct.pack_into("<I", bad, 12, 4)
        with self.assertRaises(ValueError):
            discovery.parse_descriptor(bad)
        bad = bytearray(descriptor())
        bad[-1] = 65
        with self.assertRaises(ValueError):
            discovery.parse_descriptor(bad)

    def test_discovery_uses_metadata_query_and_keeps_drives_with_denied_metadata(self):
        drive = MagicMock()
        drive.__enter__.return_value = drive
        drive.query.return_value = descriptor()
        with (
            patch.object(discovery, "physical_indices", return_value=[0, 3]),
            patch.object(discovery, "PhysicalDrive", side_effect=[drive, OSError("Access denied")]) as opened,
        ):
            payload = discovery.discover_storage()
        self.assertEqual([d["Index"] for d in payload["disks"]], [0, 3])
        self.assertEqual(payload["disks"][0]["BusType"], 11)
        self.assertIn("Access denied", payload["disks"][1]["ReaderError"])
        self.assertEqual(opened.call_args_list[0].args, (0,))
        self.assertEqual(opened.call_args_list[0].kwargs, {})  # No ATA read/write-access handle.
        args = drive.query.call_args
        self.assertEqual(args.args[0], 0x2D1400)
        self.assertEqual(args.args[1][:8], bytes(8))
        self.assertEqual(args.kwargs["input_size"], 12)
        drive.__exit__.assert_called_once()

    def test_query_reports_original_stderr_without_guessing_a_security_block(self):
        reader = WindowsQuery()
        process = Mock(returncode=1)
        process.communicate.return_value = b"", b"Actual CIM provider exception: INVALID_PARAMETER"
        with patch("weaselware.providers.windows_query.subprocess.Popen", return_value=process):
            with self.assertRaises(WindowsQueryError) as caught:
                reader.run("Get-Disk")
        self.assertEqual(caught.exception.category, "query")
        self.assertIn("INVALID_PARAMETER", str(caught.exception))
        self.assertNotIn("was blocked", str(caught.exception))
        self.assertIsNone(reader._process)

    def test_blocked_query_executable_is_not_launched_again(self):
        reader = WindowsQuery()
        error = OSError("Windows blocked this file")
        error.winerror = 4551
        with patch("weaselware.providers.windows_query.subprocess.Popen", side_effect=error) as launch:
            for attempt in range(30):
                with self.assertRaises(OSError) as caught:
                    reader.run("Get-Disk")
                self.assertIn("4551", str(caught.exception))
                self.assertIsNot(caught.exception, reader._blocked)
                self.assertIsNone(reader._blocked.__traceback__)
            launch.assert_called_once()

    def test_policy_restricted_query_falls_back_to_direct_smart_and_retains_details(self):
        reader = HardwareTelemetry(start=False)
        reader._storage_attempted = False
        error = WindowsQueryError("powershell.exe", 1, "MethodInvocationNotSupportedInConstrainedLanguage")
        original = DemoCollector().sample(0).drive_health[0]
        attempts = 0

        def wait(seconds):
            nonlocal attempts
            attempts += 1
            if attempts == 2:
                reader._stop.set()

        try:
            with (
                patch.object(reader._storage_queries, "run", side_effect=error) as query,
                patch(
                    "weaselware.providers.sensors.discover_storage", return_value={"disks": [{"Index": 0}]}
                ) as native,
                patch("weaselware.providers.sensors.assemble_drives", return_value=(original,)),
                patch.object(reader._stop, "wait", side_effect=wait),
            ):
                reader._storage_loop()
            query.assert_called_once()
            self.assertEqual(native.call_count, 2)
            health = reader.snapshot()[3][0]
            self.assertEqual(health.passed, original.passed)
            self.assertEqual(health.temperature, original.temperature)
            self.assertIn("direct device SMART", health.error)
            self.assertIn("ConstrainedLanguage", " ".join(health.technical_details))
            self.assertEqual(reader.snapshot()[5], "")
            self.assertNotIn("storage", reader.pending())
        finally:
            reader.close()

    def test_total_storage_failure_preserves_raw_diagnostics_separately_and_finishes_attempt(self):
        reader = HardwareTelemetry(start=False)
        reader._storage_attempted = False
        try:
            with (
                patch.object(
                    reader._storage_queries,
                    "run",
                    side_effect=OSError("Query failed\nOriginal diagnostic: provider error 991"),
                ),
                patch(
                    "weaselware.providers.sensors.discover_storage",
                    side_effect=OSError("Native device enumeration denied"),
                ),
                patch.object(reader._stop, "wait", side_effect=lambda seconds: reader._stop.set()),
            ):
                reader._storage_loop()
            self.assertIn("991", reader.storage_diagnostics())
            self.assertIn("Native device enumeration denied", reader.storage_diagnostics())
            self.assertNotIn("991", reader.snapshot()[5])
            self.assertNotIn("Previous results", reader.snapshot()[5])
            self.assertNotIn("storage", reader.pending())
        finally:
            reader.close()
