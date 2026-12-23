"""Pingo, the little creature that lives in the island.

A drop of light with eyes, an original character of DXS Jarvis. ``mood``
decides what he does when something asks for him and ``PetLife`` when nothing
does; ``paint`` draws him from the clock, about 26 px tall at scale 1,
standing on ``foot``. He dresses (``OUTFITS``) and grows (``stage`` 1 to 5).
"""

from __future__ import annotations

import math
import random
from datetime import datetime
from typing import Dict, List, Optional

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QConicalGradient, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient

from jarvis.utils.life_log import CLOTHES_WON
from desktop_app.island_art import alpha, blend, ease_out, glow, sans

SLEEP_FROM, SLEEP_TO = 23, 5
JOY_SECONDS = 2.4
STARTLE_SECONDS = 1.6
COLD = 15                               # degrees
SIZES = (0.8, 0.94, 1.0, 1.03, 1.06)    # of each stage
CORD = 13                               # how far below the island he swings


OUTFITS: Dict[str, str] = {"auto": "Automática", "nada": "Sem roupa", "fone": "Fone", "oculos": "Óculos escuros", "capacete": "Capacete", "gorro": "Gorro",
                           "cartola": "Cartola", "coroa": "Coroa", "capa": "Capa de herói", "chama": "Cabelo de fogo", "aureola": "Auréola"}


def trophy_for(outfit: str) -> str:
    """Key of the trophy that gives an outfit, "" for the ones everybody has."""
    return CLOTHES_WON.get(outfit, "")


def dressed(chosen: str, now: datetime, *, theme: str = "padrao", temp: Optional[float] = None, gaming: bool = False, leaves: str = "") -> str:
    """What he wears now. A festive theme comes before the weather and the work day."""
    if chosen != "auto":
        return chosen if chosen in OUTFITS else "nada"
    if gaming:
        return "oculos"
    if theme in ("natal", "halloween", "carnaval"):
        return theme
    if now.hour >= SLEEP_FROM or now.hour < SLEEP_TO:
        return "touca"
    if temp is not None and temp <= COLD:
        return "gorro"
    if leaves and now.weekday() < 5 and "07:00" <= now.strftime("%H:%M") < leaves.zfill(5):
        return "capacete"
    return "nada"


class PetLife:
    """What he gets up to when he is left alone: a walk, a yawn, some juggling, a swing under the island."""

    ACTS = {"walk": 7.5, "yawn": 2.4, "juggle": 5.0, "swing": 6.5}
    REST = (45.0, 140.0)                # seconds between two of them

    def __init__(self, seed: Optional[int] = None):
        self._rng = random.Random(seed)
        self.act, self.age, self._last = "", 0.0, ""
        self._wait = self._rng.uniform(12, 40)

    def step(self, dt: float, free: bool) -> None:
        """``free``: nothing else asks for him."""
        if not free:
            self.act = ""
            return
        if self.act:
            self.age += dt
            if self.age >= self.ACTS[self.act]:
                self.act, self._wait = "", self._rng.uniform(*self.REST)
            return
        self._wait -= dt
        if self._wait <= 0:
            self.start(self._rng.choice([act for act in self.ACTS if act != self._last]))

    def start(self, act: str) -> None:
        self.act, self.age, self._last = act, 0.0, act

    @property
    def k(self) -> float:
        return self.age / self.ACTS[self.act] if self.act else 0.0

    def away(self) -> float:
        """How far along his walk he is: 0 at home, 1 at the other end."""
        if self.act != "walk":
            return 0.0
        k = self.k
        return k / 0.42 if k < 0.42 else 1.0 if k < 0.58 else (1 - k) / 0.42


def mood(now: datetime, *, music: bool, listening: bool, thinking: bool, joy: float, quiet: bool, near: bool, startled: float = 0.0,
         watching: bool = False, act: str = "") -> str:
    """startle, joy, listen, think, watch, dance, sleep, calm or one of ``PetLife.ACTS``. ``joy`` and ``startled`` are seconds left."""
    if startled > 0:
        return "startle"
    if joy > 0:
        return "joy"
    if listening:
        return "listen"
    if thinking:
        return "think"
    if watching:
        return "watch"
    if music:
        return "dance"
    if act:
        return act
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


