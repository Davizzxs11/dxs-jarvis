"""The words of the song over the whole screen, in the colours of its cover (DXS edition).

Each line becomes a poster: its words fill the width, arrive as they are sung
and leave together. Everything heavy is drawn once per line, a frame only
places pictures. A click or Esc closes it, and nothing runs while it is closed.
"""

from __future__ import annotations

import math
import time as _time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetricsF, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPixmap, QRadialGradient
from PyQt6.QtWidgets import QWidget

from jarvis.utils.lyrics import Line, line_at
from desktop_app import island_art as art
from desktop_app.desk_glass import still
from desktop_app.dxs_ui import CENTRE, RIGHT, paint_icon, start_painting, write
from desktop_app.island_art import Weight, alpha, ease_out, sans, text_width, tight

LOOKS = ("poster", "left", "tilt", "steps")     # each line takes the next one
LEAVE = 0.34                                    # seconds a line takes to go
ARRIVE = 0.42                                   # and each word to come
FRAME_MS = 33
ROW = 0.86                                      # height of a row, for a font of 1
ACCENTS = set("ÁÀÂÃÉÊÍÓÔÕÚÜ")                   # these need air above them
FAR = 12_000                                    # a silence this long shows how much is left of it


@dataclass
class Word:
    text: str
    picture: QPixmap
    place: QRectF                               # where it rests, in the poster
    start: float                                # when it is sung, 0 to 1 of the line
    turn: float                                 # degrees it comes from


def rows_of(words: Sequence[str], ratio: float) -> List[List[str]]:
    """Split a line in rows of similar length, as many as suit a screen ``ratio`` times wider than tall."""
    letters = sum(map(len, words)) + len(words) - 1
    count = max(1, min(4, len(words), round(math.sqrt(letters / (ratio * 2.6)))))
    rows, row, left = [], [], letters
    for i, word in enumerate(words):
        row.append(word)
        remaining = count - len(rows)
        so_far = len(" ".join(row))
        if remaining > 1 and len(words) - i - 1 >= remaining - 1 and (so_far >= left / remaining * 0.86 or len(words) - i - 1 == remaining - 1):
            rows.append(row)
            left -= so_far + 1
            row = []
    return rows + ([row] if row else [])


def sung_at(words: Sequence[str]) -> List[float]:
    """When each word starts, 0 to 1: longer words take longer, and the last ones finish before the line does."""
    weights = [len(word) + 1.6 for word in words]
    total, starts, so_far = sum(weights), [], 0.0
    for weight in weights:
        starts.append(so_far / total * 0.82)
        so_far += weight
    return starts


