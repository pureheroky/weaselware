from __future__ import annotations

import multiprocessing
import threading
import time
import unittest
from unittest.mock import Mock, patch

import _support  # noqa: F401

from weaselware.collector_process import collector_main
from weaselware.initialization import CollectorChannel, StartupCheck, report_check


def blocked_collector(connection, demo, interval):
    time.sleep(60)


class CollectorProcessTests(unittest.TestCase):
    def next_sample(self, connection, timeout):
        deadline = time.monotonic() + timeout
        while connection.poll(max(0, deadline - time.monotonic())):
            kind, value = connection.recv()
            if kind == "sample":
                return value
            self.assertIn(kind, ("slow", "startup"), value)
        self.fail("The spawned collector did not produce a sample")

    def test_spawn_collects_live_data_changes_interval_and_stops(self):
        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe()
        process = context.Process(target=collector_main, args=(child, False, 0.1), daemon=True)
        process.start()
        child.close()
        try:
            sample = self.next_sample(parent, 15)
            self.assertFalse(sample.demo)
            self.assertGreater(sample.memory_total, 0)
            parent.send(("interval", 5.0))
            self.next_sample(parent, 5)  # The already scheduled tick, then the long interval.
            parent.send(("refresh", None))
            refreshed = self.next_sample(parent, 3)
            self.assertGreater(refreshed.monotonic, sample.monotonic)
            parent.send(("interval", 0.05))
            second = self.next_sample(parent, 5)
            self.assertGreater(second.monotonic, refreshed.monotonic)
            parent.send(("stop", None))
            process.join(5)
            self.assertFalse(process.is_alive(), "Collector did not stop")
            self.assertEqual(process.exitcode, 0)
        finally:
            if process.is_alive():
                process.terminate()
                process.join(5)
            parent.close()
            process.close()

    def test_bridge_keeps_latest_sample_without_growing_gui_event_queue(self):
        from weaselware.worker import MonitorWorker

        worker = MonitorWorker(demo=True, interval_ms=50)
        worker.start()
        try:
            deadline = time.monotonic() + 10
            first = None
            while time.monotonic() < deadline and first is None:
                first = worker.take_latest()
                time.sleep(0.02)
            self.assertIsNotNone(first)
            time.sleep(0.3)
            latest = worker.take_latest()
            self.assertIsNotNone(latest)
            self.assertGreater(latest.monotonic, first.monotonic)
            self.assertIsNone(worker.take_latest())
        finally:
            worker.stop()
            self.assertTrue(worker.wait(5000), "Collector bridge did not stop")

    def test_hung_collector_is_terminated_without_blocking_shutdown(self):
        from weaselware.worker import MonitorWorker

        with patch("weaselware.worker.collector_main", blocked_collector):
            worker = MonitorWorker()
            worker.start()
            time.sleep(0.3)
            worker.stop()
            self.assertTrue(worker.wait(5000), "A hung collector blocked shutdown")

    def test_interval_change_during_process_start_is_not_lost(self):
        from weaselware.worker import MonitorWorker

        worker = MonitorWorker(interval_ms=1000)
        context = Mock()
        parent, child = Mock(), Mock()
        context.Pipe.return_value = (parent, child)
        process = context.Process.return_value
        process.start.side_effect = lambda: worker.set_interval(50)
        process.is_alive.return_value = False
        parent.poll.side_effect = lambda timeout: worker.stop() or False
        with patch("weaselware.worker.multiprocessing.get_context", return_value=context):
            worker.run()
        self.assertEqual(context.Process.call_args.kwargs["args"], (child, False, 1.0))
        parent.send.assert_any_call(("interval", 0.05))

    def test_completed_readers_request_a_fresh_snapshot_without_waiting_for_the_interval(self):
        from dataclasses import replace

        from weaselware.providers.demo import DemoCollector
        from weaselware.worker import MonitorWorker

        sample = replace(DemoCollector().sample(0), startup_pending=("sensors",))
        messages = [
            ("sample", sample),
            *(
                ("startup", StartupCheck(key, "ready"))
                for key in ("core", "inventory", "events", "storage", "sensors")
            ),
        ]
        worker = MonitorWorker(interval_ms=2000)
        context = Mock()
        parent, child = Mock(), Mock()
        context.Pipe.return_value = (parent, child)
        context.Process.return_value.is_alive.return_value = False
        parent.poll.side_effect = lambda timeout: bool(messages) or worker.stop() or False
        parent.recv.side_effect = lambda: messages.pop(0)
        with patch("weaselware.worker.multiprocessing.get_context", return_value=context):
            worker.run()
        self.assertEqual(parent.send.call_args_list[0].args, (("refresh", None),))
        self.assertEqual([call.args for call in parent.send.call_args_list].count((("refresh", None),)), 1)

    def test_startup_progress_arrives_while_the_first_sample_is_blocked(self):
        from weaselware.providers.demo import DemoCollector

        reading = threading.Event()
        release = threading.Event()
        reader_finished = threading.Event()

        class SlowSampler:
            def __init__(self, *, on_startup):
                def inventory():
                    reading.wait(3)
                    report_check(on_startup, "inventory", loading=True)
                    report_check(on_startup, "inventory")
                    reader_finished.set()

                self.reader = threading.Thread(target=inventory)
                self.reader.start()

            def sample(self):
                reading.set()
                if not release.wait(5):
                    raise TimeoutError("Test did not release first metrics")
                return DemoCollector().sample(0)

            def close(self):
                self.reader.join(1)

        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe()
        with patch("weaselware.providers.system.SystemCollector", SlowSampler):
            thread = threading.Thread(target=collector_main, args=(child, False, 0.01))
            thread.start()
            try:
                states = []
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    self.assertTrue(parent.poll(3))
                    kind, check = parent.recv()
                    self.assertEqual(kind, "startup", "No metrics may bypass the blocked sampler")
                    states.append((check.key, check.state))
                    if (check.key, check.state) == ("inventory", "ready"):
                        break
                self.assertEqual(
                    states, [("core", "loading"), ("inventory", "loading"), ("inventory", "ready")]
                )
                self.assertTrue(reader_finished.wait(1))
                self.assertFalse(release.is_set())
                release.set()
                self.assertGreater(self.next_sample(parent, 3).memory_total, 0)
                parent.send(("stop", None))
            finally:
                release.set()
                if thread.is_alive():
                    try:
                        parent.send(("stop", None))
                    except OSError:
                        pass
                thread.join(3)
                parent.close()
            self.assertFalse(thread.is_alive())

    def test_startup_and_sample_writes_cannot_overlap_or_regress_completed_steps(self):
        writes, overlap = [], []
        active = 0

        def send(message):
            nonlocal active
            active += 1
            if active > 1:
                overlap.append(message)
            time.sleep(0.001)
            writes.append(message)
            active -= 1

        channel = CollectorChannel(Mock(send=send))
        threads = [
            threading.Thread(target=channel.startup, args=(StartupCheck(key, "ready"),))
            for key in ("sensors", "inventory", "events", "storage")
        ]
        threads.append(threading.Thread(target=channel.send, args=(("sample", "actual metrics"),)))
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(2)
            self.assertFalse(thread.is_alive())
        self.assertFalse(overlap)
        self.assertEqual(len(writes), 5)
        channel.startup(StartupCheck("inventory", "loading"))
        channel.startup(StartupCheck("inventory", "ready"))
        channel.close()
        channel.startup(StartupCheck("core", "ready"))
        channel.send(("sample", "closed"))
        self.assertEqual(len(writes), 5)
