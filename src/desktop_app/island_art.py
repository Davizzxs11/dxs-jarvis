"""Drawing kit of the DXS island: type, shapes, light and little scenes.

Everything is painted with QPainter so the island stays cheap while games
run: no web engine, no image files. Functions take the time in seconds and
draw one frame; ``notch.py`` decides what to draw and where.
"""

from __future__ import annotations

import math
import random
from functools import lru_cache
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush, QColor, QConicalGradient, QFont, QFontDatabase, QFontMetricsF, QImage, QLinearGradient, QPainter,
    QPainterPath, QPen, QPixmap, QPolygonF, QRadialGradient,
)

from jarvis.debug import debug_log

FONT_DIR = Path(__file__).resolve().parent / "desktop_assets" / "fonts"
INK = "#f5f3ff"
AMBER = "#ffb224"
Weight = QFont.Weight
_loaded = False


# ── type ────────────────────────────────────────────────────────────────
def _load_fonts() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    for path in sorted(FONT_DIR.glob("*.ttf")):
        if QFontDatabase.addApplicationFont(str(path)) < 0:
            debug_log(f"island font not loaded: {path.name}", "desktop")


@lru_cache(maxsize=128)
def _font(family: str, px: float, weight: int) -> QFont:
    _load_fonts()
    font = QFont(family)
    font.setPixelSize(max(1, round(px)))
    font.setWeight(Weight(weight))
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return font


def sans(px: float, weight: Weight = Weight.Medium) -> QFont:
    return _font("DXS Sans", px, weight.value)


def tight(px: float, weight: Weight = Weight.ExtraBold) -> QFont:
    """Condensed numerals: clocks, temperatures."""
    return _font("DXS Tight", px, weight.value)


def text_width(text: str, font: QFont) -> float:
    return QFontMetricsF(font).horizontalAdvance(text)


def alpha(colour, value: float) -> QColor:
    """``colour`` with an opacity from 0 to 1."""
    out = QColor(colour)
    out.setAlphaF(max(0.0, min(1.0, value)))
    return out


def blend(a: QColor, b: QColor, k: float) -> QColor:
    k = max(0.0, min(1.0, k))
    return QColor(*(round(x + (y - x) * k) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])))


def shift_hue(colour: QColor, degrees: int, light: float = 1.0) -> QColor:
    h, s, v, _ = colour.getHsv()
    return QColor.fromHsv((max(h, 0) + degrees) % 360, s, min(255, int(v * light)))


def companions(colour: QColor) -> List[QColor]:
    """``colour`` and the two hues that move with it inside the glass."""
    return [colour, shift_hue(colour, 48, 1.05), shift_hue(colour, -52, 1.05)]


def ease_out(k: float) -> float:
    k = max(0.0, min(1.0, k))
    return 1 - (1 - k) ** 4


# ── shapes ──────────────────────────────────────────────────────────────
def squircle(rect: QRectF, radius: float) -> QPainterPath:
    """Rounded rectangle whose corners flow into the sides (no visible joint)."""
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    half = min(w, h) / 2
    radius = min(radius, half)
    reach = min(radius * 1.35, half)
    smooth = 0.0 if radius <= 0 else max(0.0, min(1.0, (reach / radius - 1) / 0.35))
    c = reach * (0.4477 + (0.27 - 0.4477) * smooth)  # a circle when it is a pill
    path = QPainterPath(QPointF(x + reach, y))
    path.lineTo(x + w - reach, y)
    path.cubicTo(x + w - c, y, x + w, y + c, x + w, y + reach)
    path.lineTo(x + w, y + h - reach)
    path.cubicTo(x + w, y + h - c, x + w - c, y + h, x + w - reach, y + h)
    path.lineTo(x + reach, y + h)
    path.cubicTo(x + c, y + h, x, y + h - c, x, y + h - reach)
    path.lineTo(x, y + reach)
    path.cubicTo(x, y + c, x + c, y, x + reach, y)
    path.closeSubpath()
    return path


