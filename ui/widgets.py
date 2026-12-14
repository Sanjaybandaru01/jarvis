"""Reusable custom futuristic widgets for JARVIS AI."""

from __future__ import annotations

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)


class GlassCard(QFrame):
    """Glassmorphic dark panel card with glowing cyan border."""

    def __init__(self, highlighted: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("GlassCardHighlight" if highlighted else "GlassCard")


class TelemetryGauge(QWidget):
    """Circular HUD arc gauge for CPU and RAM telemetry."""

    def __init__(
        self,
        label: str,
        accent_color: str = "#00E5FF",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._label = label
        self._value = 0.0
        self._subtitle = ""
        self._accent = QColor(accent_color)
        self.setMinimumSize(104, 108)

    def set_accent_color(self, hex_color: str) -> None:
        self._accent = QColor(hex_color)
        self.update()

    def set_value(self, percent: float, subtitle: str = "") -> None:
        self._value = max(0.0, min(100.0, float(percent)))
        self._subtitle = subtitle
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = self.width()
        h = self.height()
        size = min(w, h - 18) - 12
        if size <= 10:
            return

        rect = QRectF((w - size) / 2.0, 4.0, size, size)

        # Background track arc
        track_pen = QPen(QColor(22, 48, 84, 210), 7)
        track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(track_pen)
        painter.drawArc(rect, 225 * 16, -270 * 16)

        # Active value arc (turns amber/coral at high load)
        arc_color = QColor(self._accent)
        if self._value >= 85.0:
            arc_color = QColor("#FF5370")
        elif self._value >= 65.0:
            arc_color = QColor("#FFB74D")

        val_pen = QPen(arc_color, 7)
        val_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(val_pen)
        span = int((-270.0 * (self._value / 100.0)) * 16)
        painter.drawArc(rect, 225 * 16, span)

        # Percentage text
        painter.setPen(QColor("#F0FAFF"))
        font = QFont("Consolas", 13, QFont.Weight.Bold)
        painter.setFont(font)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, f"{int(round(self._value))}%")

        # Label underneath
        label_rect = QRectF(0, size + 6, w, 20)
        painter.setPen(QColor("#8EB4D9"))
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        caption = f"{self._label} {self._subtitle}".strip()
        painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, caption)


class SectionHeader(QWidget):
    """Consistent uppercase futuristic section header with optional subtitle."""

    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 4)
        layout.setSpacing(2)

        self.title_label = QLabel(title.upper())
        self.title_label.setObjectName("SectionTitle")
        layout.addWidget(self.title_label)

        if subtitle:
            self.sub_label = QLabel(subtitle)
            self.sub_label.setObjectName("MutedLabel")
            layout.addWidget(self.sub_label)


def ask_action_confirmation(parent: QWidget | None, title: str, description: str) -> bool:
    """Display a clear confirmation dialog for consequential automation actions."""
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(description)
    box.setInformativeText("Confirm to proceed, or Cancel to abort this action.")
    box.setIcon(QMessageBox.Icon.Question)
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
    box.setDefaultButton(QMessageBox.StandardButton.Cancel)
    return box.exec() == QMessageBox.StandardButton.Yes
