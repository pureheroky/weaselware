from __future__ import annotations

import json
import unittest
from dataclasses import replace

import _support  # noqa: F401

from weaselware.diagnostics import diagnose
from weaselware.health import current_guidance, explain_event
from weaselware.history import History
from weaselware.models import SystemEvent, VolumeSample
from weaselware.providers.demo import DemoCollector
from weaselware.reports import report_json


class HealthTests(unittest.TestCase):
    def setUp(self):
        self.sample = DemoCollector().sample(0)

    def test_idle_now_is_not_treated_as_healthy_hardware_or_affected_by_old_events(self):
        sample = replace(self.sample, cpu=5, cores=(5,) * 16, disks=(), memory_percent=40)
        self.assertTrue(sample.system_events)
        self.assertEqual(current_guidance(sample), [])

    def test_single_busy_core_detected_with_low_total_cpu(self):
        sample = replace(self.sample, cpu=12, cores=(100, 0, 0, 0, 0, 0, 0, 0), disks=())
        finding, advice = current_guidance(sample)[0]
        self.assertEqual(finding.key, "core")
        self.assertEqual(advice.resource, "cpu")

    def test_low_space_requires_small_fraction_and_small_absolute_space(self):
        low = VolumeSample("C:\\", 100 * 1024**3, 99 * 1024**3, 1024**3)
        roomy = VolumeSample("D:\\", 10 * 1024**4, 9.5 * 1024**4, 0.5 * 1024**4)
        sample = replace(self.sample, disks=(), volumes=(low, roomy))
        findings = [f for f in diagnose(sample) if f.key.startswith("space:")]
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].level, "critical")

    def test_busy_thread_moving_between_cores_does_not_flood_the_journal(self):
        history = History()
        for cores in ((100, 0, 0, 0), (0, 100, 0, 0), (0, 0, 100, 0)):
            history.append(replace(self.sample, cpu=25, cores=cores, disks=()))
        self.assertEqual(len(history.events), 1)

    def test_critical_load_is_sorted_first_and_each_finding_has_next_steps(self):
        sample = replace(self.sample, cpu=95, memory_percent=96)
        guidance = current_guidance(sample)
        self.assertEqual(guidance[0][0].level, "critical")
        self.assertTrue(all(advice.steps and advice.resource for _, advice in guidance))

    def test_event_id_is_never_interpreted_without_matching_provider(self):
        event = SystemEvent(1, 1, "System", "Unrelated provider", 41, "critical", "Original text")
        self.assertEqual(explain_event(event).title, "Review the Windows event details")
        event = replace(event, provider="Microsoft-Windows-Kernel-Power")
        meaning = explain_event(event).meaning
        self.assertIn("does not identify a faulty power supply", meaning)

    def test_event_categories_have_specific_guidance(self):
        for provider, event_id, resource in (
            ("disk", 153, "disk"),
            ("Display", 4101, "system"),
            ("Application Error", 1000, "processes"),
            ("Microsoft-Windows-WHEA-Logger", 18, "system"),
            ("Microsoft-Windows-Resource-Exhaustion-Detector", 2004, "memory"),
        ):
            with self.subTest(provider=provider):
                advice = explain_event(SystemEvent(1, 1, "System", provider, event_id, "error", "Original"))
                self.assertEqual(advice.resource, resource)
                self.assertNotEqual(advice.title, "Review the Windows event details")
                self.assertTrue(advice.steps)

    def test_inventory_and_os_events_are_exported_once_in_current_snapshot(self):
        history = History()
        history.append(self.sample)
        stored = history.samples[-1]
        self.assertIsNone(stored.system_info)
        self.assertEqual(stored.system_events, ())
        data = json.loads(report_json(self.sample, history))
        self.assertEqual(data["current"]["system_info"]["source"], "Demo inventory")
        self.assertEqual(len(data["current"]["system_events"]), 3)
        self.assertIsNone(data["history"][0]["system_info"])
