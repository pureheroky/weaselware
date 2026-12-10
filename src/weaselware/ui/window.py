from __future__ import annotations

import logging
import sys
import time
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QSettings, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..history import History
from ..models import Snapshot
from ..providers.demo import DemoCollector
from ..reports import metrics_csv, processes_csv, report_json, save_atomic
from ..worker import MonitorWorker
from .brand import mascot_icon
from .components import button, label
from .dialogs import ProcessDialog, SettingsDialog
from .icons import icon
from .pages import EventsPage, OverviewPage, ProcessesPage, ResourcePage
from .sensors_page import SensorsPage
from .startup import StartupPage
from .storage_page import StoragePage
from .system_pages import HealthPage, SystemPage
from .theme import RED
from .tray import TrayController

PAGE_INFO = {
    "overview": "System overview",
    "system": "System information",
    "health": "System health",
    "sensors": "Sensors & SMART",
    "cpu": "Processor",
    "memory": "Memory",
    "disk": "Disk diagnostics",
    "folders": "Large folders",
    "network": "Network",
    "processes": "Processes",
    "events": "Event journal",
}


class Pages(Mapping):
    """Keep navigation discoverable while constructing only pages the user opens."""

    def __init__(self, factory):
        self.factory = factory
        self.loaded = {}

    def __getitem__(self, key):
        if key not in PAGE_INFO:
            raise KeyError(key)
        if key not in self.loaded:
            self.loaded[key] = self.factory(key)
        return self.loaded[key]

    def __iter__(self):
        return iter(PAGE_INFO)

    def __len__(self):
        return len(PAGE_INFO)


