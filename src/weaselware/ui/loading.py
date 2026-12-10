from __future__ import annotations

import math

from PySide6.QtCore import Property, QEasingCurve, QElapsedTimer, QPropertyAnimation, QRectF, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

from .theme import BORDER, RED


class LoadingIndicator(QWidget):
    """Indeterminate until work finishes; animation never guesses a percentage."""

    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(4)
        self._active = True
        self._completion = 0.0
        self.clock = QElapsedTimer()
        self.clock.start()
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.update)
        self.animation = QPropertyAnimation(self, b"completion", self)
        self.animation.setDuration(240)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.finished.connect(self.finished)

    def get_completion(self):
        return self._completion

    def set_completion(self, value):
        self._completion = value
        self.update()

    completion = Property(float, get_completion, set_completion)

    def set_active(self, active):
        self._active = active
        self.timer.start() if active and self.isVisible() else self.timer.stop()
        self.update()

    def reset(self):
        self.animation.stop()
        self._completion = 0
        self.set_active(True)

    def finish(self):
        self.set_active(False)
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.animation.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.set_active(self._active)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor(BORDER))
        painter.setBrush(QColor(BORDER))
        painter.drawRoundedRect(QRectF(0, 0, self.width(), 4), 2, 2)
        painter.setPen(QColor(RED))
        painter.setBrush(QColor(RED))
        if self._completion:
            painter.drawRoundedRect(QRectF(0, 0, self.width() * self._completion, 4), 2, 2)
        elif self._active:
            width = self.width() * 0.24
            fraction = (1 - math.cos(self.clock.elapsed() / 750)) / 2
            painter.drawRoundedRect(QRectF((self.width() - width) * fraction, 0, width, 4), 2, 2)
