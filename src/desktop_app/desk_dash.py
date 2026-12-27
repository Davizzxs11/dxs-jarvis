"""The quick panel: calendar, weather, music, the volume of each program and the PC (DXS edition).

It opens from the clock or the shortcut and closes when the mouse goes
elsewhere. Closed, it reads and draws nothing.
"""

from __future__ import annotations

import calendar
import time as _time
from datetime import date
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPixmap
from PyQt6.QtWidgets import QWidget

from jarvis.utils.briefing import MONTHS
from jarvis.utils.desk_pc import AppSound
from desktop_app import island_art as art
from desktop_app.desk_glass import DIM, FAINT, INK, Dress, floating, glass, hover_light, paint_program, shadow, still, tile
from desktop_app.dxs_ui import CENTRE, LEFT, RIGHT, Spring, paint_icon, ring, start_painting, write
from desktop_app.island_art import Weight, alpha, sans, text_width, tight

AIR, WIDTH, PAD, GAP = 34, 716, 16, 12
LEFT_WIDE = 300
INITIALS = ("S", "T", "Q", "Q", "S", "S", "D")
MIXER_MOST = 5
STATS_EVERY = 2.0


def month_weeks(year: int, month: int) -> List[List[int]]:
    """Weeks from Monday, 0 where the day belongs to another month."""
    return calendar.Calendar(0).monthdayscalendar(year, month)


def clock_of(ms: int) -> str:
    return f"{ms // 60000}:{ms // 1000 % 60:02d}"


