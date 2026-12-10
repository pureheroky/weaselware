"""Draw application-owned control symbols; keep operating-system cursors and window controls."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QProxyStyle, QStyle, QStyleOptionHeader

from .icons import icon
from .theme import AMBER, BORDER, MUTED, PANEL, RED, TEXT


class WeaselwareStyle(QProxyStyle):
    def __init__(self) -> None:
        super().__init__("Fusion")
        self._icons: dict[tuple[str, str], QIcon] = {}

    def _icon(self, name: str, color: str = MUTED) -> QIcon:
        key = name, color
        if key not in self._icons:
            self._icons[key] = icon(name, color)
        return self._icons[key]

    def standardIcon(self, standard_icon, option=None, widget=None):
        symbols = {
            QStyle.StandardPixmap.SP_LineEditClearButton: "close",
            QStyle.StandardPixmap.SP_DialogOkButton: "check",
            QStyle.StandardPixmap.SP_DialogYesButton: "check",
            QStyle.StandardPixmap.SP_DialogSaveButton: "check",
            QStyle.StandardPixmap.SP_DialogApplyButton: "check",
            QStyle.StandardPixmap.SP_DialogCancelButton: "close",
            QStyle.StandardPixmap.SP_DialogCloseButton: "close",
            QStyle.StandardPixmap.SP_DialogNoButton: "close",
            QStyle.StandardPixmap.SP_ArrowUp: "chevron-up",
            QStyle.StandardPixmap.SP_ArrowDown: "chevron-down",
            QStyle.StandardPixmap.SP_ArrowLeft: "chevron-left",
            QStyle.StandardPixmap.SP_ArrowRight: "chevron-right",
            QStyle.StandardPixmap.SP_MessageBoxInformation: "info",
            QStyle.StandardPixmap.SP_MessageBoxQuestion: "question",
            QStyle.StandardPixmap.SP_MessageBoxWarning: "warning",
            QStyle.StandardPixmap.SP_MessageBoxCritical: "critical",
        }
        if name := symbols.get(standard_icon):
            color = RED if name == "critical" else AMBER if name == "warning" else MUTED
            return self._icon(name, color)
        return super().standardIcon(standard_icon, option, widget)

    def drawPrimitive(self, element, option, painter, widget=None):
        arrows = {
            QStyle.PrimitiveElement.PE_IndicatorArrowDown: "chevron-down",
            QStyle.PrimitiveElement.PE_IndicatorArrowUp: "chevron-up",
            QStyle.PrimitiveElement.PE_IndicatorArrowLeft: "chevron-left",
            QStyle.PrimitiveElement.PE_IndicatorArrowRight: "chevron-right",
        }
        name = arrows.get(element)
        if element == QStyle.PrimitiveElement.PE_IndicatorHeaderArrow:
            name = (
                "chevron-up"
                if option.sortIndicator == QStyleOptionHeader.SortIndicator.SortUp
                else "chevron-down"
            )
        if name:
            mode = QIcon.Mode.Normal if option.state & QStyle.StateFlag.State_Enabled else QIcon.Mode.Disabled
            self._icon(name).paint(painter, option.rect, Qt.AlignmentFlag.AlignCenter, mode)
            return
        if element == QStyle.PrimitiveElement.PE_IndicatorCheckBox:
            self._checkbox(option, painter)
            return
        super().drawPrimitive(element, option, painter, widget)

    @staticmethod
    def _checkbox(option, painter) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect).adjusted(1, 1, -1, -1)
        checked = bool(option.state & (QStyle.StateFlag.State_On | QStyle.StateFlag.State_NoChange))
        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
        focused = bool(option.state & QStyle.StateFlag.State_HasFocus)
        border = RED if (checked or focused) and enabled else MUTED if enabled else BORDER
        painter.setPen(QPen(QColor(border), 1.2))
        painter.setBrush(QColor(RED if checked and enabled else PANEL))
        painter.drawRoundedRect(rect, 3, 3)
        if checked:
            painter.setPen(
                QPen(
                    QColor(TEXT if enabled else MUTED),
                    1.6,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            if option.state & QStyle.StateFlag.State_NoChange:
                painter.drawLine(
                    QPointF(rect.center().x() - 3, rect.center().y()),
                    QPointF(rect.center().x() + 3, rect.center().y()),
                )
            else:
                path = QPainterPath()
                path.moveTo(rect.left() + rect.width() * 0.23, rect.top() + rect.height() * 0.52)
                path.lineTo(rect.left() + rect.width() * 0.43, rect.top() + rect.height() * 0.73)
                path.lineTo(rect.left() + rect.width() * 0.79, rect.top() + rect.height() * 0.28)
                painter.drawPath(path)
        painter.restore()

    def pixelMetric(self, metric, option=None, widget=None):
        if metric in (QStyle.PixelMetric.PM_IndicatorWidth, QStyle.PixelMetric.PM_IndicatorHeight):
            return 17
        return super().pixelMetric(metric, option, widget)

    def styleHint(self, hint, option=None, widget=None, returnData=None):
        if hint == QStyle.StyleHint.SH_ComboBox_Popup:
            return 0
        return super().styleHint(hint, option, widget, returnData)
