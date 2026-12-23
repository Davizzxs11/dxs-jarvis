"""The DXS opening: sparks gather into the letters, light runs over them and all of it falls into the island.

Lasts under four seconds, plays on the first start of the day and leaves on
any click or key.
"""

from __future__ import annotations

import math
import random
import time as _time
from datetime import date
from typing import List, Tuple

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

from desktop_app import island_art as art
from desktop_app.dxs_ui import CENTRE, start_painting, write
from desktop_app.island_art import Weight, alpha, ease_out, sans, tight

GATHER, SHINE, FALL = 1.35, 2.55, 3.35     # when each part ends, in seconds
SPARKS = 520


def _smooth(k: float) -> float:
    k = max(0.0, min(1.0, k))
    return k * k * (3 - 2 * k)


class DxsOpening(QWidget):
    finished = pyqtSignal()

    def __init__(self, accent: str = "#8b5cf6", size: Tuple[int, int] = (0, 0), parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.accent, self._began, self._over = QColor(accent), 0.0, False
        screen = QGuiApplication.primaryScreen()
        if any(size):
            self.resize(*size)
        elif screen is not None:
            self.setGeometry(screen.geometry())
        font = tight(max(90.0, self.width() * 0.16))
        letters = QPainterPath()
        letters.addText(0, 0, font, "DXS")
        box = letters.boundingRect()
        self._letters = letters.translated(self.width() / 2 - box.center().x(), self.height() * 0.46 - box.center().y())
        self._box = self._letters.boundingRect()
        self._sparks = self._place_sparks()
        self._clock = QTimer(self)
        self._clock.setTimerType(Qt.TimerType.PreciseTimer)
        self._clock.setInterval(16)
        self._clock.timeout.connect(self._tick)

    def _place_sparks(self) -> List[tuple]:
        """(start, bend, end, delay, size, tone): from the edges, by a curve, to the outline."""
        rng, sparks = random.Random(3), []
        reach = max(self.width(), self.height()) * 0.62
        for i in range(SPARKS):
            end = self._letters.pointAtPercent((i + rng.random()) / (SPARKS + 1))
            angle, far = rng.random() * math.tau, reach * (0.6 + 0.5 * rng.random())
            start = QPointF(self.width() / 2 + math.cos(angle) * far, self.height() / 2 + math.sin(angle) * far)
            middle = (start + end) / 2 + QPointF(-math.sin(angle), math.cos(angle)) * far * 0.35
            sparks.append((start, middle, end, rng.random() * 0.4, 1.0 + 1.6 * rng.random(), rng.random()))
        return sparks

    def play(self) -> None:
        self._began = _time.monotonic()
        self.show()
        self.raise_()
        self._clock.start()

    def _tick(self) -> None:
        if _time.monotonic() - self._began >= FALL:
            self.skip()
        else:
            self.update()

    def skip(self) -> None:
        if self._over:
            return
        self._over = True
        self._clock.stop()
        self.finished.emit()
        self.close()

    def mousePressEvent(self, event) -> None:
        self.skip()

    def keyPressEvent(self, event) -> None:
        self.skip()

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        self.paint_at(p, _time.monotonic() - self._began)
        p.end()

    def paint_at(self, p: QPainter, t: float) -> None:
        """One frame, ``t`` seconds in."""
        falling = _smooth((t - SHINE) / (FALL - SHINE))
        dark = _smooth(t / 0.45) * (1 - falling)
        p.fillRect(self.rect(), QColor(5, 3, 9, int(238 * dark) + 1))
        colours, centre = art.companions(self.accent), QPointF(self.width() / 2, self._box.center().y())
        art.glow(p, centre, self.width() * (0.2 + 0.16 * _smooth(t / GATHER)), colours[0], 0.4 * dark)
        art.glow(p, centre + QPointF(self.width() * 0.12 * math.sin(t), 40), self.width() * 0.22, colours[1], 0.25 * dark)
        p.save()
        if falling > 0:  # the whole name shrinks into the island
            goal, size = QPointF(self.width() / 2, 28), 1 - 0.97 * falling
            at = centre + (goal - centre) * falling
            p.translate(at)
            p.scale(size, size)
            p.translate(-centre)
        formed = _smooth((t - GATHER * 0.72) / 0.55)
        if formed > 0:
            fill = QLinearGradient(self._box.topLeft(), self._box.bottomRight())
            fill.setColorAt(0, colours[0].lighter(150))
            fill.setColorAt(0.5, QColor("#ffffff"))
            fill.setColorAt(1, colours[1].lighter(125))
            p.setOpacity(formed)
            p.fillPath(self._letters, fill)
            sweep = (t - GATHER) / 0.75  # a blade of light crosses the letters
            if 0 < sweep < 1:
                p.save()
                p.setClipPath(self._letters)
                x = self._box.left() + (self._box.width() + 260) * _smooth(sweep) - 130
                blade = QLinearGradient(x - 90, 0, x + 90, 0)
                for stop, k in ((0, 0), (0.5, 1), (1, 0)):
                    blade.setColorAt(stop, alpha("#fff3c9", 0.95 * k))
                p.setTransform(p.transform().shear(-0.25, 0))
                p.fillRect(self._box.adjusted(-400, -40, 800, 40), QBrush(blade))
                p.restore()
        p.setOpacity(1.0)
        if t < GATHER + 0.35:
            p.setPen(Qt.PenStyle.NoPen)
            left = 1 - _smooth((t - GATHER) / 0.35)
            for start, middle, end, delay, size, tone in self._sparks:
                k = ease_out((t - delay * 0.8) / (GATHER - delay * 0.6))
                if k <= 0:
                    continue
                q = 1 - k
                at = start * (q * q) + middle * (2 * q * k) + end * (k * k)
                p.setBrush(alpha(art.blend(colours[0], colours[1], tone).lighter(140), left * min(1.0, k * 3)))
                p.drawEllipse(at, size, size)
        ring = (t - GATHER) / 0.7  # the flash when the letters close
        if 0 < ring < 1:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(alpha("#ffffff", 0.5 * (1 - ring)), 3 * (1 - ring) + 0.5))
            p.drawEllipse(centre, self.width() * 0.42 * ease_out(ring), self.width() * 0.2 * ease_out(ring))
        said = _smooth((t - GATHER - 0.25) / 0.4) * (1 - falling)
        if said > 0:
            p.setOpacity(said)
            text = "J A R V I S"
            area = QRectF(0, self._box.bottom() + self.height() * 0.035 + 14 * (1 - said), self.width(), 60)
            write(p, area, text, sans(max(20.0, self.width() * 0.017), Weight.DemiBold), alpha("#f5f3ff", 0.85), CENTRE)
        p.restore()
        p.setOpacity(1.0)


def first_of_the_day(marker, today: date) -> bool:
    """True once a day; ``marker`` is the small file that remembers the last one."""
    try:
        if marker.read_text(encoding="utf-8").strip() == today.isoformat():
            return False
    except OSError:
        pass
    try:
        marker.write_text(today.isoformat(), encoding="utf-8")
    except OSError:
        return False
    return True
