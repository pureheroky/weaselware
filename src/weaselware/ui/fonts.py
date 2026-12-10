"""Load the bundled Inter font, including on machines without a system installation."""

from __future__ import annotations

from functools import lru_cache
from importlib.resources import files

from PySide6.QtCore import QByteArray
from PySide6.QtGui import QFont, QFontDatabase

FONT_FAMILY = "Inter Variable"


@lru_cache(maxsize=1)
def load_inter() -> str:
    data = files("weaselware").joinpath("assets", "fonts", "InterVariable.ttf").read_bytes()
    font_id = QFontDatabase.addApplicationFontFromData(QByteArray(data))
    if font_id < 0 or FONT_FAMILY not in QFontDatabase.applicationFontFamilies(font_id):
        raise RuntimeError("The bundled Inter font could not be loaded")
    return FONT_FAMILY


def inter_font(point_size: int = 10) -> QFont:
    return QFont(load_inter(), point_size)
