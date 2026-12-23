"""Two things to look at inside the island: the look back in slides and the trophies."""

from __future__ import annotations

import calendar
import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Dict, List, Sequence, Tuple

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QLinearGradient, QPen

from jarvis.utils.life_log import Trophy, spoken_minutes
from desktop_app import island_art as art
from desktop_app import island_pet as pet
from desktop_app.dxs_ui import CENTRE, MUTED, TEXT, TEXT2, Living, paint_icon, start_painting, write
from desktop_app.island_art import Weight, alpha, ease_out, sans, tight

SLIDE_SECONDS = 4.2
MONTHS = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")


@dataclass(frozen=True)
class Slide:
    small: str                 # over the number
    big: str                   # the number, or a word
    under: str
    tones: Tuple[str, str]
    bars: Tuple[Tuple[str, int], ...] = ()
    count: int = 0             # when > 0 ``big`` is this number counting up


def period_of(when: str, today: date) -> Tuple[date, date, str]:
    if "ano" in when:
        return today.replace(month=1, day=1), today, f"Seu {today.year}"
    if "passado" in when:
        last = today.replace(day=1) - timedelta(days=1)
        return last.replace(day=1), last, f"Seu {MONTHS[last.month - 1]}"
    return today.replace(day=1), min(today, today.replace(day=calendar.monthrange(today.year, today.month)[1])), f"Seu {MONTHS[today.month - 1]}"


def slides_for(data: Dict[str, Any], title: str) -> List[Slide]:
    """Only what there is to tell; nothing is made up for an empty month."""
    slides = [Slide("Retrospectiva", title, f"{data['days']} dia{'s' if data['days'] != 1 else ''} com o Jarvis", ("#7a5cff", "#d946ef"))]
    if data.get("musicas"):
        singers = data.get("musicas_por")
        slides.append(Slide("Você pediu", "", "músicas", ("#ff5c8a", "#ff7a3d"), count=data["musicas"]))
        if singers:
            slides.append(Slide("Quem mais tocou", singers.most_common(1)[0][0], "", ("#1ed760", "#0f9b8e"), tuple(singers.most_common(4))))
    if data.get("jogo"):
        games = data.get("jogo_por")
        slides.append(Slide("Você jogou", spoken_minutes(data["jogo"]), f"mais em {games.most_common(1)[0][0]}" if games else "", ("#00c2ff", "#7a5cff"),
                            tuple(games.most_common(3)) if games and len(games) > 1 else ()))
    if data.get("tarefas"):
        slides.append(Slide("Você terminou", "", "tarefas" if data["tarefas"] != 1 else "tarefa", ("#4aa8ff", "#3565f0"), count=data["tarefas"]))
    if data.get("pedidos"):
        slides.append(Slide("Você me pediu", "", "coisas. Valeu pela companhia!", ("#ffb224", "#ff5c8a"), count=data["pedidos"]))
    return slides


