from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Callable
from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QToolTip, QWidget

from .fonts import inter_font
from .theme import BORDER, MUTED, RED, TEXT

Point = tuple[float, float | None]
Series = tuple[str, str, list[Point]]


def visible_points(points: list[Point], start: float, end: float, pixels: int) -> list[Point]:
    """Retain endpoints and extrema per pixel; preserve missing-data breaks."""
    if len(points) <= pixels * 2 or end <= start:
        return points
    result = []
    first = last = low = high = None
    previous_column = None

    def flush():
        if first is not None:
            result.append(first[1])
            middle = (low, high) if low[0] <= high[0] else (high, low)
            previous = first[0]
            for index, point in middle:
                if previous < index < last[0]:
                    result.append(point)
                    previous = index
            if last[0] != first[0]:
                result.append(last[1])

    factor = pixels / (end - start)
    for index, point in enumerate(points):
        timestamp, value = point
        if timestamp < start or timestamp > end:
            continue
        if value is None or not math.isfinite(value):
            flush()
            if not result or result[-1][1] is not None:
                result.append((timestamp, None))
            previous_column = None
            first = None
            continue
        column = int((timestamp - start) * factor)
        if column != previous_column:
            flush()
            previous_column = column
            first = low = high = (index, point)
        last = (index, point)
        if value < low[1][1]:
            low = last
        if value > high[1][1]:
            high = last
    flush()
    return result


