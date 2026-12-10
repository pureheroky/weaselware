from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import _support  # noqa: F401

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HAS_QT = importlib.util.find_spec("PySide6") is not None

if HAS_QT:
    from PySide6.QtCore import QCoreApplication, QEvent, QProcess, QSettings, Qt, QTimer
    from PySide6.QtGui import QFontInfo, QIcon
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon

    from weaselware.models import ProcessSample
    from weaselware.providers.demo import DemoCollector
    from weaselware.ui.brand import ICON_SIZES, mascot_pixmap
    from weaselware.ui.fonts import FONT_FAMILY, inter_font
    from weaselware.ui.processes import ProcessTable
    from weaselware.ui.theme import apply_theme
    from weaselware.ui.window import MainWindow


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class InterfaceTests(unittest.TestCase):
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
        self.exceptions = []
        self.previous_hook = sys.excepthook
        sys.excepthook = lambda kind, value, trace: self.exceptions.append(value)
        self.window = MainWindow(demo=True, start_worker=False, enable_tray=False)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        sys.excepthook = self.previous_hook
        self.assertEqual(self.exceptions, [], f"Exceptions in Qt callbacks: {self.exceptions}")

    def test_all_pages_render_with_data(self):
        for page in self.window.pages:
            with self.subTest(page=page):
                self.window.navigate(page)
                self.app.processEvents()
                self.assertFalse(self.window.grab().isNull())

    def test_history_range_and_drive_selection(self):
        self.window.navigate("disk")
        self.window.change_range(300)
        page = self.window.pages["disk"]
        page.selector.setCurrentIndex(1)
        self.assertEqual(page.strip.values[0].text(), "8.0%")
        self.assertEqual(page.charts["active"].chart.seconds, 300)

    def test_pause_freezes_view_and_history_but_keeps_collecting(self):
        old_displayed = self.window.displayed
        self.window.toggle_pause()
        old_history = len(self.window.display_history.samples)
        self.window.receive_sample(DemoCollector().sample(1))
        self.assertIs(self.window.displayed, old_displayed)
        self.assertEqual(len(self.window.display_history.samples), old_history)
        self.assertIsNot(self.window.latest, old_displayed)
        self.window.toggle_pause()
        self.assertIs(self.window.displayed, self.window.latest)

    def test_search_is_literal_and_case_insensitive(self):
        table = self.window.pages["processes"].processes
        process = ProcessSample(111, 1, "APP[1].exe", path="C:\\Apps\\APP[1].exe")
        table.update_processes((process, ProcessSample(222, 2, "other")))
        table.search.setText("app[1].exe")
        self.assertEqual(table.proxy.rowCount(), 1)
        table.search.setText("222")
        self.assertEqual(table.proxy.rowCount(), 1)
        table.search.setText("missing")
        self.assertEqual(table.proxy.rowCount(), 0)
        self.assertFalse(table.empty.isHidden())

    def test_sort_is_numeric_and_selection_survives_refresh(self):
        table = ProcessTable()
        processes = (
            ProcessSample(1, 1, "small", cpu=9),
            ProcessSample(2, 2, "large", cpu=80),
            ProcessSample(3, 3, "unknown"),
        )
        table.update_processes(processes)
        table.table.sortByColumn(2, Qt.SortOrder.DescendingOrder)
        self.assertEqual(table.proxy.index(0, 0).data(), "large")
        self.assertEqual(table.proxy.index(2, 0).data(), "unknown")
        table.table.selectRow(0)
        table.update_processes(tuple(replace(p, cpu=(p.cpu or 0) + 1) for p in processes))
        selected = table.table.selectionModel().selectedRows()[0]
        source = table.proxy.mapToSource(selected)
        self.assertEqual(table.model.processes[source.row()].pid, 2)
        table.table.sortByColumn(2, Qt.SortOrder.AscendingOrder)
        selected = table.table.selectionModel().selectedRows()[0]
        source = table.proxy.mapToSource(selected)
        self.assertEqual(table.model.processes[source.row()].pid, 2)
        table.deleteLater()

    def test_unknown_values_render_without_errors(self):
        sample = replace(
            self.window.latest,
            disks=(),
            networks=(),
            processes=(),
            cores=(),
            cpu_mhz=None,
            pages_in=None,
            volumes=(),
        )
        self.window.receive_sample(sample)
        for key in self.window.pages:
            self.window.navigate(key)
            self.app.processEvents()
        self.assertEqual(self.window.pages["disk"].strip.values[0].text(), "—")

    def test_process_panel_tracks_identity_and_exit(self):
        process = self.window.latest.processes[0]
        self.window.open_process(process)
        dialog = next(iter(self.window._dialogs))
        replacement = replace(process, created=process.created + 1)
        self.window.receive_sample(replace(self.window.latest, processes=(replacement,)))
        self.assertIn("exited", dialog.status.text())
        dialog.close()

    def test_brand_renders_at_small_sizes_and_high_dpi(self):
        for size in (16, 20, 32, 256):
            image = mascot_pixmap(size, dpr=2)
            self.assertEqual(image.width(), size * 2)
            self.assertEqual(image.devicePixelRatio(), 2)
            self.assertGreater(image.toImage().pixelColor(size, size).alpha(), 0)

    def test_inter_is_the_actual_rendering_font(self):
        for font in (
            self.window.title.font(),
            self.window.pages["processes"].processes.search.font(),
            inter_font(8),
        ):
            self.assertEqual(QFontInfo(font).family(), FONT_FAMILY)

    def test_system_information_copies_readable_inventory_and_keeps_cards_on_live_update(self):
        self.window.navigate("system")
        page = self.window.pages["system"]
        first_card = page.grid.itemAt(0).widget()
        page.copy.click()
        copied = self.app.clipboard().text()
        self.assertIn("AMD Ryzen 7 7700X", copied)
        self.assertIn("Demo inventory", copied)
        self.window.receive_sample(replace(self.window.latest, memory_available=8 * 1024**3))
        self.assertIs(page.grid.itemAt(0).widget(), first_card)
        self.assertEqual(page.strip.values[2].text(), "8.0 GiB")
        self.assertFalse(self.window.range_controls.isVisible())

    def test_health_explains_events_preserves_selection_and_updates_live_evidence(self):
        self.window.navigate("health")
        page = self.window.pages["health"]
        page.table.selectRow(2)
        self.app.processEvents()
        self.assertIn("shut down", page.detail_title.text())
        self.assertIn("does not identify a faulty power supply", page.meaning.text())
        selected = page.selected.identity
        sample = replace(self.window.latest, system_events=self.window.latest.system_events[1:])
        self.window.receive_sample(sample)
        self.assertEqual(page.selected.identity, selected)
        self.window.receive_sample(replace(sample, disks=(), cpu=1, cores=(1,) * 16))
        self.assertEqual(page.cards, {})
        self.assertIn("No high-load", page.summary.text())
        self.assertTrue(page.selected)
        page.event_action.click()
        self.assertEqual(self.window.current_page, "system")

    def test_health_does_not_claim_empty_logs_when_read_was_blocked(self):
        self.window.receive_sample(
            replace(
                self.window.latest,
                system_events=(),
                system_events_checked=None,
                system_events_error="Blocked by policy",
            )
        )
        self.window.navigate("health")
        page = self.window.pages["health"]
        self.assertIn("Blocked by policy", page.event_alert.detail.toPlainText())
        self.assertNotIn("No matching events", page.event_status.text())

    def test_navigation_icons_are_distinct(self):
        from weaselware.ui.icons import icon

        images = [icon(key).pixmap(24, 24).toImage() for key in ("processes", "events", "system", "health")]
        for i, image in enumerate(images):
            for other in images[i + 1 :]:
                self.assertNotEqual(image, other)

    def test_sensors_show_live_values_and_preserve_rows_and_selected_drive(self):
        self.window.navigate("sensors")
        page = self.window.pages["sensors"]
        self.assertEqual(page.table.rowCount(), len(self.window.latest.sensors))
        page.drives.setCurrentIndex(1)
        self.assertEqual(page.attributes.rowCount(), 3)
        self.assertEqual(page.drive_strip.values[0].text(), "Passed")
        item = page.table.item(0, 0)
        sample = self.window.latest
        self.window.receive_sample(
            replace(
                sample,
                sensors=(replace(sample.sensors[0], value=81), *sample.sensors[1:]),
                sensors_checked=sample.timestamp + 2,
            )
        )
        self.assertIs(page.table.item(0, 0), item)
        self.assertIn("81.0", page.table.item(0, 2).text())
        self.assertEqual(page.drives.currentData(), "physical:1")

    def test_storage_unknown_is_not_shown_as_passed(self):
        sample = self.window.latest
        unknown = replace(sample.drive_health[0], passed=None, error="No access")
        self.window.receive_sample(replace(sample, drive_health=(unknown,)))
        self.window.navigate("sensors")
        page = self.window.pages["sensors"]
        self.assertEqual(page.drive_strip.values[0].text(), "Not reported")
        self.assertIn("No access", page.drive_alert.detail.toPlainText())

    def test_sensor_failure_is_visible_and_empty_charts_recover_when_data_returns(self):
        sample = self.window.latest
        self.window.receive_sample(
            replace(sample, sensors=(), sensors_error="Sensor setup failed: no connection")
        )
        self.window.navigate("sensors")
        page = self.window.pages["sensors"]
        self.assertTrue(page.sensor_alert.isVisible())
        self.assertEqual(page.sensor_alert.property("severity"), "error")
        self.assertIn("no connection", page.sensor_alert.detail.toPlainText())
        self.assertTrue(page.chart.isHidden())
        self.assertTrue(page.selector.isHidden())
        self.assertTrue(page.hardware_frame.isHidden())
        self.window.receive_sample(replace(sample, sensors_error=""))
        self.assertTrue(page.sensor_alert.isHidden())
        self.assertTrue(page.chart.isVisible())
        self.assertTrue(page.selector.isVisible())
        self.assertTrue(page.hardware_frame.isVisible())
        self.assertGreater(page.table.rowCount(), 0)

    def test_source_sensor_preparation_and_storage_errors_have_distinct_visible_states(self):
        self.window.receive_sample(
            replace(
                self.window.latest,
                sensors=(),
                sensors_error="Preparing sensors: downloading the library…",
                drive_health=(),
                drive_health_error="Storage query was blocked",
            )
        )
        self.window.navigate("sensors")
        page = self.window.pages["sensors"]
        self.assertEqual(page.sensor_alert.title.text(), "Preparing hardware sensors")
        self.assertEqual(page.sensor_alert.property("severity"), "warning")
        self.assertEqual(page.drive_alert.property("severity"), "error")
        self.assertIn("blocked", page.drive_alert.detail.toPlainText())
        self.assertTrue(page.drives.isHidden())
        self.assertTrue(page.drive_strip.isHidden())

    def test_policy_block_stays_visible_while_working_gpu_readings_remain_live(self):
        from weaselware.providers.windows_security import PolicyBlockedError

        sample = replace(self.window.latest, demo=False)
        self.window.receive_sample(replace(sample, sensors_error=str(PolicyBlockedError("reader.exe", 4551))))
        self.window.navigate("sensors")
        page = self.window.pages["sensors"]
        self.assertEqual(page.sensor_alert.title.text(), "Windows blocked the sensor component")
        self.assertEqual(page.sensor_alert.property("severity"), "error")
        self.assertTrue(page.chart.isVisible())
        # The direct signed-driver path is independent of the optional blocked EXE.
        self.assertTrue(page.driver.isEnabled())
        self.assertIn("Automatic retries have stopped", page.sensor_alert.detail.toPlainText())
        self.window.receive_sample(replace(sample, sensors_error=""))
        self.assertTrue(page.sensor_alert.isHidden())
        self.assertTrue(page.driver.isEnabled())

    def test_driver_install_starts_only_after_explicit_action_and_keeps_live_readings(self):
        self.window.navigate("sensors")
        page = self.window.pages["sensors"]
        process = Mock()
        process.readAllStandardOutput.return_value = b""
        page.driver_setup = process
        command = ["C:/WindowsApps/winget.exe", "install", "--id", "namazso.PawnIO"]
        with patch("weaselware.ui.sensors_page.sensor_driver_command", return_value=command):
            page._install_driver()  # Demo mode never changes the real system.
            process.start.assert_not_called()
            self.window.receive_sample(replace(self.window.latest, demo=False))
            process.start.assert_not_called()
            page._install_driver()
            page._install_driver()  # Repeated clicks cannot start two installers.
        process.start.assert_called_once_with(command[0], command[1:])
        self.assertFalse(page.driver.isEnabled())
        self.assertEqual(page.sensor_alert.title.text(), "Installing sensor driver")
        self.assertTrue(page.chart.isVisible())
        page._driver_finished(0, QProcess.ExitStatus.NormalExit)
        self.assertTrue(page.driver.isEnabled())
        self.assertTrue(page.sensor_alert.isHidden())

    def test_driver_install_failure_is_visible_and_reboot_request_is_not_a_failure(self):
        self.window.receive_sample(replace(self.window.latest, demo=False))
        self.window.navigate("sensors")
        page = self.window.pages["sensors"]
        process = Mock()
        process.readAllStandardOutput.return_value = b"Installation declined"
        page.driver_setup = process
        page._driver_finished(1, QProcess.ExitStatus.NormalExit)
        self.assertEqual(page.sensor_alert.property("severity"), "error")
        self.assertIn("Installation declined", page.sensor_alert.detail.toPlainText())
        page._driver_finished(3010, QProcess.ExitStatus.NormalExit)
        self.assertEqual(page.sensor_alert.property("severity"), "warning")
        self.assertIn("Restart Windows", page.sensor_alert.detail.toPlainText())

    def test_close_waits_for_driver_setup_without_terminating_it(self):
        self.window.navigate("sensors")
        page = self.window.pages["sensors"]
        page._driver_installing = True
        self.window.close()
        self.assertTrue(self.window.isVisible())
        self.assertIn("Finishing sensor driver setup", self.window.notice.text())
        self.assertTrue(self.window.isEnabled())
        with patch.object(page.driver_setup, "readAllStandardOutput", return_value=b""):
            page.driver_setup.finished.emit(0, QProcess.ExitStatus.NormalExit)
        self.assertFalse(page._driver_installing)
        self.assertFalse(self.window.isVisible())

    def test_smart_unsupported_explanation_preserves_original_error_in_flat_details(self):
        sample = self.window.latest
        drive = replace(
            sample.drive_health[0],
            passed=None,
            attributes=(),
            availability="unsupported",
            error="This controller does not expose raw SMART through the available Windows methods. This does not mean that the drive has failed.",
            technical_details=("ATA SMART read: OSError: [WinError 1] Incorrect function.",),
        )
        self.window.receive_sample(replace(sample, drive_health=(drive,)))
        self.window.navigate("sensors")
        page = self.window.pages["sensors"]
        self.assertEqual(page.drive_alert.property("severity"), "warning")
        self.assertNotIn("WinError", page.drive_alert.detail.toPlainText())
        self.assertIn("WinError 1", page.drive_technical_text.toPlainText())
        self.assertEqual(page.drive_strip.values[0].text(), "Not reported")

    def test_sensor_graph_can_show_negative_voltage_without_clamping_to_zero(self):
        sample = self.window.latest
        rail = replace(
            sample.sensors[-1],
            key="/board/voltage/-12",
            device="Motherboard",
            name="-12V rail",
            value=-12.045,
        )
        self.window.receive_sample(
            replace(sample, sensors=(rail,), sensors_checked=sample.sensors_checked + 2)
        )
        self.window.navigate("sensors")
        page = self.window.pages["sensors"]
        self.assertIn("-12.045", page.table.item(0, 2).text())
        minimum, maximum = page.chart.chart._bounds()
        self.assertLess(minimum, -12.045)
        self.assertEqual(maximum, 0)

    def test_graph_hover_reuses_picture_but_live_samples_rebuild_it(self):
        chart = self.window.pages["overview"].activity.chart
        self.app.processEvents()
        chart.repaint()
        with patch.object(chart, "_draw_background", wraps=chart._draw_background) as draw:
            for x in range(10, 110, 10):
                chart.hover_x = x
                chart.repaint()
            draw.assert_not_called()
            old_end = chart.end
            sample = replace(self.window.latest, cpu=99, monotonic=old_end + 1)
            self.window.receive_sample(sample)
            chart.repaint()
            self.assertEqual(draw.call_count, 1)
            self.assertEqual(chart.end, sample.monotonic)
            self.assertEqual(chart.series[0][2][-1][1], 99)
            chart.resize(chart.width() + 10, chart.height())
            chart.repaint()
            self.assertEqual(draw.call_count, 2)

    def test_hidden_and_minimized_windows_collect_without_rendering_and_restore_latest(self):
        page = self.window.pages["overview"]
        original = self.window.latest
        self.window.hide()
        self.assertIsNone(page.activity.chart._background)
        with patch.object(page, "render", wraps=page.render) as render:
            for step in range(1, 5):
                self.window.receive_sample(
                    replace(original, cpu=step * 20, monotonic=original.monotonic + step)
                )
            render.assert_not_called()
            self.assertEqual(self.window.latest.cpu, 80)
            self.assertEqual(self.window.history.samples[-1].cpu, 80)
            self.assertIn("80.0%", self.window.tray.icon.toolTip())
            self.window.show()
            self.app.processEvents()
            self.assertEqual(page.activity.chart.series[0][2][-1][1], 80)
            render.assert_called()
        self.window.showMinimized()
        self.app.processEvents()
        with patch.object(page, "render", wraps=page.render) as render:
            self.window.receive_sample(replace(original, cpu=35, monotonic=original.monotonic + 5))
            render.assert_not_called()
            self.window.showNormal()
            self.app.processEvents()
            self.assertEqual(page.activity.chart.series[0][2][-1][1], 35)

    def test_repeated_render_requests_do_not_rebuild_the_same_chart_data(self):
        page = self.window.pages["overview"]
        with patch.object(page, "render", wraps=page.render) as render:
            self.window.render()
            self.window.render()
            render.assert_not_called()
            self.window.change_range(300)
            self.assertEqual(render.call_count, 1)

    def test_pages_are_created_on_demand_and_reused_without_deferring_collection(self):
        self.assertEqual(set(self.window.pages.loaded), {"overview"})
        self.assertTrue(self.window.latest.sensors)
        self.assertIsNotNone(self.window.latest.system_info)
        self.window.navigate("sensors")
        page = self.window.pages["sensors"]
        self.window.navigate("overview")
        self.window.navigate("sensors")
        self.assertIs(self.window.pages["sensors"], page)
        self.assertEqual(set(self.window.pages.loaded), {"overview", "sensors"})

    def test_closed_preferences_do_not_accumulate_under_the_main_window(self):
        from weaselware.ui.dialogs import SettingsDialog

        for _ in range(5):
            QTimer.singleShot(0, lambda: QApplication.activeModalWidget().reject())
            self.window.open_settings()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertEqual(self.window.findChildren(SettingsDialog), [])

    def test_graph_tooltip_uses_current_samples_and_retains_gaps(self):
        from PySide6.QtCore import QEvent, QPointF
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QToolTip

        chart = self.window.pages["overview"].activity.chart
        chart.set_series([("CPU", "#ff465b", [(1, 25), (2, None), (3, 80)])], seconds=2, end=3)
        area = chart._area()
        position = QPointF(area.center().x(), area.center().y())
        event = QMouseEvent(
            QEvent.Type.MouseMove,
            position,
            position,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        with patch.object(QToolTip, "showText") as show:
            chart.mouseMoveEvent(event)
            self.assertIn("unavailable", show.call_args.args[1])

    def test_graph_decimation_preserves_spikes_gaps_and_raw_history(self):
        from weaselware.ui.charts import visible_points

        points = [(i / 10, 10.0) for i in range(1000)]
        points[15] = (1.5, 100.0)
        points[16] = (1.6, 0.0)
        points[500] = (50.0, None)
        reduced = visible_points(points, 0, 100, 50)
        self.assertIn((1.5, 100.0), reduced)
        self.assertIn((1.6, 0.0), reduced)
        self.assertIn((50.0, None), reduced)
        self.assertEqual(reduced[0], points[0])
        self.assertEqual(reduced[-1], points[-1])
        self.assertEqual(reduced, sorted(reduced, key=lambda point: point[0]))
        self.assertLess(len(reduced), 220)
        self.assertEqual(len(points), 1000)

    def test_preferences_uses_custom_popup_and_keyboard_selection(self):
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QListView, QStyle

        from weaselware.ui.components import ComboItemDelegate
        from weaselware.ui.dialogs import SettingsDialog

        dialog = SettingsDialog(1000, False, self.window)
        dialog.show()
        combo = dialog.interval
        self.assertIsInstance(combo.view(), QListView)
        self.assertIsInstance(combo.itemDelegate(), ComboItemDelegate)
        self.assertEqual(combo.style().styleHint(QStyle.StyleHint.SH_ComboBox_Popup, None, combo), 0)
        combo.showPopup()
        self.app.processEvents()
        QTest.keyClick(combo.view(), Qt.Key.Key_Down)
        QTest.keyClick(combo.view(), Qt.Key.Key_Return)
        self.assertEqual(combo.currentData(), 2000)
        dialog.close()

    def test_tray_uses_the_mascot_without_the_window_icon_background(self):
        from weaselware.ui.brand import mascot_icon

        self.assertEqual(self.window.windowIcon().cacheKey(), mascot_icon().cacheKey())
        tray = self.window.tray.icon.icon()
        self.assertEqual(tray.cacheKey(), mascot_icon(tile=False).cacheKey())
        for size in (16, 20, 24, 32):
            actual = tray.pixmap(size, size).toImage()
            expected = mascot_pixmap(size, tile=False).toImage()
            self.assertEqual(actual, expected)
            # Left center lies inside the dark tile but outside the weasel head.
            self.assertEqual(actual.pixelColor(0, size // 2).alpha(), 0)
            self.assertGreater(mascot_pixmap(size, tile=True).toImage().pixelColor(0, size // 2).alpha(), 0)
        self.assertEqual({size.width() for size in mascot_icon().availableSizes()}, set(ICON_SIZES))

    def test_windows_ico_is_readable_as_a_multi_size_icon(self):
        from scripts.make_icon import ico_bytes

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "weaselware.ico"
            path.write_bytes(ico_bytes())
            loaded = QIcon(str(path))
            self.assertFalse(loaded.isNull())
            self.assertEqual({size.width() for size in loaded.availableSizes()}, set(ICON_SIZES))

    def test_no_tray_does_not_allow_hiding_the_window(self):
        self.window.tray.hide_window()
        self.assertTrue(self.window.isVisible())

    def test_tray_hide_and_activation_restore_the_window(self):
        tray = self.window.tray
        tray.enabled = True
        with patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True):
            tray.refresh()
            tray.hide_action.trigger()
            self.assertTrue(self.window.isHidden())
            tray.icon.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
            self.assertTrue(self.window.isVisible())

    def test_tray_pause_and_resume_use_the_same_view_state(self):
        tray = self.window.tray
        tray.pause_action.trigger()
        self.assertTrue(self.window.paused)
        self.assertEqual(tray.pause_action.text(), "Resume view")
        tray.pause_action.trigger()
        self.assertFalse(self.window.paused)
        self.assertEqual(tray.pause_action.text(), "Pause view")

    def test_tray_tooltip_keeps_live_metrics_when_view_is_paused(self):
        old = self.window.displayed
        self.window.toggle_pause()
        self.window.receive_sample(replace(old, cpu=63, memory_percent=50))
        self.assertIs(self.window.displayed, old)
        self.assertIn("CPU 63.0%", self.window.tray.icon.toolTip())
        self.assertIn("RAM 50.0%", self.window.tray.icon.toolTip())
        self.assertIn("View paused", self.window.tray.icon.toolTip())

    def test_tray_quit_exits_even_when_main_window_is_hidden(self):
        self.window.hide()
        with patch.object(self.app, "quit") as quit_app:
            self.window.tray.quit_action.trigger()
            quit_app.assert_called_once()
        self.window._quit_requested = False
