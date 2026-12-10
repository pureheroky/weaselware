import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from .brand import mascot_icon
from .theme import MUTED


@lru_cache(maxsize=256)
def icon(name: str, color: str = MUTED, size: int = 20) -> QIcon:
    if name == "logo":
        return QIcon(mascot_icon(tile=False))
    image = QPixmap(size * 2, size * 2)
    image.fill(Qt.GlobalColor.transparent)
    image.setDevicePixelRatio(2)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 24, size / 24)
    p.setPen(
        QPen(QColor(color), 1.65, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    )
    p.setBrush(Qt.BrushStyle.NoBrush)
    if name in ("overview", "grid"):
        for x in (4, 14):
            for y in (4, 14):
                p.drawRoundedRect(QRectF(x, y, 6, 6), 1, 1)
    elif name == "cpu":
        p.drawRoundedRect(QRectF(6, 6, 12, 12), 2, 2)
        p.drawRect(QRectF(9, 9, 6, 6))
        for a in (9, 15):
            for b, c in ((2, 6), (18, 22)):
                p.drawLine(a, b, a, c)
                p.drawLine(b, a, c, a)
    elif name == "disk":
        p.drawRoundedRect(QRectF(3, 5, 18, 14), 3, 3)
        p.drawLine(4, 14, 20, 14)
        p.drawPoint(17, 17)
        p.drawLine(6, 17, 11, 17)
    elif name == "folders":
        path = QPainterPath(QPointF(3, 7))
        path.lineTo(3, 4)
        path.lineTo(10, 4)
        path.lineTo(13, 7)
        path.lineTo(21, 7)
        path.lineTo(21, 20)
        path.lineTo(3, 20)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(3, 10, 21, 10)
    elif name == "memory":
        p.drawRoundedRect(QRectF(3, 6, 18, 11), 1, 1)
        for x in (6, 10, 14, 18):
            p.drawLine(x, 17, x, 20)
        for x in (6, 11, 16):
            p.drawRect(QRectF(x, 9, 2, 5))
    elif name == "network":
        p.drawRect(QRectF(9, 3, 6, 5))
        p.drawLine(12, 8, 12, 13)
        p.drawLine(5, 13, 19, 13)
        p.drawLine(5, 13, 5, 16)
        p.drawLine(19, 13, 19, 16)
        p.drawRect(QRectF(2, 16, 6, 5))
        p.drawRect(QRectF(16, 16, 6, 5))
    elif name == "processes":
        p.drawRoundedRect(QRectF(3, 4, 18, 16), 2, 2)
        p.drawLine(3, 9, 21, 9)
        for x, top in ((7, 15), (12, 12), (17, 14)):
            p.drawLine(x, top, x, 17)
    elif name == "events":
        p.drawLine(5, 4, 5, 20)
        for y in (6, 12, 18):
            p.drawEllipse(QRectF(3.5, y - 1.5, 3, 3))
            p.drawLine(10, y, 20, y)
    elif name == "system":
        p.drawRoundedRect(QRectF(3, 3, 18, 13), 2, 2)
        p.drawLine(12, 16, 12, 21)
        p.drawLine(7, 21, 17, 21)
        p.drawLine(7, 7, 11, 7)
        p.drawLine(7, 11, 17, 11)
    elif name == "sensors":
        p.drawRoundedRect(QRectF(9, 3, 6, 12), 3, 3)
        p.drawEllipse(QRectF(7, 13, 10, 9))
        p.drawLine(12, 7, 12, 17)
        p.drawLine(17, 5, 21, 5)
        p.drawLine(17, 9, 20, 9)
    elif name == "health":
        path = QPainterPath(QPointF(12, 2))
        path.lineTo(21, 5)
        path.cubicTo(21, 14, 18, 19, 12, 22)
        path.cubicTo(6, 19, 3, 14, 3, 5)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(7, 12, 10, 12)
        p.drawLine(10, 12, 12, 8)
        p.drawLine(12, 8, 14, 15)
        p.drawLine(14, 15, 17, 12)
    elif name == "pause":
        p.drawLine(8, 5, 8, 19)
        p.drawLine(16, 5, 16, 19)
    elif name == "play":
        path = QPainterPath(QPointF(7, 4))
        path.lineTo(20, 12)
        path.lineTo(7, 20)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "export":
        p.drawLine(12, 3, 12, 15)
        p.drawLine(7, 10, 12, 15)
        p.drawLine(17, 10, 12, 15)
        p.drawLine(4, 16, 4, 21)
        p.drawLine(4, 21, 20, 21)
        p.drawLine(20, 21, 20, 16)
    elif name == "settings":
        gear = QPainterPath()
        for i in range(32):
            angle = math.tau * i / 32 - math.pi / 8
            radius = 9.5 if i % 4 in (1, 2) else 7.3
            point = QPointF(12 + math.cos(angle) * radius, 12 + math.sin(angle) * radius)
            if i == 0:
                gear.moveTo(point)
            else:
                gear.lineTo(point)
        gear.closeSubpath()
        p.drawPath(gear)
        p.drawEllipse(QRectF(9, 9, 6, 6))
    elif name in ("chevron-down", "chevron-up", "chevron-left", "chevron-right"):
        points = {
            "chevron-down": ((6, 9), (12, 15), (18, 9)),
            "chevron-up": ((6, 15), (12, 9), (18, 15)),
            "chevron-left": ((15, 6), (9, 12), (15, 18)),
            "chevron-right": ((9, 6), (15, 12), (9, 18)),
        }[name]
        path = QPainterPath(QPointF(*points[0]))
        for point in points[1:]:
            path.lineTo(*point)
        p.drawPath(path)
    elif name == "arrow-right":
        p.drawLine(4, 12, 20, 12)
        p.drawLine(14, 6, 20, 12)
        p.drawLine(14, 18, 20, 12)
    elif name == "close":
        p.drawLine(7, 7, 17, 17)
        p.drawLine(17, 7, 7, 17)
    elif name == "check":
        path = QPainterPath(QPointF(5, 12))
        path.lineTo(10, 17)
        path.lineTo(19, 7)
        p.drawPath(path)
    elif name == "copy":
        p.drawRoundedRect(QRectF(8, 8, 12, 13), 2, 2)
        path = QPainterPath(QPointF(5, 16))
        path.lineTo(4, 16)
        path.lineTo(4, 3)
        path.lineTo(15, 3)
        path.lineTo(15, 5)
        p.drawPath(path)
    elif name in ("warning", "critical", "question"):
        if name == "warning":
            path = QPainterPath(QPointF(12, 3))
            path.lineTo(22, 21)
            path.lineTo(2, 21)
            path.closeSubpath()
            p.drawPath(path)
            p.drawLine(12, 9, 12, 14)
            p.drawPoint(12, 18)
        else:
            p.drawEllipse(QRectF(3, 3, 18, 18))
            if name == "critical":
                p.drawLine(9, 9, 15, 15)
                p.drawLine(15, 9, 9, 15)
            else:
                path = QPainterPath(QPointF(9, 9))
                path.cubicTo(9, 5, 17, 6, 15, 10)
                path.cubicTo(14, 12, 12, 11, 12, 14)
                p.drawPath(path)
                p.drawPoint(12, 17)
    elif name == "search":
        p.drawEllipse(QRectF(4, 3, 12, 12))
        p.drawLine(14, 14, 21, 21)
    elif name == "minimize":
        p.drawLine(5, 16, 19, 16)
    else:
        p.drawEllipse(QRectF(4, 4, 16, 16))
        p.drawLine(12, 10, 12, 16)
        p.drawPoint(12, 7)
    p.end()
    return QIcon(image)
