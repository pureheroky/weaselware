from __future__ import annotations

import base64
import ctypes
import struct
import subprocess
import sys
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

import _support  # noqa: F401

from weaselware.diagnostics import diagnose
from weaselware.history import History
from weaselware.models import DriveHealth, SensorReading
from weaselware.providers import smart, storage_io
from weaselware.providers.demo import DemoCollector
from weaselware.providers.sensors import HardwareTelemetry, parse_sensors


def nvme_log(flags=0):
    data = bytearray(512)
    data[0] = flags
    data[1:3] = (315).to_bytes(2, "little")
    data[3:6] = bytes((100, 10, 7))
    for offset, value in ((32, 123456), (48, 2**70), (128, 1234), (144, 7), (160, 0)):
        data[offset : offset + 16] = value.to_bytes(16, "little")
    return bytes(data)


def ata_pages(current=100, raw=12):
    data = bytearray(512)
    data[0] = 1
    data[2] = 5
    data[3:5] = (1).to_bytes(2, "little")
    data[5:7] = bytes((current, 100))
    data[7:13] = raw.to_bytes(6, "little")
    thresholds = bytearray(512)
    thresholds[2:4] = bytes((5, 10))
    return data, thresholds


def no_nvme(index):
    raise OSError("Unsupported protocol")


