"""Custom 60fps animated circular JARVIS HUD & audio-reactive voice visualizer."""

from __future__ import annotations

import math
from PySide6.QtCore import Qt, QPointF, QRectF, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from core.event_manager import AssistantState


class JarvisVisualizerWidget(QWidget):
    """Animated concentric-ring JARVIS core that reacts to live mic and TTS audio."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state: AssistantState = AssistantState.ONLINE
        self._status_detail: str = "Systems Online"
        self._accent_color = QColor("#00E5FF")
        self._secondary_color = QColor("#0077FF")

        self._animations_enabled = True
        self._intensity = 1.0

        self._target_level = 0.0
        self._smoothed_level = 0.0
        self._phase = 0.0
        self._ring_angles = [0.0, 45.0, 120.0, 210.0]

        self.setMinimumSize(260, 260)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._timer = QTimer(self)
        self._timer.setInterval(16)  # ~60 FPS
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_state(self, state: AssistantState, detail: str = "") -> None:
        self._state = state
        if detail:
            self._status_detail = detail
        self.update()

    def set_audio_level(self, level: float) -> None:
        """Feed normalized audio RMS level (0.0 .. 1.0)."""
        self._target_level = max(0.0, min(1.0, float(level)))

    def set_accent_color(self, hex_color: str) -> None:
        self._accent_color = QColor(hex_color)
        self.update()

    def set_animations_enabled(self, enabled: bool) -> None:
        self._animations_enabled = bool(enabled)
        if not self._animations_enabled:
            self.update()

    def set_intensity(self, intensity: float) -> None:
        self._intensity = max(0.3, min(2.0, float(intensity)))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def _tick(self) -> None:
        if not self._animations_enabled:
            return

        # Smooth spring-like audio envelope
        attack = 0.35 if self._target_level > self._smoothed_level else 0.14
        self._smoothed_level += (self._target_level - self._smoothed_level) * attack

        # Decay target slowly in case caller stopped sending updates
        self._target_level *= 0.92

        speed_mult = 1.0
        if self._state == AssistantState.THINKING:
            speed_mult = 2.6
        elif self._state == AssistantState.PROCESSING:
            speed_mult = 2.1
        elif self._state == AssistantState.SPEAKING:
            speed_mult = 1.5 + self._smoothed_level * 1.4
        elif self._state == AssistantState.LISTENING:
            speed_mult = 1.2 + self._smoothed_level * 1.1

        self._phase += 0.045 * speed_mult
        self._ring_angles[0] = (self._ring_angles[0] + 0.35 * speed_mult) % 360.0
        self._ring_angles[1] = (self._ring_angles[1] - 0.55 * speed_mult) % 360.0
        self._ring_angles[2] = (self._ring_angles[2] + 0.85 * speed_mult) % 360.0
        self._ring_angles[3] = (self._ring_angles[3] - 1.10 * speed_mult) % 360.0
        self.update()

    def _active_colors(self) -> tuple[QColor, QColor]:
        if self._state == AssistantState.ERROR:
            return QColor("#FF5370"), QColor("#FFB74D")
        if self._state == AssistantState.THINKING:
            return QColor("#40C4FF"), QColor("#7C4DFF")
        if self._state == AssistantState.LISTENING:
            return QColor("#00FFC8"), self._accent_color
        return self._accent_color, self._secondary_color

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = self.width()
        h = self.height()
        cx = w / 2.0
        cy = h / 2.0 - 12.0
        max_r = max(60.0, min(w, h - 42) * 0.44)

        primary, secondary = self._active_colors()
        amp = self._smoothed_level * self._intensity

        # Subtle idle breathing or thinking pulse
        idle_pulse = 0.0
        if self._animations_enabled:
            if self._state == AssistantState.THINKING:
                idle_pulse = 0.5 + 0.5 * math.sin(self._phase * 2.2)
            elif self._state == AssistantState.PROCESSING:
                idle_pulse = 0.4 + 0.4 * math.sin(self._phase * 3.0)
            else:
                idle_pulse = 0.15 + 0.15 * math.sin(self._phase * 0.9)

        energy = min(1.4, amp + idle_pulse * 0.35)

        # 1. Outer ambient radial glow
        glow_r = max_r * (1.12 + 0.08 * energy)
        grad = QRadialGradient(cx, cy, glow_r)
        c_inner = QColor(primary)
        c_inner.setAlpha(int(65 + 75 * min(1.0, energy)))
        c_mid = QColor(secondary)
        c_mid.setAlpha(int(25 + 35 * min(1.0, energy)))
        c_outer = QColor(0, 0, 0, 0)
        grad.setColorAt(0.0, c_inner)
        grad.setColorAt(0.55, c_mid)
        grad.setColorAt(1.0, c_outer)
        painter.setBrush(grad)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(cx, cy), glow_r, glow_r)

        # 2. Outermost HUD tick ring
        r0 = max_r * 0.98
        tick_pen = QPen(QColor(primary.red(), primary.green(), primary.blue(), 110), 1.4)
        painter.setPen(tick_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(60):
            angle_deg = i * 6.0 + self._ring_angles[0] * 0.35
            rad = math.radians(angle_deg)
            inner_tick = r0 - (8.0 if i % 5 == 0 else 4.0)
            p1 = QPointF(cx + inner_tick * math.cos(rad), cy + inner_tick * math.sin(rad))
            p2 = QPointF(cx + r0 * math.cos(rad), cy + r0 * math.sin(rad))
            painter.drawLine(p1, p2)

        # 3. Rotating segmented outer arcs
        r1 = max_r * 0.87
        arc_rect_1 = QRectF(cx - r1, cy - r1, 2 * r1, 2 * r1)
        pen1 = QPen(QColor(primary.red(), primary.green(), primary.blue(), 200), 3.0)
        pen1.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen1)
        for offset in (0, 120, 240):
            start_angle = int((self._ring_angles[0] + offset) * 16)
            painter.drawArc(arc_rect_1, start_angle, 72 * 16)

        # 4. Counter-rotating secondary arc ring
        r2 = max_r * 0.75
        arc_rect_2 = QRectF(cx - r2, cy - r2, 2 * r2, 2 * r2)
        pen2 = QPen(QColor(secondary.red(), secondary.green(), secondary.blue(), 220), 4.0)
        pen2.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen2)
        for offset in (0, 90, 180, 270):
            start_angle = int((self._ring_angles[1] + offset) * 16)
            painter.drawArc(arc_rect_2, start_angle, 52 * 16)

        # 5. Audio-reactive radial waveform bars around inner ring
        r_wave_base = max_r * 0.56
        num_bars = 48
        bar_pen = QPen(primary, 2.6)
        bar_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(bar_pen)
        for i in range(num_bars):
            theta = (2.0 * math.pi * i) / num_bars + (self._ring_angles[2] * math.pi / 360.0)
            harmonic = (
                0.55 * math.sin(i * 0.65 + self._phase * 3.1)
                + 0.45 * math.cos(i * 1.15 - self._phase * 2.3)
            )
            if self._state in (AssistantState.SPEAKING, AssistantState.LISTENING):
                bar_len = (4.0 + 28.0 * amp) * (0.55 + 0.45 * abs(harmonic))
            elif self._state in (AssistantState.THINKING, AssistantState.PROCESSING):
                bar_len = (6.0 + 14.0 * idle_pulse) * (0.4 + 0.6 * abs(harmonic))
            else:
                bar_len = 3.5 + 4.5 * abs(harmonic) * (0.5 + 0.5 * idle_pulse)

            r_in = r_wave_base
            r_out = min(r2 - 6.0, r_wave_base + bar_len)
            p1 = QPointF(cx + r_in * math.cos(theta), cy + r_in * math.sin(theta))
            p2 = QPointF(cx + r_out * math.cos(theta), cy + r_out * math.sin(theta))
            painter.drawLine(p1, p2)

        # 6. Inner glowing core ring + JARVIS emblem
        r_core = max_r * (0.45 + 0.04 * min(1.0, energy))
        core_rect = QRectF(cx - r_core, cy - r_core, 2 * r_core, 2 * r_core)
        painter.setBrush(QColor(6, 15, 32, 230))
        painter.setPen(QPen(primary, 2.4))
        painter.drawEllipse(core_rect)

        # Inner scanning arc
        r_scan = r_core * 0.85
        scan_rect = QRectF(cx - r_scan, cy - r_scan, 2 * r_scan, 2 * r_scan)
        scan_pen = QPen(QColor(primary.red(), primary.green(), primary.blue(), 170), 2.0)
        painter.setPen(scan_pen)
        painter.drawArc(scan_rect, int(self._ring_angles[3] * 16), 110 * 16)
        painter.drawArc(scan_rect, int((self._ring_angles[3] + 180) * 16), 110 * 16)

        # Center text: JARVIS
        painter.setPen(QColor("#F2FBFF"))
        painter.setFont(QFont("Segoe UI", max(11, int(max_r * 0.12)), QFont.Weight.Bold))
        painter.drawText(
            QRectF(cx - r_core, cy - 18, 2 * r_core, 26),
            Qt.AlignmentFlag.AlignCenter,
            "J.A.R.V.I.S",
        )

        # State label inside core
        painter.setPen(primary)
        painter.setFont(QFont("Consolas", max(8, int(max_r * 0.068)), QFont.Weight.Bold))
        painter.drawText(
            QRectF(cx - r_core, cy + 8, 2 * r_core, 20),
            Qt.AlignmentFlag.AlignCenter,
            self._state.value,
        )

        # Bottom detail caption under orb
        painter.setPen(QColor("#8EB4D9"))
        painter.setFont(QFont("Segoe UI", 9))
        painter.drawText(
            QRectF(10, cy + max_r + 8, w - 20, 22),
            Qt.AlignmentFlag.AlignCenter,
            self._status_detail,
        )