def _wear(p: QPainter, what: str, h: float, t: float, colours: List[QColor]) -> None:
    """Everything that sits on his head or face. The cape is behind him, in ``_cape``."""
    p.setPen(Qt.PenStyle.NoPen)
    if what in ("natal", "halloween", "carnaval"):
        _hat(p, what, h)
    elif what == "oculos":
        p.setPen(QPen(QColor("#0b0713"), 1.2))
        p.drawLine(QPointF(-7.6, -h * 0.47), QPointF(7.6, -h * 0.47))
        p.setPen(Qt.PenStyle.NoPen)
        for side in (-1, 1):
            p.setBrush(QColor("#0b0713"))
            p.drawRoundedRect(QRectF(side * 3.9 - 3.3, -h * 0.51, 6.6, 4.8), 2, 2)
            p.setBrush(alpha(colours[1 % len(colours)].lighter(150), 0.75))
            p.drawPolygon(QPolygonF([QPointF(side * 3.9 - 1.6, -h * 0.49), QPointF(side * 3.9 - 0.2, -h * 0.49), QPointF(side * 3.9 - 1.6, -h * 0.35)]))
    elif what == "capacete":
        dome = QPainterPath(QPointF(-8.4, -h * 0.68))
        dome.cubicTo(QPointF(-8.4, -h * 1.12), QPointF(8.4, -h * 1.12), QPointF(8.4, -h * 0.68))
        dome.closeSubpath()
        p.fillPath(dome, QColor("#ffc21f"))
        p.setBrush(QColor("#ffdf73"))
        p.drawRoundedRect(QRectF(-1.5, -h * 1.03, 3, 6.4), 1.4, 1.4)
        p.setBrush(QColor("#e59f00"))
        p.drawRoundedRect(QRectF(-10.2, -h * 0.71, 20.4, 2.3), 1.1, 1.1)
    elif what == "gorro":
        knit = QPainterPath(QPointF(-7.8, -h * 0.7))
        knit.cubicTo(QPointF(-7.6, -h * 1.13), QPointF(7.6, -h * 1.13), QPointF(7.8, -h * 0.7))
        knit.closeSubpath()
        p.fillPath(knit, QColor("#2f7de0"))
        p.setPen(QPen(QColor("#6fb0ff"), 0.9))
        for x in (-4.2, 0, 4.2):
            p.drawLine(QPointF(x, -h * 0.75), QPointF(x * 0.7, -h * 0.97))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#f3f8ff"))
        p.drawRoundedRect(QRectF(-8.6, -h * 0.76, 17.2, 3.5), 1.7, 1.7)
        p.drawEllipse(QPointF(0.4 * math.sin(t * 3), -h * 1.08), 2.5, 2.5)
    elif what == "cartola":
        p.setBrush(QColor("#4a3f63"))
        p.drawRoundedRect(QRectF(-9.4, -h * 0.82, 18.8, 2.3), 1.1, 1.1)
        p.drawRoundedRect(QRectF(-5.9, -h * 1.27, 11.8, 10.2), 1.3, 1.3)
        p.setBrush(colours[0].lighter(115))
        p.drawRect(QRectF(-5.9, -h * 0.93, 11.8, 2.2))
    elif what == "coroa":
        crown = QPolygonF([QPointF(-7, -h * 0.76), QPointF(-7.8, -h * 1.1), QPointF(-3.6, -h * 0.93), QPointF(0, -h * 1.2), QPointF(3.6, -h * 0.93),
                           QPointF(7.8, -h * 1.1), QPointF(7, -h * 0.76)])
        p.setBrush(QColor("#ffc93d"))
        p.drawPolygon(crown)
        p.setBrush(QColor("#fff1b8"))
        p.drawRect(QRectF(-7, -h * 0.8, 14, 1.4))
        for x, y, colour in ((-7.8, 1.1, "#ff5c8a"), (0, 1.2, "#4aa8ff"), (7.8, 1.1, "#4be38f")):
            p.setBrush(QColor(colour))
            p.drawEllipse(QPointF(x, -h * y), 1.25, 1.25)
    elif what == "chama":
        for width, tall, colour in ((7.6, 13, "#ff4d1f"), (5.4, 9.6, "#ff9a1f"), (3, 6, "#ffe27a")):
            flame = QPainterPath(QPointF(-width, -h * 0.74))
            for i in range(3):
                x = -width + width * 2 * (i + 0.5) / 3
                tip = tall * (0.72 + 0.28 * math.sin(t * 11 + i * 2.1 + width)) * (1.15 if i == 1 else 0.85)
                flame.quadTo(QPointF(x - width * 0.3, -h * 0.76 - tip * 0.5), QPointF(x + math.sin(t * 7 + i) * 1.1, -h * 0.76 - tip))
                flame.quadTo(QPointF(x + width * 0.3, -h * 0.76 - tip * 0.4), QPointF(-width + width * 2 * (i + 1) / 3, -h * 0.76))
            flame.closeSubpath()
            p.fillPath(flame, QColor(colour))
    elif what == "aureola":
        glow(p, QPointF(0, -h * 1.2), 9, QColor("#ffe27a"), 0.6)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#fff0b0"), 1.7))
        p.drawEllipse(QPointF(0, -h * 1.2 + 0.7 * math.sin(t * 2)), 6.4, 2.0)
        p.setPen(Qt.PenStyle.NoPen)
    elif what == "touca":
        cap = QPainterPath(QPointF(-7.4, -h * 0.74))
        cap.quadTo(QPointF(-1, -h * 1.26), QPointF(9.4, -h * 0.72))
        cap.quadTo(QPointF(5.2, -h * 0.9), QPointF(6.6, -h * 0.72))
        cap.closeSubpath()
        p.fillPath(cap, QColor("#5a63d8"))
        p.setBrush(QColor("#f5f3ff"))
        p.drawRoundedRect(QRectF(-8.2, -h * 0.79, 15.6, 2.9), 1.4, 1.4)
        p.drawEllipse(QPointF(9.8, -h * 0.68), 1.9, 1.9)
    elif what == "fone":
        _phones(p, h, colours[1 % len(colours)].lighter(120))


