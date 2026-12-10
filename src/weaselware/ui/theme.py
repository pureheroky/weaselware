from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from .fonts import inter_font

BG = "#0c0d10"
PANEL = "#131418"
BORDER = "#25262d"
TEXT = "#f1f1f4"
MUTED = "#8e909e"
RED = "#ff465b"
ROSE = "#c97585"
SOFT = "#a5a9b8"
AMBER = "#efb66b"
GREEN = "#83c4a0"

STYLESHEET = """
QWidget { color: #f1f1f4; font-family: 'Inter Variable'; font-size: 13px; }
QMainWindow, QDialog { background: #0c0d10; }
QWidget#sidebar { background: #101115; border-right: 1px solid #25262d; }
QFrame#panel { background: #131418; border: 1px solid #25262d; border-radius: 12px; }
QLabel { background: transparent; border: none; }
QLabel#muted { color: #8e909e; }
QLabel#pageTitle { font-size: 25px; font-weight: 600; letter-spacing: -0.5px; }
QLabel#sectionTitle { font-size: 15px; font-weight: 600; }
QLabel#metric { font-size: 30px; font-weight: 600; letter-spacing: -1px; }
QLabel#notice { color: #b6a49a; background: #201b17; border: 1px solid #3c3027; border-radius: 7px; padding: 9px 12px; font-size: 11px; }
QLabel#notice[severity="error"] { color: #ffd3d9; background: #2a171d; border-color: #9c3a4b; font-size: 13px; }
QFrame#alertMessage { background: #211a13; border: none; border-left: 3px solid #efb66b; border-radius: 0; }
QFrame#alertMessage[severity="error"] { background: #29171e; border-left-color: #ff465b; }
QFrame#alertMessage QLabel { color: #f1d8dd; }
QPushButton { background: #1b1c22; border: 1px solid #30313b; padding: 9px 14px; border-radius: 7px; color: #c9cbd5; }
QPushButton:hover { background: #25262f; border-color: #555765; color: #ffffff; }
QPushButton:pressed { background: #30313c; }
QPushButton:focus { border-color: #b93b4d; }
QPushButton:disabled { color: #535563; border-color: #272830; }
QPushButton#primary { background: #ed3b51; border-color: #ff465b; color: white; font-weight: 600; }
QPushButton#primary:hover { background: #ff5266; }
QPushButton#primary:disabled { background: #1b1c22; border-color: #272830; color: #535563; }
QPushButton#nav { background: transparent; border: 1px solid transparent; text-align: left; padding: 12px 15px; color: #999caa; }
QPushButton#nav:hover { color: #f1f1f4; background: #1c1d23; }
QPushButton#nav:checked { color: #ff6173; background: #2a171e; border-color: #4a222d; font-weight: 600; }
QPushButton#range { padding: 6px 12px; background: transparent; border: none; color: #777b8d; }
QPushButton#range:checked { background: #303039; color: #f1f1f4; }
QPushButton#disclosure { background: transparent; border: none; text-align: left; padding: 3px 0; color: #8e909e; }
QPushButton#disclosure:hover { color: #f1f1f4; }
QPushButton#disclosure:focus { color: #ff6173; }
QComboBox, QLineEdit { background: #17181e; border: 1px solid #30313b; border-radius: 7px; padding: 8px 11px; color: #c9cbd5; selection-background-color: #692735; }
QLineEdit:focus, QComboBox:focus { border-color: #b93b4d; }
QComboBox::drop-down { border: none; width: 23px; }
QComboBox::down-arrow { image: none; }
QComboBox QAbstractItemView { background: #1b1c22; border: 1px solid #30313b; selection-background-color: #53222d; }
QMenu { background: #17181e; border: 1px solid #30313b; padding: 5px; }
QMenu::item { padding: 8px 26px 8px 12px; border-radius: 5px; }
QMenu::item:selected { background: #53222d; }
QMenu::item:disabled { color: #535563; }
QMenu::separator { height: 1px; background: #30313b; margin: 5px 8px; }
QTableView { background: #131418; alternate-background-color: #15161b; border: none; gridline-color: #22232a; selection-background-color: #3b2029; selection-color: #ffffff; outline: none; }
QTableView::item { padding: 8px 12px; border-bottom: 1px solid #202127; }
QTableView::item:hover { background: #202127; }
QHeaderView::section { background: #191a20; color: #848898; padding: 11px 12px; border: none; border-bottom: 1px solid #2a2b33; font-size: 11px; font-weight: 500; }
QTableCornerButton::section { background: #191a20; border: none; }
QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: #111216; width: 7px; margin: 0; }
QScrollBar::handle:vertical { background: #363842; min-height: 30px; border-radius: 3px; }
QScrollBar::handle:vertical:hover { background: #5d424b; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
QScrollBar:horizontal { background: #111216; height: 7px; }
QScrollBar::handle:horizontal { background: #363842; min-width: 30px; border-radius: 3px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QToolTip { color: #e6e7ed; background: #252630; border: 1px solid #454752; padding: 8px; }
QCheckBox { spacing: 9px; color: #c9cbd5; }
QTextEdit, QPlainTextEdit { background: #15161b; border: 1px solid #30313b; border-radius: 7px; padding: 8px; selection-background-color: #692735; }
QTextEdit#readOnlyText { background: transparent; border: none; border-radius: 0; padding: 0; }
QTabBar::tab { background: #17181e; padding: 10px 18px; border: 1px solid #282a32; color: #8e909e; }
QTabBar::tab:selected { background: #2a171e; color: #ff6173; }
QTabWidget::pane { border: 1px solid #282a32; }
"""


def apply_theme(app: QApplication) -> None:
    from .style import WeaselwareStyle

    app.setStyle(WeaselwareStyle())
    palette = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, BG),
        (QPalette.ColorRole.WindowText, TEXT),
        (QPalette.ColorRole.Base, PANEL),
        (QPalette.ColorRole.Text, TEXT),
        (QPalette.ColorRole.Button, PANEL),
        (QPalette.ColorRole.ButtonText, TEXT),
        (QPalette.ColorRole.Highlight, "#53222d"),
        (QPalette.ColorRole.HighlightedText, TEXT),
        (QPalette.ColorRole.ToolTipBase, "#252630"),
        (QPalette.ColorRole.ToolTipText, TEXT),
        (QPalette.ColorRole.PlaceholderText, "#696d7d"),
    ):
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    app.setFont(inter_font())
    app.setStyleSheet(STYLESHEET)