class Chart(QWidget):
    """Time-based Qt plot. Missing values break the line; no sample-count time axis."""

    def __init__(
        self,
        *,
        compact: bool = False,
        maximum: float | None = 100,
        formatter: Callable[[float], str] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.compact = compact
        self.maximum = maximum
        self.minimum: float | None = 0
        self.formatter = formatter or (lambda value: f"{value:.0f}%")
        self.series: list[Series] = []
        self.seconds = 60
        self.end = 0.0
        self.wall_offset = 0.0
        self._background = None
        self._times: list[list[float]] = []
        self.hover_x: float | None = None
        self.setMouseTracking(True)
        self.setMinimumHeight(44 if compact else 170)
        self.setAccessibleName("Resource history chart")

    def set_series(
        self, series: list[Series], *, seconds: int = 60, end: float = 0, wall_offset: float = 0
    ) -> None:
        self.series, self.seconds, self.end = series, seconds, end
        self.wall_offset = wall_offset
        self._times = [] if self.compact else [[point[0] for point in points] for _, _, points in series]
        self._background = None
        self.update()

    def _area(self) -> QRectF:
        if self.compact:
            return QRectF(1, 3, max(1, self.width() - 2), max(1, self.height() - 6))
        return QRectF(3, 10, max(1, self.width() - 76), max(1, self.height() - 39))

    def _scale(self) -> float:
        if self.maximum is not None:
            return max(1, self.maximum)
        values = [
            value
            for _, _, points in self.series
            for _, value in points
            if value is not None and math.isfinite(value)
        ]
        value = max(values, default=1) * 1.15
        if value <= 1:
            return 1
        magnitude = 10 ** math.floor(math.log10(value))
        return math.ceil(value / magnitude * 2) / 2 * magnitude

    def _bounds(self) -> tuple[float, float]:
        maximum = self._scale()
        minimum = self.minimum
        if minimum is None:
            values = [
                value
                for _, _, points in self.series
                for _, value in points
                if value is not None and math.isfinite(value)
            ]
            minimum = min(0, min(values, default=0) * 1.15)
            if minimum < 0 and max(values, default=0) <= 0 and self.maximum is None:
                maximum = 0
        return minimum, max(maximum, minimum + 1e-9)

    def paintEvent(self, event) -> None:
        dpr = self.devicePixelRatioF()
        size = self.size() * dpr
        if (
            self._background is None
            or self._background.size() != size
            or self._background.devicePixelRatio() != dpr
        ):
            self._background = QPixmap(size)
            self._background.setDevicePixelRatio(dpr)
            self._background.fill(Qt.GlobalColor.transparent)
            background_painter = QPainter(self._background)
            self._draw_background(background_painter)
            background_painter.end()
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._background)
        area = self._area()
        if self.hover_x is not None and area.left() <= self.hover_x <= area.right() and not self.compact:
            painter.setPen(QPen(QColor("#8c6670"), 1, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(self.hover_x, area.top()), QPointF(self.hover_x, area.bottom()))
        painter.end()

    def _draw_background(self, painter) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = self._area()
        minimum, maximum = self._bounds()
        span = maximum - minimum
        start = self.end - self.seconds
        if not self.compact:
            painter.setFont(inter_font(8))
            for step in range(5):
                y = area.top() + area.height() * step / 4
                painter.setPen(QPen(QColor(BORDER), 1, Qt.PenStyle.DotLine))
                painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
                painter.setPen(QColor(MUTED))
                painter.drawText(
                    QRectF(area.right() + 10, y - 8, 63, 16),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    self.formatter(maximum - span * step / 4),
                )
            for step in range(5):
                x = area.left() + area.width() * step / 4
                painter.setPen(QPen(QColor("#202127"), 1, Qt.PenStyle.DotLine))
                painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
                remaining = self.seconds * (1 - step / 4)
                label = (
                    "now"
                    if step == 4
                    else (f"−{remaining / 60:g}m" if remaining >= 60 else f"−{remaining:g}s")
                )
                painter.setPen(QColor("#696d7d"))
                align = (
                    Qt.AlignmentFlag.AlignLeft
                    if step == 0
                    else (Qt.AlignmentFlag.AlignRight if step == 4 else Qt.AlignmentFlag.AlignHCenter)
                )
                painter.drawText(
                    QRectF(x - (0 if step == 0 else 44), area.bottom() + 9, 44 if step in (0, 4) else 88, 18),
                    align,
                    label,
                )
        painter.save()
        painter.setClipRect(area.adjusted(-2, -2, 2, 2))
        has_values = False
        for _, color, points in self.series:
            segments: list[list[QPointF]] = []
            segment: list[QPointF] = []
            for timestamp, value in visible_points(points, start, self.end, max(1, int(area.width()))):
                if timestamp < start or timestamp > self.end:
                    continue
                if value is None or not math.isfinite(value):
                    if segment:
                        segments.append(segment)
                        segment = []
                    continue
                x = area.left() + (timestamp - start) / self.seconds * area.width()
                y = area.bottom() - (min(maximum, max(minimum, value)) - minimum) / span * area.height()
                segment.append(QPointF(x, y))
                has_values = True
            if segment:
                segments.append(segment)
            for points_segment in segments:
                line = QPainterPath(points_segment[0])
                for point in points_segment[1:]:
                    line.lineTo(point)
                if len(self.series) == 1:
                    fill = QPainterPath(line)
                    fill.lineTo(points_segment[-1].x(), area.bottom())
                    fill.lineTo(points_segment[0].x(), area.bottom())
                    fill.closeSubpath()
                    gradient = QLinearGradient(0, area.top(), 0, area.bottom())
                    top = QColor(color)
                    top.setAlpha(45 if self.compact else 38)
                    bottom = QColor(color)
                    bottom.setAlpha(0)
                    gradient.setColorAt(0, top)
                    gradient.setColorAt(1, bottom)
                    painter.fillPath(fill, gradient)
                painter.setPen(
                    QPen(
                        QColor(color),
                        1.7 if self.compact else 2,
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.BevelJoin,
                    )
                )
                painter.drawPath(line)
                if not self.compact and points_segment:
                    painter.setBrush(QColor(color))
                    painter.drawEllipse(points_segment[-1], 2.5, 2.5)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.restore()
        if not has_values and not self.compact:
            painter.setPen(QColor(MUTED))
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, "Waiting for measurements…")

    def mouseMoveEvent(self, event) -> None:
        if self.compact or not self.series:
            return
        area = self._area()
        self.hover_x = event.position().x()
        if area.contains(event.position()):
            at = self.end - self.seconds + (self.hover_x - area.left()) / area.width() * self.seconds
            lines = [datetime.fromtimestamp(at + self.wall_offset).strftime("%H:%M:%S")]
            for series_index, (name, _, points) in enumerate(self.series):
                if points:
                    nearest = bisect_left(self._times[series_index], at)
                    timestamp, value = min(
                        points[max(0, nearest - 1) : nearest + 1], key=lambda point: abs(point[0] - at)
                    )
                    if abs(timestamp - at) <= max(2.5, self.seconds / 200):
                        lines.append(
                            f"{name}: {self.formatter(value) if value is not None else 'unavailable'}"
                        )
            if len(lines) > 1:
                QToolTip.showText(event.globalPosition().toPoint(), "\n".join(lines), self)
            else:
                QToolTip.hideText()
        else:
            QToolTip.hideText()
        self.update()

    def leaveEvent(self, event) -> None:
        self.hover_x = None
        QToolTip.hideText()
        self.update()

    def hideEvent(self, event) -> None:
        # Inactive pages need their data, not a full-resolution raster copy.
        self._background = None
        super().hideEvent(event)


class CoreGrid(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.values: tuple[float, ...] = ()
        self.setMinimumHeight(140)

    def set_values(self, values: tuple[float, ...]) -> None:
        self.values = values
        columns = max(1, min(8, self.width() // 90))
        self.setMinimumHeight(max(130, math.ceil(len(values) / columns) * 50 + 10))
        self.update()

    def resizeEvent(self, event) -> None:
        self.set_values(self.values)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        columns = max(1, min(8, self.width() // 90))
        width = self.width() / columns
        p.setFont(inter_font(8))
        for i, value in enumerate(self.values):
            x, y = (i % columns) * width, (i // columns) * 50
            rect = QRectF(x + 2, y + 3, width - 10, 40)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#1c1d24"))
            p.drawRoundedRect(rect, 5, 5)
            tint = QColor(RED)
            tint.setAlpha(int(20 + value * 1.4))
            p.setBrush(tint)
            p.drawRoundedRect(rect, 5, 5)
            p.setPen(QColor(MUTED))
            p.drawText(
                rect.adjusted(8, 2, -7, -16),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                f"CPU {i}",
            )
            p.setPen(QColor(TEXT))
            p.drawText(
                rect.adjusted(8, 16, -7, -1),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                f"{value:.0f}%",
            )
        if not self.values:
            p.setPen(QColor(MUTED))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Waiting for core measurements…")
        p.end()
