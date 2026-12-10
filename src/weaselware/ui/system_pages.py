from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..formatting import duration, size
from ..health import current_guidance, explain_event
from .components import AlertMessage, Disclosure, ReadOnlyText, StatStrip, button, label, panel
from .theme import AMBER, RED


def time_text(timestamp):
    return datetime.fromtimestamp(timestamp).strftime("%d %b %H:%M:%S") if timestamp else "Not checked yet"


def selectable(text):
    result = label(text, wrap=True)
    result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return result


class SystemPage(QWidget):
    def __init__(self):
        super().__init__()
        self.info = None
        self._schema = None
        self._fields = {}
        self.sample = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)
        row = QHBoxLayout()
        self.status = label("Reading system information…", "muted", wrap=True)
        row.addWidget(self.status, 1)
        self.copy = button("Copy details", "copy")
        self.copy.setEnabled(False)
        self.copy.clicked.connect(self.copy_details)
        row.addWidget(self.copy)
        layout.addLayout(row)
        self.inventory_alert = AlertMessage()
        layout.addWidget(self.inventory_alert)
        self.strip = StatStrip(["Uptime", "Usable RAM", "Available RAM", "Processes"])
        layout.addWidget(self.strip)
        self.grid = QGridLayout()
        self.grid.setSpacing(16)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1)
        layout.addLayout(self.grid)
        self.notes = label("", "muted", wrap=True)
        layout.addWidget(self.notes)
        layout.addStretch()

    def copy_details(self):
        if self.info:
            text = [
                "Weaselware · System information",
                f"Source: {self.info.source}",
                f"Inventory checked: {time_text(self.info.checked_at)}",
            ]
            for section in self.info.sections:
                text += ["", section.title] + [f"{name}: {value}" for name, value in section.values]
            if self.sample:
                text += [
                    "",
                    f"Uptime: {duration(self.sample.uptime)}",
                    f"Available RAM: {size(self.sample.memory_available)}",
                ]
                if self.sample.system_info_error:
                    text += ["", self.sample.system_info_error]
            if self.info.notes:
                text += ["", *self.info.notes]
            QApplication.clipboard().setText("\n".join(text))

    def render(self, sample, history, seconds):
        self.sample = sample
        self.strip.update_values(
            [
                duration(sample.uptime),
                size(sample.memory_total),
                size(sample.memory_available),
                str(len(sample.processes)),
            ]
        )
        info = sample.system_info
        if info is not None and info != self.info:
            self.info = info
            order = {
                "os": 0,
                "cpu": 1,
                "memory": 2,
                "graphics": 3,
                "board": 4,
                "bios": 5,
                "storage": 6,
                "network": 7,
            }
            sections = sorted(info.sections, key=lambda s: order.get(s.key, 9))
            schema = tuple((s.key, s.title, tuple(name for name, value in s.values)) for s in sections)
            if schema != self._schema:
                while self.grid.count():
                    self.grid.takeAt(0).widget().deleteLater()
                self._fields = {}
                for i, section in enumerate(sections):
                    frame, box = panel()
                    box.addWidget(label(section.title, "sectionTitle"))
                    fields = QGridLayout()
                    fields.setHorizontalSpacing(18)
                    fields.setVerticalSpacing(12)
                    fields.setColumnStretch(1, 1)
                    for row, (name, value) in enumerate(section.values):
                        key = label(name, "muted", wrap=True)
                        key.setMinimumWidth(130)
                        key.setMaximumWidth(185)
                        fields.addWidget(key, row, 0, alignment=Qt.AlignmentFlag.AlignTop)
                        field = selectable(value)
                        fields.addWidget(field, row, 1, alignment=Qt.AlignmentFlag.AlignTop)
                        self._fields[section.key, row] = field
                    box.addLayout(fields)
                    self.grid.addWidget(frame, i // 2, i % 2, alignment=Qt.AlignmentFlag.AlignTop)
                self._schema = schema
            for section in sections:
                for row, (name, value) in enumerate(section.values):
                    self._fields[section.key, row].setText(value)
            self.copy.setEnabled(True)
        if info:
            self.status.setText(f"{info.source} · inventory checked {time_text(info.checked_at)}")
        else:
            self.status.setText("Reading system information…")
        if sample.system_info_error:
            self.inventory_alert.set_message(
                "System information could not be refreshed", sample.system_info_error
            )
        else:
            self.inventory_alert.hide()
        self.notes.setText(
            "\n".join(
                filter(
                    None,
                    (
                        "\n".join(info.notes) if info and not sample.system_info_error else "",
                        "Hardware inventory refreshes every 5 minutes on Windows. Live counters above update at your sampling interval.",
                    ),
                )
            )
        )


class AdviceCard(QWidget):
    navigate = Signal(str)

    def __init__(self, finding, advice):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        frame, box = panel()
        title = label(finding.title, "sectionTitle", wrap=True)
        title.setStyleSheet(
            f"color: {RED if finding.level == 'critical' else AMBER}; font-size: 15px; font-weight: 600;"
        )
        box.addWidget(title)
        self.evidence = selectable(finding.evidence)
        box.addWidget(self.evidence)
        box.addWidget(label(advice.meaning, "muted", wrap=True))
        box.addWidget(label("What to check", "sectionTitle"))
        box.addWidget(label("\n".join(f"{i + 1}. {step}" for i, step in enumerate(advice.steps)), wrap=True))
        action = button(
            "Open "
            + {
                "disk": "Disk diagnostics",
                "cpu": "Processor",
                "memory": "Memory",
                "sensors": "Sensors & SMART",
            }.get(advice.resource, "System"),
            "arrow-right",
        )
        action.clicked.connect(lambda: self.navigate.emit(advice.resource))
        box.addWidget(action, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(frame)


class HealthPage(QWidget):
    navigate = Signal(str)

    def __init__(self):
        super().__init__()
        self.cards = {}
        self._card_signature = None
        self.events = ()
        self._events_initialized = False
        self.selected = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)
        self.summary = label("Waiting for live measurements…", "sectionTitle", wrap=True)
        layout.addWidget(self.summary)
        self.conditions = QVBoxLayout()
        self.conditions.setSpacing(14)
        layout.addLayout(self.conditions)
        self.live_note = label("", "muted", wrap=True)
        layout.addWidget(self.live_note)
        self.hardware_status = AlertMessage()
        layout.addWidget(self.hardware_status)
        frame, box = panel()
        box.addWidget(label("Recent Windows events", "sectionTitle"))
        self.event_status = label("Reading System and Application logs…", "muted", wrap=True)
        box.addWidget(self.event_status)
        self.event_alert = AlertMessage()
        box.addWidget(self.event_alert)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Recorded", "Level", "Source / ID", "Explanation"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for column, width in enumerate((155, 110, 250)):
            self.table.setColumnWidth(column, width)
        self.table.setMinimumHeight(230)
        self.table.itemSelectionChanged.connect(self._select_event)
        box.addWidget(self.table)
        self.detail_title = label("Select an event to see what it means", "sectionTitle", wrap=True)
        box.addWidget(self.detail_title)
        self.meaning = label("", "muted", wrap=True)
        box.addWidget(self.meaning)
        self.steps = label("", wrap=True)
        box.addWidget(self.steps)
        self.event_action = button("Open System", "arrow-right")
        self.event_action.hide()
        self.event_action.clicked.connect(self._open_event_resource)
        box.addWidget(self.event_action, alignment=Qt.AlignmentFlag.AlignLeft)
        raw = Disclosure("Original event details")
        self.raw = ReadOnlyText()
        raw.body_layout.addWidget(self.raw)
        box.addWidget(raw)
        layout.addWidget(frame)
        layout.addWidget(
            label(
                "Load observations describe this measurement. Windows events describe a recorded moment; they may already be resolved. "
                "This page does not run hardware health tests or repair Windows automatically.",
                "muted",
                wrap=True,
            )
        )

    def _open_event_resource(self):
        if self.selected:
            self.navigate.emit(explain_event(self.selected).resource)

    def _select_event(self):
        row = self.table.currentRow()
        if not 0 <= row < len(self.events):
            self.selected = None
            self.detail_title.setText("No events to display")
            self.meaning.setText("")
            self.steps.setText("")
            self.raw.clear()
            self.event_action.hide()
            return
        self.selected = event = self.events[row]
        advice = explain_event(event)
        self.detail_title.setText(advice.title)
        self.meaning.setText(advice.meaning)
        self.steps.setText(
            "What to check\n" + "\n".join(f"{i + 1}. {step}" for i, step in enumerate(advice.steps))
        )
        self.raw.setPlainText(
            f"{event.log} · {event.provider} · Event {event.event_id}\n{time_text(event.timestamp)} · {event.level.upper()}\n\n"
            + (event.message or "Windows did not provide a formatted message for this event.")
        )
        self.event_action.setText(
            "Open "
            + {
                "cpu": "Processor",
                "disk": "Disk diagnostics",
                "memory": "Memory",
                "system": "System",
                "processes": "Processes",
            }.get(advice.resource, "System")
        )
        self.event_action.show()

    def render(self, sample, history, seconds):
        findings = current_guidance(sample)
        hardware_errors = "\n".join(filter(None, (sample.sensors_error, sample.drive_health_error)))
        if hardware_errors:
            self.hardware_status.set_message("Hardware readings need attention", hardware_errors)
        else:
            self.hardware_status.hide()
        self.summary.setText(
            f"{len(findings)} current load observation" + ("s" if len(findings) != 1 else "")
            if findings
            else "No high-load conditions detected right now"
        )
        signature = tuple((f.key, f.level, f.title, advice) for f, advice in findings)
        if signature != self._card_signature:
            while self.conditions.count():
                self.conditions.takeAt(0).widget().deleteLater()
            self.cards = {}
            for finding, advice in findings:
                card = AdviceCard(finding, advice)
                card.navigate.connect(self.navigate)
                self.conditions.addWidget(card)
                self.cards[finding.key] = card
            self._card_signature = signature
        for finding, advice in findings:
            self.cards[finding.key].evidence.setText(finding.evidence)
        self.live_note.setText(
            f"Measurement: {time_text(sample.timestamp)}. "
            "A brief spike can be normal; compare several samples. Missing counters cannot establish that the system is healthy."
        )
        error = sample.system_events_error
        if error:
            self.event_alert.set_message(
                "Windows event logs could not be refreshed",
                error + " Previous results may be incomplete or out of date.",
            )
        else:
            self.event_alert.hide()
        self.event_status.setText(
            f"Up to 40 recent warnings/errors from System and Application in the last 24 hours. "
            f"Read every minute · last check: {time_text(sample.system_events_checked)}"
            + (
                "\nNo matching events were returned."
                if sample.system_events_checked and not sample.system_events and not error
                else ""
            )
        )
        events = sample.system_events
        if events != self.events or not self._events_initialized:
            self._events_initialized = True
            identity = self.selected.identity if self.selected else None
            self.events = events
            self.table.blockSignals(True)
            self.table.setRowCount(len(events))
            for row, event in enumerate(events):
                for column, value in enumerate(
                    (
                        time_text(event.timestamp),
                        event.level.upper(),
                        f"{event.provider} / {event.event_id}",
                        explain_event(event).title,
                    )
                ):
                    item = QTableWidgetItem(value)
                    item.setToolTip(value)
                    self.table.setItem(row, column, item)
                self.table.setRowHeight(row, 39)
            self.table.blockSignals(False)
            selected_row = next((i for i, event in enumerate(events) if event.identity == identity), 0)
            if events:
                self.table.selectRow(selected_row)
            self._select_event()