def _cape(p: QPainter, h: float, t: float) -> None:
    wave = math.sin(t * 3.1)
    cape = QPainterPath(QPointF(-6.4, -h * 0.66))
    cape.cubicTo(QPointF(-13, -h * 0.4), QPointF(-15 - 2 * wave, -h * 0.16), QPointF(-14.5 - 2.4 * wave, 0.4))
    cape.quadTo(QPointF(0, -3.4 + wave), QPointF(14.5 - 2.4 * wave, 0.4))
    cape.cubicTo(QPointF(15 - 2 * wave, -h * 0.16), QPointF(13, -h * 0.4), QPointF(6.4, -h * 0.66))
    cape.closeSubpath()
    p.fillPath(cape, QColor("#d92340"))


def _popcorn(p: QPainter, h: float, t: float) -> None:
    """A bucket in his lap, and one piece at a time on its way up."""
    for i, (x, y) in enumerate(((-3.4, -7.9), (-1.1, -8.9), (1.4, -8.3), (3.6, -7.7), (0.2, -7.4))):
        p.setBrush(QColor("#fff6d6" if i % 2 else "#ffe7a3"))
        p.drawEllipse(QPointF(x, y + 2.2), 1.7, 1.5)
    k = (t * 0.8) % 1
    if k < 0.62:
        k /= 0.62
        p.setBrush(QColor("#fff6d6"))
        p.drawEllipse(QPointF(2.6 * (1 - k), -6 + (-h * 0.28 + 6) * k - 9 * k * (1 - k)), 1.4, 1.3)
    p.setBrush(QColor("#f5f3ff"))
    bucket = QPolygonF([QPointF(-5.2, -6), QPointF(5.2, -6), QPointF(3.9, 0.6), QPointF(-3.9, 0.6)])
    p.drawPolygon(bucket)
    p.setBrush(QColor("#e3344a"))
    for x in (-3.4, 0, 3.4):
        p.drawPolygon(QPolygonF([QPointF(x - 0.95, -6), QPointF(x + 0.95, -6), QPointF(x * 0.76 + 0.7, 0.6), QPointF(x * 0.76 - 0.7, 0.6)]))


