from __future__ import annotations

from PySide6.QtCore import QObject, Slot
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..formatting import percent
from .brand import mascot_icon
from .icons import icon


class TrayController(QObject):
    def __init__(self, window, *, enabled: bool = True) -> None:
        super().__init__(window)
        self.window = window
        self.enabled = enabled
        self.icon = QSystemTrayIcon(mascot_icon(tile=False), window)
        self.menu = QMenu(window)
        self.open_action = self._action("Open Weaselware", "logo", self.show_window)
        self.hide_action = self._action("Hide to tray", "minimize", self.hide_window)
        self.menu.addSeparator()
        self.pause_action = self._action("Pause view", "pause", window.toggle_pause)
        self.export_action = self._action("Export report", "export", self.export_report)
        self.preferences_action = self._action("Preferences", "settings", self.open_preferences)
        self.menu.addSeparator()
        self.quit_action = self._action("Quit", "close", window.request_quit)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._activate)
        self.menu.aboutToShow.connect(self.refresh)
        window.sample_ready.connect(self.update_sample)
        self.refresh()
        if self.available:
            self.icon.show()

    @property
    def available(self) -> bool:
        return self.enabled and QSystemTrayIcon.isSystemTrayAvailable()

    def _action(self, text: str, glyph: str, callback) -> QAction:
        action = QAction(icon(glyph), text, self.menu)
        action.triggered.connect(callback)
        self.menu.addAction(action)
        return action

    @Slot()
    def show_window(self) -> None:
        if self.window.isMinimized():
            self.window.showNormal()
        else:
            self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    @Slot()
    def hide_window(self) -> None:
        # Never strand the application on a desktop without a system tray.
        if self.available:
            self.window.hide()

    @Slot(object)
    def _activate(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_window()

    @Slot()
    def export_report(self) -> None:
        self.show_window()
        self.window.export_report()

    @Slot()
    def open_preferences(self) -> None:
        self.show_window()
        self.window.open_settings()

    @Slot(object)
    def update_sample(self, sample) -> None:
        self.refresh()

    @Slot()
    def refresh(self) -> None:
        self.pause_action.setText("Resume view" if self.window.paused else "Pause view")
        self.pause_action.setIcon(icon("play" if self.window.paused else "pause"))
        self.pause_action.setEnabled(self.window.latest is not None)
        self.export_action.setEnabled(self.window.displayed is not None)
        self.hide_action.setEnabled(self.available and self.window.isVisible())
        lines = ["Weaselware" + (" · Demo data" if self.window.demo else "")]
        if sample := self.window.latest:
            lines.append(f"CPU {percent(sample.cpu)} · RAM {percent(sample.memory_percent)}")
            if disk := sample.busiest_disk:
                lines.append(f"{disk.name}: {percent(disk.active)}")
        if self.window.paused:
            lines.append("View paused · background collection continues")
        self.icon.setToolTip("\n".join(lines))

    def shutdown(self) -> None:
        self.menu.close()
        self.icon.hide()
