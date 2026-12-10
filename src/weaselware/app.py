from __future__ import annotations

import argparse
import logging
import multiprocessing
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QStandardPaths, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from . import __version__
from .platform_windows import WindowsIntegration
from .ui.brand import mascot_icon
from .ui.theme import apply_theme
from .ui.window import PAGE_INFO, MainWindow

SMOKE_TIMEOUT_MS = 40000


def main(argv: list[str] | None = None) -> int:
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser(description="Weaselware · native system activity monitor")
    parser.add_argument("--demo", action="store_true", help="Use clearly labelled synthetic preview data")
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Close 4 seconds after initialization; fail if startup exceeds 40 seconds",
    )
    parser.add_argument("--screenshot", type=Path, help="Save the rendered window to a PNG after 2 seconds")
    parser.add_argument("--page", choices=PAGE_INFO, default="overview", help="Open a specific page")
    args = parser.parse_args(argv)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Weaselware")
    app.setOrganizationName("Weaselware")
    app.setApplicationDisplayName("Weaselware")
    app.setApplicationVersion(__version__)
    app.setWindowIcon(mascot_icon())
    apply_theme(app)
    logs = (
        Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)) / "logs"
    )
    logs.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        logs / "weaselware.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8"
    )
    logging.basicConfig(
        level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    windows = WindowsIntegration()

    def exception_hook(kind, value, traceback) -> None:
        logging.critical("Unhandled application error", exc_info=(kind, value, traceback))
        QMessageBox.critical(
            None, "Weaselware error", f"An unexpected error occurred. Details were saved in:\n{logs}"
        )

    sys.excepthook = exception_hook
    window = MainWindow(demo=args.demo, startup=True)
    window.show()
    window.navigate(args.page)
    screenshot_saved = False
    if args.screenshot:

        def capture() -> None:
            nonlocal screenshot_saved
            args.screenshot.parent.mkdir(parents=True, exist_ok=True)
            screenshot_saved = window.grab().save(str(args.screenshot), "PNG")

    def initialized():
        if args.screenshot:
            QTimer.singleShot(2000, capture)
        if args.smoke_test:
            QTimer.singleShot(4000, window.close)

    window.initialized.connect(initialized)
    if not window._startup_active:
        initialized()
    if args.smoke_test:
        QTimer.singleShot(SMOKE_TIMEOUT_MS, window.close)
    try:
        status = app.exec()
        if args.smoke_test and (
            window._startup_active or window.latest is None or (args.screenshot and not screenshot_saved)
        ):
            return 1
        return status
    finally:
        windows.close()