def smooth_line(points: Sequence[QPointF]) -> QPainterPath:
    """A soft curve through the points, left to right."""
    path = QPainterPath(points[0])
    for a, b in zip(points, points[1:]):
        middle = (a.x() + b.x()) / 2
        path.cubicTo(middle, a.y(), middle, b.y(), b.x(), b.y())
    return path


def liquid_neck(left: QRectF, right: QRectF, reach: float = 6.5) -> Optional[QPainterPath]:
    """The bridge between two drops that are parting. None once it has snapped."""
    gap = right.left() - left.right()
    if gap >= reach or gap <= -min(right.height(), left.height()):
        return None
    k = 1 - max(0.0, gap) / reach
    r1, r2 = left.height() / 2, right.height() / 2
    y1, y2 = left.center().y(), right.center().y()
    open1, open2 = r1 * (0.35 + 0.5 * k), r2 * (0.35 + 0.5 * k)
    x1 = left.right() - r1 + math.sqrt(max(0.0, r1 * r1 - open1 * open1))
    x2 = right.left() + r2 - math.sqrt(max(0.0, r2 * r2 - open2 * open2))
    waist = min(r1, r2) * 0.85 * k ** 1.5
    mid, my = (x1 + x2) / 2, (y1 + y2) / 2
    path = QPainterPath(QPointF(x1, y1 - open1))
    path.quadTo(mid, my - waist * 0.7, x2, y2 - open2)
    path.lineTo(x2, y2 + open2)
    path.quadTo(mid, my + waist * 0.7, x1, y1 + open1)
    path.closeSubpath()
    return path


def _soften(a: np.ndarray, n: int) -> np.ndarray:
    """Three box blurs along both axes: very close to a gaussian."""
    size = 2 * n + 1
    for _ in range(3):
        for axis in (0, 1):
            pad = [(0, 0)] * a.ndim
            pad[axis] = (n + 1, n)
            total = np.cumsum(np.pad(a, pad, mode="edge"), axis=axis)
            a = ((total[size:] - total[:-size]) if axis == 0 else (total[:, size:] - total[:, :-size])) / size
    return a


SHADOW_PAD = 48