class SmartTests(unittest.TestCase):
    def test_nvme_zero_warning_is_pass_and_128_bit_counters_keep_precision(self):
        health = smart.parse_nvme_log(nvme_log(), "physical:0", "SSD", 100)
        self.assertIs(health.passed, True)
        self.assertAlmostEqual(health.temperature, 41.85)
        self.assertEqual(health.power_on_hours, 1234)
        self.assertEqual(health.percentage_used, 7)
        self.assertEqual(health.bytes_written, (2**70) * 512000)
        self.assertEqual(health.media_errors, 0)

    def test_nvme_warning_flags_fail_and_unknown_temperature_is_not_zero(self):
        data = bytearray(nvme_log(0x0C))
        data[1:3] = b"\0\0"
        data[5] = 150
        health = smart.parse_nvme_log(data, "0", "SSD", 1)
        self.assertIs(health.passed, False)
        self.assertIsNone(health.temperature)
        self.assertEqual(health.percentage_used, 150)
        self.assertIn(("Device warning", "Media is read-only"), health.details)

    def test_empty_or_truncated_nvme_log_is_never_pass(self):
        for data in (b"", bytes(511), bytes(512), bytes([255]) * 512):
            with self.assertRaises(ValueError):
                smart.parse_nvme_log(data, "0", "SSD", 1)

    def test_nvme_protocol_response_bounds_and_type_are_validated(self):
        header = struct.pack("<12I", 48, 48, 3, 2, 2, 0, 40, 512, 0, 0, 0, 0)
        self.assertEqual(smart.decode_nvme_response(header + nvme_log()), nvme_log())
        for position, value in ((0, 0), (1, 0xFFFFFFFF), (2, 1), (3, 1), (6, 4000), (7, 32)):
            fields = list(struct.unpack("<12I", header))
            fields[position] = value
            with self.subTest(position=position), self.assertRaises(ValueError):
                smart.decode_nvme_response(struct.pack("<12I", *fields) + nvme_log())

    def test_native_query_opens_without_write_access_and_closes_handle(self):
        kernel = Mock()
        kernel.CreateFileW.return_value = 123
        response = struct.pack("<12I", 48, 48, 3, 2, 2, 0, 40, 512, 0, 0, 0, 0) + nvme_log()

        def ioctl(handle, code, request, size, output, capacity, returned, overlapped):
            self.assertEqual(code, 0x2D1400)
            self.assertEqual(struct.unpack_from("<8I", bytes(request)), (50, 0, 3, 2, 2, 0, 40, 512))
            ctypes.memmove(output, response, len(response))
            returned._obj.value = len(response)
            return 1

        kernel.DeviceIoControl.side_effect = ioctl
        with (
            patch.object(storage_io.sys, "platform", "win32"),
            patch.object(storage_io.ct, "WinDLL", return_value=kernel, create=True),
        ):
            self.assertEqual(smart.read_nvme_log(0), nvme_log())
        self.assertEqual(kernel.CreateFileW.call_args.args[0], r"\\.\PhysicalDrive0")
        self.assertEqual(kernel.CreateFileW.call_args.args[1], 0)
        kernel.CloseHandle.assert_called_once_with(123)

    def test_ata_attribute_thresholds_raw_48_bit_and_failing_flag(self):
        data, thresholds = ata_pages(5, 2**40 + 9)
        attr = smart.parse_ata_attributes(data, thresholds)[0]
        self.assertEqual(attr.identifier, 5)
        self.assertEqual(attr.threshold, 10)
        self.assertTrue(attr.failing)
        self.assertEqual(attr.raw, 2**40 + 9)
        self.assertEqual(smart.parse_ata_attributes(base64.b64encode(data).decode(), thresholds)[0], attr)

    def test_ata_bad_pages_fail_and_missing_threshold_is_unknown(self):
        with self.assertRaises(ValueError):
            smart.parse_ata_attributes(b"bad")
        data, _ = ata_pages()
        attr = smart.parse_ata_attributes(data)[0]
        self.assertIsNone(attr.threshold)
        self.assertFalse(attr.failing)

    def test_ata_records_are_matched_by_pnp_id_not_position(self):
        data, thresholds = ata_pages()
        payload = {
            "disks": [
                {"Index": 0, "Model": "SSD A", "PNPDeviceID": "PNP_A"},
                {"Index": 1, "Model": "SSD B", "PNPDeviceID": "PNP_B"},
            ],
            "data": [{"InstanceName": "PNP_B_0", "VendorSpecific": list(data)}],
            "status": [{"InstanceName": "PNP_B_0", "PredictFailure": False, "Active": True}],
            "thresholds": [{"InstanceName": "PNP_B_0", "VendorSpecific": list(thresholds)}],
        }
        a, b = smart.assemble_drives(payload, nvme_reader=no_nvme, ata_reader=no_nvme, checked_at=10)
        self.assertIsNone(a.passed)
        self.assertFalse(a.attributes)
        self.assertIs(b.passed, True)
        self.assertEqual(len(b.attributes), 1)

    def test_reliability_only_cannot_claim_smart_pass(self):
        payload = {
            "disks": [{"Index": 0, "Model": "SSD"}],
            "reliability": [{"number": 0, "temperature": 40, "hours": 0, "wear": 0, "read_errors": 0}],
        }
        health = smart.assemble_drives(payload, nvme_reader=no_nvme, ata_reader=no_nvme, checked_at=1)[0]
        self.assertIsNone(health.passed)
        self.assertEqual(health.temperature, 40)
        self.assertEqual(health.power_on_hours, 0)
        self.assertIn("unavailable", health.error)

    def test_inactive_predictor_is_not_pass(self):
        payload = {
            "disks": [{"Index": 0, "PNPDeviceID": "A"}],
            "status": [{"InstanceName": "A_0", "PredictFailure": False, "Active": False}],
        }
        self.assertIsNone(smart.assemble_drives(payload, nvme_reader=no_nvme, ata_reader=no_nvme)[0].passed)
        payload["status"][0]["Active"] = None
        self.assertIsNone(smart.assemble_drives(payload, nvme_reader=no_nvme, ata_reader=no_nvme)[0].passed)


