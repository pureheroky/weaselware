from __future__ import annotations

import csv
import io
import os
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import _support  # noqa: F401

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtTest import QAbstractItemModelTester, QTest
from PySide6.QtWidgets import QApplication

from weaselware.providers.disk_usage import FolderUsage, UsageSnapshot
from weaselware.ui.storage_page import StoragePage, usage_csv
from weaselware.ui.theme import apply_theme
from weaselware.ui.window import MainWindow
from weaselware.usage_worker import UsageWorker


def wait_until(predicate, seconds=6):
    deadline = time.monotonic() + seconds
    while not predicate() and time.monotonic() < deadline:
        QTest.qWait(20)
    return predicate()


class StorageInterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        QSettings.setDefaultFormat(QSettings.Format.IniFormat)
        QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, cls.temp.name)
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.page = StoragePage()
        self.page.resize(850, 900)
        self.page.show()
        self.app.processEvents()

    def tearDown(self):
        self.page.stop()
        self.assertTrue(wait_until(lambda: not self.page.is_running()))
        self.page.close()
        self.page.deleteLater()
        self.app.processEvents()

    def fixture(self):
        rows = (FolderUsage("C:\\Games", 9000, 10000, 50, 3), FolderUsage("C:\\Users", 4000, 6000, 23, 4))
        return UsageSnapshot(
            ("C:\\",), "scanning", 3, "C:\\Users", 13000, 16000, 73, 7, 0, 0, 0, rows, rows, ()
        )

    def test_scanning_only_starts_after_explicit_action(self):
        with patch("weaselware.ui.storage_page.UsageWorker") as worker:
            self.page.show()
            self.page._paint_snapshot()
            self.app.processEvents()
            worker.assert_not_called()
            self.page.scan_button.click()
            worker.assert_called_once()
            worker.return_value.start.assert_called_once()
            worker.return_value.isRunning.return_value = False
            worker.return_value.take_latest.return_value = None
            self.page._finished()

    def test_live_ranking_keeps_selected_path_and_copying(self):
        tester = QAbstractItemModelTester(
            self.page.model, QAbstractItemModelTester.FailureReportingMode.Warning
        )
        value = self.fixture()
        self.page.snapshot = value
        self.page._paint_snapshot()
        self.page.table.selectRow(0)
        self.page.snapshot = replace(value, by_allocated=tuple(reversed(value.by_allocated)))
        self.page._paint_snapshot()
        self.assertEqual(self.page.selected_path(), "C:\\Games")
        self.page.copy_button.click()
        self.assertEqual(QApplication.clipboard().text(), "C:\\Games")
        self.assertIn("C:\\Games", self.page.selected.toPlainText())
        self.page.metric_selector.setCurrentIndex(1)
        self.assertEqual(self.page.selected_path(), "C:\\Games")
        extra = FolderUsage("C:\\Windows", 1000, 1000, 3, 0)
        self.page.snapshot = replace(value, by_logical=(*value.by_logical, extra))
        self.page._paint_snapshot()
        self.assertEqual(self.page.selected_path(), "C:\\Games")
        self.assertEqual(tester.model().rowCount(), 3)

    def test_diagnostics_are_flat_selectable_and_csv_identifies_partial_scope(self):
        value = replace(
            self.fixture(), state="cancelled", unmeasured=1, issues=("C:\\Locked\nAccess denied",)
        )
        self.page.snapshot = value
        self.page._paint_snapshot()
        self.assertTrue(self.page.alert.isVisible())
        self.assertEqual(self.page.alert.property("severity"), "warning")
        self.page.details.toggle.setChecked(True)
        self.page.detail_text.selectAll()
        self.assertIn("Access denied", self.page.detail_text.textCursor().selectedText())
        rows = list(csv.reader(io.StringIO(usage_csv(value, value.by_allocated))))
        self.assertEqual(rows[1][0], "C:\\Games")
        self.assertEqual(rows[1][-2:], ["cancelled", "C:\\"])

    def test_inaccessible_scan_location_has_a_red_unavailable_state(self):
        self.page.snapshot = replace(
            self.fixture(),
            state="partial",
            files=0,
            folders=0,
            unmeasured=1,
            by_allocated=(),
            by_logical=(),
            issues=("C:\\Locked\nAccess denied",),
        )
        self.page._paint_snapshot()
        self.assertEqual(self.page.alert.property("severity"), "error")
        self.assertIn("unavailable", self.page.alert.title.text())
        self.assertIn("Access denied", self.page.detail_text.toPlainText())

    def test_demo_cannot_start_real_disk_work(self):
        page = StoragePage(demo=True)
        try:
            with patch("weaselware.ui.storage_page.UsageWorker") as worker:
                page.start_scan()
                worker.assert_not_called()
            self.assertFalse(page.scan_button.isEnabled())
        finally:
            page.deleteLater()

    def test_spawned_worker_pause_resume_and_gui_heartbeat(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "folder").mkdir()
            (root / "folder" / "file").write_bytes(b"x" * 10000)
            worker = UsageWorker((directory,))
            worker.set_paused(True)
            frames, failures, beats = [], [], []
            worker.ready.connect(lambda: frames.append(worker.take_latest()))
            worker.failed.connect(failures.append)
            timer = QTimer()
            timer.setInterval(10)
            timer.timeout.connect(lambda: beats.append(1))
            timer.start()
            worker.start()
            try:
                self.assertTrue(
                    wait_until(lambda: any(frame and frame.state == "paused" for frame in frames))
                )
                self.assertEqual(frames[-1].files, 0)
                worker.set_paused(False)
                self.assertTrue(wait_until(lambda: not worker.isRunning()))
                self.app.processEvents()
                if last := worker.take_latest():
                    frames.append(last)
                self.assertFalse(failures)
                self.assertEqual(frames[-1].state, "completed")
                self.assertEqual(frames[-1].logical, 10000)
                self.assertGreater(len(beats), 5)
            finally:
                timer.stop()
                worker.stop()
                worker.wait(4000)
            self.assertFalse(worker.isRunning())

    def test_closing_window_stops_folder_process_before_destroying_page(self):
        with tempfile.TemporaryDirectory() as directory:
            window = MainWindow(demo=False, start_worker=False, enable_tray=False)
            window.show()
            page = window.pages["folders"]
            page.scope.addItem(directory, directory)
            page.scope.setCurrentIndex(page.scope.count() - 1)
            page.start_scan()
            worker = page.worker
            self.assertTrue(worker.isRunning())
            self.assertFalse(window.close())
            self.assertTrue(window._closing)
            self.assertTrue(wait_until(lambda: not window.isVisible()))
            self.assertIsNone(page.worker)
            window.deleteLater()
            self.app.processEvents()
