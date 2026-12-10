"""One SVG master for the sidebar, taskbar, tray and exported brand assets."""

from __future__ import annotations

from functools import lru_cache
from importlib.resources import files
from xml.etree import ElementTree

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


@lru_cache(maxsize=2)
def mascot_svg(*, compact: bool = False) -> bytes:
    data = files("weaselware").joinpath("assets", "weasel.svg").read_bytes()
    if not compact:
        return data
    root = ElementTree.fromstring(data)
    for parent in root.iter():
        for node in list(parent):
            if node.get("id") == "eye-highlights":
                parent.remove(node)
    return ElementTree.tostring(root, encoding="utf-8")


def mascot_pixmap(size: int, *, tile: bool = False, dpr: float = 1.0) -> QPixmap:
    pixmap = QPixmap(round(size * dpr), round(size * dpr))
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if tile:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#14151a"))
        painter.drawRoundedRect(QRectF(0, 0, size, size), size * 0.23, size * 0.23)
    renderer = QSvgRenderer(QByteArray(mascot_svg(compact=size <= 20)))
    if not renderer.isValid():
        painter.end()
        raise ValueError("Invalid Weaselware mascot SVG")
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return pixmap


@lru_cache(maxsize=2)
def mascot_icon(*, tile: bool = True) -> QIcon:
    if tile:
        path = files("weaselware").joinpath("assets", "weaselware.ico")
        if path.is_file():
            native = QIcon(str(path))
            if not native.isNull():
                return native
    result = QIcon()
    for size in ICON_SIZES:
        result.addPixmap(mascot_pixmap(size, tile=tile))
    return result
