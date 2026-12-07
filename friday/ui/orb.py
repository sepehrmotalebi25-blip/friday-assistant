"""The animated holographic core: state ring, orbiting signal and waveform."""
from __future__ import annotations

import math
from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from . import theme

_SPEED = {"idle": 0.010, "listening": 0.035, "thinking": 0.060, "speaking": 0.045, "error": 0.020}


class OrbWidget(QWidget):
    """A restrained holographic assistant core with a light animated signal."""

    def __init__(self, diameter: int = 190, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = "idle"
        self._level = 0.0
        self._phase = 0.0
        self._history: deque[float] = deque([0.0] * 42, maxlen=42)
        self._waveform_visible = True
        self._diameter = diameter
        self.setMinimumSize(diameter, diameter)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(42)

    def set_state(self, state: str) -> None:
        if state == self._state:
            return
        self._state = state if state in theme.STATE_COLORS else "idle"
        self.update()

    def set_level(self, level: float) -> None:
        self._level = max(0.0, min(1.0, float(level)))
        self._history.append(self._level)
        self.update()

    def set_waveform_visible(self, visible: bool) -> None:
        self._waveform_visible = bool(visible)
        self.update()

    def _tick(self) -> None:
        speed = _SPEED.get(self._state, 0.01)
        if self._state == "listening":
            speed += self._level * 0.04
        self._phase = (self._phase + speed) % (2 * math.pi)
        if self.isVisible():
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        colour = theme.color_for_state(self._state)
        side = min(self.width(), self.height())
        centre = QPointF(self.width() / 2.0, self.height() * 0.43)
        pulse = 1.0 + 0.025 * math.sin(self._phase) + 0.09 * self._level
        radius = side * 0.215 * pulse

        # Wide, soft halo behind the core.
        halo = QRadialGradient(centre, radius * 2.45)
        halo.setColorAt(0.0, QColor(colour.red(), colour.green(), colour.blue(), 54))
        halo.setColorAt(0.48, QColor(colour.red(), colour.green(), colour.blue(), 20))
        halo.setColorAt(1.0, QColor(colour.red(), colour.green(), colour.blue(), 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(centre, radius * 2.45, radius * 2.45)

        # Fine concentric instrument rings.
        for scale, alpha, width in ((1.42, 95, 1.0), (1.72, 48, 0.8), (2.02, 30, 0.7)):
            ring = QColor(colour)
            ring.setAlpha(alpha)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(ring, width))
            painter.drawEllipse(centre, radius * scale, radius * scale)

        # Rotating orbit arcs and two moving signal satellites.
        painter.save()
        painter.translate(centre)
        painter.rotate(math.degrees(self._phase * 0.55))
        orbit_pen = QPen(QColor(colour.red(), colour.green(), colour.blue(), 145), 1.35)
        orbit_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(orbit_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        orbit_rect = QRectF(-radius * 1.78, -radius * 0.72, radius * 3.56, radius * 1.44)
        painter.drawArc(orbit_rect, 18 * 16, 145 * 16)
        painter.drawArc(orbit_rect, 215 * 16, 105 * 16)
        satellite = QPointF(radius * 1.78 * math.cos(0.85), radius * 0.72 * math.sin(0.85))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(220, 255, 247, 230))
        painter.drawEllipse(satellite, max(2.2, side * 0.012), max(2.2, side * 0.012))
        satellite2 = QPointF(-radius * 1.78 * math.cos(0.45), -radius * 0.72 * math.sin(0.45))
        painter.setBrush(QColor(colour.red(), colour.green(), colour.blue(), 205))
        painter.drawEllipse(satellite2, max(1.8, side * 0.009), max(1.8, side * 0.009))
        painter.restore()

        # A small set of radial index marks gives the core a purposeful HUD feel.
        painter.save()
        painter.translate(centre)
        for index in range(36):
            angle = (index / 36.0) * math.tau - self._phase * 0.08
            inner = radius * 1.84
            outer = inner + (side * 0.018 if index % 3 == 0 else side * 0.008)
            p1 = QPointF(math.cos(angle) * inner, math.sin(angle) * inner)
            p2 = QPointF(math.cos(angle) * outer, math.sin(angle) * outer)
            alpha = 115 if index % 3 == 0 else 45
            tick = QColor(colour)
            tick.setAlpha(alpha)
            painter.setPen(QPen(tick, 1.0))
            painter.drawLine(p1, p2)
        painter.restore()

        # Glass-like nucleus, intentionally smaller and less saturated than the old orb.
        shell = QRadialGradient(
            QPointF(centre.x() - radius * 0.28, centre.y() - radius * 0.34), radius * 1.55
        )
        shell.setColorAt(0.0, QColor(228, 255, 246, 248))
        shell.setColorAt(0.18, QColor(138, 242, 211, 245))
        shell.setColorAt(0.52, QColor(colour.red(), colour.green(), colour.blue(), 230))
        shell.setColorAt(0.84, QColor(22, 115, 97, 238))
        shell.setColorAt(1.0, QColor(9, 31, 37, 245))
        painter.setPen(QPen(QColor(153, 255, 225, 115), 1.1))
        painter.setBrush(shell)
        painter.drawEllipse(centre, radius, radius)

        # Small specular highlight, not a large white hotspot.
        highlight = QRadialGradient(
            QPointF(centre.x() - radius * 0.31, centre.y() - radius * 0.38), radius * 0.48
        )
        highlight.setColorAt(0.0, QColor(255, 255, 255, 130))
        highlight.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(highlight)
        painter.drawEllipse(
            QPointF(centre.x() - radius * 0.18, centre.y() - radius * 0.22),
            radius * 0.48,
            radius * 0.32,
        )

        if self._waveform_visible:
            # Bottom waveform reacts to microphone amplitude.
            bar_width = max(1.6, side / 100.0)
            gap = bar_width * 0.95
            total = len(self._history) * (bar_width + gap)
            start_x = self.width() / 2.0 - total / 2.0
            baseline = self.height() * 0.91
            painter.setPen(Qt.PenStyle.NoPen)
            for index, level in enumerate(self._history):
                idle_wave = 0.12 + 0.08 * abs(math.sin(self._phase + index * 0.42))
                amplitude = max(level, idle_wave if self._state == "idle" else 0.04)
                height = 2.0 + amplitude * side * 0.055
                alpha = 75 + int(130 * amplitude)
                bar_colour = QColor(colour.red(), colour.green(), colour.blue(), alpha)
                painter.setBrush(bar_colour)
                x = start_x + index * (bar_width + gap)
                painter.drawRoundedRect(
                    QRectF(x, baseline - height, bar_width, height * 2),
                    bar_width / 2,
                    bar_width / 2,
                )
        painter.end()
