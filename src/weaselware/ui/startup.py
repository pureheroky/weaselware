from __future__ import annotations

from PySide6.QtCore import QPropertyAnimation, Qt, Signal
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..initialization import TERMINAL_STATES, StartupCheck
from .components import AlertMessage, Disclosure, ReadOnlyText, button, label
from .icons import icon
from .loading import LoadingIndicator
from .theme import AMBER, MUTED, RED

STEPS = (
    ("interface", "Interface", "grid"),
    ("core", "Live system counters", "cpu"),
    ("inventory", "System information", "system"),
    ("sensors", "Hardware sensors", "sensors"),
    ("storage", "Storage health / SMART", "disk"),
    ("events", "Windows event logs", "events"),
)


class StartupPage(QWidget):
    open_available = Signal()
    retry = Signal()
    transition_finished = Signal()

    def __init__(self, *, demo=False):
        super().__init__()
        self._slow = False
        self._failure = ""
        self._available = False
        self.complete = False
        self._checks = {}
        self._pending = {key for key, *_ in STEPS if key != "interface"}
        self._errors = {}
        self._transitioning = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(40, 30, 40, 30)
        outer.addStretch()
        content = QWidget()
        content.setFixedWidth(520)
        self.content = content
        box = QVBoxLayout(content)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(18)
        brand = QHBoxLayout()
        mark = QLabel()
        mark.setPixmap(icon("logo", RED, 42).pixmap(42, 42))
        brand.addWidget(mark)
        brand.addWidget(label("Weaselware", "pageTitle"))
        brand.addStretch()
        box.addLayout(brand)
        demo_note = label("Demo preview · synthetic data", "muted")
        demo_note.setVisible(demo)
        box.addWidget(demo_note)
        self.phase = label("Starting system collection…", "muted", wrap=True)
        box.addWidget(self.phase)
        self.indicator = LoadingIndicator()
        box.addWidget(self.indicator)
        self.alert = AlertMessage()
        box.addWidget(self.alert)
        self.details = Disclosure("Initialization details")
        self.details.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.details.body_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        detail_box = self.details.body_layout
        self.count = label("", "muted")
        detail_box.addWidget(self.count)
        self.progress = QProgressBar()
        self.progress.setRange(0, len(STEPS))
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(4)
        self.progress.setStyleSheet(
            "QProgressBar { border: none; background: #282a32; border-radius: 2px; } QProgressBar::chunk { background: #ef3655; border-radius: 2px; }"
        )
        detail_box.addWidget(self.progress)
        self.rows = {}
        for key, title, glyph in STEPS:
            row = QHBoxLayout()
            row.setSpacing(14)
            symbol = QLabel()
            symbol.setFixedSize(20, 20)
            row.addWidget(symbol, alignment=Qt.AlignmentFlag.AlignTop)
            text = QVBoxLayout()
            text.setSpacing(4)
            heading = label(title)
            heading.setStyleSheet("font-weight: 600;")
            caption = label("Waiting", "muted", wrap=True)
            text.addWidget(heading)
            text.addWidget(caption)
            row.addLayout(text, 1)
            detail_box.addLayout(row)
            self.rows[key] = symbol, caption
        self.error_text = ReadOnlyText()
        self.details.body_layout.addWidget(self.error_text)
        box.addWidget(self.details)
        self.hint = label("", "muted", wrap=True)
        self.hint.hide()
        box.addWidget(self.hint)
        actions = QHBoxLayout()
        self.retry_button = button("Retry", "play")
        self.retry_button.clicked.connect(self.retry)
        self.retry_button.hide()
        actions.addWidget(self.retry_button)
        self.continue_button = button("Open available data", "chevron-right", primary=True)
        self.continue_button.clicked.connect(self.open_available)
        self.continue_button.hide()
        actions.addWidget(self.continue_button)
        actions.addStretch()
        box.addLayout(actions)
        outer.addWidget(content, alignment=Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch()
        self.opacity = QGraphicsOpacityEffect(content)
        self.opacity.setOpacity(1)
        content.setGraphicsEffect(self.opacity)
        self.fade = QPropertyAnimation(self.opacity, b"opacity", self)
        self.fade.setDuration(160)
        self.fade.setStartValue(1.0)
        self.fade.setEndValue(0.0)
        self.indicator.finished.connect(self.fade.start)
        self.fade.finished.connect(self.transition_finished)
        self.render(None)

    def render(self, sample):
        if self._transitioning:
            return
        self._available = sample is not None
        self._pending = (
            set(sample.startup_pending) if sample else {key for key, *_ in STEPS if key != "interface"}
        )
        self.complete = sample is not None and not self._pending
        self._errors = {}
        if sample:
            self._failure = ""
            self._errors = {
                "inventory": sample.system_info_error,
                "sensors": sample.sensors_error,
                "storage": sample.drive_health_error,
                "events": sample.system_events_error,
            }
            if not self._errors["storage"]:
                self._errors["storage"] = "\n".join(
                    dict.fromkeys(d.error for d in sample.drive_health if d.error)
                )
        self._refresh()

    def update_check(self, check):
        if self._transitioning or check.key not in self.rows:
            return
        previous = self._checks.get(check.key)
        if previous is not None and previous.state in TERMINAL_STATES:
            return
        self._checks[check.key] = check
        self._refresh()

    def _check(self, key):
        if key == "interface":
            return StartupCheck(key, "ready")
        if key == "core" and self._failure:
            return StartupCheck(key, "unavailable", self._failure)
        if key == "core" and self._available:
            return StartupCheck(key, "ready")
        check = self._checks.get(key)
        if check is not None and check.state in TERMINAL_STATES:
            return check
        if self._available and key not in self._pending:
            error = self._errors.get(key, "")
            return StartupCheck(key, "partial" if error else "ready", error)
        return check or StartupCheck(key, "pending")

    def _refresh(self):
        resolved = 0
        active = []
        diagnostics = []
        for key, title, glyph in STEPS:
            symbol, caption = self.rows[key]
            check = self._check(key)
            if check.state == "loading":
                symbol.setPixmap(icon(glyph, RED).pixmap(20, 20))
                caption.setText("Reading…")
                active.append(title)
            elif check.state == "pending":
                symbol.setPixmap(icon(glyph, MUTED).pixmap(20, 20))
                caption.setText("Waiting")
            elif check.state in ("partial", "unavailable"):
                resolved += 1
                symbol.setPixmap(
                    icon("warning", RED if check.state == "unavailable" else AMBER).pixmap(20, 20)
                )
                caption.setText(
                    "Unavailable · see details"
                    if check.state == "unavailable"
                    else "Partial readings · see details"
                )
                diagnostics.append(f"{title}\n{check.detail}")
            elif check.state == "ready":
                resolved += 1
                symbol.setPixmap(icon("check", MUTED).pixmap(20, 20))
                caption.setText("Ready")
        self.progress.setValue(resolved)
        self.count.setText(f"{resolved} of {len(STEPS)} initial checks finished")
        phase = (
            "System collection needs attention"
            if self._failure
            else "Loading " + active[0][0].lower() + active[0][1:] + "…"
            if active
            else "Initial checks complete"
            if self.complete
            else "Waiting for system measurements…"
            if self._available
            else "Starting collectors…"
        )
        self.phase.setText(phase if self.complete or self._failure else f"{phase} · {resolved}/{len(STEPS)}")
        self.phase.setStyleSheet(f"color: {RED};" if self._failure else "")
        self.error_text.setPlainText("\n\n".join(diagnostics))
        self.error_text.setVisible(bool(diagnostics))
        self.indicator.set_active(not self._failure)
        if self._failure:
            self.alert.set_message(
                "System collection could not start", self._failure.splitlines()[0], severity="error"
            )
        elif diagnostics:
            self.alert.set_message(
                "Some initial readings are unavailable",
                "Available data is retained. Original errors can be copied from Initialization details.",
                severity="warning",
            )
        else:
            self.alert.hide()
        self.continue_button.setVisible(self._available and (self._slow or bool(diagnostics)))
        if self._slow:
            self._slow_hint()

    def _slow_hint(self):
        self.hint.show()
        self.hint.setText(
            "Some checks are taking longer. You can open available data while the remaining readers continue in the background."
            if self._available
            else "Waiting for the first system measurements. You can close the app and try again if the sampler does not respond."
        )

    def allow_partial(self):
        if self._transitioning:
            return
        self._slow = True
        self._slow_hint()
        self.continue_button.setVisible(self._available)

    def set_failure(self, detail):
        if self._transitioning:
            return
        self._failure = detail
        self._refresh()

    def allow_retry(self):
        self.retry_button.show()

    def reset(self):
        self.cancel_transition()
        self._failure = ""
        self._checks.clear()
        self._slow = False
        self.hint.hide()
        self.retry_button.hide()
        self.indicator.reset()
        self.render(None)

    def finish_transition(self):
        if self._transitioning:
            return
        self._transitioning = True
        self.phase.setText("Ready" if self.complete else "Opening available data…")
        self.retry_button.hide()
        self.continue_button.hide()
        self.indicator.finish()

    def cancel_transition(self):
        self._transitioning = False
        self.indicator.animation.stop()
        self.indicator.set_active(False)
        self.fade.stop()
        self.opacity.setOpacity(1)
