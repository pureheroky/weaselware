from __future__ import annotations

import os
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import patch

import _support  # noqa: F401

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from weaselware.initialization import StartupCheck
from weaselware.providers import inventory
from weaselware.ui.components import ReadOnlyText, label
from weaselware.ui.theme import apply_theme
from weaselware.ui.window import MainWindow


class LoadingAndSelectionTests(unittest.TestCase):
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
        self.window = MainWindow(demo=True, start_worker=False, enable_tray=False)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def enable_startup(self):
        self.window._startup_active = True
        self.window.shell.setCurrentIndex(0)

    def test_unchanged_error_selection_survives_live_chart_updates_and_keyboard_copy(self):
        sample = replace(self.window.latest, sensors_error="Select this original sensor diagnostic")
        self.window.navigate("sensors")
        self.window.receive_sample(sample)
        page = self.window.pages["sensors"]
        page.sensor_alert.detail.selectAll()
        selected = page.sensor_alert.detail.textCursor().selectedText()
        for index in range(10):
            self.window.receive_sample(
                replace(
                    sample,
                    cpu=index,
                    monotonic=sample.monotonic + index,
                    sensors_checked=sample.sensors_checked + index,
                )
            )
        self.assertEqual(page.sensor_alert.detail.textCursor().selectedText(), selected)
        self.assertEqual(self.window.latest.cpu, 9)
        page.sensor_alert.detail.setFocus()
        QTest.keyClick(page.sensor_alert.detail, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(QApplication.clipboard().text(), selected)

    def test_readonly_text_updates_live_and_preserves_reverse_selection_and_unicode_offsets(self):
        text = ReadOnlyText()
        text.setPlainText("😀 value: 10\nSelected text")
        cursor = text.textCursor()
        cursor.setPosition(26)
        cursor.setPosition(13, QTextCursor.MoveMode.KeepAnchor)
        text.setTextCursor(cursor)
        before = cursor.selectedText()
        text.setPlainText("😀 value: 1000\nSelected text")
        self.assertEqual(text.textCursor().selectedText(), before)
        self.assertGreater(text.textCursor().anchor(), text.textCursor().position())
        self.assertIn("1000", text.toPlainText())
        changes = QSignalSpy(text.document().contentsChanged)
        text.setPlainText(text.toPlainText())
        self.assertEqual(changes.count(), 0)

    def test_selected_label_survives_changed_values_and_prefix_insertion(self):
        text = label("Memory: 10 GiB · selected detail")
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        start = text.text().index("selected")
        text.setSelection(start, len("selected detail"))
        text.setText("Memory: 100 GiB · selected detail")
        self.assertEqual(text.selectedText(), "selected detail")
        text.setText("Updated · Memory: 100 GiB · selected detail")
        self.assertEqual(text.selectedText(), "selected detail")

    def test_windows_line_endings_do_not_rewrite_the_document_or_clear_selection(self):
        text = ReadOnlyText()
        message = "Query error\r\nOriginal diagnostic\r\nWindows\u00a0device"
        text.setPlainText(message)
        text.selectAll()
        selected = text.textCursor().selectedText()
        changes = QSignalSpy(text.document().contentsChanged)
        for frame in range(10):
            text.setPlainText(message)
        self.assertEqual(changes.count(), 0)
        self.assertEqual(text.textCursor().selectedText(), selected)
        self.assertFalse(text.document().isUndoAvailable())

    def test_inventory_refresh_reuses_selected_fields(self):
        self.window.navigate("system")
        page = self.window.pages["system"]
        key, field = next(iter(page._fields.items()))
        field.setSelection(0, len(field.text()))
        selected = field.selectedText()
        sample = self.window.latest
        self.window.receive_sample(
            replace(
                sample,
                system_info=replace(sample.system_info, checked_at=sample.system_info.checked_at + 300),
            )
        )
        self.assertIs(page._fields[key], field)
        self.assertEqual(field.selectedText(), selected)

    def test_startup_waits_for_real_first_attempts_then_opens_with_explicit_errors(self):
        self.enable_startup()
        sample = replace(
            self.window.latest,
            startup_pending=("inventory", "sensors", "storage", "events"),
            sensors_error="Hardware sensor reading is starting.",
        )
        opened = QSignalSpy(self.window.initialized)
        self.window.receive_sample(sample)
        self.assertEqual(self.window.shell.currentIndex(), 0)
        self.assertEqual(self.window.startup.progress.value(), 2)
        self.assertEqual(self.window.startup.error_text.toPlainText(), "")
        self.window.receive_sample(
            replace(sample, startup_pending=("storage",), sensors_error="The sensor driver is unavailable")
        )
        self.assertEqual(self.window.startup.progress.value(), 5)
        self.assertTrue(self.window._startup_active)
        self.window.receive_sample(
            replace(sample, startup_pending=(), drive_health_error="Storage access denied")
        )
        self.assertTrue(self.window._startup_active)
        self.assertEqual(opened.count(), 0)
        self.assertTrue(opened.wait(1500))
        self.assertFalse(self.window._startup_active)
        self.assertEqual(self.window.shell.currentIndex(), 1)
        self.assertEqual(opened.count(), 1)
        self.assertEqual(self.window.latest.drive_health_error, "Storage access denied")

    def test_initial_steps_update_before_first_metrics_without_opening_an_empty_window(self):
        window = MainWindow(demo=False, start_worker=False, enable_tray=False, startup=True)
        window.show()
        try:
            window.worker.startup_changed.emit(StartupCheck("core", "loading"))
            window.worker.startup_changed.emit(StartupCheck("inventory", "ready"))
            self.app.processEvents()
            self.assertEqual(window.startup.rows["inventory"][1].text(), "Ready")
            self.assertEqual(window.startup.rows["sensors"][1].text(), "Waiting")
            self.assertEqual(window.startup.progress.value(), 2)
            self.assertIn("2/6", window.startup.phase.text())
            self.assertIsNone(window.latest)
            self.assertEqual(window.shell.currentIndex(), 0)
            window.worker.startup_changed.emit(StartupCheck("sensors", "unavailable", "Sensor access denied"))
            self.app.processEvents()
            self.assertEqual(window.startup.progress.value(), 3)
            self.assertIn("3/6", window.startup.phase.text())
            self.assertIn("Sensor access denied", window.startup.error_text.toPlainText())
            self.assertFalse(window.startup.complete)
            self.assertTrue(window.startup.continue_button.isHidden())
        finally:
            window.close()
            window.deleteLater()

    def test_old_metric_snapshot_does_not_regress_independent_completed_steps(self):
        self.enable_startup()
        self.window.startup.update_check(StartupCheck("inventory", "ready"))
        sample = replace(self.window.latest, startup_pending=("inventory", "sensors", "storage", "events"))
        self.window.receive_sample(sample)
        self.assertEqual(self.window.startup.rows["inventory"][1].text(), "Ready")
        self.assertEqual(self.window.startup.progress.value(), 3)
        self.assertTrue(self.window._startup_active)
        self.window.startup.reset()
        self.assertEqual(self.window.startup.rows["inventory"][1].text(), "Waiting")

    def test_slow_initialization_can_open_data_without_stopping_background_collection(self):
        self.enable_startup()
        self.window.receive_sample(replace(self.window.latest, startup_pending=("storage",)))
        self.window.startup.allow_partial()
        self.assertTrue(self.window.startup.continue_button.isVisible())
        with patch.object(self.window.worker, "stop") as stopped:
            self.window.startup.continue_button.click()
        stopped.assert_not_called()
        QTest.qWait(600)
        self.assertFalse(self.window._startup_active)
        self.assertEqual(self.window.latest.startup_pending, ("storage",))

    def test_startup_failure_has_copyable_reason_and_explicit_retry(self):
        self.enable_startup()
        self.window.collection_failed("Collector exited: policy denied a dependency")
        self.window._worker_finished()
        self.assertIn("policy denied", self.window.startup.error_text.toPlainText())
        self.assertTrue(self.window.startup.retry_button.isVisible())
        with patch.object(self.window.worker, "restart", return_value=True) as restarted:
            self.window.startup.retry_button.click()
        restarted.assert_called_once()
        self.assertEqual(self.window.startup.error_text.toPlainText(), "")

    def test_failed_inventory_and_event_attempts_do_not_remain_pending(self):
        with (
            patch.object(inventory.sys, "platform", "win32"),
            patch.object(inventory, "basic_info", return_value=self.window.latest.system_info),
        ):
            reader = inventory.SystemDetails(start=False)
        try:
            self.assertEqual(set(reader.pending()), {"inventory", "events"})
            with (
                patch.object(reader, "_query", side_effect=OSError("CIM denied")),
                patch.object(reader._stop, "wait", side_effect=lambda seconds: reader._stop.set()),
            ):
                reader._run()
            self.assertEqual(reader.pending(), ())
            self.assertIn("CIM denied", reader.snapshot()[1])
        finally:
            reader.close()

    def test_startup_without_first_measurement_cannot_open_an_empty_interface(self):
        window = MainWindow(demo=False, start_worker=False, enable_tray=False, startup=True)
        try:
            window.startup.allow_partial()
            window.startup.open_available.emit()
            self.assertTrue(window._startup_active)
            self.assertTrue(window.startup.continue_button.isHidden())
            self.assertIn("first system measurements", window.startup.hint.text())
        finally:
            window.close()
            window.deleteLater()

    def test_late_sample_during_shutdown_does_not_finish_startup(self):
        self.enable_startup()
        opened = QSignalSpy(self.window.initialized)
        with (
            patch.object(self.window.worker, "isRunning", return_value=True),
            patch.object(self.window.worker, "stop"),
        ):
            self.window.close()
            self.window.receive_sample(self.window.latest)
        self.assertTrue(self.window._startup_active)
        self.assertEqual(opened.count(), 0)
        self.assertIn("Stopping collectors", self.window.startup.phase.text())

    def test_loading_animation_moves_while_first_sample_is_pending(self):
        self.enable_startup()
        self.window.startup.render(None)
        indicator = self.window.startup.indicator
        first = indicator.grab().toImage()
        QTest.qWait(180)
        second = indicator.grab().toImage()
        self.assertNotEqual(first, second)
        self.assertTrue(self.window._startup_active)
        self.assertFalse(self.window.startup.details.toggle.isChecked())

    def test_closing_during_completion_prevents_a_late_window_transition(self):
        self.enable_startup()
        opened = QSignalSpy(self.window.initialized)
        self.window.receive_sample(replace(self.window.latest, startup_pending=()))
        self.assertTrue(self.window.startup._transitioning)
        self.window.close()
        QTest.qWait(600)
        self.assertEqual(opened.count(), 0)