class SensorTests(unittest.TestCase):
    def test_temperature_margin_is_not_treated_as_an_actual_hot_cpu(self):
        readings = parse_sensors(
            {
                "sensors": [
                    {
                        "key": "margin",
                        "device": "CPU",
                        "name": "Core Distance to TjMax",
                        "kind": "temperature",
                        "value": 99,
                        "group": "Cpu",
                        "unit": "°C",
                    },
                    {
                        "key": "limit",
                        "device": "CPU",
                        "name": "TjMax",
                        "kind": "temperature",
                        "value": 100,
                        "group": "Cpu",
                        "unit": "°C",
                    },
                ]
            }
        )
        self.assertEqual(readings[0].kind, "temperaturedelta")
        self.assertEqual(readings[1].kind, "temperaturelimit")
        sample = DemoCollector().sample(0)
        sample = replace(sample, disks=(), sensors=readings)
        self.assertFalse(any(f.key.startswith("temperature:") for f in diagnose(sample)))

    def test_sensor_helper_pipe_uses_unambiguous_utf8_commands_and_reuses_process(self):
        real_popen = subprocess.Popen
        stub = "import sys,json\nfor line in sys.stdin:\n print(json.dumps({'protocol':1 if line=='sample\\n' else 0,'sensors':[]}),flush=True)"

        def launch(arguments, **options):
            return real_popen([sys.executable, "-u", "-c", stub], **options)

        telemetry = HardwareTelemetry(start=False)
        try:
            with patch("weaselware.providers.sensors.subprocess.Popen", side_effect=launch) as popen:
                self.assertEqual(telemetry._read_helper()["protocol"], 1)
                self.assertEqual(telemetry._read_helper()["protocol"], 1)
                self.assertEqual(popen.call_count, 1)
        finally:
            telemetry.close()

    def test_missing_nan_and_plausibility_but_zero_fan_is_real(self):
        rows = [
            {"key": "cpu", "kind": "temperature", "value": float("nan")},
            {"key": "fan", "kind": "fan", "value": 0},
            {"key": "acpi", "kind": "temperature", "value": -273.15},
            {"key": "rail", "kind": "voltage", "value": -12.045},
        ]
        values = parse_sensors({"sensors": rows})
        self.assertIsNone(values[0].value)
        self.assertEqual(values[1].value, 0)
        self.assertIsNone(values[2].value)
        self.assertEqual(values[3].value, -12.045)

    def test_stale_sensor_and_smart_data_do_not_become_current_alerts(self):
        sample = DemoCollector().sample(0)
        readings = (SensorReading("cpu", "CPU", "Package", "temperature", 110, "°C", "Test", 100, "Cpu"),)
        drive = DriveHealth("0", "SSD", "Test", sample.timestamp - 1000, False)
        sample = replace(
            sample, disks=(), sensors=readings, sensors_checked=sample.timestamp - 1000, drive_health=(drive,)
        )
        self.assertFalse(any(f.key.startswith(("smart:", "temperature:")) for f in diagnose(sample)))
        sample = replace(
            sample,
            sensors_checked=sample.timestamp,
            drive_health=(replace(drive, checked_at=sample.timestamp),),
        )
        self.assertTrue(any(f.key.startswith("smart:") for f in diagnose(sample)))
        self.assertTrue(
            any(f.key.startswith("temperature:") and f.level == "critical" for f in diagnose(sample))
        )

    def test_sensor_frames_reuse_history_metadata_and_smart_is_current_only(self):
        sample = DemoCollector().sample(0)
        history = History()
        history.append(sample)
        history.append(replace(sample, monotonic=sample.monotonic + 0.5))
        self.assertIs(history.samples[0].sensors, history.samples[1].sensors)
        self.assertEqual(history.samples[0].drive_health, ())
        self.assertTrue(sample.drive_health)
        newer = replace(
            sample,
            sensors_checked=sample.sensors_checked + 2,
            sensors=(replace(sample.sensors[0], value=80),),
        )
        history.append(newer)
        self.assertEqual(history.samples[-1].sensors[0].value, 80)
        self.assertIs(history.samples[-1].sensors[0].device, history.samples[0].sensors[0].device)

    def test_failed_storage_read_keeps_previous_results(self):
        telemetry = HardwareTelemetry(start=False)
        telemetry._drives = DemoCollector().sample(0).drive_health
        original = telemetry._drives
        with (
            patch.object(telemetry._storage_queries, "run", side_effect=OSError("Denied")),
            patch("weaselware.providers.sensors.discover_storage", side_effect=OSError("Native unavailable")),
            patch.object(telemetry._stop, "wait", side_effect=lambda seconds: telemetry._stop.set()),
        ):
            telemetry._storage_loop()
        self.assertEqual(telemetry.snapshot()[3], original)
        self.assertIn("stale", telemetry.snapshot()[5])
        telemetry.close()


@unittest.skipUnless(sys.platform == "win32", "Native Windows storage health requires Windows")
class NativeStorageTests(unittest.TestCase):
    def test_windows_storage_discovery_and_supported_or_unknown_smart(self):
        from weaselware.providers.windows_query import WindowsQuery

        reader = WindowsQuery()
        try:
            payload = reader.run(smart.STORAGE_SCRIPT)
            self.assertIn("disks", payload)
            result = smart.assemble_drives(payload)
            self.assertTrue(result, "No Windows disk was discovered")
            self.assertTrue(all(d.passed in (True, False, None) for d in result))
            self.assertTrue(all(d.source and d.checked_at for d in result))
        finally:
            reader.close()
