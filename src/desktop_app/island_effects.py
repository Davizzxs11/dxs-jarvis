"""Short animations of the island: a goal, liquid volume, one theme taking over from another, the weather on the glass.

Everything is a function of the time since it began, so nothing here keeps
state and a finished effect costs nothing.
"""

from __future__ import annotations

import math
import random
from datetime import datetime
from typing import List, Optional, Sequence, Tuple

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF

from desktop_app import island_art as art
from desktop_app import island_themes as themes
from desktop_app.island_art import INK, Weight, alpha, ease_out, glow, sans, tight

THEME_SECONDS = 1.3
SONG_SECONDS = 0.9
GOAL_SIZE = (460, 150)
_RNG = random.Random(29)
_SEEDS = [tuple(_RNG.random() for _ in range(4)) for _ in range(60)]


def _smooth(k: float) -> float:
    k = max(0.0, min(1.0, k))
    return k * k * (3 - 2 * k)


# ── one theme taking over from another ──────────────────────────────────
def _way(theme: str) -> str:
    return {"gelo": "freeze", "lava": "melt", "neon": "flicker", "natal": "pile"}.get(theme, "bloom")


def front(theme: str, area: QRectF, k: float) -> QPainterPath:
    """The part of ``area`` that already wears ``theme``, ``k`` from 0 to 1."""
    path, way, k = QPainterPath(), _way(theme), max(0.0, min(1.0, k))
    if k >= 1:
        path.addRect(area.adjusted(-20, -20, 20, 20))
    elif way == "flicker":  # a tube that catches on the third try
        if 0.12 < k < 0.2 or 0.34 < k < 0.46 or k > 0.62:
            path.addRect(area.adjusted(-20, -20, 20, 20))
    elif way == "freeze":  # crystals close in from both ends
        reach, teeth = (area.width() / 2 + 18) * _smooth(k), 9
        for side in (-1, 1):
            start = area.left() - 20 if side > 0 else area.right() + 20
            points = [QPointF(start, area.top() - 20)]
            for i in range(teeth + 1):
                tooth = 16 * _SEEDS[i + (12 if side > 0 else 0)][0] * (1 if i % 2 else -0.4)
                edge = (area.left() if side > 0 else area.right()) + side * (reach + tooth * (0.4 + 0.6 * k))
                points.append(QPointF(edge, area.top() - 20 + (area.height() + 40) * i / teeth))
            points.append(QPointF(start, area.bottom() + 20))
            path.addPolygon(QPolygonF(points))
            path.closeSubpath()
        path.setFillRule(Qt.FillRule.WindingFill)
    elif way in ("melt", "pile"):
        falls = way == "melt"
        begin, height = (area.top() if falls else area.bottom()), area.height() + 34
        points = []
        for i in range(33):
            x = i / 32
            if falls:  # some drips run ahead of the others
                lead = 15 * max(0.0, math.sin(x * 21 + 1.3)) ** 3 + 9 * max(0.0, math.sin(x * 34 + 0.4)) ** 4
            else:
                lead = 5 * math.sin(x * 15) + 3 * math.sin(x * 31 + 2)
            y = begin + (1 if falls else -1) * (height * k - 17 + lead * math.sin(math.pi * min(1.0, k + 0.12)))
            points.append(QPointF(area.left() - 20 + (area.width() + 40) * x, y))
        path = art.smooth_line(points)
        far = area.top() - 20 if falls else area.bottom() + 20
        path.lineTo(area.right() + 20, far)
        path.lineTo(area.left() - 20, far)
        path.closeSubpath()
    else:
        radius = (math.hypot(area.width(), area.height()) / 2 + 8) * _smooth(k)
        path.addEllipse(area.center(), radius, radius)
    return path


