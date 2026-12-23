"""Clothes for the island: neon, ice, lava and Christmas.

A theme gives the island its colours and glass and paints two layers: one
inside the glass (``inside``: snow, embers, glints) and one on its edge
(``edge``: neon tube, fairy lights, settled snow). Everything is computed from
the clock, so a theme keeps no state and costs little.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import List, Tuple

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QConicalGradient, QPainter, QPainterPath, QPen

from desktop_app.island_art import alpha, glow

_RNG = random.Random(11)
_SEEDS = [tuple(_RNG.random() for _ in range(4)) for _ in range(90)]


@dataclass(frozen=True)
class Look:
    colours: Tuple[str, ...] = ()                      # () follows the chosen accent
    glass: Tuple[str, str] = ("#0f0b1a", "#07050d")


LOOKS = {
    "padrao": Look(),
    "neon": Look(("#ff2bd6", "#00e5ff", "#7a5cff"), ("#12061f", "#06030f")),
    "gelo": Look(("#6fd3ff", "#b9ecff", "#4d8dff"), ("#0b2136", "#060f1c")),
    "lava": Look(("#ff5a1f", "#ffb224", "#e0262f"), ("#220a06", "#0c0403")),
    "natal": Look(("#ff4d5e", "#2fd07a", "#ffd166"), ("#101a2c", "#080d18")),
}
BULBS = ("#ff4d5e", "#ffd166", "#2fd07a", "#4aa8ff", "#ff8ad4")


def palette(theme: str) -> List[QColor]:
    return [QColor(c) for c in LOOKS[theme].colours]


def _amount(rect: QRectF, per: float, least: int, most: int) -> int:
    return max(least, min(most, int(rect.width() * rect.height() / per)))


# ── inside the glass ────────────────────────────────────────────────────
def _snow(p: QPainter, rect: QRectF, t: float, strength: float) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    for a, b, c, d in _SEEDS[:_amount(rect, 520, 16, 80)]:
        speed = 9 + 15 * c
        y = rect.top() - 4 + (b * (rect.height() + 8) + t * speed) % (rect.height() + 8)
        x = rect.left() + (a * rect.width() + math.sin(t * (0.5 + d) + a * 9) * 7) % rect.width()
        p.setBrush(alpha("#ffffff", strength * (0.35 + 0.5 * c)))
        size = 0.8 + 1.3 * c
        p.drawEllipse(QPointF(x, y), size, size)


def _embers(p: QPainter, rect: QRectF, t: float, strength: float) -> None:
    for i, (a, b, c, d) in enumerate(_SEEDS[:5]):  # slow bubbles of molten rock on the floor
        x = rect.left() + rect.width() * (0.1 + 0.2 * i + 0.07 * math.sin(t * (0.3 + 0.2 * c) + a * 6))
        lift = 0.5 + 0.5 * math.sin(t * (0.5 + 0.4 * d) + b * 6)
        radius = min(rect.width() * 0.2, 16 + rect.height() * 0.3)
        glow(p, QPointF(x, rect.bottom() + radius * (0.35 - 0.4 * lift)), radius, QColor("#ff6a1f" if i % 2 else "#ffae2b"), strength * 0.75)
    p.setPen(Qt.PenStyle.NoPen)
    for a, b, c, d in _SEEDS[5:5 + _amount(rect, 900, 10, 45)]:
        life = (b + t * (0.12 + 0.22 * c)) % 1
        x = rect.left() + a * rect.width() + math.sin(t * (1 + d) + a * 9) * 6
        y = rect.bottom() - life * (rect.height() + 6)
        p.setBrush(alpha("#ffd27a" if c > 0.5 else "#ff7a2b", strength * math.sin(life * math.pi) * (0.6 + 0.4 * math.sin(t * 9 + a * 20))))
        size = 0.7 + 1.0 * d
        p.drawEllipse(QPointF(x, y), size, size)


def _crystal(p: QPainter, centre: QPointF, size: float, angle: float, colour: QColor) -> None:
    path = QPainterPath()
    for arm in range(6):
        a = angle + arm * math.pi / 3
        dx, dy = math.cos(a), math.sin(a)
        path.moveTo(centre)
        path.lineTo(centre.x() + dx * size, centre.y() + dy * size)
        for along, reach in ((0.45, 0.32), (0.7, 0.22)):
            base = QPointF(centre.x() + dx * size * along, centre.y() + dy * size * along)
            for side in (-1, 1):
                b = a + side * math.pi / 3
                path.moveTo(base)
                path.lineTo(base.x() + math.cos(b) * size * reach, base.y() + math.sin(b) * size * reach)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(colour, max(0.7, size / 16), cap=Qt.PenCapStyle.RoundCap))
    p.drawPath(path)


def _frost(p: QPainter, rect: QRectF, t: float, strength: float) -> None:
    big = rect.height() > 70
    for i, (a, b, c, d) in enumerate(_SEEDS[:9 if big else 5]):  # crystals grown on the rim
        size = (22 if big else 11) + (26 if big else 9) * c
        x = rect.left() + rect.width() * (i + 0.2 + 0.6 * a) / (9 if big else 5)
        y = rect.top() - size * 0.15 if i % 2 else rect.bottom() + size * 0.15
        _crystal(p, QPointF(x, y), size, a * 3 + t * 0.05 * (1 if i % 2 else -1), alpha("#d9f6ff", strength * (0.2 + 0.18 * d)))
    p.setPen(Qt.PenStyle.NoPen)
    for a, b, c, d in _SEEDS[20:20 + _amount(rect, 1600, 7, 26)]:  # glints
        shine = max(0.0, math.sin(t * (0.7 + c) + a * 30)) ** 8
        if shine > 0.02:
            at = QPointF(rect.left() + a * rect.width(), rect.top() + b * rect.height())
            glow(p, at, 6, QColor("#ffffff"), strength * shine * 0.8)
            p.setPen(QPen(alpha("#ffffff", strength * shine), 0.8))
            reach = 2 + 3 * d
            p.drawLine(QPointF(at.x() - reach, at.y()), QPointF(at.x() + reach, at.y()))
            p.drawLine(QPointF(at.x(), at.y() - reach), QPointF(at.x(), at.y() + reach))
            p.setPen(Qt.PenStyle.NoPen)


def _beams(p: QPainter, rect: QRectF, t: float, strength: float) -> None:
    for i, colour in enumerate(("#ff2bd6", "#00e5ff")):  # two sheets of light crossing
        x = rect.left() + rect.width() * ((t * (0.07 + 0.03 * i) * (1 if i else -1) + 0.5 * i) % 1.4 - 0.2)
        beam = QPainterPath()
        beam.addPolygon(_slab(x, rect, 34))
        p.fillPath(beam, alpha(colour, 0.1 * strength))
    p.setPen(QPen(alpha("#ffffff", 0.035 * strength), 1))
    y = rect.top() + 3
    while y < rect.bottom():
        p.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
        y += 4


def _slab(x: float, rect: QRectF, width: float):
    from PyQt6.QtGui import QPolygonF

    lean = rect.height() * 0.45
    return QPolygonF([QPointF(x + lean, rect.top()), QPointF(x + lean + width, rect.top()), QPointF(x + width - lean, rect.bottom()),
                      QPointF(x - lean, rect.bottom())])


_INSIDE = {"natal": _snow, "lava": _embers, "gelo": _frost, "neon": _beams}


def inside(p: QPainter, theme: str, rect: QRectF, t: float, strength: float = 1.0) -> None:
    """Paint under the content. The caller clips to the glass."""
    painter = _INSIDE.get(theme)
    if painter is not None:
        painter(p, rect, t, strength)


# ── on the edge ─────────────────────────────────────────────────────────
def _tube(p: QPainter, shape: QPainterPath, rect: QRectF, t: float) -> None:
    flicker = 0.55 if math.sin(t * 1.7) > 0.985 and math.sin(t * 60) > 0 else 1.0
    g = QConicalGradient(rect.center(), (t * 40) % 360)
    for stop, colour in ((0, "#ff2bd6"), (0.3, "#7a5cff"), (0.55, "#00e5ff"), (0.8, "#7a5cff"), (1, "#ff2bd6")):
        g.setColorAt(stop, QColor(colour))
    base = p.opacity()
    p.setBrush(Qt.BrushStyle.NoBrush)
    for width, k in ((9.0, 0.12), (4.5, 0.28), (1.7, 1.0)):
        p.setOpacity(base * k * flicker)
        p.setPen(QPen(QBrush(g), width))
        p.drawPath(shape)
    p.setOpacity(base)


def _settled_snow(p: QPainter, rect: QRectF, radius: float) -> None:
    left, right, top = rect.left() + radius * 0.8, rect.right() - radius * 0.8, rect.top()
    if right - left < 14:
        return
    count = max(3, int((right - left) / 17))
    step = (right - left) / count
    snow = QPainterPath(QPointF(left - 4, top + 1.6))
    snow.quadTo(QPointF(left - 2, top - 0.5), QPointF(left, top))
    for i in range(count):  # soft heaps of different heights
        a, _, c, _ = _SEEDS[i % len(_SEEDS)]
        high = (3.0 + 2.6 * a) * min(1.0, (i + 0.7) / 1.6, (count - i - 0.3) / 1.6)
        snow.quadTo(QPointF(left + step * (i + 0.5), top - 2 * high + 1.2), QPointF(left + step * (i + 1), top + 0.6 + 0.9 * c))
    snow.quadTo(QPointF(right + 2, top - 0.5), QPointF(right + 4, top + 1.6))
    snow.quadTo(QPointF(right + 2, top + 3), QPointF(right, top + 2.6))
    for i in range(count, 0, -1):
        _, b, _, d = _SEEDS[(i * 3) % len(_SEEDS)]
        snow.quadTo(QPointF(left + step * (i - 0.5), top + 3.6 + 3.4 * b), QPointF(left + step * (i - 1), top + 2.6 + d))
    snow.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#f4f9ff"))
    p.drawPath(snow)


def _fairy_lights(p: QPainter, rect: QRectF, radius: float, t: float) -> None:
    left, right, y = rect.left() + radius * 0.7, rect.right() - radius * 0.7, rect.bottom() - 0.5
    count = int((right - left) / 26)
    if count < 2:
        return
    step = (right - left) / count
    wire = QPainterPath(QPointF(left, y))
    for i in range(count):
        wire.quadTo(QPointF(left + step * (i + 0.5), y + 5), QPointF(left + step * (i + 1), y))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("#1d5b3a"), 1.3))
    p.drawPath(wire)
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(count):
        colour = QColor(BULBS[i % len(BULBS)])
        lit = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(t * 2.6 + i * 2.1))
        at = QPointF(left + step * (i + 0.5), y + 4.6)
        glow(p, at, 9, colour, 0.75 * lit)
        p.setBrush(colour.lighter(100 + int(45 * lit)) if lit > 0.6 else colour.darker(135))
        p.drawEllipse(at, 2.0, 2.7)


def edge(p: QPainter, theme: str, shape: QPainterPath, rect: QRectF, radius: float, t: float) -> None:
    if theme == "neon":
        _tube(p, shape, rect, t)
    elif theme == "natal":
        _fairy_lights(p, rect, radius, t)
        _settled_snow(p, rect, radius)
    elif theme == "gelo":
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(alpha("#c9f3ff", 0.55 + 0.15 * math.sin(t * 1.3)), 1.3))
        p.drawPath(shape)
    elif theme == "lava":
        g = QConicalGradient(rect.center(), (-t * 25) % 360)
        for stop, colour in ((0, "#ffb224"), (0.35, "#ff3d1f"), (0.7, "#5a120a"), (1, "#ffb224")):
            g.setColorAt(stop, QColor(colour))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QBrush(g), 1.6))
        p.drawPath(shape)
