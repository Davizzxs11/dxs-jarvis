"""Moments that take the whole screen for a second or two: the entrance of a scene and the count before a live.

The entrances let every click through, so they never get in the way. The count
stops at a click or a key.
"""

from __future__ import annotations

import math
import random
import time as _time
from typing import Dict, Tuple, Type

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PyQt6.QtWidgets import QWidget

from desktop_app import island_art as art
from desktop_app.dxs_ui import CENTRE, start_painting, write
from desktop_app.island_art import Weight, alpha, ease_out, sans, tight

ISLAND_Y = 28.0          # where the island is, from the top
_RNG = random.Random(41)
_SEEDS = [tuple(_RNG.random() for _ in range(4)) for _ in range(150)]


def smooth(k: float) -> float:
    k = max(0.0, min(1.0, k))
    return k * k * (3 - 2 * k)


class ScreenShow(QWidget):
    """Plays ``paint_at`` over the main screen for ``LASTS`` seconds."""

    finished = pyqtSignal()
    LASTS = 1.5
    THROUGH = False       # clicks go to what is under it

    def __init__(self, accent: str = "#8b5cf6", size: Tuple[int, int] = (0, 0), parent=None):
        super().__init__(parent)
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags | Qt.WindowType.WindowTransparentForInput if self.THROUGH else flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.accent, self._began, self._over = QColor(accent), 0.0, False
        screen = QGuiApplication.primaryScreen()
        if any(size):
            self.resize(*size)
        elif screen is not None:
            self.setGeometry(screen.geometry())
        self._clock = QTimer(self)
        self._clock.setTimerType(Qt.TimerType.PreciseTimer)
        self._clock.setInterval(16)
        self._clock.timeout.connect(self._tick)

    def play(self) -> None:
        self._began = _time.monotonic()
        self.show()
        self.raise_()
        self._clock.start()

    def _tick(self) -> None:
        if _time.monotonic() - self._began >= self.LASTS:
            self.end()
        else:
            self.update()

    def end(self) -> None:
        if self._over:
            return
        self._over = True
        self._clock.stop()
        self.finished.emit()
        self.close()

    def skip(self) -> None:
        self.end()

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

    def _title(self, p: QPainter, text: str, colours, t: float, since: float, until: float) -> None:
        """Big letters that come in wide and leave rising."""
        k, gone = ease_out((t - since) / 0.45), smooth((t - until) / 0.35)
        if k <= 0 or gone >= 1:
            return
        size = max(48.0, self.width() * 0.088)
        letters = QPainterPath()
        x, font = 0.0, tight(size)
        for char in text:
            letters.addText(x, 0, font, char)
            x += art.text_width(char, font) + size * (0.05 + 0.5 * (1 - k))
        box = letters.boundingRect()
        letters.translate(self.width() / 2 - box.center().x(), self.height() * 0.44 - box.center().y() - 40 * gone)
        box = letters.boundingRect()
        p.save()
        p.setOpacity(k * (1 - gone))
        art.glow(p, box.center(), box.width() * 0.62, colours[0], 0.3)
        fill = QLinearGradient(box.topLeft(), box.bottomRight())
        fill.setColorAt(0, colours[0].lighter(150))
        fill.setColorAt(0.5, QColor("#ffffff"))
        fill.setColorAt(1, colours[1].lighter(130))
        p.fillPath(letters.translated(0, size * 0.04), alpha("#000000", 0.35))
        p.fillPath(letters, fill)
        p.restore()


class NeonWave(ScreenShow):
    """"Modo jogo": a ring of neon leaves the island and runs over the screen."""

    LASTS, THROUGH = 1.9, True

    def paint_at(self, p: QPainter, t: float) -> None:
        pink, blue = QColor("#ff2bd6"), QColor("#00e5ff")
        far, fade = math.hypot(self.width(), self.height()), 1 - smooth((t - 1.45) / 0.45)
        p.fillRect(self.rect(), QColor(8, 3, 16, int(165 * smooth(t / 0.3) * fade)))
        centre = QPointF(self.width() / 2, ISLAND_Y)
        for i, (colour, late) in enumerate(((pink, 0.0), (blue, 0.13), (pink, 0.3))):
            k = (t - late) / 0.95
            if not 0 < k < 1:
                continue
            radius = far * ease_out(k) * 0.95
            p.setBrush(Qt.BrushStyle.NoBrush)
            for width, strength in ((46, 0.1), (20, 0.24), (4.5, 0.95)):
                p.setPen(QPen(alpha(colour, strength * (1 - k)), width))
                p.drawEllipse(centre, radius, radius)
        rise = smooth(t / 0.7)
        p.setClipRect(self.rect())
        floor = self.height() * 0.72  # a grid that runs towards who is watching
        p.setPen(QPen(alpha(pink, 0.75 * rise * fade), 1.8))
        for i in range(-12, 13):
            p.drawLine(QPointF(self.width() / 2 + i * 34, floor), QPointF(self.width() / 2 + i * self.width() * 0.13, self.height()))
        for i in range(9):
            q = ((i + t * 5) % 9) / 9
            y = floor + (self.height() - floor) * q ** 2.4
            p.setPen(QPen(alpha(blue, 0.85 * q * rise * fade), 1.8))
            p.drawLine(QPointF(0, y), QPointF(self.width(), y))
        self._title(p, "MODO JOGO", (pink, blue), t, 0.25, 1.4)


