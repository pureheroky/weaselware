from __future__ import annotations

from math import ceil

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QTextCursor, QTextOption
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListView,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .charts import Chart
from .icons import icon
from .theme import AMBER, RED


def plain_text(text):
    # Match QTextDocument.toPlainText, including Windows CRLF diagnostics.
    return (
        text.replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\u2028", "\n")
        .replace("\u2029", "\n")
        .replace("\u00a0", " ")
    )


def text_edit_bounds(old: str, new: str):
    """One minimal replacement; Qt cursor positions count UTF-16 code units."""
    prefix = 0
    while prefix < min(len(old), len(new)) and old[prefix] == new[prefix]:
        prefix += 1
    suffix = 0
    while suffix < min(len(old), len(new)) - prefix and old[-suffix - 1] == new[-suffix - 1]:
        suffix += 1

    def units(value):
        return len(value.encode("utf-16-le", errors="surrogatepass")) // 2

    start = units(old[:prefix])
    end = units(old[: len(old) - suffix])
    replacement = new[prefix : len(new) - suffix]
    return start, end, replacement, units(replacement)


def translated_position(position, start, end, length):
    if position < start:
        return position
    if position >= end:
        return position + length - (end - start)
    return start + min(position - start, length)


class LiveLabel(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(plain_text(text), parent)

    def setText(self, text):
        text = plain_text(text)
        old = self.text()
        if old == text:
            return
        start, selected = self.selectionStart(), self.selectedText()
        super().setText(text)
        if start >= 0 and selected:
            before, after, replacement, length = text_edit_bounds(old, text)
            end = start + len(selected.encode("utf-16-le", errors="surrogatepass")) // 2
            mapped_start = translated_position(start, before, after, length)
            mapped_end = translated_position(end, before, after, length)
            if mapped_end > mapped_start:
                self.setSelection(mapped_start, mapped_end - mapped_start)


def label(text: str = "", kind: str = "", *, wrap: bool = False) -> QLabel:
    widget = LiveLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if kind:
        widget.setObjectName(kind)
    widget.setWordWrap(wrap)
    return widget


def panel() -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("panel")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(20, 18, 20, 18)
    layout.setSpacing(12)
    return frame, layout


def button(text: str, glyph: str | None = None, *, primary: bool = False) -> QPushButton:
    result = QPushButton(text)
    if glyph:
        result.setIcon(icon(glyph, "#ffffff" if primary else "#b3b6c4"))
    if primary:
        result.setObjectName("primary")
    return result


class AlertMessage(QFrame):
    """Functional error/warning notice, with a single accent edge rather than a card."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("alertMessage")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._severity = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)
        self.glyph = QLabel()
        layout.addWidget(self.glyph, alignment=Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(5)
        self.title = label()
        self.title.setWordWrap(True)
        self.title.setStyleSheet("font-weight: 600;")
        self.detail = ReadOnlyText()
        self.detail.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        text.addWidget(self.title)
        text.addWidget(self.detail)
        layout.addLayout(text, 1)
        self.hide()

    def set_message(self, title: str, detail: str = "", *, severity: str = "error"):
        if severity != self._severity:
            self._severity = severity
            self.setProperty("severity", severity)
            self.style().unpolish(self)
            self.style().polish(self)
            self.glyph.setPixmap(icon("warning", RED if severity == "error" else AMBER).pixmap(18, 18))
        self.title.setText(title)
        self.detail.setPlainText(detail)
        self.detail.setVisible(bool(detail))
        self.setAccessibleName(title)
        self.show()


class ComboItemDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        active = option.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#53222d" if active else "#1b1c22"))
        painter.drawRoundedRect(option.rect.adjusted(3, 1, -3, -1), 5, 5)
        painter.setFont(option.font)
        painter.setPen(QColor("#f1f1f4"))
        painter.drawText(
            option.rect.adjusted(12, 0, -30, 0), Qt.AlignmentFlag.AlignVCenter, str(index.data())
        )
        if index.row() == self.parent().currentIndex():
            icon("check", RED).paint(
                painter, QRect(option.rect.right() - 25, option.rect.center().y() - 8, 16, 16)
            )
        painter.restore()

    def sizeHint(self, option, index):
        return QSize(max(160, option.fontMetrics.horizontalAdvance(str(index.data())) + 50), 36)


class ComboBox(QComboBox):
    """Explicit Qt list and painted rows prevent native Windows popup rendering."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        view = QListView(self)
        view.setUniformItemSizes(True)
        view.setMouseTracking(True)
        view.setFrameShape(QFrame.Shape.NoFrame)
        self.setView(view)
        self.setItemDelegate(ComboItemDelegate(self))
        self.setMaxVisibleItems(8)
        self._caret = icon("chevron-down")

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        mode = QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled
        self._caret.paint(
            painter,
            QRect(self.width() - 23, (self.height() - 16) // 2, 16, 16),
            Qt.AlignmentFlag.AlignCenter,
            mode,
        )
        painter.end()


class MetricCard(QFrame):
    clicked = Signal()

    def __init__(self, title: str, glyph: str, color: str = RED, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("panel")
        self.color = color
        self.setMinimumWidth(170)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(172)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(17, 15, 17, 11)
        layout.setSpacing(3)
        row = QHBoxLayout()
        glyph_label = QLabel()
        glyph_label.setPixmap(icon(glyph, color).pixmap(19, 19))
        row.addWidget(glyph_label)
        row.addWidget(label(title, "muted"))
        row.addStretch()
        layout.addLayout(row)
        self.value = label("—", "metric")
        layout.addWidget(self.value)
        self.caption = label("Waiting for data", "muted")
        self.caption.setStyleSheet("font-size: 11px;")
        layout.addWidget(self.caption)
        self.chart = Chart(compact=True)
        self.chart.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.chart)
        self.setAccessibleName(title)
        self.setToolTip(f"Open {title.lower()} details")

    def set_value(self, value: str, caption: str, *, alert: bool = False) -> None:
        self.value.setText(value)
        style = f"color: {RED if alert else '#f1f1f4'};"
        if self.value.styleSheet() != style:
            self.value.setStyleSheet(style)
        self.caption.setText(caption)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class ChartPanel(QFrame):
    def __init__(
        self, title: str, subtitle: str = "", *, maximum: float | None = 100, formatter=None, parent=None
    ) -> None:
        super().__init__(parent)
        self.setObjectName("panel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 15, 12)
        layout.setSpacing(4)
        row = QHBoxLayout()
        row.addWidget(label(title, "sectionTitle"))
        row.addStretch()
        self.current = label("—")
        self.current.setStyleSheet(f"color: {RED}; font-size: 15px; font-weight: 600;")
        row.addWidget(self.current)
        layout.addLayout(row)
        self.subtitle = label(subtitle, "muted")
        self.subtitle.setStyleSheet("font-size: 11px;")
        layout.addWidget(self.subtitle)
        self.chart = Chart(maximum=maximum, formatter=formatter)
        layout.addWidget(self.chart, 1)


class Disclosure(QFrame):
    """Inline by default; only standalone page sections need a surrounding panel."""

    def __init__(self, title: str, parent=None, *, framed: bool = False) -> None:
        super().__init__(parent)
        if framed:
            self.setObjectName("panel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*((18, 12, 18, 12) if framed else (0, 0, 0, 0)))
        layout.setSpacing(0)
        self.toggle = button(title, "chevron-right")
        self.toggle.setObjectName("disclosure")
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self._expand)
        layout.addWidget(self.toggle)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 12 if framed else 8, 0, 4 if framed else 0)
        self.body_layout.setSpacing(10)
        layout.addWidget(self.body)
        self.body.hide()

    def _expand(self, expanded: bool) -> None:
        self.toggle.setIcon(icon("chevron-down" if expanded else "chevron-right"))
        self.body.setVisible(expanded)


class ReadOnlyText(QTextEdit):
    """Selectable plain text that grows with its content and scrolls with the page."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("readOnlyText")
        self.setReadOnly(True)
        self.setUndoRedoEnabled(False)
        self.setAcceptRichText(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(self._fit_height)
        self._fit_height()

    def setPlainText(self, text):
        text = plain_text(text)
        old = self.toPlainText()
        if old == text:
            return
        cursor = self.textCursor()
        anchor, position = cursor.anchor(), cursor.position()
        start, end, replacement, length = text_edit_bounds(old, text)
        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        edit.setPosition(start)
        edit.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        edit.insertText(replacement)
        edit.endEditBlock()
        cursor.setPosition(translated_position(anchor, start, end, length))
        cursor.setPosition(translated_position(position, start, end, length), QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cursor)

    def _fit_height(self, *_):
        height = max(self.fontMetrics().lineSpacing(), ceil(self.document().size().height()))
        if self.height() != height:
            self.setFixedHeight(height)


class StatStrip(QWidget):
    """Use unframed metrics when the strip already belongs to a panel."""

    def __init__(self, titles: list[str], parent=None, *, framed: bool = True) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        self.values: list[QLabel] = []
        for title in titles:
            frame = QFrame()
            layout = QVBoxLayout(frame)
            if framed:
                frame.setObjectName("panel")
                layout.setContentsMargins(17, 14, 17, 14)
            else:
                layout.setContentsMargins(0, 8, 0, 8)
            layout.setSpacing(7)
            layout.addWidget(label(title, "muted"))
            value = label("—")
            value.setStyleSheet("font-size: 23px; font-weight: 600;")
            layout.addWidget(value)
            self.values.append(value)
            row.addWidget(frame, 1)

    def update_values(self, values: list[str]) -> None:
        for widget, value in zip(self.values, values):
            widget.setText(value)