def soft_shadow(size: Tuple[int, int], path: QPainterPath, colour: QColor, blur: float) -> QPixmap:
    """``path`` blurred, computed small and scaled up. It has ``SHADOW_PAD`` around ``size``."""
    scale = 6
    w, h = ((v + 2 * SHADOW_PAD) // scale for v in size)
    small = QImage(w, h, QImage.Format.Format_Alpha8)
    small.fill(0)
    p = QPainter(small)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(1 / scale, 1 / scale)
    p.translate(SHADOW_PAD, SHADOW_PAD)
    p.fillPath(path, QColor(0, 0, 0, 255))
    p.end()
    stride = small.bytesPerLine()
    a = np.frombuffer(small.constBits().asarray(stride * h), np.uint8).reshape(h, stride)[:, :w].astype(np.float32)
    k = (_soften(a, max(1, round(blur / scale))) / 255 * colour.alphaF())[..., None]
    rgba = (k * np.array([colour.blue(), colour.green(), colour.red(), 255], np.float32)).clip(0, 255).astype(np.uint8)
    image = QImage(rgba.tobytes(), w, h, w * 4, QImage.Format.Format_ARGB32_Premultiplied)
    return QPixmap.fromImage(image.scaled(w * scale, h * scale, Qt.AspectRatioMode.IgnoreAspectRatio,
                                          Qt.TransformationMode.SmoothTransformation))


# ── light ───────────────────────────────────────────────────────────────
def glow(p: QPainter, centre: QPointF, radius: float, colour: QColor, strength: float) -> None:
    if radius <= 0 or strength <= 0:
        return
    g = QRadialGradient(centre, radius)
    for stop, k in ((0.0, 1.0), (0.35, 0.55), (0.7, 0.15), (1.0, 0.0)):
        g.setColorAt(stop, alpha(colour, strength * k))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawEllipse(centre, radius, radius)


def aurora(p: QPainter, rect: QRectF, colours: Sequence[QColor], t: float, strength: float) -> None:
    """Slow coloured light that lives inside the glass, near its floor."""
    if strength <= 0.01:
        return
    for i, colour in enumerate(colours):
        x = rect.left() + rect.width() * (0.5 + 0.46 * math.sin(t * (0.33 + 0.11 * i) + i * 2.2))
        y = rect.bottom() + rect.height() * (0.02 + 0.16 * math.sin(t * (0.41 + 0.07 * i) + i * 1.3))
        r = max(rect.width() * 0.34, rect.height() * 0.75)
        glow(p, QPointF(x, y), r, colour, strength * (0.8 + 0.2 * math.sin(t * 0.9 + i * 2)))


def glass_edge(p: QPainter, path: QPainterPath, rect: QRectF, strength: float = 1.0) -> None:
    """A hairline of light: bright on top, gone at the sides, faint below."""
    g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    g.setColorAt(0.0, alpha("#ffffff", 0.26 * strength))
    g.setColorAt(0.35, alpha("#ffffff", 0.05 * strength))
    g.setColorAt(1.0, alpha("#ffffff", 0.13 * strength))
    p.setPen(QPen(QBrush(g), 1.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)


def comet(p: QPainter, path: QPainterPath, centre: QPointF, colours: Sequence[QColor], t: float, strength: float) -> None:
    """A light running around the edge while Jarvis thinks."""
    if strength <= 0.01:
        return
    g = QConicalGradient(centre, (-t * 260) % 360)
    g.setColorAt(0.0, alpha("#ffffff", strength))
    g.setColorAt(0.06, alpha(colours[0].lighter(130), strength))
    g.setColorAt(0.22, alpha(colours[1 % len(colours)], 0.7 * strength))
    g.setColorAt(0.45, alpha(colours[2 % len(colours)], 0.0))
    g.setColorAt(0.96, alpha("#ffffff", 0.0))
    g.setColorAt(1.0, alpha("#ffffff", strength))
    p.setBrush(Qt.BrushStyle.NoBrush)
    for width, k in ((5.0, 0.3), (1.8, 1.0)):
        p.setOpacity(k)
        p.setPen(QPen(QBrush(g), width))
        p.drawPath(path)
    p.setOpacity(1.0)


# ── Jarvis himself ──────────────────────────────────────────────────────
@lru_cache(maxsize=4)
def _sphere(count: int) -> np.ndarray:
    i = np.arange(count) + 0.5
    y = 1 - 2 * i / count
    s = np.sqrt(1 - y * y)
    a = i * 2.39996323
    return np.stack([np.cos(a) * s, y, np.sin(a) * s], axis=1)


def orb(p: QPainter, centre: QPointF, radius: float, t: float, colours: Sequence[QColor], energy: float = 0.0,
        opacity: float = 1.0) -> None:
    """The Jarvis sphere: moving points over liquid light. ``energy`` stirs it."""
    base = p.opacity()
    p.setOpacity(base * opacity)
    glow(p, centre, radius * (1.7 + 0.3 * energy), colours[0], 0.32 + 0.3 * energy)
    ball = QPainterPath()
    ball.addEllipse(centre, radius * 0.96, radius * 0.96)
    p.save()
    p.setClipPath(ball, Qt.ClipOperation.IntersectClip)
    p.fillPath(ball, blend(QColor("#0b0716"), colours[0], 0.45))
    for i, colour in enumerate(colours):
        a = t * (0.9 + 0.35 * i) * (1 + energy) + i * 2.1
        spot = QPointF(centre.x() + math.cos(a) * radius * 0.5, centre.y() + math.sin(a * 1.13) * radius * 0.5)
        glow(p, spot, radius * 1.05, colour, 0.85)
    p.restore()
    count = 34 if radius < 16 else 190 if radius < 30 else 320
    q = _sphere(count)
    spin = t * (0.7 + 2.2 * energy)
    c, s = math.cos(spin), math.sin(spin)
    lift = 1 + (0.03 + 0.16 * energy) * np.sin(q[:, 0] * 3.1 + t * 2.3) * np.sin(q[:, 1] * 2.7 - t * 1.7)
    x = (q[:, 0] * c + q[:, 2] * s) * lift
    z = (q[:, 2] * c - q[:, 0] * s) * lift
    y = q[:, 1] * lift * 0.95 + z * 0.31
    z = z * 0.95 - q[:, 1] * 0.31
    shine = QRadialGradient(QPointF(centre.x() - radius * 0.35, centre.y() - radius * 0.45), radius * 0.75)
    shine.setColorAt(0, alpha("#ffffff", 0.42))
    shine.setColorAt(1, alpha("#ffffff", 0.0))
    p.fillPath(ball, shine)
    size = max(1.0, radius / 17)
    for low, high, k, grow in ((-2, -0.3, 0.22, 0.8), (-0.3, 0.35, 0.6, 1.0), (0.35, 2, 1.0, 1.25)):
        pick = (z >= low) & (z < high)
        points = QPolygonF([QPointF(centre.x() + a * radius, centre.y() + b * radius) for a, b in zip(x[pick], y[pick])])
        p.setPen(QPen(alpha("#ffffff", k), size * grow, cap=Qt.PenCapStyle.RoundCap))
        p.drawPoints(points)
    p.setOpacity(base)


def ribbons(p: QPainter, rect: QRectF, t: float, colours: Sequence[QColor], energy: float) -> None:
    """Voice as three ribbons of light that cross each other."""
    if energy <= 0.01:
        return
    p.save()
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
    xs = np.linspace(0, 1, 40)
    envelope = np.sin(np.pi * xs) ** 1.6
    mid = rect.center().y()
    for i in range(4):
        pulse = 0.5 + 0.5 * math.sin(t * (3.7 + i * 1.3) + i * 1.7)
        amp = rect.height() * 0.5 * energy * (0.35 + 0.65 * pulse) * (1 - 0.13 * i)
        wave = np.sin(xs * (7.5 + i * 2.6) + t * (5.2 + i * 1.1) * (1 if i % 2 else -1) + i) * envelope * amp
        path = QPainterPath(QPointF(rect.left(), mid))
        for k, v in zip(xs, wave):
            path.lineTo(rect.left() + k * rect.width(), mid - v)
        for k, v in zip(xs[::-1], wave[::-1]):
            path.lineTo(rect.left() + k * rect.width(), mid + v * 0.55)
        colour = colours[i % len(colours)]
        g = QLinearGradient(rect.topLeft(), rect.topRight())
        g.setColorAt(0.0, alpha(colour, 0.0))
        g.setColorAt(0.5, alpha(colour, 0.62))
        g.setColorAt(1.0, alpha(colour, 0.0))
        p.fillPath(path, g)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(alpha(blend(colour, QColor("#ffffff"), 0.55), 0.55), 1.1))
        p.drawPolyline(QPolygonF([QPointF(rect.left() + k * rect.width(), mid - v) for k, v in zip(xs, wave)]))
    p.restore()


# ── text that moves ─────────────────────────────────────────────────────
def rolling_text(p: QPainter, x: float, baseline: float, font: QFont, old: str, new: str, k: float, colour: QColor) -> float:
    """Digits that changed roll up into place. Returns the width drawn."""
    metrics = QFontMetricsF(font)
    cell = max(metrics.horizontalAdvance(d) for d in "0123456789")
    rise = metrics.capHeight() * 1.25
    base = p.opacity()
    p.setFont(font)
    p.setPen(colour)
    start = x
    for i, char in enumerate(new):
        before = old[i] if i < len(old) else char
        width = cell if char.isdigit() else metrics.horizontalAdvance(char) + font.pixelSize() * 0.06
        local = ease_out((k - i * 0.07) / 0.72)
        if before == char or local >= 1:
            p.drawText(QPointF(x + (width - metrics.horizontalAdvance(char)) / 2, baseline), char)
        else:
            p.setOpacity(base * (1 - local))
            p.drawText(QPointF(x + (width - metrics.horizontalAdvance(before)) / 2, baseline - rise * local), before)
            p.setOpacity(base * local)
            p.drawText(QPointF(x + (width - metrics.horizontalAdvance(char)) / 2, baseline + rise * (1 - local)), char)
            p.setOpacity(base)
        x += width
    return x - start


def clock_width(font: QFont, text: str = "00:00") -> float:
    metrics = QFontMetricsF(font)
    cell = max(metrics.horizontalAdvance(d) for d in "0123456789")
    return sum(cell if c.isdigit() else metrics.horizontalAdvance(c) + font.pixelSize() * 0.06 for c in text)


def shimmer_text(p: QPainter, rect: QRectF, font: QFont, text: str, t: float, colour: QColor) -> None:
    """Text with a light passing through it."""
    width = text_width(text, font)
    head = (t * 0.75) % 1.6 - 0.3
    g = QLinearGradient(rect.left(), 0, rect.left() + width, 0)
    dim = alpha("#ffffff", 0.45)
    for stop, c in ((head - 0.25, dim), (head, blend(colour, QColor("#ffffff"), 0.8)), (head + 0.25, dim)):
        g.setColorAt(max(0.0, min(1.0, stop)), c)
    p.setFont(font)
    p.setPen(QPen(QBrush(g), 1))
    p.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)