class DeepFocus(ScreenShow):
    """"Modo foco": the edges go quiet and the light gathers in the middle."""

    LASTS, THROUGH = 2.2, True

    def paint_at(self, p: QPainter, t: float) -> None:
        ice, deep = QColor("#6fd3ff"), QColor("#4d8dff")
        held = smooth(t / 0.7) * (1 - smooth((t - 1.6) / 0.6))
        centre = QPointF(self.width() / 2, self.height() * 0.44)
        reach = math.hypot(self.width(), self.height()) / 2
        shade = QRadialGradient(centre, reach)
        shade.setColorAt(0, QColor(4, 12, 24, int(70 * held)))
        shade.setColorAt(0.45, QColor(4, 12, 24, int(140 * held)))
        shade.setColorAt(1, QColor(2, 6, 14, int(235 * held)))
        p.fillRect(self.rect(), shade)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(4):  # rings that close in, like a breath
            k = (t - 0.14 * i) / 1.2
            if 0 < k < 1:
                p.setPen(QPen(alpha(ice, 0.55 * math.sin(math.pi * k)), 2.2))
                radius = reach * (0.75 * (1 - ease_out(k)) + 0.2)
                p.drawEllipse(centre, radius, radius)
        self._title(p, "MODO FOCO", (ice, deep), t, 0.45, 1.65)


class NightFall(ScreenShow):
    """"Vou dormir": the night comes down over the screen with its stars and the moon."""

    LASTS, THROUGH = 4.0, True

    def paint_at(self, p: QPainter, t: float) -> None:
        gone = smooth((t - 3.2) / 0.8)
        down, held = smooth(t / 1.1), 1 - gone
        night = QLinearGradient(0, 0, 0, self.height())
        for stop, colour, strength in ((0, "#05061a", 0.96), (0.6, "#0c1136", 0.93), (1, "#251a4d", 0.88)):
            here = max(0.0, min(1.0, (down * 1.5 - stop * 0.5)))
            night.setColorAt(stop, alpha(colour, strength * here * held))
        p.fillRect(self.rect(), night)
        p.setPen(Qt.PenStyle.NoPen)
        for i, (a, b, c, d) in enumerate(_SEEDS):
            lit = smooth((t - 0.5 - 0.9 * d) / 0.5) * held
            if lit <= 0:
                continue
            twinkle = 0.55 + 0.45 * math.sin(t * (1.5 + 3 * c) + i)
            at = QPointF(a * self.width(), b * b * self.height() * 0.86)
            size = 0.8 + 1.7 * c
            p.setBrush(alpha("#f3f1ff", lit * twinkle))
            p.drawEllipse(at, size, size)
            if c > 0.9:
                art.glow(p, at, 13, QColor("#b7bcff"), 0.55 * lit * twinkle)
        k = (t - 1.5) / 0.7  # one falling star
        if 0 < k < 1:
            head = QPointF(self.width() * (0.72 - 0.3 * k), self.height() * (0.12 + 0.2 * k))
            tail = head + QPointF(self.width() * 0.11, -self.height() * 0.073)
            streak = QLinearGradient(head, tail)
            streak.setColorAt(0, alpha("#ffffff", 0.95 * math.sin(math.pi * k)))
            streak.setColorAt(1, alpha("#ffffff", 0))
            p.setPen(QPen(streak, 2.6, cap=Qt.PenCapStyle.RoundCap))
            p.drawLine(head, tail)
        rise = ease_out((t - 0.4) / 1.3)
        moon, size = QPointF(self.width() * 0.8, self.height() * (0.42 - 0.2 * rise)), self.height() * 0.055
        if rise > 0:
            p.setOpacity(rise * held)
            art.glow(p, moon, size * 3.6, QColor("#cfd3ff"), 0.4)
            disc, bite = QPainterPath(), QPainterPath()
            disc.addEllipse(moon, size, size)
            bite.addEllipse(moon + QPointF(size * 0.48, -size * 0.2), size * 0.86, size * 0.86)
            p.fillPath(disc.subtracted(bite), QColor("#fdfaf0"))
            p.setOpacity(1.0)
        self._title(p, "BOA NOITE", (QColor("#b7bcff"), QColor("#7a83ff")), t, 1.0, 3.1)


