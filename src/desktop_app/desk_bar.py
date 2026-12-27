"""The top bar: two pieces of glass, one on each side of the island (DXS edition).

They are repainted when what they say changes, once a minute with nothing
going on. There is no clock of frames here.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QWidget

from desktop_app import island_art as art
from desktop_app.desk_glass import DIM, INK, Dress, floating, glass, hover_light, paint_program, shadow, still
from desktop_app.dxs_ui import paint_icon, start_painting, write
from desktop_app.island_art import Weight, alpha, sans, text_width, tight

TOP, HEIGHT, SIDE, AIR = 8, 40, 14, 22      # aligned with the island; AIR is the room of the shadow
STRIP = TOP + HEIGHT + 6                    # what maximised windows leave free
TITLE_MOST = 250
DAYS = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")
MONTHS = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")


@dataclass(frozen=True)
class BarFacts:
    """Everything the bar says. Equal facts are not painted twice."""

    clock: str = ""
    day: str = ""
    program: str = ""
    title: str = ""
    temp: Optional[int] = None
    scene: str = "clear"
    is_day: bool = True
    volume: Optional[int] = None
    muted: bool = False
    online: bool = True
    battery: Optional[Tuple[int, bool]] = None
    song: bool = False


def day_text(now: datetime) -> str:
    return f"{DAYS[now.weekday()]}, {now.day} {MONTHS[now.month - 1]}"


class BarPiece(QWidget):
    """One side of the bar. A click tells which part it was on."""

    pressed = pyqtSignal(str)
    wheeled = pyqtSignal(str, int)          # part, steps up or down

    def __init__(self, side: str, dress: Dress):
        super().__init__()
        self.side, self.dress, self.facts = side, dress, BarFacts()
        self.parts: Dict[str, QRectF] = {}
        self._over = ""
        self._picture: Optional[QPixmap] = None
        self._screen = QRectF(0, 0, 1920, 1080)
        floating(self)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    # ── what it says ─────────────────────────────────────────────────
    def set_facts(self, facts: BarFacts) -> bool:
        """Keep what this side shows. True when something of it changed."""
        facts = (BarFacts(program=facts.program, title=facts.title, song=facts.song) if self.side == "left"
                 else replace(facts, program="", title="", song=False))
        if facts == self.facts:
            return False
        self.facts = facts
        self.refresh()
        return True

    def set_dress(self, dress: Dress) -> None:
        if dress != self.dress:
            self.dress = dress
            self.refresh()

    def place(self, screen: QRectF) -> None:
        self._screen = screen
        self.refresh()

    def _layout(self) -> List[Tuple[str, float]]:
        """The parts in order, with their widths."""
        f = self.facts
        if self.side == "left":
            parts = [("jarvis", 34.0)]
            if f.title:
                parts.append(("window", min(TITLE_MOST, text_width(f.title, sans(14, Weight.DemiBold))) + 38))
            if f.song:
                parts.append(("lyrics", 34.0))
            return parts
        parts = []
        if f.temp is not None:
            parts.append(("weather", 34 + text_width(f"{f.temp}°", sans(14, Weight.DemiBold))))
        parts.append(("network", 32.0))
        if f.volume is not None:
            parts.append(("volume", 34 + text_width("100", sans(13, Weight.DemiBold))))
        if f.battery is not None:
            parts.append(("battery", 40 + text_width("100", sans(13, Weight.DemiBold))))
        parts.append(("notices", 32.0))
        parts.append(("clock", 22 + text_width(f.day, sans(13)) + 8 + text_width(f.clock, tight(18))))
        return parts

    def refresh(self) -> None:
        layout = self._layout()
        wide = sum(width for _name, width in layout) + 12
        x = AIR + 6.0
        self.parts = {}
        for name, width in layout:
            self.parts[name] = QRectF(x, TOP + 4, width, HEIGHT - 8)
            x += width
        size = (int(wide + AIR * 2), TOP + HEIGHT + AIR)
        left = self._screen.left() + SIDE - AIR if self.side == "left" else self._screen.right() - SIDE - wide - AIR
        self.setGeometry(round(left), round(self._screen.top()), *size)
        body = QRectF(AIR, TOP, wide, HEIGHT)

        def draw(p: QPainter) -> None:
            shadow(p, size, body, HEIGHT / 2, self.dress)
            glass(p, body, HEIGHT / 2, self.dress)
            for name, area in self.parts.items():
                getattr(self, f"_draw_{name}")(p, area)

        self._picture = still(size, self.devicePixelRatioF(), draw)
        self.update()

    # ── its parts ────────────────────────────────────────────────────
    def _draw_jarvis(self, p: QPainter, area: QRectF) -> None:
        art.orb(p, area.center(), 9.5, 2.4, self.dress.colours, 0.25)

    def _draw_window(self, p: QPainter, area: QRectF) -> None:
        paint_program(p, QRectF(area.left() + 7, area.center().y() - 9, 18, 18), self.facts.program, self.facts.title, self.dress)
        write(p, area.adjusted(32, 0, -6, 0), self.facts.title, sans(14, Weight.DemiBold), INK)

    def _draw_lyrics(self, p: QPainter, area: QRectF) -> None:
        paint_icon(p, "music", QRectF(area.center().x() - 8, area.center().y() - 8, 16, 16), self.dress.colours[0].lighter(145))

    def _draw_weather(self, p: QPainter, area: QRectF) -> None:
        art.weather_mark(p, QRectF(area.left() + 5, area.center().y() - 10, 20, 20), self.facts.scene, self.facts.is_day, 1.2)
        write(p, area.adjusted(29, 0, 0, 0), f"{self.facts.temp}°", sans(14, Weight.DemiBold), INK)

    def _draw_network(self, p: QPainter, area: QRectF) -> None:
        c, on = QPointF(area.center().x(), area.center().y() + 5.5), self.facts.online
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i, radius in enumerate((4.2, 8.0, 11.8)):
            p.setPen(QPen(QColor(INK if on else "#6d6783"), 1.9, cap=Qt.PenCapStyle.RoundCap))
            p.drawArc(QRectF(c.x() - radius, c.y() - radius, radius * 2, radius * 2), 45 * 16, 90 * 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(INK if on else "#ff5c6e"))
        p.drawEllipse(c, 1.7, 1.7)
        if not on:
            p.setPen(QPen(QColor("#ff5c6e"), 2, cap=Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(area.center().x() - 7, area.center().y() - 7), QPointF(area.center().x() + 7, area.center().y() + 7))

    def _draw_volume(self, p: QPainter, area: QRectF) -> None:
        paint_icon(p, "volume", QRectF(area.left() + 6, area.center().y() - 8.5, 17, 17), QColor("#ff8a96" if self.facts.muted else INK))
        write(p, area.adjusted(27, 0, 0, 0), "mudo" if self.facts.muted else str(self.facts.volume), sans(13, Weight.DemiBold), DIM)

    def _draw_battery(self, p: QPainter, area: QRectF) -> None:
        level, plugged = self.facts.battery
        box = QRectF(area.left() + 6, area.center().y() - 5.5, 21, 11)
        p.setPen(QPen(alpha(INK, 0.8), 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box, 3.4, 3.4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(alpha(INK, 0.8))
        p.drawRoundedRect(QRectF(box.right() + 1.6, box.center().y() - 2.2, 2, 4.4), 1, 1)
        p.setBrush(QColor("#4be38f" if plugged else "#ff5c6e" if level <= 20 else INK))
        p.drawRoundedRect(QRectF(box.left() + 2.2, box.top() + 2.2, max(2.0, (box.width() - 4.4) * level / 100), box.height() - 4.4), 1.8, 1.8)
        write(p, area.adjusted(34, 0, 0, 0), str(level), sans(13, Weight.DemiBold), DIM)

    def _draw_notices(self, p: QPainter, area: QRectF) -> None:
        paint_icon(p, "bell", QRectF(area.center().x() - 8.5, area.center().y() - 8.5, 17, 17), QColor(INK))

    def _draw_clock(self, p: QPainter, area: QRectF) -> None:
        line = QPainterPath(QPointF(area.left() + 4, area.top() + 8))
        line.lineTo(area.left() + 4, area.bottom() - 8)
        p.setPen(QPen(alpha("#ffffff", 0.16), 1))
        p.drawPath(line)
        day = text_width(self.facts.day, sans(13))
        write(p, QRectF(area.left() + 13, area.top(), day + 2, area.height()), self.facts.day, sans(13), DIM)
        write(p, QRectF(area.left() + 21 + day, area.top() - 0.5, 60, area.height()), self.facts.clock, tight(18), INK)

    # ── mouse ────────────────────────────────────────────────────────
    def part_at(self, pos: QPointF) -> str:
        return next((name for name, area in self.parts.items() if name != "window" and area.contains(pos)), "")

    def mouseMoveEvent(self, event) -> None:
        over = self.part_at(event.position())
        if over != self._over:
            self._over = over
            self.update()

    def leaveEvent(self, event) -> None:
        self._over = ""
        self.update()

    def mousePressEvent(self, event) -> None:
        part = self.part_at(event.position())
        if part and event.button() == Qt.MouseButton.LeftButton:
            self.pressed.emit(part)

    def wheelEvent(self, event) -> None:
        part = self.part_at(event.position())
        if part and event.angleDelta().y():
            self.wheeled.emit(part, 1 if event.angleDelta().y() > 0 else -1)

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        if self._picture is not None:
            p.drawPixmap(0, 0, self._picture)
        if self._over:
            hover_light(p, self.parts[self._over], 1.0, 14)
        p.end()
