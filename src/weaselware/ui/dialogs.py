from __future__ import annotations

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QPlainTextEdit,
    QVBoxLayout,
)

from ..formatting import number, percent, size
from ..models import ProcessSample, Snapshot
from .charts import Chart
from .components import ComboBox, StatStrip, button, label
from .icons import icon
from .theme import RED


class SettingsDialog(QDialog):
    def __init__(self, interval: int, always_on_top: bool, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Preferences · Weaselware")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 24)
        layout.setSpacing(18)
        form = QFormLayout()
        self.interval = ComboBox()
        for value, text in ((500, "0.5 seconds"), (1000, "1 second"), (2000, "2 seconds")):
            self.interval.addItem(text, value)
        self.interval.setCurrentIndex(max(0, self.interval.findData(interval)))
        form.addRow("Sampling interval", self.interval)
        layout.addLayout(form)
        self.on_top = QCheckBox("Keep window on top")
        self.on_top.setChecked(always_on_top)
        layout.addWidget(self.on_top)
        layout.addWidget(
            label(
                "History keeps up to 30 minutes. Pause freezes the view while collection continues.",
                "muted",
                wrap=True,
            )
        )
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        save = buttons.button(QDialogButtonBox.StandardButton.Save)
        save.setIcon(icon("check", "#ffffff"))
        save.setObjectName("primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setIcon(icon("close"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class ProcessDialog(QDialog):
    def __init__(self, process: ProcessSample, parent=None) -> None:
        super().__init__(parent)
        self.identity = process.identity
        self.setWindowTitle(f"{process.name} · Process details")
        self.resize(760, 650)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)
        layout.addWidget(label(process.name, "pageTitle"))
        self.status = label(f"PID {process.pid} · {process.user or 'User unavailable'}", "muted")
        layout.addWidget(self.status)
        self.strip = StatStrip(["CPU", "Memory · RSS", "Read I/O", "Write I/O"])
        layout.addWidget(self.strip)
        self.chart = Chart()
        self.chart.setMinimumHeight(130)
        layout.addWidget(label("CPU · since opening this panel", "sectionTitle"))
        layout.addWidget(self.chart)
        self.points: list[tuple[float, float | None]] = []
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMinimumHeight(150)
        self.details.setPlainText(
            f"Executable\n{process.path or 'Unavailable (access may be restricted)'}\n\n"
            f"Command line\n{process.command or 'Unavailable'}\n\n"
            f"User: {process.user or 'Unavailable'}\nThreads: {number(process.threads, digits=0)}\n"
            "I/O is process-wide. Cached, network and device activity may be included on Windows."
        )
        layout.addWidget(self.details, 1)
        row = QHBoxLayout()
        copy = button("Copy details", "copy")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.details.toPlainText()))
        row.addWidget(copy)
        row.addStretch()
        close = button("Close", "close")
        close.clicked.connect(self.close)
        row.addWidget(close)
        layout.addLayout(row)
        self._values(process)

    def _values(self, process: ProcessSample) -> None:
        self.strip.update_values(
            [
                percent(process.cpu),
                size(process.memory),
                size(process.read_bps, rate=True),
                size(process.write_bps, rate=True),
            ]
        )

    @Slot(object)
    def update_sample(self, sample: Snapshot) -> None:
        process = next((p for p in sample.processes if p.identity == self.identity), None)
        if process is None:
            self.status.setText(f"PID {self.identity[0]} · exited or no longer accessible")
            return
        self._values(process)
        self.points.append((sample.monotonic, process.cpu))
        self.points = [p for p in self.points if sample.monotonic - p[0] <= 300]
        self.chart.set_series(
            [("CPU", RED, self.points)],
            seconds=300,
            end=sample.monotonic,
            wall_offset=sample.timestamp - sample.monotonic,
        )