def marquee(p: QPainter, area: QRectF, font: QFont, text: str, t: float, colour) -> None:
    """One line; long ones pause, then glide, fading at both ends."""
    width = text_width(text, font)
    p.setFont(font)
    if width <= area.width():
        p.setPen(QColor(colour))
        p.drawText(area, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        return
    span = width + 40
    offset = max(0.0, (t * 28) % (span + 70) - 70)
    g = QLinearGradient(area.left(), 0, area.right(), 0)
    edge = 14 / max(area.width(), 28)
    g.setColorAt(0, alpha(colour, 0.0 if offset > 1 else 1.0))
    g.setColorAt(edge, QColor(colour))
    g.setColorAt(1 - edge, QColor(colour))
    g.setColorAt(1, alpha(colour, 0.0))
    p.save()
    p.setClipRect(area, Qt.ClipOperation.IntersectClip)
    p.setPen(QPen(QBrush(g), 1))
    for i in (0, 1):
        p.drawText(QRectF(area.left() - offset + i * span, area.top(), width + 4, area.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
    p.restore()


def lay_out(text: str, font: QFont, width: float, max_lines: int) -> List[List[Tuple[str, float, int]]]:
    """Lines of (word, x, position in the text), ending in '…' when it does not fit."""
    metrics = QFontMetricsF(font)
    space = metrics.horizontalAdvance(" ")
    lines: List[List[Tuple[str, float, int]]] = [[]]
    x, offset = 0.0, 0
    for word in text.split():
        advance = metrics.horizontalAdvance(word)
        if x and x + advance > width:
            if len(lines) == max_lines:
                last, at, start = lines[-1][-1]
                lines[-1][-1] = (last.rstrip(".,;:") + "…", at, start)
                return lines
            lines.append([])
            x = 0.0
        lines[-1].append((word, x, offset))
        x += advance + space
        offset += len(word) + 1
    return lines


# ── little scenes ───────────────────────────────────────────────────────
_SKY = {
    "clear": ("#1a63c9", "#5aa8f2"), "cloudy": ("#4a5f7f", "#8ea1bd"), "fog": ("#59626f", "#98a0ac"),
    "rain": ("#1b2b45", "#4a6a8e"), "storm": ("#151029", "#463c66"), "snow": ("#6d83a6", "#c4d4ea"),
}
_RNG = random.Random(5)
_SEEDS = [(_RNG.random(), _RNG.random(), _RNG.random()) for _ in range(60)]


def _cloud(p: QPainter, x: float, y: float, w: float, colour: str, strength: float) -> None:
    for dx, dy, r in ((0.18, 0.1, 0.32), (0.42, -0.02, 0.42), (0.68, 0.04, 0.38), (0.9, 0.12, 0.27)):
        glow(p, QPointF(x + dx * w, y + dy * w), r * w, QColor(colour), strength)


def sky(p: QPainter, rect: QRectF, scene: str, is_day: bool, t: float) -> None:
    """Living weather, clipped by the caller."""
    top, bottom = _SKY.get(scene, _SKY["clear"]) if is_day else ("#0b1033", "#3a2c6b")
    g = QLinearGradient(rect.topLeft(), rect.bottomRight())
    g.setColorAt(0, QColor(top))
    g.setColorAt(1, QColor(bottom))
    p.fillRect(rect, g)
    if not is_day:
        p.setPen(Qt.PenStyle.NoPen)
        for a, b, s in _SEEDS[:26]:
            p.setBrush(alpha("#ffffff", 0.25 + 0.7 * abs(math.sin(t * (0.5 + s) + a * 20))))
            p.drawEllipse(QPointF(rect.left() + a * rect.width(), rect.top() + b * rect.height() * 0.8), 0.5 + s * 0.6, 0.5 + s * 0.6)
    if scene in ("clear", "cloudy"):
        r = rect.height() * 0.2
        c = QPointF(rect.right() - rect.height() * 0.5, rect.top() + rect.height() * 0.42)
        if is_day:
            p.save()
            p.translate(c)
            p.rotate(t * 7)
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(10):
                p.rotate(36)
                reach = r * (2.5 + 0.35 * math.sin(t * 1.7 + i * 1.9))
                ray = QLinearGradient(r, 0, reach, 0)
                ray.setColorAt(0, QColor(255, 226, 150, 130))
                ray.setColorAt(1, QColor(255, 210, 110, 0))
                p.setBrush(ray)
                p.drawPolygon(QPolygonF([QPointF(r * 0.8, -r * 0.1), QPointF(reach, -r * 0.34), QPointF(reach, r * 0.34), QPointF(r * 0.8, r * 0.1)]))
            p.restore()
        glow(p, c, r * 2.5, QColor("#ffd277" if is_day else "#b9c4ff"), 0.75)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffe39a" if is_day else "#eef1ff"))
        p.drawEllipse(c, r, r)
        if not is_day:  # craters
            p.setBrush(QColor(196, 203, 236))
            p.drawEllipse(QPointF(c.x() - r * 0.3, c.y() - r * 0.2), r * 0.2, r * 0.2)
            p.drawEllipse(QPointF(c.x() + r * 0.3, c.y() + r * 0.3), r * 0.14, r * 0.14)
    if scene != "fog":
        tone, k = ("#ffffff", 0.5) if is_day and scene in ("clear", "snow") else ("#c6d2e6", 0.5) if is_day else ("#7f86c4", 0.4)
        if scene == "storm":
            tone, k = "#7c72a6", 0.55
        for i in range(2 if scene == "clear" else 4):
            a, b, s = _SEEDS[i + 30]
            w = rect.width() * (0.36 + s * 0.2)
            x = rect.left() + ((a + t * (0.012 + 0.01 * s)) % 1.5 - 0.35) * rect.width()
            _cloud(p, x, rect.top() + rect.height() * (0.1 + b * 0.5), w, tone, k)
    if scene in ("rain", "storm"):
        p.setPen(QPen(QColor(205, 228, 255, 120), 1.0))
        for a, b, s in _SEEDS:
            y = (b + t * (1.3 + s)) % 1.2 - 0.1
            x = rect.left() + ((a + 0.12 * y) % 1) * rect.width()
            length = rect.height() * (0.1 + 0.09 * s)
            p.drawLine(QPointF(x, rect.top() + y * rect.height()), QPointF(x - length * 0.2, rect.top() + y * rect.height() + length))
    if scene == "snow":
        p.setPen(Qt.PenStyle.NoPen)
        for a, b, s in _SEEDS[:36]:
            p.setBrush(alpha("#ffffff", 0.5 + 0.5 * s))
            p.drawEllipse(QPointF(rect.left() + ((a + 0.02 * math.sin(t + b * 9)) % 1) * rect.width(),
                                  rect.top() + ((b + t * (0.07 + 0.07 * s)) % 1.1) * rect.height()), 1 + s, 1 + s)
    if scene == "storm":
        flash = max(0.0, 1 - ((t * 0.9) % 5.3) * 7) * 0.6 + max(0.0, 1 - abs((t * 0.9) % 5.3 - 0.25) * 14) * 0.4
        if flash > 0:
            p.fillRect(rect, alpha("#e6dcff", flash * 0.7))
    if scene == "fog":
        for i in range(4):
            glow(p, QPointF(rect.left() + rect.width() * (0.5 + 0.4 * math.sin(t * 0.2 + i * 1.9)), rect.top() + rect.height() * (0.25 + 0.2 * i)),
                 rect.width() * 0.4, QColor("#ffffff"), 0.22)


def weather_mark(p: QPainter, rect: QRectF, scene: str, is_day: bool, t: float) -> None:
    """Small coloured weather icon."""
    c, u = rect.center(), rect.width()
    sun = QColor("#ffc94d") if is_day else QColor("#cdd5ff")
    cloud = QPainterPath()
    cloud.setFillRule(Qt.FillRule.WindingFill)
    cx, cy = c.x() + (0.06 * u if scene == "cloudy" else 0), c.y() + 0.04 * u
    for dx, dy, r in ((-0.22, 0.08, 0.16), (0.0, -0.06, 0.24), (0.23, 0.07, 0.17)):
        cloud.addEllipse(QPointF(cx + dx * u, cy + dy * u), r * u, r * u)
    cloud.addRoundedRect(QRectF(cx - 0.38 * u, cy + 0.02 * u, 0.78 * u, 0.22 * u), 0.11 * u, 0.11 * u)
    p.setPen(Qt.PenStyle.NoPen)
    if scene == "clear" and is_day:
        p.save()
        p.translate(c)
        p.rotate(t * 14)
        p.setPen(QPen(sun, u * 0.09, cap=Qt.PenCapStyle.RoundCap))
        for _ in range(8):
            p.rotate(45)
            p.drawLine(QPointF(u * 0.38, 0), QPointF(u * 0.47, 0))
        p.restore()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(sun)
        p.drawEllipse(c, u * 0.25, u * 0.25)
        return
    if scene == "clear":
        moon = QPainterPath()
        moon.addEllipse(c, u * 0.36, u * 0.36)
        bite = QPainterPath()
        bite.addEllipse(QPointF(c.x() + u * 0.17, c.y() - u * 0.13), u * 0.31, u * 0.31)
        p.setBrush(sun)
        p.drawPath(moon.subtracted(bite))
        return
    if scene == "cloudy":
        p.setBrush(sun)
        p.drawEllipse(QPointF(c.x() - u * 0.17, c.y() - u * 0.17), u * 0.21, u * 0.21)
    p.setBrush(QColor("#e7ecfb"))
    p.drawPath(cloud)
    if scene in ("rain", "storm"):
        p.setPen(QPen(QColor("#63b3ff"), u * 0.09, cap=Qt.PenCapStyle.RoundCap))
        for i in range(3):
            k = (t * 1.4 + i * 0.37) % 1
            x, y = cx + (i - 1) * 0.22 * u, cy + (0.3 + 0.14 * k) * u
            p.setOpacity(p.opacity())
            p.drawLine(QPointF(x, y), QPointF(x - 0.03 * u, y + 0.08 * u))


# ── music ───────────────────────────────────────────────────────────────
def vivid(colour: QColor, fallback: QColor) -> QColor:
    """A glow-friendly version of a cover colour (grey covers use ``fallback``)."""
    h, s, v, _ = colour.getHsv()
    if h < 0 or s < 24:
        return QColor(fallback)
    return QColor.fromHsv(h, max(s, 150), max(v, 210))


def cover_palette(image: QImage, fallback: QColor) -> List[QColor]:
    """Three lively colours taken from different parts of the cover."""
    tiny = image.scaled(3, 3, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    average = image.scaled(1, 1, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    main = vivid(QColor(average.pixel(0, 0)), fallback)
    return [main, vivid(QColor(tiny.pixel(0, 0)), shift_hue(main, 30)), vivid(QColor(tiny.pixel(2, 2)), shift_hue(main, -35))]


def blurred(image: QImage) -> QPixmap:
    """The cover turned into soft light, to sit behind the player."""
    side = 72
    small = image.scaled(side, side, Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation).convertToFormat(QImage.Format.Format_RGB32)
    a = np.frombuffer(small.constBits().asarray(side * side * 4), np.uint8).reshape(side, side, 4).astype(np.float32)
    data = _soften(a, 8).clip(0, 255).astype(np.uint8).tobytes()
    soft = QImage(data, side, side, side * 4, QImage.Format.Format_RGB32)
    return QPixmap.fromImage(soft.scaled(360, 360, Qt.AspectRatioMode.IgnoreAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation))


def equaliser_levels(t: float, bars: int = 4) -> List[float]:
    """Smooth pseudo-random bar heights in [0.15, 1] for the music animation."""
    levels = []
    for i in range(bars):
        value = (0.55 + 0.25 * math.sin(t * (5.1 + 1.7 * i) + i * 1.3) + 0.12 * math.sin(t * (8.3 + 0.9 * i) + i * 2.1)
                 + 0.08 * math.sin(t * (2.2 + 0.4 * i) + i))
        levels.append(max(0.15, min(1.0, value)))
    return levels


def equaliser(p: QPainter, rect: QRectF, t: float, colours: Sequence[QColor], bars: int = 4, gain: float = 1.0) -> None:
    gap = rect.width() / (bars * 2 - 1)
    p.setPen(Qt.PenStyle.NoPen)
    for i, level in enumerate(equaliser_levels(t, bars)):
        h = max(gap, min(rect.height(), rect.height() * level * gain))
        p.setBrush(blend(colours[0], colours[1 % len(colours)], i / max(1, bars - 1)).lighter(118))
        p.drawRoundedRect(QRectF(rect.left() + i * 2 * gap, rect.center().y() - h / 2, gap, h), gap / 2, gap / 2)


def progress_wave(p: QPainter, rect: QRectF, fraction: float, t: float, colour: QColor, liveliness: float) -> None:
    """Played part as a wave that flows with the song, the rest as a thin line."""
    y, split = rect.center().y(), rect.left() + rect.width() * max(0.0, min(1.0, fraction))
    p.setPen(QPen(alpha("#ffffff", 0.22), 2.4, cap=Qt.PenCapStyle.RoundCap))
    if split + 8 < rect.right():
        p.drawLine(QPointF(split + 7, y), QPointF(rect.right(), y))
    points, x = [], rect.left()
    while x < split:
        fade = min(1.0, (x - rect.left()) / 14, (split - x) / 14)
        points.append(QPointF(x, y + math.sin((x - rect.left()) * 0.33 - t * 5) * 3.1 * liveliness * fade))
        x += 2
    points.append(QPointF(split, y))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(colour, 2.8, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
    p.drawPolyline(QPolygonF(points))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#ffffff"))
    p.drawRoundedRect(QRectF(split - 1.9, y - 6.5, 3.8, 13), 1.9, 1.9)


def bell(p: QPainter, centre: QPointF, size: float, angle: float, colour) -> None:
    """A bell hanging from its top, with the clapper lagging behind."""
    p.save()
    p.translate(centre.x(), centre.y() - size * 0.46)
    p.rotate(angle)
    body = QPainterPath(QPointF(-size * 0.42, size * 0.72))
    body.cubicTo(-size * 0.2, size * 0.56, -size * 0.36, size * 0.1, 0, size * 0.06)
    body.cubicTo(size * 0.36, size * 0.1, size * 0.2, size * 0.56, size * 0.42, size * 0.72)
    body.quadTo(0, size * 0.8, -size * 0.42, size * 0.72)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(colour))
    p.drawEllipse(QPointF(-angle * 0.004 * size, size * 0.83), size * 0.1, size * 0.1)
    p.drawPath(body)
    p.drawEllipse(QPointF(0, size * 0.05), size * 0.07, size * 0.07)
    p.restore()