class LookBack(Living):
    """The slides, one after another. A click goes to the next."""

    FRAME_MS = 16

    def __init__(self, slides: Sequence[Slide], accent: QColor, width: int, parent=None):
        super().__init__(parent)
        self.slides, self.accent = list(slides), QColor(accent)
        self.index, self._since = 0, 0.0
        self.setFixedSize(width, 262)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def restart(self) -> None:
        self.index, self._since = 0, self.t()

    def mousePressEvent(self, event) -> None:
        back = event.position().x() < self.width() * 0.25
        self.index = max(0, self.index - 1) if back else min(len(self.slides) - 1, self.index + 1)
        self._since = self.t()
        self.update()

    def paintEvent(self, event) -> None:
        age = self.t() - self._since
        if age > SLIDE_SECONDS and self.index < len(self.slides) - 1:
            self.index, self._since, age = self.index + 1, self.t(), 0.0
        p = start_painting(self)
        self.paint_slide(p, self.index, age, self.t())
        p.end()

    def paint_slide(self, p, index: int, age: float, t: float) -> None:
        slide, r = self.slides[index], QRectF(0, 0, self.width(), self.height())
        shape, k = art.squircle(r, 26), ease_out(age / 0.55)
        wash = QLinearGradient(r.topLeft(), r.bottomRight())
        wash.setColorAt(0, QColor(slide.tones[0]).darker(135))
        wash.setColorAt(1, QColor(slide.tones[1]).darker(170))
        p.save()
        p.setClipPath(shape)
        p.fillRect(r, wash)
        for i in range(5):  # big soft rings turning behind the words
            at = QPointF(r.width() * (0.5 + 0.45 * math.sin(t * 0.3 + i * 1.3)), r.height() * (0.5 + 0.5 * math.cos(t * 0.23 + i * 2)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(alpha("#ffffff", 0.07), 14 - 2 * i))
            p.drawEllipse(at, 50 + 26 * i, 50 + 26 * i)
        width = (r.width() - 32 - 5 * (len(self.slides) - 1)) / len(self.slides)
        for i in range(len(self.slides)):  # like the stories of a phone
            bar = QRectF(16 + i * (width + 5), 13, width, 3.2)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(alpha("#ffffff", 0.28))
            p.drawRoundedRect(bar, 1.6, 1.6)
            done = 1.0 if i < index else min(1.0, age / SLIDE_SECONDS) if i == index else 0.0
            p.setBrush(QColor("#ffffff"))
            p.drawRoundedRect(QRectF(bar.x(), bar.y(), bar.width() * done, bar.height()), 1.6, 1.6)
        top = 34 if slide.bars else 58
        p.setOpacity(k)
        write(p, QRectF(0, top + 12 * (1 - k), r.width(), 24), slide.small, sans(16, Weight.DemiBold), alpha("#ffffff", 0.85), CENTRE)
        big = f"{round(slide.count * ease_out(age / 1.3)):,}".replace(",", ".") if slide.count else slide.big
        size = 72.0 if slide.count else 50.0
        while size > 22 and art.text_width(big, tight(size)) > r.width() - 48:
            size -= 2
        pop = 0.82 + 0.18 * ease_out((age - 0.08) / 0.5)
        middle = QPointF(r.width() / 2, top + 68)
        p.save()
        p.translate(middle)
        p.scale(pop, pop)
        write(p, QRectF(-r.width() / 2, -44, r.width(), 88), big, tight(size), "#ffffff", CENTRE)
        p.restore()
        late = ease_out((age - 0.35) / 0.5)
        p.setOpacity(late)
        write(p, QRectF(20, top + 112, r.width() - 40, 24), slide.under, sans(17, Weight.DemiBold), "#ffffff", CENTRE)
        most = max((value for _, value in slide.bars), default=1) or 1
        for i, (name, value) in enumerate(slide.bars):
            grown = ease_out((age - 0.45 - 0.14 * i) / 0.7)
            y = r.height() - 26 * (len(slide.bars) - i) - 12
            p.setOpacity(max(0.0, grown))
            write(p, QRectF(26, y, 150, 20), name, sans(13, Weight.DemiBold), "#ffffff")
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(alpha("#ffffff", 0.9 if i == 0 else 0.5))
            p.drawRoundedRect(QRectF(184, y + 5, max(8.0, (r.width() - 214) * value / most * grown), 10), 5, 5)
        p.setOpacity(1.0)
        if not slide.bars:
            pet.paint(p, QPointF(r.width() - 44, r.height() - 16), 1.7, t, art.companions(self.accent), "joy" if age < 1.6 else "dance")
        p.restore()


class TrophyShelf(Living):
    """Every trophy: lit when won, with how far along the others are."""

    ROW, COLUMNS = 62, 2

    def __init__(self, trophies: Sequence[Tuple[Trophy, str, float]], width: int, parent=None):
        super().__init__(parent)
        self.trophies = sorted(trophies, key=lambda item: (not item[1], -item[2]))
        self.setFixedSize(width, self.ROW * -(-len(self.trophies) // self.COLUMNS))

    def paintEvent(self, event) -> None:
        p, t, width = start_painting(self), self.t(), self.width() / self.COLUMNS
        for i, (trophy, day, done) in enumerate(self.trophies):
            r = QRectF(i % self.COLUMNS * width + 2, i // self.COLUMNS * self.ROW + 2, width - 8, self.ROW - 8)
            p.fillPath(art.squircle(r, 16), alpha("#ffb224" if day else "#ffffff", 0.13 if day else 0.05))
            at = QPointF(r.left() + 27, r.center().y())
            if day:
                art.glow(p, at, 26, QColor("#ffb224"), 0.45 + 0.15 * math.sin(t * 2 + i))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#ffb224") if day else alpha("#ffffff", 0.1))
            p.drawEllipse(at, 16, 16)
            paint_icon(p, "check" if day else "spark", QRectF(at.x() - 8, at.y() - 8, 16, 16), "#3a2200" if day else MUTED, 2.2)
            if not day and done > 0:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor("#ffb224"), 2.4, cap=Qt.PenCapStyle.RoundCap))
                p.drawArc(QRectF(at.x() - 16, at.y() - 16, 32, 32), 90 * 16, -int(360 * 16 * done))
            write(p, QRectF(r.left() + 52, r.top() + 8, r.width() - 58, 20), trophy.title, sans(14, Weight.Bold), TEXT if day else TEXT2)
            write(p, QRectF(r.left() + 52, r.top() + 27, r.width() - 58, 18), trophy.text, sans(12), TEXT2 if day else MUTED)
        p.end()