def paint(p: QPainter, foot: QPointF, scale: float, t: float, colours: List[QColor], how: str, wear: str = "nada", beat: float = 0.0,
          look: float = 0.0, look_y: float = 0.0, stage: int = 3, k: float = 0.0) -> None:
    """``look`` from -1 to 1 is where the eyes point, ``beat`` how hard the music hits and ``k`` how far into an act he is."""
    hop, tilt, squash = 0.0, 0.0, 1 + 0.025 * math.sin(t * 2.1)
    stage = max(1, min(len(SIZES), stage))
    scale *= SIZES[stage - 1]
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
    elif how == "startle":  # up in the air and shaking
        jump = math.sin(math.pi * min(1.0, k / 0.3))
        hop, tilt, squash = 9 * jump, 5 * math.sin(t * 55) * (1 - k), 1 + 0.2 * jump
    elif how == "yawn":
        squash = 1 + 0.13 * math.sin(math.pi * k)
    elif how == "walk":
        step = math.sin(t * 9)
        hop, tilt = abs(step) * 2.2, 6 * look + step * 4
    elif how == "juggle":
        tilt, squash = 4 * math.sin(t * 5), 1 + 0.03 * math.sin(t * 10)
    elif how == "swing":
        tilt = 13 * math.sin(t * 2.6)
    elif how == "watch":
        squash = 0.97 + 0.015 * math.sin(t * 8)
    if how in ("walk", "swing", "watch", "juggle", "startle", "yawn") and wear == "touca":
        wear = "nada"
    base, main, second = p.opacity(), QColor(colours[0]), QColor(colours[1 % len(colours)])
    p.save()
    p.translate(foot)
    p.scale(scale, scale)
    p.setPen(Qt.PenStyle.NoPen)
    if how == "swing":  # the cord he hangs from
        p.setPen(QPen(alpha(main.lighter(150), 0.8), 1.1))
        p.rotate(tilt * 0.5)
        p.drawLine(QPointF(0, -18), QPointF(0, -26 - CORD * 1.6))
        p.setPen(Qt.PenStyle.NoPen)
    else:
        p.setBrush(QColor(0, 0, 0, 90))
        p.drawEllipse(QPointF(0, 0.6), max(3.0, 8.4 - hop * 0.45), 1.6)
    if stage == 5:  # the legend has a ring of light
        ring = QConicalGradient(QPointF(0, -11), (t * 70) % 360)
        for stop, colour in ((0, main.lighter(160)), (0.33, QColor("#ffd166")), (0.66, second.lighter(150)), (1, main.lighter(160))):
            ring.setColorAt(stop, alpha(colour, 0.85))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(ring, 1.4))
        p.drawEllipse(QPointF(0, -11), 15.5 + 0.7 * math.sin(t * 2), 14.8 + 0.7 * math.sin(t * 2))
        p.setPen(Qt.PenStyle.NoPen)
    p.translate(0, -hop)
    p.rotate(tilt)
    h = 21.5 * squash
    glow(p, QPointF(0, -h * 0.45), 17, main, 0.35)
    if wear == "capa":
        _cape(p, h, t)
    if stage >= 4:  # little feet
        p.setBrush(second.darker(135))
        for side in (-1, 1):
            lift = max(0.0, side * math.sin(t * 9)) * 1.6 if how in ("walk", "dance") else 0.0
            p.drawEllipse(QPointF(side * 3.9, -0.4 - lift), 2.7, 1.5)
    body, skin = _body(squash), QRadialGradient(QPointF(-3, -h * 0.62), 20)
    skin.setColorAt(0, main.lighter(165))
    skin.setColorAt(0.55, blend(main.lighter(112), QColor("#ffd166"), 0.25 + 0.2 * math.sin(t * 1.4)) if stage == 5 else main.lighter(112))
    skin.setColorAt(1, second.darker(118))
    p.setPen(Qt.PenStyle.NoPen)
    p.fillPath(body, skin)
    p.setBrush(alpha("#ffffff", 0.55))
    p.drawEllipse(QPointF(-4.2, -h * 0.66), 1.7, 2.5)

    eye_y, ink = -h * 0.43, QColor("#150d26")
    closed = how in ("sleep", "joy") or (how == "yawn" and 0.15 < k < 0.85)
    blink = 0.12 if not closed and how != "startle" and math.sin(t * 0.9) > 0.985 else 1.0
    if how == "juggle":
        look, look_y = 0.6 * math.sin(t * 5), -0.8
    elif how == "watch":
        look, look_y = 0.25 * math.sin(t * 0.7), -0.5
    for side in (-1, 1):
        at = QPointF(side * 3.7 + look * 1.5, eye_y + look_y)
        if closed:  # closed, down when asleep and up when happy
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(ink, 1.35, cap=Qt.PenCapStyle.RoundCap))
            box = QRectF(at.x() - 1.9, at.y() - 1.5, 3.8, 3.2)
            p.drawArc(box, (0 if how == "joy" else 180) * 16, 180 * 16)
            p.setPen(Qt.PenStyle.NoPen)
            continue
        size = {"listen": 1.25, "startle": 1.45}.get(how, 1.0)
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
    elif how in ("yawn", "startle"):
        wide = 3.0 * math.sin(math.pi * k) if how == "yawn" else 1.6
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ink)
        p.drawEllipse(mouth + QPointF(0, 0.7), 0.7 + wide * 0.72, 0.7 + wide)
    elif how == "watch":
        chew = abs(math.sin(t * 9)) if (t * 0.8) % 1 > 0.6 or (t * 0.8) % 1 < 0.2 else 0.0
        p.drawEllipse(mouth, 1.3, 0.5 + 0.8 * chew)
    elif how in ("listen", "sleep"):
        p.drawEllipse(mouth, 0.75, 0.75 + (0.3 * math.sin(t * 1.3) if how == "sleep" else 0))
    else:
        p.drawArc(QRectF(mouth.x() - 1.4, mouth.y() - 1.6, 2.8, 2.4), 200 * 16, 140 * 16)
    _wear(p, wear, h, t, colours)
    if how == "dance" and wear != "fone":
        _phones(p, h, second.lighter(120))
    if how == "watch":
        _popcorn(p, h, t)
    if stage >= 3:  # hands
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(main.lighter(135))
        for side in (-1, 1):
            up = {"joy": 9.0, "startle": 9.0, "swing": 11.0, "juggle": 4 + 3 * math.sin(t * 10 + side), "dance": 3 + 3 * math.sin(t * 6.2 + side),
                  "watch": 1.0, "walk": 1.6 * side * math.sin(t * 9)}.get(how, 0.4 * math.sin(t * 2.1))
            reach = 4.2 if how == "watch" else 3.4 if how == "swing" else 10.4
            p.drawEllipse(QPointF(side * reach, -h * 0.3 - up), 2.0, 2.0)
    if stage >= 4 and wear in ("nada", "capa", "oculos", "fone"):  # a star on his forehead
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#fff3c4"))
        p.drawPolygon(QPolygonF([QPointF(math.sin(j * math.pi / 5) * (2.5 if j % 2 == 0 else 1.05), -h * 0.66 - math.cos(j * math.pi / 5) * (2.5 if j % 2 == 0 else 1.05))
                                 for j in range(10)]))
    if how == "juggle":
        show = min(1.0, k * 8, (1 - k) * 8)
        for i in range(3):
            q = (t * 1.05 + i / 3) % 1
            at = QPointF(-9 + 18 * q if int(t * 1.05 + i / 3) % 2 else 9 - 18 * q, -h * 0.55 - 19 * 4 * q * (1 - q) * 0.62)
            glow(p, at, 5, QColor(("#ffd166", "#ff5c8a", "#4be38f")[i]), 0.7 * show)
            p.setBrush(alpha(("#ffd166", "#ff5c8a", "#4be38f")[i], show))
            p.drawEllipse(at, 1.9, 1.9)
    p.restore()
    if stage >= 4 and how != "sleep":  # sparks that go around him
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(2 + (stage == 5)):
            angle = t * 1.7 + i * math.tau / (2 + (stage == 5))
            p.setOpacity(base * (0.45 + 0.4 * math.sin(angle)))
            p.setBrush(QColor("#fff3c4"))
            p.drawEllipse(QPointF(foot.x() + math.cos(angle) * 14 * scale, foot.y() - (11 + 4 * math.sin(angle)) * scale), 1.1 * scale, 1.1 * scale)
        p.setOpacity(base)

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
    elif how == "startle":
        p.setFont(sans(max(1, round(11 * scale))))
        p.setPen(QColor("#ffd166"))
        p.setOpacity(base * (1 - k))
        p.drawText(QPointF(foot.x() + 10 * scale, foot.y() - (22 + 5 * ease_out(k * 3)) * scale), "!")
    elif how == "think":
        for i in range(3):
            p.setOpacity(base * (0.35 + 0.65 * max(0.0, math.sin(t * 4 - i * 0.9))))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#f5f3ff"))
            p.drawEllipse(QPointF(foot.x() + (9 + i * 3.4) * scale, foot.y() - (21 + i * 1.4) * scale), (0.8 + 0.3 * i) * scale, (0.8 + 0.3 * i) * scale)
    p.setOpacity(base)