def front_light(p: QPainter, theme: str, area: QRectF, k: float) -> None:
    """The line where the two themes meet, and what flies off it."""
    if not 0 < k < 1:
        return
    way, fade = _way(theme), math.sin(math.pi * k)
    colours = themes.palette(theme) or [QColor("#ffffff")]
    if way == "flicker":
        if not front(theme, area, k).isEmpty() and k < 0.75:
            p.fillRect(area, alpha(colours[0].lighter(150), 0.22))
        return
    p.setBrush(Qt.BrushStyle.NoBrush)
    width = {"melt": 5.0, "freeze": 2.2, "pile": 3.5}.get(way, 3.0)
    line = {"melt": QColor("#ffd27a"), "pile": QColor("#ffffff")}.get(way, colours[-1].lighter(140))
    p.setPen(QPen(alpha(line, 0.85 * fade), width))
    p.drawPath(front(theme, area, k))
    p.setPen(Qt.PenStyle.NoPen)
    for i, (a, b, c, d) in enumerate(_SEEDS[:26]):
        along = _smooth(k) * area.width() / 2
        if way == "freeze":
            x = area.left() + along - 8 * a if i % 2 else area.right() - along + 8 * a
            at = QPointF(x, area.top() + b * area.height())
        elif way in ("melt", "pile"):
            edge = area.top() + area.height() * k if way == "melt" else area.bottom() - area.height() * k
            at = QPointF(area.left() + a * area.width(), edge + (12 if way == "melt" else -16) * c * fade)
        else:
            angle = a * math.tau
            at = area.center() + QPointF(math.cos(angle), math.sin(angle)) * (along * (0.85 + 0.35 * c))
        size = 0.8 + 1.7 * d
        p.setBrush(alpha(colours[i % len(colours)].lighter(150), fade * (0.4 + 0.6 * b)))
        p.drawEllipse(at, size, size)


# ── a new song ──────────────────────────────────────────────────────────
def turn(k: float) -> Tuple[float, bool]:
    """A disc being flipped: how wide it looks and whether the new side is up."""
    angle = math.pi * _smooth(k)
    return max(0.03, abs(math.cos(angle))), angle >= math.pi / 2


def spill(p: QPainter, rect: QRectF, source: float, k: float, colours: Sequence[QColor]) -> None:
    """The colour of the new cover runs through the glass, from ``source`` (an x)."""
    if not 0 < k < 1:
        return
    reach, fade = (rect.width() + 60) * ease_out(k), (1 - k) ** 1.3
    middle = QPointF(source, rect.center().y())
    for i, colour in enumerate(colours[:2]):
        glow(p, middle, reach * (1 - 0.28 * i), colour.lighter(115), 0.75 * fade)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(alpha(colours[0].lighter(165), 0.8 * fade), 2.5 * (1 - k) + 0.5))
    p.drawEllipse(middle, reach * 0.8, reach * 0.8)


# ── liquid volume ───────────────────────────────────────────────────────
def liquid(p: QPainter, rect: QRectF, level: float, speed: float, t: float, colours: Sequence[QColor], muted: bool) -> None:
    """A tank seen from the side: ``level`` fills it, ``speed`` (levels a second) makes it slosh."""
    first, second = (QColor("#8f8aa3"), QColor("#5d586e")) if muted else (colours[0], colours[1 % len(colours)])
    level, slosh = max(0.0, min(1.04, level)), min(9.0, abs(speed) * 5.5)
    edge = rect.left() + rect.width() * level
    for depth, (shift, strength) in enumerate(((7.0, 0.4), (0.0, 0.92))):
        points = []
        for i in range(9):
            y = rect.top() - 4 + (rect.height() + 8) * i / 8
            lean = (0.5 - i / 8) * max(-12.0, min(12.0, speed * 14))
            points.append(QPointF(edge + shift + lean + (1.5 + slosh) * math.sin(t * (6.2 - depth) + i * 0.85 + depth * 2), y))
        shape = art.smooth_line(points)
        shape.lineTo(rect.left() - 4, rect.bottom() + 4)
        shape.lineTo(rect.left() - 4, rect.top() - 4)
        shape.closeSubpath()
        water = QLinearGradient(rect.topLeft(), QPointF(max(edge, rect.left() + 40), rect.bottom()))
        water.setColorAt(0, alpha(second, strength * 0.75))
        water.setColorAt(1, alpha(first.lighter(108), strength))
        p.fillPath(shape, water)
    p.setPen(Qt.PenStyle.NoPen)
    for a, b, c, d in _SEEDS[:int(6 + 14 * level)]:  # bubbles
        x = rect.left() + a * max(0.0, edge - rect.left() - 10)
        rise = (b + t * (0.25 + 0.5 * c)) % 1
        size = 0.8 + 1.5 * d
        p.setBrush(alpha("#ffffff", 0.38 * math.sin(rise * math.pi)))
        p.drawEllipse(QPointF(x + math.sin(t * 2 + a * 9) * 2, rect.bottom() - rise * rect.height()), size, size)


