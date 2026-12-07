"""F.R.I.D.A.Y. visual system: midnight graphite, deep teal and soft mint."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QRadialGradient,
    QPalette,
)
from PySide6.QtWidgets import QApplication

BG = "#02070d"
BG_ALT = "#031520"
PANEL = "#031822"
PANEL_RAISED = "#05232e"
PANEL_HOVER = "#0a3543"
BORDER = "#0d5262"
BORDER_SOFT = "#0a3441"
TEXT = "#d8fbff"
TEXT_MUTED = "#7caab4"
ACCENT = "#19e3ff"
ACCENT_DEEP = "#087f98"
ACCENT_DIM = "#0d5264"
INFO = "#aefcff"
WARN = "#ffb02e"
DANGER = "#ff5a5a"

STATE_COLORS = {
    "idle": QColor(25, 227, 255),
    "listening": QColor(174, 252, 255),
    "thinking": QColor(255, 176, 46),
    "speaking": QColor(25, 227, 255),
    "error": QColor(255, 90, 90),
    "offline": QColor(87, 130, 143),
}

STYLESHEET = f"""
QWidget {{
    color: {TEXT};
    font-family: "Consolas", "Cascadia Mono", "Courier New";
    font-size: 9pt;
    letter-spacing: 0.4px;
    outline: none;
}}
QMainWindow, QDialog {{ background-color: {BG}; }}
QDialog#SettingsDialog {{ background-color: {BG}; }}
QWidget#SettingsPage {{ background-color: {BG_ALT}; }}
QWidget#Root {{ background-color: {BG}; }}
QFrame#Topbar {{ background-color: rgba(3,24,34,235); border: 1px solid {BORDER}; border-radius: 2px; }}
QFrame#Sidebar, QFrame#ConversationSurface, QFrame#HUDPanel, QFrame#HUDCore {{
    background-color: rgba(3,24,34,225); border: 1px solid rgba(25,227,255,65); border-radius: 2px;
}}
QFrame#HUDPanel {{ border-color: rgba(25,227,255,90); }}
QFrame#MetricRow {{ background-color: rgba(2,18,27,175); border: 1px solid rgba(25,227,255,24); border-radius: 1px; }}
QFrame#Composer {{ background-color: rgba(2,18,27,215); border: 1px solid rgba(25,227,255,90); border-radius: 2px; }}
QLineEdit#ChatInput {{ background: transparent; border: none; padding: 9px 11px; color: {INFO}; }}
QFrame#OrbStage {{ background: transparent; border: none; }}
QFrame#Card {{ background-color: {PANEL}; border: 1px solid {BORDER_SOFT}; border-radius: 2px; }}
QFrame#Card:hover {{ border-color: {ACCENT}; }}
QWidget#CompactPanel {{ background-color: {PANEL}; border: 1px solid {ACCENT}; border-radius: 2px; }}
QLabel#AppTitle {{ font-size: 22pt; font-weight: 700; letter-spacing: 8px; color: {ACCENT}; }}
QLabel#AppSubtitle {{ color: {TEXT_MUTED}; letter-spacing: 2px; font-size: 8pt; }}
QLabel#SectionTitle {{ color: {TEXT}; font-weight: 700; font-size: 10pt; letter-spacing: 3px; }}
QLabel#Hint {{ color: {TEXT_MUTED}; font-size: 8pt; }}
QLabel#MetricTitle {{ color: {TEXT_MUTED}; font-size: 8pt; letter-spacing: 2px; }}
QLabel#MetricValue {{ color: {ACCENT}; font-size: 11pt; font-weight: 700; letter-spacing: 1px; }}
QLabel#MetricSub {{ color: #527d88; font-size: 7pt; letter-spacing: 1px; }}
QLabel#StateLabel {{ color: {INFO}; letter-spacing: 3px; font-size: 9pt; font-weight: 700; }}
QLabel#TopStatus {{ color: {INFO}; background-color: rgba(5,42,54,190); border: 1px solid {ACCENT_DIM}; border-radius: 1px; padding: 7px 12px; font-size: 8pt; font-weight: 700; letter-spacing: 2px; }}
QLabel#TopEyebrow {{ color: {TEXT_MUTED}; letter-spacing: 2px; font-size: 7.5pt; }}
QLabel#PageTitle {{ color: {ACCENT}; font-size: 15pt; font-weight: 700; letter-spacing: 3px; }}
QLabel#PageSubtitle {{ color: {TEXT_MUTED}; font-size: 8pt; letter-spacing: 1.1px; }}
QPushButton {{ background-color: rgba(3,24,34,245); color: {ACCENT}; border: 1px solid rgba(25,227,255,110); border-radius: 1px; padding: 8px 13px; min-height: 18px; letter-spacing: 1.5px; font-weight: 650; }}
QPushButton:hover {{ background-color: rgba(25,227,255,30); border-color: {ACCENT}; color: {INFO}; }}
QPushButton:pressed {{ background-color: {ACCENT}; color: {BG}; }}
QPushButton:disabled {{ color: #42616a; border-color: #163440; background-color: #07151d; }}
QPushButton#Primary {{ background-color: {ACCENT}; color: {BG}; font-weight: 800; border: 1px solid {INFO}; }}
QPushButton#Primary:hover {{ background-color: {INFO}; border-color: #ffffff; color: {BG}; }}
QPushButton#Quiet {{ background-color: rgba(3,24,34,160); border-color: {BORDER_SOFT}; color: {TEXT_MUTED}; }}
QPushButton#ActionTile {{ text-align: left; padding: 7px 10px; min-height: 18px; background-color: rgba(3,24,34,180); border: 1px solid {BORDER_SOFT}; border-radius: 1px; }}
QPushButton#ActionTile:hover {{ background-color: rgba(25,227,255,28); border-color: {ACCENT}; color: {ACCENT}; }}
QPushButton#TalkButton {{ min-height: 44px; border-radius: 1px; font-size: 9pt; letter-spacing: 2px; font-weight: 800; }}
QPushButton#Danger:hover {{ border-color: {DANGER}; color: {DANGER}; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextBrowser, QTextEdit {{
    background-color: #020d14; color: {TEXT}; border: 1px solid #154554; border-radius: 1px;
    padding: 8px 10px; selection-background-color: #087f98; selection-color: #ffffff;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QPlainTextEdit:focus, QTextEdit:focus {{ border-color: {ACCENT}; }}
QLineEdit::placeholder {{ color: #426c77; }}
QComboBox::drop-down {{ border: 0; width: 25px; }}
QComboBox QAbstractItemView {{ background: {PANEL}; color: {TEXT}; border: 1px solid {BORDER}; selection-background-color: {PANEL_HOVER}; selection-color: {ACCENT}; outline: 0; padding: 4px; }}
QCheckBox, QRadioButton {{ color: {TEXT}; spacing: 9px; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; border-radius: 1px; border: 1px solid #367080; background: #020d14; }}
QCheckBox::indicator:checked {{ background: {ACCENT_DEEP}; border: 1px solid {ACCENT}; image: none; }}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QRadioButton::indicator {{ border-radius: 8px; }}
QRadioButton::indicator:checked {{ background: {ACCENT_DEEP}; border: 4px solid #020d14; }}
QSlider::groove:horizontal {{ height: 3px; background: #123744; }}
QSlider::handle:horizontal {{ background: {ACCENT}; border: 1px solid {INFO}; width: 12px; margin: -5px 0; }}
QProgressBar {{ background: #020d14; border: 1px solid #123744; border-radius: 0; height: 4px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 0; }}
QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 2px; background-color: {BG_ALT}; top: -1px; }}
QTabBar::tab {{ background: transparent; padding: 10px 12px; margin-right: 2px; color: {TEXT_MUTED}; border-bottom: 2px solid transparent; font-size: 8pt; font-weight: 700; letter-spacing: 1.3px; }}
QTabBar::tab:selected {{ color: {ACCENT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover {{ color: {TEXT}; background-color: rgba(25,227,255,18); }}
QFrame#SettingsShell {{ background-color: rgba(2,13,20,245); border: 1px solid {BORDER}; }}
QFrame#SettingsNavPanel {{ background-color: rgba(3,24,34,220); border: 1px solid rgba(25,227,255,45); }}
QLabel#SettingsNavHeading {{ color: {TEXT_MUTED}; letter-spacing: 2px; font-size: 8pt; font-weight: 700; padding: 4px 6px; }}
QListWidget#SettingsNavigation {{ background: transparent; border: none; outline: none; color: {TEXT_MUTED}; padding: 2px; }}
QListWidget#SettingsNavigation::item {{ padding: 12px 9px; border: 1px solid transparent; margin: 1px 0; }}
QListWidget#SettingsNavigation::item:selected {{ color: {ACCENT}; background: rgba(25,227,255,20); border: 1px solid rgba(25,227,255,90); }}
QListWidget#SettingsNavigation::item:hover {{ color: {INFO}; background: rgba(25,227,255,12); }}
QScrollArea {{ border: none; background-color: {BG_ALT}; }}
QScrollArea::viewport {{ background-color: {BG_ALT}; }}
QScrollArea QWidget#SettingsPage {{ background-color: {BG_ALT}; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #155063; border-radius: 0; min-height: 26px; }}
QScrollBar::handle:vertical:hover {{ background: {ACCENT_DIM}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #155063; border-radius: 0; min-width: 26px; }}
QToolTip {{ background: #04141e; color: {TEXT}; border: 1px solid {ACCENT}; padding: 5px; }}
QMenu {{ background: {PANEL}; color: {TEXT}; border: 1px solid {BORDER}; padding: 5px; }}
QMenu::item {{ padding: 8px 24px 8px 14px; }}
QMenu::item:selected {{ background: {PANEL_HOVER}; color: {ACCENT}; }}
QTableWidget {{ background: {BG_ALT}; gridline-color: {BORDER}; border: 1px solid {BORDER}; }}
QHeaderView::section {{ background: {PANEL}; color: {TEXT_MUTED}; border: none; padding: 7px; }}
QGroupBox {{ background: #061822; border: 1px solid {BORDER}; margin-top: 14px; padding: 12px 10px 10px; font-weight: 700; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 5px; color: {ACCENT}; }}
QSplitter::handle {{ background: {BORDER}; width: 1px; }}
"""


def apply(app: QApplication) -> None:
    """Apply a consistent Fusion palette so Windows-native defaults do not leak in."""
    app.setStyle("Fusion")
    font = QFont("Segoe UI", 10)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(font)
    palette = app.palette()
    for role, value in (
        (QPalette.ColorRole.Window, BG),
        (QPalette.ColorRole.WindowText, TEXT),
        (QPalette.ColorRole.Base, BG_ALT),
        (QPalette.ColorRole.AlternateBase, PANEL),
        (QPalette.ColorRole.Text, TEXT),
        (QPalette.ColorRole.Button, PANEL_RAISED),
        (QPalette.ColorRole.ButtonText, TEXT),
        (QPalette.ColorRole.Highlight, ACCENT_DEEP),
        (QPalette.ColorRole.HighlightedText, "#061a17"),
        (QPalette.ColorRole.ToolTipBase, PANEL_HOVER),
        (QPalette.ColorRole.ToolTipText, TEXT),
    ):
        palette.setColor(role, QColor(value))
    app.setPalette(palette)
    app.setStyleSheet(STYLESHEET)


def color_for_state(state: str) -> QColor:
    return STATE_COLORS.get(state, STATE_COLORS["idle"])


def make_icon(size: int = 64) -> QIcon:
    """Draw Friday's signature luminous core without shipping image assets."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    rect = QRectF(2, 2, size - 4, size - 4)
    glow = QRadialGradient(rect.center(), rect.width() / 1.55)
    glow.setColorAt(0.0, QColor(25, 227, 255, 210))
    glow.setColorAt(0.55, QColor(25, 227, 255, 130))
    glow.setColorAt(1.0, QColor(9, 17, 23, 0))
    painter.setBrush(glow)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(rect)
    core = QRadialGradient(
        QPointF(rect.center().x() - rect.width() * 0.14, rect.center().y() - rect.height() * 0.18),
        rect.width() * 0.72,
    )
    core.setColorAt(0.0, QColor(238, 255, 255))
    core.setColorAt(0.42, QColor(25, 227, 255))
    core.setColorAt(1.0, QColor(3, 55, 70))
    painter.setBrush(core)
    painter.drawEllipse(rect.adjusted(size * 0.20, size * 0.20, -size * 0.20, -size * 0.20))
    painter.setPen(QPen(QColor(98, 230, 192, 190), max(1.0, size / 38)))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(rect.adjusted(size * 0.08, size * 0.08, -size * 0.08, -size * 0.08))
    painter.end()
    return QIcon(pixmap)


def header_font(size: int = 13, weight: int = 600) -> QFont:
    font = QFont("Segoe UI", size)
    font.setWeight(QFont.Weight.DemiBold if weight >= 600 else QFont.Weight.Normal)
    return font


def gradient_backdrop(rect: QRectF) -> QLinearGradient:
    gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
    gradient.setColorAt(0.0, QColor(BG))
    gradient.setColorAt(1.0, QColor(BG_ALT))
    return gradient
