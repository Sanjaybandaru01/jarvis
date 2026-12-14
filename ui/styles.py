"""Futuristic Iron Man / JARVIS dark glassmorphic QSS theme and palette helpers."""

from __future__ import annotations


def hex_to_rgba(hex_color: str, alpha: float) -> str:
    """Convert #RRGGBB hex string to CSS rgba() string."""
    cleaned = hex_color.lstrip("#")
    if len(cleaned) != 6:
        cleaned = "00E5FF"
    r = int(cleaned[0:2], 16)
    g = int(cleaned[2:4], 16)
    b = int(cleaned[4:6], 16)
    a = max(0, min(255, int(alpha * 255)))
    return f"rgba({r}, {g}, {b}, {a})"


def build_stylesheet(accent_color: str = "#00E5FF", font_size: int = 13) -> str:
    """Generate the full application stylesheet using the configured accent and font size."""
    accent = accent_color if accent_color.startswith("#") and len(accent_color) == 7 else "#00E5FF"
    accent_soft = hex_to_rgba(accent, 0.16)
    accent_border = hex_to_rgba(accent, 0.42)
    accent_glow = hex_to_rgba(accent, 0.72)
    base_fs = max(10, min(18, int(font_size)))
    small_fs = max(9, base_fs - 2)
    title_fs = base_fs + 5

    return f"""
    QMainWindow, QWidget {{
        background-color: #050A14;
        color: #E2F1FF;
        font-family: "Segoe UI", "Inter", "Consolas", sans-serif;
        font-size: {base_fs}px;
    }}

    QFrame#SidebarPanel, QFrame#RightPanel {{
        background-color: rgba(8, 16, 32, 235);
        border: 1px solid {accent_border};
        border-radius: 14px;
    }}

    QFrame#BottomBar {{
        background-color: rgba(7, 14, 28, 240);
        border: 1px solid {accent_border};
        border-radius: 14px;
    }}

    QFrame#GlassCard {{
        background-color: rgba(11, 22, 44, 210);
        border: 1px solid rgba(0, 180, 255, 70);
        border-radius: 12px;
    }}

    QFrame#GlassCardHighlight {{
        background-color: rgba(12, 26, 52, 225);
        border: 1px solid {accent_border};
        border-radius: 12px;
    }}

    QLabel#BrandTitle {{
        color: {accent};
        font-size: {title_fs + 3}px;
        font-weight: 700;
        letter-spacing: 5px;
        background: transparent;
    }}

    QLabel#SectionTitle {{
        color: {accent};
        font-size: {base_fs + 1}px;
        font-weight: 700;
        letter-spacing: 1.5px;
        background: transparent;
    }}

    QLabel#MutedLabel {{
        color: #7FA3C7;
        font-size: {small_fs}px;
        background: transparent;
    }}

    QLabel#ClockLabel {{
        color: #F0FAFF;
        font-size: {base_fs + 11}px;
        font-weight: 700;
        font-family: "Consolas", "Segoe UI", monospace;
        background: transparent;
    }}

    QLabel#StatePill {{
        color: {accent};
        background-color: {accent_soft};
        border: 1px solid {accent_border};
        border-radius: 12px;
        padding: 4px 12px;
        font-weight: 700;
        font-size: {small_fs}px;
        letter-spacing: 1.2px;
    }}

    QPushButton#NavButton {{
        text-align: left;
        padding: 10px 14px;
        border-radius: 10px;
        border: 1px solid transparent;
        background-color: transparent;
        color: #A8C5E2;
        font-weight: 600;
    }}

    QPushButton#NavButton:hover {{
        background-color: rgba(0, 170, 255, 30);
        border: 1px solid rgba(0, 229, 255, 75);
        color: #FFFFFF;
    }}

    QPushButton#NavButton[active="true"] {{
        background-color: {accent_soft};
        border: 1px solid {accent_glow};
        color: {accent};
    }}

    QPushButton {{
        background-color: rgba(15, 34, 66, 220);
        border: 1px solid {accent_border};
        border-radius: 9px;
        padding: 8px 14px;
        color: #E6F7FF;
        font-weight: 600;
    }}

    QPushButton:hover {{
        background-color: {accent_soft};
        border: 1px solid {accent};
        color: #FFFFFF;
    }}

    QPushButton:pressed {{
        background-color: rgba(0, 140, 200, 110);
    }}

    QPushButton:disabled {{
        background-color: rgba(16, 28, 48, 120);
        border: 1px solid rgba(80, 110, 140, 60);
        color: #55708A;
    }}

    QPushButton#PrimaryButton {{
        background-color: {accent_soft};
        border: 1px solid {accent};
        color: {accent};
        font-weight: 700;
    }}

    QPushButton#PrimaryButton:hover {{
        background-color: {accent};
        color: #040B16;
    }}

    QPushButton#DangerButton {{
        background-color: rgba(130, 24, 42, 130);
        border: 1px solid rgba(255, 82, 108, 160);
        color: #FFB3C0;
    }}

    QPushButton#DangerButton:hover {{
        background-color: rgba(210, 42, 68, 200);
        color: #FFFFFF;
    }}

    QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
        background-color: rgba(6, 13, 27, 235);
        border: 1px solid rgba(0, 180, 255, 90);
        border-radius: 9px;
        padding: 7px 11px;
        color: #EAF6FF;
        selection-background-color: {accent};
        selection-color: #030914;
    }}

    QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{
        border: 1px solid {accent};
    }}

    QComboBox QAbstractItemView {{
        background-color: #081224;
        border: 1px solid {accent_border};
        color: #EAF6FF;
        selection-background-color: {accent_soft};
    }}

    QListWidget, QTableWidget {{
        background-color: rgba(6, 13, 27, 210);
        border: 1px solid rgba(0, 180, 255, 70);
        border-radius: 10px;
        padding: 4px;
        outline: none;
    }}

    QListWidget::item {{
        padding: 8px 10px;
        border-radius: 7px;
        margin: 2px 0;
    }}

    QListWidget::item:selected {{
        background-color: {accent_soft};
        border: 1px solid {accent_border};
        color: #FFFFFF;
    }}

    QListWidget::item:hover {{
        background-color: rgba(0, 160, 255, 28);
    }}

    QTabWidget::pane {{
        border: 1px solid rgba(0, 180, 255, 70);
        border-radius: 10px;
        background-color: rgba(8, 16, 32, 190);
    }}

    QTabBar::tab {{
        background-color: rgba(10, 20, 40, 190);
        border: 1px solid rgba(0, 180, 255, 60);
        border-top-left-radius: 8px;
        border-top-right-radius: 8px;
        padding: 8px 16px;
        margin-right: 4px;
        color: #8EB2D4;
        font-weight: 600;
    }}

    QTabBar::tab:selected {{
        background-color: {accent_soft};
        border: 1px solid {accent};
        color: {accent};
    }}

    QSlider::groove:horizontal {{
        height: 6px;
        background: rgba(20, 42, 74, 220);
        border-radius: 3px;
    }}

    QSlider::handle:horizontal {{
        background: {accent};
        width: 16px;
        height: 16px;
        margin: -5px 0;
        border-radius: 8px;
    }}

    QCheckBox {{
        spacing: 8px;
        background: transparent;
    }}

    QCheckBox::indicator {{
        width: 18px;
        height: 18px;
        border-radius: 5px;
        border: 1px solid {accent_border};
        background-color: #061020;
    }}

    QCheckBox::indicator:checked {{
        background-color: {accent};
        border: 1px solid #FFFFFF;
    }}

    QScrollArea {{
        border: none;
        background: transparent;
    }}

    QScrollBar:vertical {{
        background: rgba(6, 13, 27, 150);
        width: 8px;
        border-radius: 4px;
    }}

    QScrollBar::handle:vertical {{
        background: rgba(0, 190, 255, 110);
        border-radius: 4px;
        min-height: 24px;
    }}

    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    """