# ── the weather on the glass ────────────────────────────────────────────
def _minutes(clock: str) -> Optional[int]:
    try:
        hour, minute = map(int, clock.split(":"))
        return hour * 60 + minute
    except (ValueError, AttributeError):
        return None


def daylight(now: datetime, sunrise: str, sunset: str) -> Tuple[float, float]:
    """(where the sun is, 0 rising to 1 setting; how golden the light is, 0 to 1). Outside 0..1 it is night."""
    first, last = _minutes(sunrise), _minutes(sunset)
    if first is None or last is None or last <= first:
        return -1.0, 0.0
    minute = now.hour * 60 + now.minute + now.second / 60
    golden = max(0.0, 1 - min(abs(minute - first), abs(minute - last)) / 45)
    return (minute - first) / (last - first), golden


def weather(p: QPainter, rect: QRectF, data: Optional[dict], theme: str, now: datetime, t: float, strength: float) -> None:
    """Beads of rain, a flash now and then, and the sun where it really is in the sky."""
    if not data or strength <= 0.02:
        return
    scene = str(data.get("scene") or "clear")
    where, golden = daylight(now, str(data.get("sunrise") or ""), str(data.get("sunset") or ""))
    if scene in ("clear", "cloudy") and 0 <= where <= 1 and theme != "sol":
        x = rect.left() + rect.width() * (0.06 + 0.88 * where)
        y = rect.bottom() + 6 - (rect.height() + 2) * math.sin(math.pi * where)
        warm = art.blend(QColor("#ffe9a8"), QColor("#ff6a2b"), golden)
        dim = 0.55 if scene == "cloudy" else 1.0
        glow(p, QPointF(x, y), 30 + 26 * golden, warm, strength * dim * (0.3 + 0.35 * golden))
        if golden > 0.02:  # the horizon burns
            haze = QLinearGradient(rect.bottomLeft(), rect.topLeft())
            haze.setColorAt(0, alpha(warm, 0.38 * golden * strength * dim))
            haze.setColorAt(1, alpha(QColor("#c2408f"), 0.1 * golden * strength * dim))
            p.fillRect(rect, haze)
    if scene in ("rain", "storm") and theme not in ("chuva", "tempestade"):
        _beads(p, rect, t, strength)
    if scene == "storm" and theme != "tempestade":
        since = t % 23.0  # now and then, so it never becomes a nuisance
        flash = max(0.0, 1 - since * 5) + max(0.0, 1 - abs(since - 0.26) * 9) * 0.7
        if flash > 0.01:
            p.fillRect(rect, alpha("#dcd8ff", 0.3 * flash * strength))


def _beads(p: QPainter, rect: QRectF, t: float, strength: float) -> None:
    """Drops hold on to the glass, get heavy and run down."""
    p.setPen(Qt.PenStyle.NoPen)
    for a, b, c, d in _SEEDS[:max(7, min(26, int(rect.width() / 24)))]:
        life = (t * (0.05 + 0.07 * c) + a) % 1
        x = rect.left() + 8 + ((a * 7 + int(t * (0.05 + 0.07 * c) + a) * 0.37) % 1) * (rect.width() - 16)
        run = _smooth((life - 0.7) / 0.3)
        y = rect.top() + rect.height() * (0.12 + 0.5 * b + 0.7 * run)
        size = (1.3 + 1.3 * d) * min(1.0, life * 4)
        if run > 0:
            p.setBrush(alpha("#d6ebff", 0.16 * strength * (1 - run)))
            p.drawRoundedRect(QRectF(x - size * 0.45, y - 14 * run, size * 0.9, 14 * run), size * 0.45, size * 0.45)
        p.setBrush(alpha("#d6ebff", 0.5 * strength))
        p.drawEllipse(QPointF(x, y), size, size * (1.15 + 0.5 * run))
        p.setBrush(alpha("#ffffff", 0.75 * strength))
        p.drawEllipse(QPointF(x - size * 0.3, y - size * 0.4), size * 0.3, size * 0.3)