class MainWindow(QMainWindow):
    sample_ready = Signal(object)
    initialized = Signal()

    def __init__(
        self,
        *,
        demo: bool = False,
        start_worker: bool = True,
        enable_tray: bool = True,
        startup: bool = False,
    ) -> None:
        super().__init__()
        self.setWindowTitle("Weaselware" + (" · Demo" if demo else ""))
        self.setWindowIcon(mascot_icon())
        self.resize(1460, 960)
        self.setMinimumSize(1120, 760)
        self.settings = QSettings("Weaselware", "Weaselware")
        self.demo = demo
        self.history = History()
        self.display_history: History | None = None
        self.latest: Snapshot | None = None
        self.displayed: Snapshot | None = None
        self.paused = False
        self.seconds = 60
        self.current_page = "overview"
        self.interval_ms = int(self.settings.value("interval", 1000))
        if self.interval_ms not in (500, 1000, 2000):
            self.interval_ms = 1000
        self._closing = False
        self._quit_requested = False
        self._collection_error = ""
        self._feedback = ""
        self._last_slow_render = -float("inf")
        self._render_stamp = None
        self._dialogs: set[ProcessDialog] = set()
        self._startup_active = startup
        self._initializing = True
        self._build()
        geometry = self.settings.value("geometry")
        if geometry:
            self.restoreGeometry(geometry)
        self.worker = MonitorWorker(demo=demo, interval_ms=self.interval_ms, parent=self)
        self.worker.ready.connect(self._take_latest, Qt.ConnectionType.QueuedConnection)
        self.worker.failed.connect(self.collection_failed, Qt.ConnectionType.QueuedConnection)
        self.worker.startup_changed.connect(self._startup_changed, Qt.ConnectionType.QueuedConnection)
        self.worker.finished.connect(self._worker_finished)
        if demo:
            provider = DemoCollector()
            for offset in range(-300, 1):
                self.history.append(provider.sample(float(offset)))
            self.receive_sample(provider.sample(0))
        self._shortcuts()
        self.tray = TrayController(self, enabled=enable_tray)
        if self.settings.value("on_top", False, type=bool):
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        if start_worker:
            self.worker.start()
        self._initializing = False
        self.startup_timer = QTimer(self)
        self.startup_timer.setSingleShot(True)
        self.startup_timer.timeout.connect(self.startup.allow_partial)
        if startup:
            self.startup_timer.start(15000)

    def _build(self) -> None:
        root = QWidget()
        horizontal = QHBoxLayout(root)
        horizontal.setContentsMargins(0, 0, 0, 0)
        horizontal.setSpacing(0)
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(204)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(16, 24, 16, 16)
        side.setSpacing(7)
        brand = QHBoxLayout()
        brand.setSpacing(8)
        mark = QLabel()
        mark.setFixedSize(28, 28)
        mark.setPixmap(icon("logo", RED, 28).pixmap(28, 28))
        brand.addWidget(mark)
        name = label("Weaselware")
        name.setStyleSheet("font-size: 20px; font-weight: 700; letter-spacing: -0.5px;")
        brand.addWidget(name)
        brand.addStretch()
        side.addLayout(brand)
        side.addSpacing(24)
        group = QButtonGroup(self)
        group.setExclusive(True)
        self.nav: dict[str, QPushButton] = {}
        for key, text, glyph in (
            ("overview", "Overview", "overview"),
            ("system", "System", "system"),
            ("health", "Health", "health"),
            ("sensors", "Sensors", "sensors"),
            ("cpu", "Processor", "cpu"),
            ("memory", "Memory", "memory"),
            ("disk", "Disk diagnostics", "disk"),
            ("folders", "Large folders", "folders"),
            ("network", "Network", "network"),
            ("processes", "Processes", "processes"),
            ("events", "Event journal", "events"),
        ):
            nav = QPushButton(text)
            nav.setObjectName("nav")
            nav.setCheckable(True)
            nav.setChecked(key == "overview")
            nav.setIcon(icon(glyph, RED if key == "overview" else "#969aaa"))
            nav.setIconSize(QSize(19, 19))
            nav.clicked.connect(lambda checked=False, page=key: self.navigate(page))
            group.addButton(nav)
            side.addWidget(nav)
            self.nav[key] = nav
        side.addStretch()
        preferences = button("Preferences", "settings")
        preferences.setObjectName("nav")
        preferences.clicked.connect(self.open_settings)
        side.addWidget(preferences)
        horizontal.addWidget(sidebar)
        main = QWidget()
        body = QVBoxLayout(main)
        body.setContentsMargins(28, 23, 28, 12)
        body.setSpacing(14)
        header = QHBoxLayout()
        header.setSpacing(10)
        self.title = label(PAGE_INFO["overview"], "pageTitle")
        header.addWidget(self.title)
        header.addStretch()
        self.range_controls = QWidget()
        range_layout = QHBoxLayout(self.range_controls)
        range_layout.setContentsMargins(0, 0, 0, 0)
        range_layout.setSpacing(2)
        ranges = QButtonGroup(self)
        for seconds, text in ((60, "1m"), (300, "5m"), (900, "15m"), (1800, "30m")):
            item = QPushButton(text)
            item.setObjectName("range")
            item.setCheckable(True)
            item.setChecked(seconds == self.seconds)
            item.setToolTip(f"Show the last {seconds // 60} minute{'s' if seconds > 60 else ''}")
            item.setAccessibleName(f"History: {seconds // 60} minutes")
            item.clicked.connect(lambda checked=False, value=seconds: self.change_range(value))
            ranges.addButton(item)
            range_layout.addWidget(item)
        header.addWidget(self.range_controls)
        header.addSpacing(8)
        self.pause_button = button("Pause", "pause")
        self.pause_button.setToolTip("Freeze the displayed view · Ctrl+Space")
        self.pause_button.clicked.connect(self.toggle_pause)
        header.addWidget(self.pause_button)
        self.export_button = button("Export report", "export", primary=True)
        self.export_button.setToolTip("Export local metrics or a process snapshot · Ctrl+E")
        self.export_button.clicked.connect(self.export_report)
        self.export_button.setEnabled(False)
        header.addWidget(self.export_button)
        body.addLayout(header)
        self.notice = label("", "notice", wrap=True)
        self.notice.hide()
        body.addWidget(self.notice)
        self.stack = QStackedWidget()
        self.page_indices: dict[str, int] = {}
        self.pages = Pages(self._create_page)
        self.pages["overview"]
        body.addWidget(self.stack, 1)
        horizontal.addWidget(main, 1)
        self.startup = StartupPage(demo=self.demo)
        self.startup.open_available.connect(self._finish_startup)
        self.startup.transition_finished.connect(self._open_initialized)
        self.startup.retry.connect(self._retry_startup)
        self.shell = QStackedWidget()
        startup_scroll = QScrollArea()
        startup_scroll.setWidgetResizable(True)
        startup_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        startup_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        startup_scroll.setWidget(self.startup)
        self.shell.addWidget(startup_scroll)
        self.shell.addWidget(root)
        self.shell.setCurrentIndex(0 if self._startup_active else 1)
        self.setCentralWidget(self.shell)
        self.feedback_timer = QTimer(self)
        self.feedback_timer.setSingleShot(True)
        self.feedback_timer.timeout.connect(self._clear_feedback)
        self._refresh_notice()

    def _create_page(self, key):
        if key in ("cpu", "memory", "disk", "network"):
            page = ResourcePage(key)
            if key == "disk":
                page.find_folders.connect(lambda: self.navigate("folders"))
        elif key == "folders":
            page = StoragePage(demo=self.demo)
            page.idle.connect(self._scanner_finished)
        elif key == "sensors":
            page = SensorsPage()
            page.elevate.connect(self.request_quit)
            page.driver_setup.finished.connect(self._driver_setup_finished)
            page.driver_setup.errorOccurred.connect(self._driver_setup_finished)
        else:
            page = {
                "overview": OverviewPage,
                "processes": ProcessesPage,
                "events": EventsPage,
                "system": SystemPage,
                "health": HealthPage,
            }[key]()
            if key in ("overview", "health"):
                page.navigate.connect(self.navigate)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        self.page_indices[key] = self.stack.addWidget(scroll)
        processes = getattr(page, "processes", None)
        if processes:
            processes.activated.connect(self.open_process)
        return page

    def _refresh_notice(self) -> None:
        messages = []
        if self.demo:
            messages.append("Demo data")
        if self._collection_error:
            messages.append(self._collection_error)
            if self.latest:
                messages.append(f"Last sample: {datetime.fromtimestamp(self.latest.timestamp):%H:%M:%S}")
        elif self.displayed is None:
            messages.append("Reading system metrics…")
        elif self.paused:
            messages.append(
                f"System monitor view paused at {datetime.fromtimestamp(self.displayed.timestamp):%H:%M:%S}; folder scans are independent"
                if self.current_page == "folders"
                else f"View paused at {datetime.fromtimestamp(self.displayed.timestamp):%H:%M:%S}"
            )
        if self.displayed:
            messages.extend(self.displayed.warnings)
        if self._feedback:
            messages.append(self._feedback)
        self.notice.setText(" · ".join(messages))
        severity = "error" if self._collection_error else "warning"
        if self.notice.property("severity") != severity:
            self.notice.setProperty("severity", severity)
            self.notice.style().unpolish(self.notice)
            self.notice.style().polish(self.notice)
        self.notice.setVisible(bool(messages))

    def _clear_feedback(self) -> None:
        self._feedback = ""
        self._refresh_notice()

    def _shortcuts(self) -> None:
        for sequence, callback in (
            ("Ctrl+Space", self.toggle_pause),
            ("Ctrl+E", self.export_report),
            ("Ctrl+,", self.open_settings),
            ("Ctrl+F", self.focus_search),
        ):
            action = QAction(self)
            action.setShortcut(QKeySequence(sequence))
            action.triggered.connect(callback)
            self.addAction(action)

    def focus_search(self) -> None:
        processes = getattr(self.pages[self.current_page], "processes", None)
        if processes:
            processes.search.setFocus()

    @Slot(str)
    def navigate(self, page: str) -> None:
        if page not in self.pages:
            return
        self.current_page = page
        self.nav[page].setChecked(True)
        for key, nav in self.nav.items():
            nav.setIcon(icon(key, RED if key == page else "#969aaa"))
        self.title.setText(PAGE_INFO[page])
        self.range_controls.setVisible(page not in ("processes", "events", "system", "health", "folders"))
        self.pause_button.setVisible(page != "folders")
        self.export_button.setVisible(page != "folders")
        self.stack.setCurrentIndex(self.page_indices[page])
        self.render()

    def change_range(self, seconds: int) -> None:
        self.seconds = seconds
        self.render()

    @Slot(object)
    def receive_sample(self, sample: Snapshot) -> None:
        self.latest = sample
        self._collection_error = ""
        self.history.append(sample)
        if not self.paused:
            self.displayed = sample
            self.render()
        else:
            self._refresh_notice()
        self.export_button.setEnabled(True)
        self.sample_ready.emit(sample)
        if self._startup_active and not self._closing:
            self.startup.render(sample)
            if self.startup.complete and not self._initializing:
                self._finish_startup()

    def _finish_startup(self):
        if not self._startup_active or self.latest is None or self._closing:
            return
        self.startup_timer.stop()
        self.startup.finish_transition()

    @Slot(object)
    def _startup_changed(self, check):
        if self._startup_active and not self._closing:
            self.startup.update_check(check)

    def _open_initialized(self):
        if not self._startup_active or self.latest is None or self._closing:
            return
        self._startup_active = False
        self.shell.setCurrentIndex(1)
        self.render()
        self.initialized.emit()

    def _retry_startup(self):
        if self._startup_active and self.worker.restart():
            self._collection_error = ""
            self.startup.reset()
            self.startup_timer.start(15000)

    def _take_latest(self) -> None:
        if (sample := self.worker.take_latest()) is not None:
            self.receive_sample(sample)

    def render(self) -> None:
        started = time.perf_counter()
        if self.displayed is None or self._startup_active or not self.isVisible() or self.isMinimized():
            return
        self._refresh_notice()
        sample = self.displayed
        history = self.display_history if self.paused and self.display_history else self.history
        stamp = (id(sample), id(history), self.current_page, self.seconds)
        if stamp == self._render_stamp:
            return
        self.pages[self.current_page].render(sample, history, self.seconds)
        self._render_stamp = stamp
        elapsed = time.perf_counter() - started
        if elapsed > 0.1 and started - self._last_slow_render > 30:
            logging.warning(
                "Slow UI update: page=%s duration_ms=%.0f processes=%d",
                self.current_page,
                elapsed * 1000,
                len(sample.processes),
            )
            self._last_slow_render = started

    def toggle_pause(self) -> None:
        if self._startup_active:
            return
        self.paused = not self.paused
        if self.paused:
            self.display_history = History()
            self.display_history.samples = self.history.samples.copy()
            self.display_history.events = self.history.events.copy()
        else:
            self.display_history = None
            self.displayed = self.latest
        self.pause_button.setText("Resume" if self.paused else "Pause")
        self.pause_button.setIcon(icon("play" if self.paused else "pause"))
        self.render()
        self.tray.refresh()

    @Slot(str)
    def collection_failed(self, message: str) -> None:
        self._collection_error = message
        if self._startup_active:
            self.startup.set_failure(message)
        self._refresh_notice()

    def open_settings(self) -> None:
        if self._startup_active:
            return
        on_top = bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        dialog = SettingsDialog(self.interval_ms, on_top, self)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.interval_ms = dialog.interval.currentData()
                self.worker.set_interval(self.interval_ms)
                self.settings.setValue("interval", self.interval_ms)
                self.settings.setValue("on_top", dialog.on_top.isChecked())
                if on_top != dialog.on_top.isChecked():
                    self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, dialog.on_top.isChecked())
                    self.show()
                self.render()
        finally:
            dialog.deleteLater()

    @Slot(object)
    def open_process(self, process) -> None:
        dialog = ProcessDialog(process, self)
        self.sample_ready.connect(dialog.update_sample)
        self._dialogs.add(dialog)
        dialog.destroyed.connect(lambda: self._dialogs.discard(dialog))
        dialog.show()

    def export_report(self) -> None:
        if self._startup_active:
            return
        if self.current_page == "folders":
            self.pages["folders"].export()
            return
        if self.displayed is None:
            return
        path, selected = QFileDialog.getSaveFileName(
            self,
            "Export local report",
            f"Weaselware-{datetime.now():%Y%m%d-%H%M%S}.json",
            "Full report (*.json);;OS metric history (*.csv);;Process snapshot (*.csv)",
            options=QFileDialog.Option.DontUseNativeDialog,
        )
        if not path:
            return
        history = self.display_history if self.paused and self.display_history else self.history
        try:
            is_json = selected.startswith("Full")
            suffix = ".json" if is_json else ".csv"
            target = Path(path).with_suffix(suffix)
            if target != Path(path) and target.exists():
                answer = QMessageBox.question(self, "Replace report?", f"Replace {target.name}?")
                if answer != QMessageBox.StandardButton.Yes:
                    return
            content = (
                report_json(self.displayed, history)
                if is_json
                else processes_csv(self.displayed)
                if selected.startswith("Process")
                else metrics_csv(history)
            )
            save_atomic(target, content, csv_file=not is_json)
            self._feedback = f"Report saved to {target}"
            self._refresh_notice()
            self.feedback_timer.start(8000)
        except (OSError, ValueError):
            logging.exception("Report export failed")
            QMessageBox.warning(
                self, "Export failed", "Could not save this report. Choose a writable location and try again."
            )

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.render()
        if sys.platform == "win32":
            # Keep native resize, snap, keyboard navigation and title-bar controls.
            try:
                import ctypes

                enabled = ctypes.c_int(1)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    ctypes.c_void_p(int(self.winId())),
                    20,
                    ctypes.byref(enabled),
                    ctypes.sizeof(enabled),
                )
            except (OSError, AttributeError):
                pass

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and not self.isMinimized():
            self.render()

    def closeEvent(self, event: QCloseEvent) -> None:
        self.startup.cancel_transition()
        scanner = self.pages.loaded.get("folders")
        scanner_busy = scanner is not None and scanner.is_running()
        if scanner_busy:
            scanner.stop()
        sensors = self.pages.loaded.get("sensors")
        if sensors is not None and sensors._driver_installing:
            self._closing = True
            self._feedback = "Finishing sensor driver setup before closing…"
            self._refresh_notice()
            event.ignore()
            return
        if self.worker.isRunning() or scanner_busy:
            self._closing = True
            if self._startup_active:
                self.startup.phase.setText("Stopping collectors…")
            self.worker.stop()
            event.ignore()
            self.setEnabled(False)
            self._feedback = "Finishing the current sample…"
            self._refresh_notice()
            return
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.sync()
        self.tray.shutdown()
        event.accept()
        if self._quit_requested:
            QApplication.instance().quit()

    @Slot()
    def _scanner_finished(self) -> None:
        if self._closing:
            self.close()

    @Slot()
    def _driver_setup_finished(self) -> None:
        if self._closing:
            self.close()

    @Slot()
    def request_quit(self) -> None:
        self._quit_requested = True
        self.close()

    @Slot()
    def _worker_finished(self) -> None:
        if self._closing:
            self.close()
        elif self._startup_active:
            self.startup.allow_retry()
