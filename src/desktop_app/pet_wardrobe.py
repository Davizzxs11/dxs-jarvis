"""Pingo's wardrobe, inside the island: how grown he is and what he can wear."""

from __future__ import annotations

import math
from typing import Dict, Set

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPen

from jarvis.utils.life_log import TROPHIES, Growth
from desktop_app import island_art as art
from desktop_app import island_pet as pet
from desktop_app.dxs_ui import CENTRE, MUTED, TEXT, TEXT2, Living, start_painting, write
from desktop_app.island_art import Weight, alpha, ease_out, sans

_TITLES: Dict[str, str] = {trophy.key: trophy.title for trophy in TROPHIES}


class Wardrobe(Living):
    """A click dresses him. What a trophy gives stays grey until it is won."""

    chosen = pyqtSignal(str)
    COLUMNS, TILE, TOP = 4, 104, 104

    def __init__(self, growth: Growth, wearing: str, won: Set[str], accent: QColor, width: int, parent=None):
        super().__init__(parent)
        self.growth, self.wearing, self.won, self.accent = growth, wearing, won, QColor(accent)
        self.keys = list(pet.OUTFITS)
        self._over = -1
        self.setFixedSize(width, self.TOP + self.TILE * -(-len(self.keys) // self.COLUMNS))
        self.setMouseTracking(True)

    def owns(self, key: str) -> bool:
        needed = pet.trophy_for(key)
        return not needed or needed in self.won

    def tile(self, index: int) -> QRectF:
        wide = self.width() / self.COLUMNS
        return QRectF(index % self.COLUMNS * wide + 3, self.TOP + index // self.COLUMNS * self.TILE + 3, wide - 6, self.TILE - 6)

    def _at(self, pos) -> int:
        return next((i for i in range(len(self.keys)) if self.tile(i).contains(pos)), -1)

    def mouseMoveEvent(self, event) -> None:
        self._over = self._at(event.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._over >= 0 and self.owns(self.keys[self._over]) else Qt.CursorShape.ArrowCursor)

    def leaveEvent(self, event) -> None:
        self._over = -1
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        index = self._at(event.position())
        if index >= 0 and self.owns(self.keys[index]):
            self.wearing = self.keys[index]
            self.chosen.emit(self.wearing)

    def paintEvent(self, event) -> None:
        p, t, colours = start_painting(self), self.t(), art.companions(self.accent)
        g = self.growth
        pet.paint(p, QPointF(52, 88), 2.7, t, colours, "calm", self.wearing if self.wearing != "auto" else "nada", stage=g.stage)
        write(p, QRectF(112, 12, self.width() - 120, 26), g.name, sans(20, Weight.Bold), TEXT)
        said = f"Fase {g.stage} de {len(pet.SIZES)}, faltam {g.goal - g.points} pontos pra crescer" if g.goal else "Chegou na última fase"
        write(p, QRectF(112, 38, self.width() - 120, 20), said, sans(13), TEXT2)
        bar = QRectF(112, 66, self.width() - 128, 10)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(alpha("#ffffff", 0.12))
        p.drawRoundedRect(bar, 5, 5)
        done = (g.points / g.goal if g.goal else 1.0) * ease_out(t / 0.9)
        p.setBrush(colours[0].lighter(115))
        p.drawRoundedRect(QRectF(bar.x(), bar.y(), max(10.0, bar.width() * min(1.0, done)), 10), 5, 5)
        for i, key in enumerate(self.keys):
            r, mine, on = self.tile(i), self.owns(key), key == self.wearing
            arrived = ease_out((t - 0.04 * i) / 0.4)
            p.setOpacity(max(0.0, arrived) * (1.0 if mine else 0.45))
            shape = art.squircle(r, 18)
            p.fillPath(shape, alpha(colours[0] if on else "#ffffff", 0.3 if on else 0.13 if i == self._over and mine else 0.06))
            if on:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(alpha(colours[0].lighter(140), 0.9), 1.6))
                p.drawPath(shape)
            how = "joy" if i == self._over and mine else "calm"
            pet.paint(p, QPointF(r.center().x(), r.top() + 62 + 14 * (1 - arrived)), 1.5, t + i * 0.7, colours if mine else [QColor("#7d788c"), QColor("#5b566a")], how,
                      "natal" if key == "auto" else key)
            write(p, QRectF(r.left() + 2, r.bottom() - 33, r.width() - 4, 16), pet.OUTFITS[key], sans(12, Weight.DemiBold), TEXT if mine else MUTED, CENTRE)
            if not mine:
                write(p, QRectF(r.left() + 2, r.bottom() - 18, r.width() - 4, 14), _TITLES[pet.trophy_for(key)], sans(10), "#ffd166", CENTRE)
        p.setOpacity(1.0)
        p.end()


def evolution(stage: int, colours):
    """The badge of the tip that says he grew: he hops, with light turning behind him."""
    def paint(p, centre, size: float, age: float, t: float) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(8):
            angle = i * math.tau / 8 + t * 0.6
            at = centre + QPointF(math.cos(angle), math.sin(angle)) * size * (0.55 + 0.35 * ease_out(age / 0.6))
            p.setBrush(alpha("#ffe9a8", 0.35 + 0.35 * math.sin(t * 5 + i)))
            p.drawEllipse(at, 1.8, 1.8)
        art.glow(p, centre, size * 1.1, QColor("#ffd166"), 0.55)
        grown = stage if age > 0.55 else max(1, stage - 1)  # the old one, a flash, the new one
        flash = max(0.0, 1 - abs(age - 0.55) * 4)
        pet.paint(p, centre + QPointF(0, size * 0.42), size / 26, t, colours, "joy", stage=grown)
        if flash > 0:
            art.glow(p, centre, size * 1.6 * flash, QColor("#ffffff"), 0.95 * flash)
    return paint
