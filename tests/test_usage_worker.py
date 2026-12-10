from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

import _support  # noqa: F401

from weaselware.providers.disk_usage import UsageSnapshot
from weaselware.usage_worker import UsageWorker


class UsageWorkerTests(unittest.TestCase):
    def run_bridge(self, state):
        value = UsageSnapshot(("C:\\",), state, 1, "", 4096, 100, 1, 1, 0, 0, 0, (), (), ())
        context = Mock()
        connection, child = Mock(), Mock()
        context.Pipe.return_value = (connection, child)
        # Windows raises this on poll after the sender closes its named pipe.
        closed = OSError(109, "The pipe has been ended")
        closed.winerror = 109
        connection.poll.side_effect = [True, closed]
        connection.recv.return_value = ("snapshot", value)
        worker = UsageWorker(())
        failures = []
        worker.failed.connect(failures.append)
        with (
            patch("weaselware.usage_worker.multiprocessing.get_context", return_value=context),
            patch("weaselware.usage_worker.finish_process") as finish,
        ):
            worker.run()
        finish.assert_called_once_with(context.Process.return_value, grace=0.2)
        connection.close.assert_called_once()
        return worker.take_latest(), failures

    def test_terminal_results_survive_the_sender_closing_its_windows_pipe(self):
        for state in ("completed", "partial", "cancelled"):
            with self.subTest(state=state):
                result, failures = self.run_bridge(state)
                self.assertEqual(result.state, state)
                self.assertEqual(result.logical, 100)
                self.assertFalse(failures)

    def test_pipe_failure_before_a_final_result_is_still_reported(self):
        result, failures = self.run_bridge("scanning")
        self.assertEqual(result.state, "failed")
        self.assertEqual(len(failures), 1)
        self.assertIn("pipe has been ended", failures[0])
