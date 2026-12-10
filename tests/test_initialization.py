from __future__ import annotations

import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import _support  # noqa: F401

from weaselware.providers import inventory, sensors
from weaselware.providers.demo import DemoCollector


class ReaderInitializationTests(unittest.TestCase):
    def test_inventory_finishes_before_the_event_log_query_returns(self):
        checks = []
        release = threading.Event()
        reading_events = threading.Event()
        with (
            patch.object(inventory.sys, "platform", "win32"),
            patch.object(inventory, "basic_info", return_value=DemoCollector().info),
        ):
            reader = inventory.SystemDetails(start=False, on_startup=checks.append)

        def query(script):
            if script == inventory.EVENTS_SCRIPT:
                reading_events.set()
                if not release.wait(3):
                    raise TimeoutError("Test did not release event query")
            return {}

        with patch.object(reader, "_query", side_effect=query):
            thread = threading.Thread(target=reader._run)
            thread.start()
            try:
                self.assertTrue(reading_events.wait(2))
                self.assertEqual(
                    [(c.key, c.state) for c in checks],
                    [("inventory", "loading"), ("inventory", "ready"), ("events", "loading")],
                )
                self.assertEqual(reader.pending(), ("events",))
                reader._stop.set()
                release.set()
                thread.join(2)
                self.assertEqual(checks[-1].key, "events")
                self.assertEqual(checks[-1].state, "ready")
                self.assertFalse(reader.pending())
            finally:
                reader._stop.set()
                release.set()
                thread.join(2)
                reader.close()
        self.assertFalse(thread.is_alive())

    def test_sensor_attempt_reports_its_own_success_or_unavailability(self):
        entry = SimpleNamespace(label="CPU package", current=51, critical=100)
        for readings, state in (({"chip": [entry]}, "ready"), ({}, "unavailable")):
            with self.subTest(state=state):
                checks = []
                reader = sensors.HardwareTelemetry(start=False, on_startup=checks.append)
                try:
                    with (
                        patch.object(sensors.sys, "platform", "linux"),
                        patch.object(
                            sensors.psutil, "sensors_temperatures", return_value=readings, create=True
                        ),
                        patch.object(reader._stop, "wait", side_effect=lambda delay: reader._stop.set()),
                    ):
                        reader._sensor_loop()
                    steps = [c for c in checks if c.key == "sensors"]
                    self.assertEqual([c.state for c in steps], ["loading", state])
                    if state == "unavailable":
                        self.assertTrue(steps[-1].detail)
                    self.assertNotIn("sensors", reader.pending())
                finally:
                    reader.close()
