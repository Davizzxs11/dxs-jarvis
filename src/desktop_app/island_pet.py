"""Pingo, the little creature that lives in the island.

A drop of light with eyes, an original character of DXS Jarvis. ``mood``
decides what he does and ``paint`` draws him from the clock, about 26 px tall
at scale 1, standing on ``foot``.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import List

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QRadialGradient

from desktop_app.island_art import alpha, glow, sans

SLEEP_FROM, SLEEP_TO = 23, 5
JOY_SECONDS = 2.4


def mood(now: datetime, *, music: bool, listening: bool, thinking: bool, joy: float, quiet: bool, near: bool) -> str:
    """joy, listen, think, dance, sleep or calm. ``joy`` is how many seconds of it are left."""
    if joy > 0:
        return "joy"
    if listening:
        return "listen"
    if thinking:
        return "think"
    if music:
        return "dance"
    if not near and (quiet or now.hour >= SLEEP_FROM or now.hour < SLEEP_TO):
        return "sleep"
    return "calm"


def _body(squash: float) -> QPainterPath:
    """A drop with its tip bent to one side; width and height around 20 and 24."""
    w, h = 10.4 * (2 - squash), 21.5 * squash
    path = QPainterPath(QPointF(0, 0))
    path.cubicTo(QPointF(w * 0.95, 0), QPointF(w * 1.18, -h * 0.52), QPointF(w * 0.52, -h * 0.76))
    path.cubicTo(QPointF(w * 0.3, -h * 0.86), QPointF(w * 0.34, -h * 1.0), QPointF(w * 0.52, -h * 1.1))
    path.cubicTo(QPointF(-w * 0.1, -h * 1.12), QPointF(-w * 0.3, -h * 0.94), QPointF(-w * 0.52, -h * 0.76))
    path.cubicTo(QPointF(-w * 1.18, -h * 0.52), QPointF(-w * 0.95, 0), QPointF(0, 0))
    return path


def _hat(p: QPainter, theme: str, h: float) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    if theme == "natal":
        hat = QPainterPath(QPointF(-6.6, -h * 0.76))
        hat.quadTo(QPointF(-2, -h * 1.32), QPointF(8.6, -h * 1.02))
        hat.quadTo(QPointF(5.4, -h * 0.98), QPointF(6.4, -h * 0.76))
        hat.closeSubpath()
        p.fillPath(hat, QColor("#e3344a"))
        p.setBrush(QColor("#ffffff"))
        p.drawRoundedRect(QRectF(-7.6, -h * 0.82, 15.2, 3.4), 1.7, 1.7)
        p.drawEllipse(QPointF(9, -h * 0.99), 2.1, 2.1)
    elif theme == "halloween":
        p.setBrush(QColor("#3a1d5c"))
        p.drawEllipse(QPointF(0, -h * 0.8), 9.6, 2.0)
        hat = QPainterPath(QPointF(-5.4, -h * 0.82))
        hat.quadTo(QPointF(-1.4, -h * 1.14), QPointF(3.4, -h * 1.42))
        hat.quadTo(QPointF(3.4, -h * 1.1), QPointF(5.4, -h * 0.82))
        hat.closeSubpath()
        p.fillPath(hat, QColor("#4a2675"))
        p.setBrush(QColor("#ff8a1f"))
        p.drawRect(QRectF(-4.9, -h * 0.9, 9.6, 1.8))
    elif theme == "carnaval":
        for i, colour in enumerate(("#ff3d9a", "#ffd21f", "#25d0ff")):
            p.save()
            p.translate(0, -h * 0.84)
            p.rotate((i - 1) * 28)
            p.setBrush(QColor(colour))
            p.drawEllipse(QPointF(0, -5.4), 2.0, 5.4)
            p.restore()


def _phones(p: QPainter, h: float, colour: QColor) -> None:
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("#f5f3ff"), 1.9, cap=Qt.PenCapStyle.RoundCap))
    p.drawArc(QRectF(-9.6, -h * 0.93, 19.2, 16), 12 * 16, 156 * 16)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(colour)
    for side in (-1, 1):
        p.drawRoundedRect(QRectF(side * 10.0 - 2.1, -h * 0.6, 4.2, 7.4), 2, 2)


def paint(p: QPainter, foot: QPointF, scale: float, t: float, colours: List[QColor], how: str, theme: str = "padrao", beat: float = 0.0,
          look: float = 0.0, look_y: float = 0.0) -> None:
    """``look`` from -1 to 1 is where the eyes point; ``beat`` how hard the music hits."""
    hop, tilt, squash = 0.0, 0.0, 1 + 0.025 * math.sin(t * 2.1)
    if how == "dance":
        step = math.sin(t * 6.2)
        hop, tilt, squash = abs(step) * 1.6 + 3.4 * beat, step * 9, 1 + 0.05 * math.sin(t * 12.4) + 0.12 * beat
    elif how == "joy":
        jump = abs(math.sin(t * 7.5))
        hop, tilt, squash = jump * 7, math.sin(t * 15) * 6, 0.9 + 0.2 * jump
    elif how == "sleep":
        squash, tilt = 0.9 + 0.035 * math.sin(t * 1.3), 5
    elif how == "think":
        tilt = math.sin(t * 2.4) * 7
    elif how == "listen":
        squash, tilt = 1.05, -5
    base, main, second = p.opacity(), QColor(colours[0]), QColor(colours[1 % len(colours)])
    p.save()
    p.translate(foot)
    p.scale(scale, scale)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 90))
    p.drawEllipse(QPointF(0, 0.6), 8.4 - hop * 0.45, 1.6)
    p.translate(0, -hop)
    p.rotate(tilt)
    h = 21.5 * squash
    glow(p, QPointF(0, -h * 0.45), 17, main, 0.35)
    body, skin = _body(squash), QRadialGradient(QPointF(-3, -h * 0.62), 20)
    skin.setColorAt(0, main.lighter(165))
    skin.setColorAt(0.55, main.lighter(112))
    skin.setColorAt(1, second.darker(118))
    p.setPen(Qt.PenStyle.NoPen)
    p.fillPath(body, skin)
    p.setBrush(alpha("#ffffff", 0.55))
    p.drawEllipse(QPointF(-4.2, -h * 0.66), 1.7, 2.5)

    eye_y, ink = -h * 0.43, QColor("#150d26")
    blink = 0.12 if how not in ("sleep", "joy") and math.sin(t * 0.9) > 0.985 else 1.0
    for side in (-1, 1):
        at = QPointF(side * 3.7 + look * 1.5, eye_y + look_y)
        if how in ("sleep", "joy"):  # closed, down when asleep and up when happy
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(ink, 1.35, cap=Qt.PenCapStyle.RoundCap))
            box = QRectF(at.x() - 1.9, at.y() - 1.5, 3.8, 3.2)
            p.drawArc(box, (180 if how == "sleep" else 0) * 16, 180 * 16)
            p.setPen(Qt.PenStyle.NoPen)
            continue
        size = 1.25 if how == "listen" else 1.0
        up = -0.9 if how == "think" else 0.0
        p.setBrush(ink)
        p.drawEllipse(QPointF(at.x(), at.y() + up), 1.75 * size, 2.35 * size * blink)
        if blink == 1.0:
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(QPointF(at.x() - 0.55, at.y() - 0.9 + up), 0.7, 0.7)
    p.setBrush(alpha("#ff6b9d", 0.5))
    for side in (-1, 1):
        p.drawEllipse(QPointF(side * 6.3 + look, eye_y + 3.1), 1.5, 0.95)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(ink, 1.05, cap=Qt.PenCapStyle.RoundCap))
    mouth = QPointF(look * 1.2, eye_y + 3.5)
    if how in ("joy", "dance"):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ink)
        p.drawChord(QRectF(mouth.x() - 1.9, mouth.y() - 1.9, 3.8, 3.9), 180 * 16, 180 * 16)
    elif how in ("listen", "sleep"):
        p.drawEllipse(mouth, 0.75, 0.75 + (0.3 * math.sin(t * 1.3) if how == "sleep" else 0))
    else:
        p.drawArc(QRectF(mouth.x() - 1.4, mouth.y() - 1.6, 2.8, 2.4), 200 * 16, 140 * 16)
    if how == "dance":
        _phones(p, h, second.lighter(120))
    else:
        _hat(p, theme, h)
    p.restore()

    if how == "sleep":
        for i in range(2):
            k = (t * 0.32 + i * 0.5) % 1
            p.setOpacity(base * math.sin(k * math.pi) * 0.8)
            p.setFont(sans(max(1, round((6 + 3 * k) * scale))))
            p.setPen(QColor("#f5f3ff"))
            p.drawText(QPointF(foot.x() + (7 + 6 * k) * scale, foot.y() - (18 + 9 * k) * scale), "z")
    elif how == "joy":
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(6):
            k = (t * 1.1 + i / 6) % 1
            angle = i * math.tau / 6 + 0.4
            p.setOpacity(base * (1 - k))
            p.setBrush(QColor(("#ffd166", "#ff5c8a", "#4be38f")[i % 3]))
            p.drawEllipse(QPointF(foot.x() + math.cos(angle) * (9 + 9 * k) * scale, foot.y() - (12 + math.sin(angle) * (9 + 9 * k)) * scale),
                          1.3 * scale, 1.3 * scale)
    elif how == "think":
        for i in range(3):
            p.setOpacity(base * (0.35 + 0.65 * max(0.0, math.sin(t * 4 - i * 0.9))))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#f5f3ff"))
            p.drawEllipse(QPointF(foot.x() + (9 + i * 3.4) * scale, foot.y() - (21 + i * 1.4) * scale), (0.8 + 0.3 * i) * scale, (0.8 + 0.3 * i) * scale)
    p.setOpacity(base)