# ── a goal ──────────────────────────────────────────────────────────────
def ball(p: QPainter, at: QPointF, radius: float, spin: float) -> None:
    p.setPen(QPen(QColor("#16211b"), max(0.8, radius / 9)))
    p.setBrush(QColor("#ffffff"))
    p.drawEllipse(at, radius, radius)
    p.save()
    clip = QPainterPath()
    clip.addEllipse(at, radius, radius)
    p.setClipPath(clip, Qt.ClipOperation.IntersectClip)
    p.setBrush(QColor("#16211b"))
    p.setPen(Qt.PenStyle.NoPen)
    for ring, count, size in ((0.0, 1, 0.36), (0.86, 5, 0.3)):
        for i in range(count):
            angle = spin + i * math.tau / count
            middle = at + QPointF(math.cos(angle), math.sin(angle)) * radius * ring
            p.drawPolygon(QPolygonF([middle + QPointF(math.cos(angle + j * math.tau / 5), math.sin(angle + j * math.tau / 5)) * radius * size for j in range(5)]))
    p.restore()


def _net(p: QPainter, goal: QRectF, hit: QPointF, push: float) -> None:
    """Posts and a net pushed out where the ball went in."""
    def at(u: float, v: float) -> QPointF:
        point = QPointF(goal.left() + goal.width() * u, goal.top() + goal.height() * v)
        far = math.hypot(point.x() - hit.x(), point.y() - hit.y())
        edge = min(1.0, 5 * min(v, 1 - v) + 0.15) * min(1.0, 4 * u)
        return point + QPointF(push * math.exp(-(far / 26) ** 2) * edge, 0)

    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(alpha("#ffffff", 0.42), 0.9))
    for i in range(8):
        for path in (art.smooth_line([at(i / 7, j / 8) for j in range(9)]), art.smooth_line([at(j / 8, i / 7) for j in range(9)])):
            p.drawPath(path)
    p.setPen(QPen(QColor("#ffffff"), 3.4, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
    p.drawPolyline(QPolygonF([goal.bottomLeft(), goal.topLeft(), goal.topRight()]))


class GoalStage:
    """The ball crosses the island, bulges the net, and the scoreboard flips. ``paint(p, rect, age)``."""

    FLIGHT, SHOUT, BOARD = 0.75, 0.85, 2.3

    def __init__(self, home: str, away: str, before: Tuple[int, int], score: Tuple[int, int], shout: str = "GOOOL!"):
        self.home, self.away, self.before, self.score, self.shout = home, away, before, score, shout

    def __call__(self, p: QPainter, rect: QRectF, age: float) -> None:
        grass = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        grass.setColorAt(0, QColor("#073d22"))
        grass.setColorAt(1, QColor("#0f7a41"))
        p.fillRect(rect, grass)
        for i in range(0, 9, 2):
            p.fillRect(QRectF(rect.left() + i * rect.width() / 9, rect.top(), rect.width() / 9, rect.height()), alpha("#ffffff", 0.035))
        glow(p, QPointF(rect.right() - 60, rect.top()), 170, QColor("#d8ffe6"), 0.28)
        goal, k = QRectF(rect.right() - 104, rect.top() + 26, 74, rect.height() - 44), age / self.FLIGHT
        hit = QPointF(goal.left() + goal.width() * 0.62, goal.top() + goal.height() * 0.38)
        after = age - self.FLIGHT
        push = 24 * math.exp(-after * 2.6) * math.cos(after * 9) if after > 0 else 0.0
        _net(p, goal, hit, push)
        if k < 1:
            for i in range(7, -1, -1):  # the ball and what it leaves behind
                q = k - i * 0.028
                if q < 0:
                    continue
                at = QPointF(rect.left() - 16 + (hit.x() - rect.left() + 16) * q, hit.y() + 46 * (1 - q) - 84 * q * (1 - q))
                if i:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(alpha("#ffffff", 0.2 * (1 - i / 8)))
                    p.drawEllipse(at, 10 - i * 0.7, 10 - i * 0.7)
                else:
                    ball(p, at, 11, age * 16)
        else:
            fall = min(1.0, after / 0.5)
            bounce = abs(math.cos(min(1.0, after / 1.1) * math.pi * 1.5)) * 14 * max(0.0, 1 - after / 1.1) if after > 0.5 else 0
            ball(p, QPointF(hit.x() + push * 0.7, hit.y() + (goal.bottom() - 11 - hit.y()) * fall * fall - bounce), 11, 12 + after * 3 * max(0.0, 1 - after))
            themes.party(p, rect, age, ("#ffd21f", "#ffffff", "#25d0ff", "#ff3d9a", "#6be36b"))
        self._words(p, QRectF(rect.left() + 18, rect.top(), goal.left() - rect.left() - 34, rect.height()), age)

    def _words(self, p: QPainter, area: QRectF, age: float) -> None:
        said, board = age - self.SHOUT, _smooth((age - self.BOARD) / 0.4)
        if said <= 0:
            return
        size = 76 - 50 * board
        slam = 1 + 1.3 * (1 - ease_out(said / 0.28))
        shake = 3 * math.exp(-said * 4) * math.sin(said * 60)
        p.save()
        p.translate(area.center().x() + shake, area.top() + 78 - 44 * board)
        p.scale(slam, slam)
        p.setOpacity(p.opacity() * min(1.0, said / 0.1))
        while size > 18 and art.text_width(self.shout, tight(size)) > area.width():
            size -= 2
        p.setFont(tight(size))
        box = QRectF(-area.width(), -40, area.width() * 2, 80)
        p.setPen(alpha("#02170c", 0.6))
        p.drawText(box.translated(0, 3), Qt.AlignmentFlag.AlignCenter, self.shout)
        p.setPen(QColor("#ffffff"))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, self.shout)
        p.restore()
        if board > 0:
            p.save()
            p.setOpacity(p.opacity() * board)
            self._board(p, area, age - self.BOARD)
            p.restore()

    def _board(self, p: QPainter, area: QRectF, age: float) -> None:
        y, middle = area.top() + 92, area.center().x()
        for side, name, old, new in ((-1, self.home, self.before[0], self.score[0]), (1, self.away, self.before[1], self.score[1])):
            tile = QRectF(middle + side * 28 - 17, y - 21, 34, 42)
            k = (age - 0.35) / 0.55 if old != new else 1.0
            fold = abs(math.cos(math.pi * _smooth(k))) if 0 < k < 1 else 1.0
            p.save()
            p.translate(tile.center())
            p.scale(1, max(0.04, fold))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#ffd21f") if old != new and k > 0.5 else QColor("#f5f3ff"))
            p.drawRoundedRect(QRectF(-17, -21, 34, 42), 9, 9)
            p.setPen(QColor("#0b2416"))
            p.setFont(tight(28))
            p.drawText(QRectF(-17, -21, 34, 42), Qt.AlignmentFlag.AlignCenter, str(new if k > 0.5 else old))
            p.restore()
            p.setFont(sans(14, Weight.Bold))
            p.setPen(QColor(INK))
            room = area.width() / 2 - 56
            shown = name
            while len(shown) > 3 and art.text_width(shown + ("…" if shown != name else ""), sans(14, Weight.Bold)) > room:
                shown = shown[:-1].rstrip()
            shown += "…" if shown != name else ""
            box = QRectF(area.left(), y - 12, room, 24) if side < 0 else QRectF(area.right() - room, y - 12, room, 24)
            p.drawText(box, (Qt.AlignmentFlag.AlignRight if side < 0 else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter, shown)
        p.setFont(sans(14, Weight.Bold))
        p.setPen(alpha(INK, 0.7))
        p.drawText(QRectF(middle - 11, y - 12, 22, 24), Qt.AlignmentFlag.AlignCenter, "x")


# ── a trophy ────────────────────────────────────────────────────────────
def trophy(p: QPainter, centre: QPointF, size: float, age: float, t: float) -> None:
    """A gold cup that arrives spinning, with rays behind it and glints on it."""
    p.save()
    p.translate(centre)
    p.setPen(Qt.PenStyle.NoPen)
    shown = ease_out(age / 0.5)
    for i in range(10):
        ray = QPainterPath(QPointF(0, 0))
        angle = i * math.tau / 10 + t * 0.35
        reach = size * (1.05 + 0.12 * math.sin(t * 2 + i)) * shown
        ray.lineTo(math.cos(angle - 0.12) * reach, math.sin(angle - 0.12) * reach)
        ray.lineTo(math.cos(angle + 0.12) * reach, math.sin(angle + 0.12) * reach)
        ray.closeSubpath()
        p.fillPath(ray, alpha("#ffd166", 0.13))
    glow(p, QPointF(0, 0), size, QColor("#ffb224"), 0.5)
    angle = 15 * math.exp(-age * 1.5) + 0.4 * math.sin(t * 1.1)
    turned = math.cos(angle)
    p.scale(size / 40 * (0.5 + 0.5 * shown) * (turned if abs(turned) > 0.05 else 0.05), size / 40 * (0.5 + 0.5 * shown))
    gold = QLinearGradient(-13, 0, 13, 0)
    for stop, colour in ((0, "#a86a00"), (0.3, "#ffcf4a"), (0.5 + 0.18 * math.sin(t * 1.7), "#fff6cf"), (0.78, "#f0a21a"), (1, "#8f5600")):
        gold.setColorAt(max(0.0, min(1.0, stop)), QColor(colour))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("#d98e12"), 2.6))
    p.drawEllipse(QPointF(-11.5, -9.5), 5.0, 5.6)
    p.drawEllipse(QPointF(11.5, -9.5), 5.0, 5.6)
    cup = QPainterPath(QPointF(-12, -18))
    cup.lineTo(12, -18)
    cup.cubicTo(QPointF(12, -3), QPointF(7, 2), QPointF(2.6, 4))
    cup.lineTo(3.2, 11)
    cup.lineTo(9, 13)
    cup.lineTo(9, 18)
    cup.lineTo(-9, 18)
    cup.lineTo(-9, 13)
    cup.lineTo(-3.2, 11)
    cup.lineTo(-2.6, 4)
    cup.cubicTo(QPointF(-7, 2), QPointF(-12, -3), QPointF(-12, -18))
    p.setPen(Qt.PenStyle.NoPen)
    p.fillPath(cup, gold)
    star = QPolygonF([QPointF(math.sin(j * math.pi / 5) * (5.6 if j % 2 == 0 else 2.4), -9 - math.cos(j * math.pi / 5) * (5.6 if j % 2 == 0 else 2.4)) for j in range(10)])
    p.setBrush(alpha("#fffbe6", 0.95))
    p.drawPolygon(star)
    p.restore()
    for i, (a, b, c, d) in enumerate(_SEEDS[:4]):
        shine = max(0.0, math.sin(t * (1.6 + c) + a * 20)) ** 10
        if shine > 0.05:
            at = centre + QPointF((a - 0.5) * size, (b - 0.6) * size)
            p.setPen(QPen(alpha("#ffffff", shine), 1.4, cap=Qt.PenCapStyle.RoundCap))
            for dx, dy in ((5, 0), (0, 5)):
                p.drawLine(at - QPointF(dx, dy) * shine, at + QPointF(dx, dy) * shine)


def sweep(p: QPainter, rect: QRectF, k: float, colour: str = "#ffe9a8") -> None:
    """A blade of light crossing the glass once."""
    if not 0 < k < 1:
        return
    x = rect.left() - 120 + (rect.width() + 240) * _smooth(k)
    blade = QLinearGradient(x - 60, 0, x + 60, 22)
    for stop, strength in ((0, 0), (0.5, 0.45), (1, 0)):
        blade.setColorAt(stop, alpha(colour, strength))
    p.fillRect(rect, blade)