class Poster:
    """One line laid out for the screen, its words already drawn."""

    def __init__(self, text: str, look: str, area: QRectF, ratio: float, light: QColor):
        self.look, self.area = look, area
        self.words: List[Word] = []
        rows = rows_of(text.upper().split(), area.width() / area.height())
        fitted = []
        for row in rows:                        # every row fills the width, up to a height that still looks well
            wide = QFontMetricsF(tight(100)).horizontalAdvance(" ".join(row))
            fitted.append(min(area.width() / wide * 100, area.height() * (0.74 if len(rows) == 1 else 0.52)))
        air = [0.13 if number and ACCENTS & set("".join(row)) else 0.0 for number, row in enumerate(rows)]
        tall = sum(size * (ROW + over) for size, over in zip(fitted, air))
        shrink = min(1.0, area.height() / tall) if tall else 1.0
        words = [word for row in rows for word in row]
        starts, index = sung_at(words), 0
        loud = max(range(len(words)), key=lambda i: (len(words[i]), i)) if len(words) > 1 else -1      # the one in colour
        y = area.center().y() - tall * shrink / 2
        for number, (row, size) in enumerate(zip(rows, fitted)):
            size *= shrink
            y += size * air[number]
            font = tight(size)
            metrics = QFontMetricsF(font)
            space = metrics.horizontalAdvance(" ")
            wide = metrics.horizontalAdvance(" ".join(row))
            x = area.left() if look == "left" else area.center().x() - wide / 2
            if look == "steps":
                x = area.left() + (area.width() - wide) * (number / max(1, len(rows) - 1) if len(rows) > 1 else 0.5)
            for word in row:
                w = metrics.horizontalAdvance(word)
                edge = size * 0.12
                box = QRectF(x - edge, y - edge, w + edge * 2, size * ROW + edge * 2)

                def draw(p: QPainter, word=word, font=font, size=size, edge=edge, box=box, lit=index == loud) -> None:
                    path = QPainterPath()
                    path.setFillRule(Qt.FillRule.WindingFill)
                    path.addText(edge, edge + size * 0.79, font, word)
                    p.fillPath(path.translated(0, size * 0.03), QColor(0, 0, 0, 90))
                    fill = QLinearGradient(0, edge, 0, box.height() - edge)
                    fill.setColorAt(0, art.blend(QColor("#ffffff"), light, 0.55 if lit else 0.0))
                    fill.setColorAt(1, light if lit else art.blend(QColor("#ffffff"), light, 0.22))
                    p.fillPath(path, fill)

                self.words.append(Word(word, still((math.ceil(box.width()), math.ceil(box.height())), ratio, draw), box, starts[index], (-1) ** index * (5 + index * 3 % 7)))
                x += w + space
                index += 1
            y += size * ROW

    def paint(self, p: QPainter, fraction: float, seconds: float, leaving: float, beat: float) -> None:
        """``fraction`` of the line sung over ``seconds``; ``leaving`` 0 to 1 once the next one took over."""
        c = self.area.center()
        p.save()
        if self.look == "tilt":
            p.translate(c)
            p.rotate(-5.0)
            p.translate(-c)
        grow = 1 + 0.035 * fraction + 0.012 * beat + 0.3 * leaving * leaving
        p.translate(c)
        p.scale(grow, grow)
        p.translate(-c)
        for word in self.words:
            since = (fraction - word.start) * seconds
            if since <= 0:
                continue
            k = min(1.0, since / ARRIVE)
            come = ease_out(k)
            over = math.sin(min(1.0, k * 1.15) * math.pi) * 0.09     # a little more than its size, then back
            p.setOpacity(min(1.0, k * 2.6) * (1 - leaving))
            if k < 1:
                at = word.place.center() + QPointF(0, (1 - come) * word.place.height() * 0.55)
                size = 0.62 + 0.38 * come + over
                p.save()
                p.translate(at)
                p.rotate(word.turn * (1 - come))
                p.scale(size, size)
                p.drawPixmap(QPointF(-word.place.width() / 2, -word.place.height() / 2), word.picture)
                p.restore()
            else:
                p.drawPixmap(word.place.topLeft(), word.picture)
        p.restore()