class Daylight(ScreenShow):
    """"Modo normal": a soft light crosses the screen and everything is back."""

    LASTS, THROUGH = 0.95, True

    def paint_at(self, p: QPainter, t: float) -> None:
        k = smooth(t / self.LASTS)
        x, wide = -self.width() * 0.35 + self.width() * 1.7 * k, self.width() * 0.32
        colours = art.companions(self.accent)
        beam = QLinearGradient(x - wide, 0, x + wide, self.height() * 0.35)
        for stop, colour, strength in ((0, colours[0], 0), (0.35, colours[0], 0.2), (0.5, QColor("#ffffff"), 0.34), (0.65, colours[1], 0.2), (1, colours[1], 0)):
            beam.setColorAt(stop, alpha(colour, strength * math.sin(math.pi * k)))
        p.fillRect(self.rect(), beam)


class Countdown(ScreenShow):
    """Three, two, one, on the air. ``counted`` tells each number, ``finished`` that it went to the end."""

    LASTS = 3.9
    counted = pyqtSignal(int)
    cancelled = pyqtSignal()

    def __init__(self, accent: str = "#8b5cf6", size: Tuple[int, int] = (0, 0), word: str = "AO VIVO", parent=None):
        super().__init__(accent, size, parent)
        self.word = word

    def play(self) -> None:
        self._said = 4
        super().play()
        self.activateWindow()
        self.setFocus()

    def _tick(self) -> None:
        number = max(0, 3 - int(_time.monotonic() - self._began))
        if number < self._said and not self._over:
            self._said = number
            self.counted.emit(number)
        super()._tick()

    def skip(self) -> None:
        if self._over:
            return
        if _time.monotonic() - self._began >= 3.0:  # it is already on the air
            self.end()
            return
        self._over = True
        self._clock.stop()
        self.cancelled.emit()
        self.close()

    def paint_at(self, p: QPainter, t: float) -> None:
        red, hot = QColor("#ff2d46"), QColor("#ff8a5c")
        gone = smooth((t - 3.45) / 0.45)
        p.fillRect(self.rect(), QColor(10, 2, 6, int(205 * smooth(t / 0.25) * (1 - gone)) + 1))
        centre, unit = QPointF(self.width() / 2, self.height() * 0.46), min(self.width(), self.height())
        turn, beat = int(t), t - int(t)
        p.setOpacity(1 - gone)
        art.glow(p, centre, unit * (0.5 + 0.06 * (1 - ease_out(beat))), red, 0.36)
        write(p, QRectF(0, self.height() * 0.1, self.width(), 40), "DXS", tight(max(26.0, self.width() * 0.022)), alpha("#ffffff", 0.9), CENTRE)
        if turn < 3:
            radius = unit * 0.2
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(alpha("#ffffff", 0.13), unit * 0.012))
            p.drawEllipse(centre, radius, radius)
            p.setPen(QPen(red, unit * 0.012, cap=Qt.PenCapStyle.RoundCap))
            p.drawArc(QRectF(centre.x() - radius, centre.y() - radius, radius * 2, radius * 2), 90 * 16, -int(360 * 16 * (1 - beat)))
            ring = ease_out(beat / 0.8)
            p.setPen(QPen(alpha(hot, 0.5 * (1 - ring)), 3))
            p.drawEllipse(centre, radius * (1 + 0.9 * ring), radius * (1 + 0.9 * ring))
            pop = 1 + 1.1 * (1 - ease_out(beat / 0.25))
            p.save()
            p.translate(centre)
            p.scale(pop, pop)
            p.setOpacity(min(1.0, beat / 0.08) * (1 - smooth((beat - 0.82) / 0.18)))
            write(p, QRectF(-radius, -radius, radius * 2, radius * 2), str(3 - turn), tight(unit * 0.25), "#ffffff", CENTRE)
            p.restore()
            write(p, QRectF(0, centre.y() + radius * 1.55, self.width(), 30), "Clica pra cancelar", sans(22, Weight.DemiBold), alpha("#ffffff", 0.6), CENTRE)
        else:
            since = t - 3
            for i in range(26):  # light bursts out
                a, b, c, d = _SEEDS[i]
                angle, reach = a * math.tau, unit * (0.2 + 0.6 * ease_out(since / 0.7)) * (0.6 + 0.6 * b)
                way = QPointF(math.cos(angle), math.sin(angle))
                p.setPen(QPen(alpha(hot if i % 2 else "#ffffff", 0.8 * (1 - smooth(since / 0.8))), 2 + 2 * c, cap=Qt.PenCapStyle.RoundCap))
                p.drawLine(centre + way * reach, centre + way * (reach + unit * 0.06))
            pop = 1 + 0.7 * (1 - ease_out(since / 0.3))
            p.save()
            p.translate(centre)
            p.scale(pop, pop)
            write(p, QRectF(-self.width() / 2, -unit * 0.15, self.width(), unit * 0.3), self.word, tight(unit * 0.17), "#ffffff", CENTRE)
            p.restore()
        p.setOpacity(1.0)


ENTRANCES: Dict[str, Type[ScreenShow]] = {"jogo": NeonWave, "foco": DeepFocus, "dormir": NightFall, "normal": Daylight}
