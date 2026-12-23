"""Pick a colour or mark an area on the screen (DXS edition).

The screen under the mouse is photographed once and shown still, so nothing
underneath reacts. The photo never leaves this window: what comes out is a
colour code, or the marked piece for the reader of ``jarvis.utils.ocr``.
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QGuiApplication, QImage, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QWidget

from desktop_app import island_art as art
from desktop_app.dxs_ui import CENTRE, start_painting, write
from desktop_app.island_art import Weight, alpha, sans

LOUPE, CELLS = 132, 11
SMALLEST = 8


class ScreenPicker(QWidget):
    colour_picked = pyqtSignal(str)
    area_picked = pyqtSignal(QPixmap)
    cancelled = pyqtSignal()

    def __init__(self, mode: str, photo: Optional[QPixmap] = None, parent=None):
        """``mode``: "colour" or "area"."""
        super().__init__(parent)
        self.mode = mode
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        self._photo = photo if photo is not None else screen.grabWindow(0)
        self._image: QImage = self._photo.toImage()
        self._ratio = self._photo.devicePixelRatio()
        self._mouse, self._from, self._done = QPoint(0, 0), None, False
        if photo is None:
            self.setGeometry(screen.geometry())
            self._mouse = self.mapFromGlobal(QCursor.pos())
        else:
            self.resize(round(photo.width() / self._ratio), round(photo.height() / self._ratio))

    def colour_at(self, pos: QPoint) -> QColor:
        x, y = int(pos.x() * self._ratio), int(pos.y() * self._ratio)
        return self._image.pixelColor(max(0, min(self._image.width() - 1, x)), max(0, min(self._image.height() - 1, y)))

    def _area(self) -> QRect:
        if self._from is None:
            return QRect()
        a, b = self._from, self._mouse
        return QRect(min(a.x(), b.x()), min(a.y(), b.y()), abs(a.x() - b.x()), abs(a.y() - b.y()))

    # ── events ───────────────────────────────────────────────────────
    def mouseMoveEvent(self, event) -> None:
        self._mouse = event.position().toPoint()
        self.update()

    def mousePressEvent(self, event) -> None:
        self._mouse = event.position().toPoint()
        if event.button() != Qt.MouseButton.LeftButton:
            self._leave()
        elif self.mode == "colour":
            self._done = True
            self.colour_picked.emit(self.colour_at(self._mouse).name().upper())
            self.close()
        else:
            self._from = self._mouse

    def mouseReleaseEvent(self, event) -> None:
        if self.mode != "area" or self._from is None:
            return
        self._mouse = event.position().toPoint()
        area = self._area()
        if min(area.width(), area.height()) < SMALLEST:
            self._from = None
            self.update()
            return
        self._done = True
        ratio = self._ratio
        piece = self._photo.copy(QRect(round(area.x() * ratio), round(area.y() * ratio), round(area.width() * ratio), round(area.height() * ratio)))
        piece.setDevicePixelRatio(1.0)
        self.area_picked.emit(piece)
        self.close()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._leave()

    def _leave(self) -> None:
        self._done = True
        self.cancelled.emit()
        self.close()

    def closeEvent(self, event) -> None:
        if not self._done:
            self._done = True
            self.cancelled.emit()
        super().closeEvent(event)

    # ── painting ─────────────────────────────────────────────────────
    def paintEvent(self, event) -> None:
        p = start_painting(self)
        p.drawPixmap(QRectF(self.rect()), self._photo, QRectF(self._photo.rect()))
        if self.mode == "colour":
            self._paint_loupe(p)
        else:
            shade, area = QPainterPath(), self._area()
            shade.addRect(QRectF(self.rect()))
            if not area.isEmpty():
                hole = QPainterPath()
                hole.addRect(QRectF(area))
                shade = shade.subtracted(hole)
            p.fillPath(shade, QColor(8, 5, 16, 120))
            if not area.isEmpty():
                p.setPen(QPen(QColor("#a78bfa"), 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(QRectF(area))
            else:
                self._paint_hint(p, "Arrasta em volta do texto. Esc cancela.")
        p.end()

    def _paint_hint(self, p, text: str) -> None:
        font = sans(16, Weight.DemiBold)
        width = art.text_width(text, font) + 44
        x = max(10.0, min(self.width() - width - 10, self._mouse.x() - width / 2))
        y = self._mouse.y() + 28 if self._mouse.y() < self.height() - 90 else self._mouse.y() - 68
        box = QRectF(x, y, width, 42)
        p.fillPath(art.squircle(box, 21), QColor(15, 11, 26, 235))
        write(p, box, text, font, "#f5f3ff", CENTRE)

    def _paint_loupe(self, p) -> None:
        colour, side = self.colour_at(self._mouse), LOUPE / CELLS
        x = self._mouse.x() + 24 if self._mouse.x() < self.width() - LOUPE - 40 else self._mouse.x() - LOUPE - 24
        y = self._mouse.y() + 24 if self._mouse.y() < self.height() - LOUPE - 80 else self._mouse.y() - LOUPE - 64
        box = QRectF(x, y, LOUPE, LOUPE)
        shape = art.squircle(box, 30)
        p.save()
        p.setClipPath(shape)
        half = CELLS // 2
        for i in range(CELLS):
            for j in range(CELLS):
                spot = QPoint(self._mouse.x() + i - half, self._mouse.y() + j - half)
                p.fillRect(QRectF(box.x() + i * side, box.y() + j * side, side + 0.6, side + 0.6), self.colour_at(spot))
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#ffffff") if colour.lightness() < 150 else QColor("#1a1030"), 2))
        p.drawRect(QRectF(box.x() + half * side, box.y() + half * side, side, side))
        p.setPen(QPen(colour, 5))
        p.drawPath(shape)
        p.setPen(QPen(alpha("#ffffff", 0.9), 1.4))
        p.drawPath(shape)
        tag = QRectF(box.x() + 4, box.bottom() + 9, LOUPE - 8, 32)
        p.fillPath(art.squircle(tag, 16), QColor(15, 11, 26, 240))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour)
        p.drawEllipse(QPointF(tag.x() + 18, tag.center().y()), 8, 8)
        write(p, tag.adjusted(34, 0, -6, 0), colour.name().upper(), sans(15, Weight.Bold), "#f5f3ff")