class BigLyrics(QWidget):
    media = pyqtSignal(str)
    closed = pyqtSignal()

    def __init__(self, music: Callable[[], tuple], lines: Callable[[], Optional[List[Line]]], beat: Callable[[], float] = lambda: 0.0,
                 size: Tuple[int, int] = (0, 0)):
        """``music`` gives (song or None, Cover); ``lines`` the words, None while they are being fetched."""
        super().__init__()
        self._music, self._lines, self._beat = music, lines, beat
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMouseTracking(True)
        screen = QGuiApplication.primaryScreen()
        if any(size):
            self.resize(*size)
        elif screen is not None:
            self.setGeometry(screen.geometry())
        self._back: Dict[object, QPixmap] = {}
        self._backs: List[object] = []                      # the cover before and the one now
        self._changed = 0.0
        self._poster: Optional[Tuple[tuple, Poster]] = None
        self._old: Optional[Tuple[Poster, float]] = None
        self._hot: Dict[str, QRectF] = {}
        self._moved = 0.0                                   # when the mouse moved, to show the buttons
        self._born = 0.0
        self._clock = QTimer(self)
        self._clock.setInterval(FRAME_MS)
        self._clock.timeout.connect(self.update)

    def open(self) -> None:
        self._born = self._moved = _time.monotonic()
        self.show()
        self.raise_()
        self.activateWindow()
        self._clock.start()

    def closeEvent(self, event) -> None:
        self._clock.stop()
        self._back.clear()
        self._backs, self._poster, self._old = [], None, None
        self.closed.emit()
        super().closeEvent(event)

    # ── the background ───────────────────────────────────────────────
    def _backdrop(self, key: object, blur: Optional[QPixmap], colours: Sequence[QColor]) -> QPixmap:
        """The cover as light, darkened. Drawn once per song, at half size: it is a blur anyway."""
        if key not in self._back:
            size = (self.width() // 2, self.height() // 2)

            def draw(p: QPainter) -> None:
                area = QRectF(0, 0, *size)
                p.fillRect(area, QColor("#07050f"))
                if blur is not None:
                    side = max(size) * 1.1
                    p.setOpacity(0.9)
                    p.drawPixmap(QRectF((size[0] - side) / 2, (size[1] - side) / 2, side, side), blur, QRectF(blur.rect()))
                    p.setOpacity(1.0)
                for i, colour in enumerate(colours):
                    art.glow(p, QPointF(size[0] * (0.12 + 0.38 * i), size[1] * (0.2 + 0.62 * (i % 2))), size[0] * 0.5, colour, 0.5)
                shade = QRadialGradient(area.center(), size[0] * 0.72)
                shade.setColorAt(0, QColor(6, 4, 14, 70))
                shade.setColorAt(1, QColor(6, 4, 14, 188))
                p.fillRect(area, shade)

            self._back = {k: v for k, v in self._back.items() if k in self._backs[-1:]}
            self._back[key] = still(size, 1.0, draw)
        return self._back[key]

    def _paint_back(self, p: QPainter, cover, now: float) -> None:
        key = getattr(cover, "key", None)
        if not self._backs or self._backs[-1] != key:
            self._backs = self._backs[-1:] + [key]
            self._changed = now
        area = QRectF(self.rect())
        fade = min(1.0, (now - self._changed) / 0.9) if len(self._backs) > 1 else 1.0
        if fade < 1 and self._backs[0] in self._back:
            p.drawPixmap(area, self._back[self._backs[0]], QRectF(self._back[self._backs[0]].rect()))
            p.setOpacity(fade)
        picture = self._backdrop(key, getattr(cover, "blur", None), getattr(cover, "colours", None) or [])
        p.drawPixmap(area, picture, QRectF(picture.rect()))
        p.setOpacity(1.0)

    # ── painting ─────────────────────────────────────────────────────
    def paintEvent(self, event) -> None:
        now = _time.monotonic()
        info, cover = self._music()
        p = start_painting(self)
        self._paint_back(p, cover, now)
        w, h = self.width(), self.height()
        self._hot = {}
        colours = getattr(cover, "colours", None) or art.companions(QColor("#8b5cf6"))
        lines = self._lines() if info is not None else []
        stage = QRectF(w * 0.07, h * 0.13, w * 0.86, h * 0.6)
        if info is None:
            self._say(p, stage, "Nada tocando", "Põe uma música que a letra aparece aqui")
        elif lines is None:
            self._say(p, stage, "Procurando a letra", info.title)
        elif not lines:
            self._say(p, stage, info.title, "Essa não tem letra sincronizada")
        else:
            self._paint_words(p, stage, info, lines, colours, now)
        if info is not None:
            self._paint_player(p, info, cover, colours, now)
        born = min(1.0, (now - self._born) / 0.5)
        if born < 1:                                        # the lights go down before the words come
            p.fillRect(self.rect(), QColor(5, 3, 12, int(255 * (1 - ease_out(born)))))
        p.end()

    @staticmethod
    def _say(p: QPainter, area: QRectF, title: str, about: str) -> None:
        size = min(area.height() * 0.24, area.width() / max(1.0, text_width(title.upper(), tight(100))) * 100)
        write(p, QRectF(area.left(), area.center().y() - size, area.width(), size), title.upper(), tight(size), "#ffffff", CENTRE)
        write(p, QRectF(area.left(), area.center().y() + size * 0.18, area.width(), 40), about, sans(area.height() * 0.036), "#cfc9e2", CENTRE)

    def _paint_words(self, p: QPainter, stage: QRectF, info, lines: List[Line], colours: Sequence[QColor], now: float) -> None:
        at = info.position_ms(now)
        index, _ = line_at(lines, at)
        line = lines[index] if index >= 0 else None
        ahead = next((other for other in lines[index + 1:] if other.text), None)
        key = (info.title, index)
        if self._poster is None or self._poster[0] != key:
            if self._poster is not None and self._poster[1] is not None:
                self._old = (self._poster[1], now)
            number = sum(1 for other in lines[:max(0, index)] if other.text)
            self._poster = (key, Poster(line.text, LOOKS[number % len(LOOKS)], stage, self.devicePixelRatioF(), QColor(colours[0]).lighter(135)) if line and line.text else None)
        beat = self._beat()
        if self._old is not None:
            gone = (now - self._old[1]) / LEAVE
            if gone < 1:
                self._old[0].paint(p, 1.0, 9.0, gone, beat)
            else:
                self._old = None
        if self._poster[1] is not None:
            end = lines[index + 1].start_ms if index + 1 < len(lines) else line.start_ms + 5000
            seconds = max(0.6, min((end - line.start_ms) / 1000, 7.0))
            self._poster[1].paint(p, min(1.0, (at - line.start_ms) / 1000 / seconds), seconds, 0.0, beat)
        elif ahead is not None:
            self._paint_wait(p, stage, (ahead.start_ms - at) / 1000, colours, now)
        if ahead is not None and ahead.start_ms - at < FAR:
            font = sans(self.height() * 0.026, Weight.DemiBold)
            write(p, QRectF(stage.left(), stage.bottom() + self.height() * 0.035, stage.width(), self.height() * 0.05), ahead.text, font, alpha("#ffffff", 0.42), CENTRE)

    def _paint_wait(self, p: QPainter, stage: QRectF, left: float, colours: Sequence[QColor], now: float) -> None:
        """Between verses: three lights that go out as the words come near."""
        size = self.height() * 0.018
        for i in range(3):
            lit = max(0.0, min(1.0, left - i))
            c = QPointF(stage.center().x() + (i - 1) * size * 4, stage.center().y() + math.sin(now * 2.4 + i * 0.7) * size * 0.5)
            art.glow(p, c, size * 4, QColor(colours[i % len(colours)]), 0.5 * lit)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(alpha("#ffffff", 0.18 + 0.82 * lit))
            p.drawEllipse(c, size * (0.55 + 0.45 * lit), size * (0.55 + 0.45 * lit))

    def _paint_player(self, p: QPainter, info, cover, colours: Sequence[QColor], now: float) -> None:
        w, h = self.width(), self.height()
        side, left, bottom = h * 0.085, w * 0.04, h * 0.955
        box = QRectF(left, bottom - side, side, side)
        picture = getattr(cover, "picture", None)
        if picture is not None:
            p.save()
            p.setClipPath(art.squircle(box, side * 0.2))
            p.drawPixmap(box, picture, QRectF(picture.rect()))
            p.restore()
        x = box.right() + side * 0.24 if picture is not None else left
        write(p, QRectF(x, box.top() + side * 0.08, w * 0.3, side * 0.44), info.title, sans(side * 0.3, Weight.Bold), "#ffffff")
        write(p, QRectF(x, box.top() + side * 0.5, w * 0.3, side * 0.36), info.artist, sans(side * 0.22), "#cfc9e2")
        if info.duration_ms:
            at = info.position_ms(now)
            track = QRectF(w * 0.36, box.center().y() - 9, w * 0.28, 18)
            art.progress_wave(p, track, at / info.duration_ms, now, QColor(colours[0]).lighter(140), 1.0 if info.playing else 0.0)
            for text, area, align in ((f"{at // 60000}:{at // 1000 % 60:02d}", QRectF(track.left() - 70, track.top(), 58, 18), RIGHT),
                                      (f"{info.duration_ms // 60000}:{info.duration_ms // 1000 % 60:02d}", QRectF(track.right() + 12, track.top(), 60, 18), Qt.AlignmentFlag.AlignVCenter)):
                write(p, area, text, sans(14), "#cfc9e2", align)
        seen = max(0.0, min(1.0, 3.2 - (now - self._moved)))
        if seen <= 0 and info.playing:
            return
        p.setOpacity(1.0 if not info.playing else seen)
        for i, name in enumerate(("previous", "pause" if info.playing else "play", "next", "close")):
            c = QPointF(w * 0.96 - side * 0.32 - (3 - i) * side * 0.78, box.center().y())
            spot = QRectF(c.x() - side * 0.32, c.y() - side * 0.32, side * 0.64, side * 0.64)
            self._hot[{"pause": "play_pause", "play": "play_pause"}.get(name, name)] = spot
            p.fillPath(art.squircle(spot, side * 0.24), alpha("#ffffff", 0.13))
            paint_icon(p, name, spot.adjusted(side * 0.17, side * 0.17, -side * 0.17, -side * 0.17), QColor("#ffffff"))
        p.setOpacity(1.0)

    # ── mouse and keys ───────────────────────────────────────────────
    def mouseMoveEvent(self, event) -> None:
        self._moved = _time.monotonic()

    def mousePressEvent(self, event) -> None:
        name = next((name for name, area in self._hot.items() if area.contains(event.position())), "close")
        if name == "close":
            self.close()
        else:
            self.media.emit(name)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        elif event.key() == Qt.Key.Key_Space:
            self.media.emit("play_pause")