class QuickPanel(QWidget):
    media = pyqtSignal(str)
    app_volume = pyqtSignal(str, int)
    master_volume = pyqtSignal(float)
    lyrics = pyqtSignal()
    needs_readings = pyqtSignal()               # it is open and wants fresh numbers
    closed = pyqtSignal()

    def __init__(self, dress: Dress, music: Callable[[], tuple] = lambda: (None, None, None)):
        super().__init__()
        self.dress, self._music = dress, music
        self.weather: Optional[dict] = None
        self.sounds: List[AppSound] = []
        self.master: Tuple[int, bool] = (0, False)
        self.stats: dict = {}
        self.busy_days: Sequence[date] = ()     # days with a reminder
        self.shown = date.today().replace(day=1)
        self._hot: Dict[str, QRectF] = {}
        self._over, self._held = "", ""
        self._base: Optional[QPixmap] = None
        self._in = Spring(0.0, 300, 27)
        self._meters: Dict[str, Spring] = {}
        self._last = self._asked = 0.0
        floating(self, focus=True)
        self.setMouseTracking(True)
        self._frames = QTimer(self)
        self._frames.setInterval(33)
        self._frames.timeout.connect(self._on_frame)

    # ── opening and closing ──────────────────────────────────────────
    def open_at(self, screen: QRectF, top: float) -> None:
        self._base, self.shown = None, date.today().replace(day=1)
        height = int(self._layout()["height"])
        self.setGeometry(round(screen.right() - WIDTH - AIR - 14), round(screen.top() + top - AIR), WIDTH + AIR * 2, height + AIR * 2)
        self._in.value, self._in.velocity, self._in.target = 0.0, 0.0, 1.0
        self._last, self._asked = _time.monotonic(), 0.0
        self.show()
        self.raise_()
        self.activateWindow()
        self._frames.start()

    def close_panel(self) -> None:
        if self.isVisible():
            self._frames.stop()
            self.hide()
            self.closed.emit()

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.WindowDeactivate:
            self.close_panel()
        return super().event(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_panel()

    def set_dress(self, dress: Dress) -> None:
        if dress != self.dress:
            self.dress, self._base = dress, None
            self.update()

    def refresh(self) -> None:
        """Something it shows is new: draw the still part again."""
        if self.isVisible():
            self._base = None
            height = int(self._layout()["height"]) + AIR * 2
            if height != self.height():
                self.resize(self.width(), height)
            self.update()

    # ── frames, only while open ──────────────────────────────────────
    def _on_frame(self) -> None:
        now = _time.monotonic()
        dt, self._last = min(0.05, now - self._last), now
        if now - self._asked >= STATS_EVERY:
            self._asked = now
            self.needs_readings.emit()
        coming = not (abs(self._in.value - 1) < 0.002 and abs(self._in.velocity) < 0.01)
        self._in.step(dt)
        moving = False
        for name, value in self._readings().items():
            meter = self._meters.setdefault(name, Spring(0.0, 90, 17))
            meter.target = value
            meter.step(dt)
            moving = moving or not (abs(meter.target - meter.value) < 0.002 and abs(meter.velocity) < 0.002)
        if coming:
            self.update()
            return
        areas = self._layout()
        if moving:
            self.update(self._on_window(areas["pc"]))
        info = self._music()[0]
        if info is not None and info.playing:
            self.update(self._on_window(areas["music"]))

    def _readings(self) -> Dict[str, float]:
        gpu = self.stats.get("gpu") or {}
        found = {"cpu": self.stats.get("cpu"), "ram": self.stats.get("ram"), "gpu": gpu.get("util"), "disk": self.stats.get("disk")}
        return {name: float(value) / 100 for name, value in found.items() if value is not None}

    @staticmethod
    def _on_window(area: QRectF) -> QRect:
        return area.translated(AIR, AIR).toAlignedRect()

    # ── places ───────────────────────────────────────────────────────
    def _layout(self) -> Dict[str, QRectF]:
        """The panes, from the corner of the glass."""
        weeks = len(month_weeks(self.shown.year, self.shown.month))
        right, wide = PAD + LEFT_WIDE + GAP, WIDTH - PAD * 2 - GAP - LEFT_WIDE
        sound = 58 + 38 * (1 + min(MIXER_MOST, len(self.sounds)))
        height = max(82 + 34 * 6 + GAP + 146, 150 + GAP + 116 + GAP + sound)
        calendar_tall = max(82 + 34 * weeks, height - GAP - 146)
        return {
            "calendar": QRectF(PAD, PAD, LEFT_WIDE, calendar_tall),
            "pc": QRectF(PAD, PAD + calendar_tall + GAP, LEFT_WIDE, height - calendar_tall - GAP),
            "weather": QRectF(right, PAD, wide, 150),
            "music": QRectF(right, PAD + 150 + GAP, wide, 116),
            "sound": QRectF(right, PAD + 150 + GAP + 116 + GAP, wide, height - 150 - 116 - GAP * 2),
            "height": height + PAD * 2,
        }

    # ── painting ─────────────────────────────────────────────────────
    def paintEvent(self, event) -> None:
        areas = self._layout()
        if self._base is None:
            self._hot = {}
            size = (self.width(), self.height())
            body = QRectF(AIR, AIR, WIDTH, areas["height"])

            def draw(p: QPainter) -> None:
                shadow(p, size, body, 30, self.dress)
                glass(p, body, 30, self.dress, 0.26, 0.97)
                p.translate(AIR, AIR)
                self._paint_calendar(p, areas["calendar"])
                self._paint_weather(p, areas["weather"])
                tile(p, areas["pc"])
                tile(p, areas["sound"])
                self._paint_sound(p, areas["sound"])

            self._base = still(size, self.devicePixelRatioF(), draw)
        p = start_painting(self)
        k = self._in.value
        if k < 0.995:                                         # it grows out of the clock
            p.setOpacity(max(0.0, min(1.0, k * 1.4)))
            corner = QPointF(self.width() - AIR - 60, AIR)
            size = 0.9 + 0.1 * k
            p.translate(corner)
            p.scale(size, size)
            p.translate(-corner)
        p.drawPixmap(0, 0, self._base)
        p.translate(AIR, AIR)
        self._paint_pc(p, areas["pc"])
        self._paint_music(p, areas["music"])
        if self._over in self._hot and not self._over.startswith("volume:"):
            hover_light(p, self._hot[self._over], 1.0, 10)
        p.end()

    def _title(self, p: QPainter, area: QRectF, text: str) -> None:
        write(p, QRectF(area.left() + 16, area.top() + 10, area.width() - 32, 24), text, sans(14, Weight.Bold), INK)

    def _paint_calendar(self, p: QPainter, area: QRectF) -> None:
        tile(p, area)
        today = date.today()
        write(p, QRectF(area.left() + 16, area.top() + 12, 170, 28), f"{MONTHS[self.shown.month - 1].capitalize()}", sans(18, Weight.Bold), INK)
        after = area.left() + 22 + text_width(MONTHS[self.shown.month - 1].capitalize(), sans(18, Weight.Bold))
        write(p, QRectF(after, area.top() + 13, 60, 28), str(self.shown.year), sans(15), DIM)
        for name, x in (("previous_month", area.right() - 70), ("next_month", area.right() - 40)):
            box = QRectF(x, area.top() + 12, 28, 28)
            self._hot[name] = box
            sign, c = (-1 if name == "previous_month" else 1), box.center()
            pen = p.pen()
            pen.setWidthF(2.0)
            pen.setColor(QColor(DIM))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawLine(QPointF(c.x() - 2.5 * sign, c.y() - 5), QPointF(c.x() + 2.5 * sign, c.y()))
            p.drawLine(QPointF(c.x() + 2.5 * sign, c.y()), QPointF(c.x() - 2.5 * sign, c.y() + 5))
        weeks = month_weeks(self.shown.year, self.shown.month)
        cell, top = (area.width() - 24) / 7, area.top() + 72
        tall = min(50.0, (area.height() - 82) / len(weeks))
        for i, initial in enumerate(INITIALS):
            write(p, QRectF(area.left() + 12 + i * cell, area.top() + 46, cell, 22), initial, sans(12, Weight.Bold), FAINT, CENTRE)
        for row, week in enumerate(weeks):
            for i, day in enumerate(week):
                if not day:
                    continue
                box = QRectF(area.left() + 12 + i * cell, top + row * tall, cell, tall)
                now = (day, self.shown.month, self.shown.year) == (today.day, today.month, today.year)
                if now:
                    c, r = box.center(), 15.0
                    art.glow(p, c, 30, self.dress.colours[0], 0.5)
                    fill = QLinearGradient(c.x() - r, c.y() - r, c.x() + r, c.y() + r)
                    fill.setColorAt(0, self.dress.colours[0].lighter(125))
                    fill.setColorAt(1, self.dress.colours[1 % len(self.dress.colours)])
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(fill)
                    p.drawEllipse(c, r, r)
                write(p, box, str(day), sans(14, Weight.Bold if now else Weight.Medium), "#ffffff" if now else INK if i < 5 else DIM, CENTRE)
                if date(self.shown.year, self.shown.month, day) in self.busy_days:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor("#ffffff") if now else self.dress.colours[1 % len(self.dress.colours)].lighter(130))
                    p.drawEllipse(QPointF(box.center().x(), box.center().y() + 11.5), 1.9, 1.9)

    def _paint_weather(self, p: QPainter, area: QRectF) -> None:
        shape = art.squircle(area, 20)
        w = self.weather
        p.save()
        p.setClipPath(shape, Qt.ClipOperation.IntersectClip)
        if w:
            art.sky(p, area, w.get("scene", "clear"), bool(w.get("is_day", True)), 2.2)
            shade = QLinearGradient(area.topLeft(), area.bottomLeft())
            shade.setColorAt(0, QColor(8, 6, 20, 30))
            shade.setColorAt(1, QColor(8, 6, 20, 150))
            p.fillRect(area, shade)
        else:
            p.fillRect(area, alpha("#ffffff", 0.06))
        p.restore()
        art.glass_edge(p, shape, area, 0.7)
        if not w or w.get("temp") is None:
            write(p, area, "Sem previsão agora", sans(14), DIM, CENTRE)
            return
        write(p, QRectF(area.left() + 16, area.top() + 8, 110, 60), f"{round(w['temp'])}°", tight(50), "#ffffff")
        x = area.left() + 24 + text_width(f"{round(w['temp'])}°", tight(50))
        write(p, QRectF(x, area.top() + 14, area.right() - x - 12, 24), str(w.get("desc", "")).capitalize(), sans(15, Weight.Bold), "#ffffff")
        about = str(w.get("city", ""))
        if w.get("max") is not None and w.get("min") is not None:
            about += f", {round(w['min'])}° a {round(w['max'])}°"
        write(p, QRectF(x, area.top() + 36, area.right() - x - 12, 22), about.strip(", "), sans(13), "#e4e0f2")
        days = (w.get("days") or [])[1:6]
        cell = (area.width() - 20) / max(1, len(days))
        for i, day in enumerate(days):
            box = QRectF(area.left() + 10 + i * cell, area.top() + 76, cell, 66)
            write(p, QRectF(box.left(), box.top(), cell, 16), str(day["name"])[:3], sans(12, Weight.Bold), "#e4e0f2", CENTRE)
            art.weather_mark(p, QRectF(box.center().x() - 12, box.top() + 17, 24, 24), day["scene"], True, 1.0 + i)
            write(p, QRectF(box.left(), box.top() + 43, cell, 18), f"{round(day['max'])}°", sans(13, Weight.Bold), "#ffffff", CENTRE)

    def _paint_music(self, p: QPainter, area: QRectF) -> None:
        info, cover, colour = self._music()
        colour = QColor(colour or self.dress.colours[0])
        tile(p, area, colour=colour if info is not None else "#ffffff", strength=0.16 if info is not None else 0.06)
        if info is None:
            write(p, area, "Nada tocando agora", sans(14), DIM, CENTRE)
            for name in ("previous", "play_pause", "next", "big_lyrics"):
                self._hot.pop(name, None)
            return
        now = _time.monotonic()
        box = QRectF(area.left() + 14, area.top() + 14, 88, 88)
        if cover is not None:
            p.save()
            p.setClipPath(art.squircle(box, 16), Qt.ClipOperation.IntersectClip)
            p.drawPixmap(box, cover, QRectF(cover.rect()))
            p.restore()
        else:
            tile(p, box, 16, 0.1)
            paint_icon(p, "music", box.adjusted(28, 28, -28, -28), QColor(INK))
        left = box.right() + 14
        write(p, QRectF(left, area.top() + 12, area.right() - left - 46, 24), info.title, sans(15.5, Weight.Bold), "#ffffff")
        write(p, QRectF(left, area.top() + 33, area.right() - left - 46, 20), info.artist, sans(13), DIM)
        if info.playing:
            art.equaliser(p, QRectF(area.right() - 38, area.top() + 18, 20, 16), now, [colour.lighter(130), self.dress.colours[1 % len(self.dress.colours)]])
        for i, (name, icon) in enumerate((("previous", "previous"), ("play_pause", "pause" if info.playing else "play"), ("next", "next"))):
            spot = QRectF(left - 6 + i * 36, area.top() + 54, 32, 28)
            self._hot[name] = spot
            paint_icon(p, icon, QRectF(spot.center().x() - 9, spot.center().y() - 9, 18, 18), QColor("#ffffff"))
        words = QRectF(area.right() - 14 - 92, area.top() + 55, 92, 26)
        self._hot["big_lyrics"] = words
        p.fillPath(art.squircle(words, 13), alpha("#ffffff", 0.13))
        write(p, words, "Letra grande", sans(12.5, Weight.DemiBold), "#ffffff", CENTRE)
        at = info.position_ms(now)
        if info.duration_ms:
            write(p, QRectF(left, area.bottom() - 28, 40, 16), clock_of(at), sans(11.5), DIM, LEFT)
            write(p, QRectF(area.right() - 54, area.bottom() - 28, 40, 16), clock_of(info.duration_ms), sans(11.5), DIM, RIGHT)
            art.progress_wave(p, QRectF(left + 38, area.bottom() - 28, area.right() - left - 90, 16), at / info.duration_ms, now, colour.lighter(135), 1.0 if info.playing else 0.0)

    def _paint_sound(self, p: QPainter, area: QRectF) -> None:
        self._title(p, area, "Volume")
        level, muted = self.master
        rows = [("volume:", "Computador", "", level, muted)] + [(f"volume:{s.name}", s.name[:1].upper() + s.name[1:], s.program, s.level, s.muted) for s in self.sounds[:MIXER_MOST]]
        for i, (key, name, program, value, silent) in enumerate(rows):
            y = area.top() + 42 + i * 38
            box = QRectF(area.left() + 14, y + 5, 24, 24)
            if program or i:
                paint_program(p, box, program, name, self.dress)
            else:
                paint_icon(p, "volume", box.adjusted(2, 2, -2, -2), QColor(INK))
            write(p, QRectF(box.right() + 10, y, 96, 34), name, sans(13.5, Weight.DemiBold), INK)
            track = QRectF(area.left() + 150, y + 12, area.width() - 150 - 52, 10)
            self._hot[key] = track.adjusted(-8, -11, 8, 11)
            p.fillPath(art.squircle(track, 5), alpha("#ffffff", 0.13))
            done = QRectF(track.left(), track.top(), max(10.0, track.width() * value / 100), 10)
            fill = QLinearGradient(track.topLeft(), track.topRight())
            fill.setColorAt(0, self.dress.colours[0])
            fill.setColorAt(1, self.dress.colours[1 % len(self.dress.colours)])
            p.save()
            p.setOpacity(p.opacity() * (0.35 if silent else 1.0))
            p.fillPath(art.squircle(done, 5), fill)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(QPointF(done.right() - 2, done.center().y()), 7, 7)
            p.restore()
            write(p, QRectF(area.right() - 48, y, 34, 34), "mudo" if silent else str(value), sans(12.5, Weight.DemiBold), DIM, RIGHT)

    def _paint_pc(self, p: QPainter, area: QRectF) -> None:
        gpu = self.stats.get("gpu") or {}
        shown = [("cpu", "CPU"), ("gpu", "Placa"), ("ram", "RAM")] if gpu else [("cpu", "CPU"), ("ram", "RAM"), ("disk", "Disco")]
        self._title(p, area, "Seu PC")
        if gpu.get("temp"):
            write(p, QRectF(area.right() - 130, area.top() + 10, 114, 24), f"placa a {gpu['temp']:.0f}°", sans(12.5), DIM, RIGHT)
        cell, side = area.width() / 3, 64.0
        for i, (key, name) in enumerate(shown):
            meter = self._meters.get(key)
            value = max(0.0, min(1.0, meter.value)) if meter is not None else 0.0
            c = QPointF(area.left() + cell * (i + 0.5), area.top() + 42 + side / 2)
            circle = QRectF(c.x() - side / 2, c.y() - side / 2, side, side)
            hot = QColor("#ff5c6e") if value > 0.9 else self.dress.colours[i % len(self.dress.colours)]
            ring(p, circle, value, [hot, art.shift_hue(hot, 30)], 6.0)
            write(p, circle, f"{value * 100:.0f}" if self.stats else "", tight(21), INK, CENTRE)
            write(p, QRectF(circle.left() - 12, circle.bottom() + 6, side + 24, 18), name, sans(12.5, Weight.DemiBold), DIM, CENTRE)

    # ── mouse ────────────────────────────────────────────────────────
    def _name_at(self, pos: QPointF) -> str:
        at = pos - QPointF(AIR, AIR)
        return next((name for name, area in self._hot.items() if area.contains(at)), "")

    def mouseMoveEvent(self, event) -> None:
        if self._held:
            self._slide(event.position())
            return
        over = self._name_at(event.position())
        if over != self._over:
            self._over = over
            self.setCursor(Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.ArrowCursor)
            self.update()

    def mousePressEvent(self, event) -> None:
        name = self._name_at(event.position())
        if name.startswith("volume:"):
            self._held = name
            self._slide(event.position())
        elif name in ("previous_month", "next_month"):
            self.turn_month(-1 if name == "previous_month" else 1)
        elif name == "big_lyrics":
            self.close_panel()
            self.lyrics.emit()
        elif name:
            self.media.emit(name)

    def mouseReleaseEvent(self, event) -> None:
        self._held = ""

    def turn_month(self, by: int) -> None:
        month = self.shown.month - 1 + by
        self.shown = date(self.shown.year + month // 12, month % 12 + 1, 1)
        self.refresh()

    def _slide(self, pos: QPointF) -> None:
        track = self._hot[self._held].adjusted(8, 0, -8, 0)
        level = round(100 * max(0.0, min(1.0, (pos.x() - AIR - track.left()) / track.width())))
        name = self._held[len("volume:"):]
        if name:
            if any(s.name == name and s.level == level for s in self.sounds):
                return
            self.sounds = [AppSound(s.name, s.program, level, False) if s.name == name else s for s in self.sounds]
            self.app_volume.emit(name, level)
        elif level != self.master[0]:
            self.master = (level, False)
            self.master_volume.emit(level / 100)
        self.refresh()

    @property
    def dragging(self) -> bool:
        """The hand is on a volume: what Windows says about it can wait."""
        return bool(self._held)
