"""Export the SVG mascot, wordmark, PNGs, a true multi-image ICO and a brand preview."""

from __future__ import annotations

import os
import struct
from pathlib import Path
from xml.etree import ElementTree as ET

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPixmap  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from weaselware.ui.brand import ICON_SIZES, mascot_pixmap, mascot_svg  # noqa: E402
from weaselware.ui.fonts import inter_font, load_inter  # noqa: E402

SVG_NS = "http://www.w3.org/2000/svg"


def wordmark_path() -> str:
    font = inter_font()
    font.setPixelSize(43)
    font.setWeight(QFont.Weight.DemiBold)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -1)
    outline = QPainterPath()
    outline.addText(QPointF(104, 63), font, "Weaselware")
    commands = []
    i = 0
    while i < outline.elementCount():
        element = outline.elementAt(i)
        if element.isMoveTo():
            commands.append(f"M{element.x:.3f} {element.y:.3f}")
        elif element.isLineTo():
            commands.append(f"L{element.x:.3f} {element.y:.3f}")
        elif element.type == QPainterPath.ElementType.CurveToElement:
            second, third = outline.elementAt(i + 1), outline.elementAt(i + 2)
            commands.append(
                f"C{element.x:.3f} {element.y:.3f} {second.x:.3f} {second.y:.3f} {third.x:.3f} {third.y:.3f}"
            )
            i += 2
        i += 1
    return " ".join(commands)


def ico_bytes() -> bytes:
    images = []
    for size in ICON_SIZES:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not mascot_pixmap(size, tile=True).save(buffer, "PNG"):
            raise RuntimeError(f"Could not render {size}px icon")
        images.append((size, bytes(buffer.data())))
    directory = bytearray(struct.pack("<HHH", 0, 1, len(images)))
    offset = 6 + len(images) * 16
    for size, data in images:
        directory.extend(struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    return bytes(directory) + b"".join(data for _, data in images)


def svg_variant(*, wordmark: bool = False) -> bytes:
    ET.register_namespace("", SVG_NS)
    root = ET.fromstring(mascot_svg())
    if wordmark:
        root.set("width", "360")
        root.set("height", "96")
        root.set("viewBox", "0 0 360 96")
        group = ET.Element(f"{{{SVG_NS}}}g", {"transform": "translate(4 8) scale(1.25)"})
        for node in list(root):
            if node.tag.rsplit("}", 1)[-1] not in ("title", "desc"):
                root.remove(node)
                group.append(node)
        root.append(group)
        ET.SubElement(root, f"{{{SVG_NS}}}path", {"d": wordmark_path(), "fill": "#f1f1f4"})
    else:
        background = ET.Element(
            f"{{{SVG_NS}}}rect",
            {
                "width": "64",
                "height": "64",
                "rx": "14.72",
                "fill": "#14151a",
            },
        )
        root.insert(0, background)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def render_svg(data: bytes, width: int, height: int) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(data))
    if not renderer.isValid():
        raise RuntimeError("Invalid brand SVG")
    image = QPixmap(width, height)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    return image


def preview(wordmark: bytes, path: Path) -> None:
    image = QPixmap(1200, 660)
    image.fill(QColor("#0c0d10"))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.drawPixmap(58, 60, mascot_pixmap(350))
    painter.drawPixmap(488, 135, render_svg(wordmark, 640, 171))
    painter.setFont(inter_font(10))
    for row, background in enumerate(("#14151a", "#f1f1f4")):
        y = 440 + row * 96
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(background))
        painter.drawRoundedRect(QRectF(488, y, 640, 80), 12, 12)
        for i, size in enumerate((16, 20, 24, 32, 48, 64)):
            x = 515 + i * 100
            painter.drawPixmap(x, y + (80 - size) // 2, mascot_pixmap(size, tile=True))
    painter.setPen(QColor("#8e909e"))
    painter.drawText(
        QRectF(488, 395, 640, 24), Qt.AlignmentFlag.AlignLeft, "Tray / app icon · 16, 20, 24, 32, 48, 64 px"
    )
    painter.end()
    if not image.save(str(path), "PNG"):
        raise RuntimeError(f"Could not save {path}")


def main() -> None:
    app = QApplication.instance() or QApplication([])
    # Keep a reference to the application until all Qt painting is complete.
    assert app is not None
    load_inter()
    target = Path("assets")
    target.mkdir(exist_ok=True)
    Path("docs").mkdir(exist_ok=True)
    wordmark = svg_variant(wordmark=True)
    (target / "weaselware-logo.svg").write_bytes(wordmark)
    (target / "weaselware-icon.svg").write_bytes(svg_variant())
    for name, pixmap in (
        ("weasel.png", mascot_pixmap(512)),
        ("weaselware-icon.png", mascot_pixmap(512, tile=True)),
        ("weaselware-logo.png", render_svg(wordmark, 1080, 288)),
    ):
        if not pixmap.save(str(target / name), "PNG"):
            raise RuntimeError(f"Could not save {name}")
    data = ico_bytes()
    Path("src/weaselware/assets/weaselware.ico").write_bytes(data)
    preview(wordmark, Path("docs/branding.png"))
    print("Updated bundled icon and brand exports in assets/; preview: docs/branding.png")


if __name__ == "__main__":
    main()
