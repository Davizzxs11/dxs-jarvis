"""Building blocks of the DXS panel: icons and animated glass widgets.

Everything is drawn with QPainter in the language of the island
(``island_art``): dark glass, light that moves inside it, squircles, coloured
app tiles and the DXS fonts. Widgets that move only run while visible.
"""

from __future__ import annotations

import math
import time as _time
from typing import Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QEasingCurve, QObject, QPointF, QRectF, QSize, QSizeF, Qt, QTimer, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QConicalGradient, QCursor, QLinearGradient, QPainter, QPainterPath, QPen, QTransform
from PyQt6.QtWidgets import QAbstractButton, QGraphicsEffect, QLabel, QWidget

from desktop_app import island_art as art
from desktop_app.island_art import INK, Weight, alpha, sans
from desktop_app.themes import COLORS

# ── palette (the shared theme over the island's glass) ──────────────────
TEXT = INK
TEXT2 = "#c3bdd6"
MUTED = "#a39cb8"
DARK = "#1a1030"            # text over white
MENU = "#120e1e"
GREEN = COLORS["success"]
AMBER = art.AMBER
RED = COLORS["error"]
FONT = "DXS Sans"

ACCENT_CHOICES = ("#8b5cf6", "#3b82f6", "#06b6d4", "#22c55e", "#f59e0b", "#ec4899", "#ef4444")


def qcolor(value, opacity: Optional[int] = None) -> QColor:
    colour = QColor(value)
    if opacity is not None:
        colour.setAlpha(max(0, min(255, int(opacity))))
    return colour


def panel_stylesheet(accent: str) -> str:
    """Stylesheet for the stock controls used inside the panel."""
    sans(14)  # the DXS fonts have to be loaded before a stylesheet names them
    return f"""
    QWidget {{ font-family: '{FONT}'; color: {TEXT}; font-size: 14px; }}
    QLabel {{ background: transparent; }}
    QLabel#pageTitle {{ font-size: 30px; font-weight: 700; }}
    QLabel#pageSubtitle {{ color: {TEXT2}; font-size: 14px; }}
    QLabel#cardTitle {{ font-size: 16px; font-weight: 700; }}
    QLabel#muted {{ color: {MUTED}; font-size: 13px; }}
    QLineEdit, QComboBox {{
        background: rgba(255, 255, 255, 18); border: 1px solid rgba(255, 255, 255, 20); border-radius: 17px;
        padding: 8px 16px; min-height: 20px; font-size: 14px; color: {TEXT};
        selection-background-color: {accent};
    }}
    QLineEdit:hover, QComboBox:hover {{ background: rgba(255, 255, 255, 26); }}
    QLineEdit:focus, QComboBox:focus {{ border: 1px solid {accent}; background: rgba(255, 255, 255, 28); }}
    QLineEdit[flat="true"] {{ background: transparent; border: none; padding: 2px; font-size: 15px; }}
    QComboBox::drop-down {{ border: none; width: 28px; }}
    QComboBox QAbstractItemView {{
        background: {MENU}; border: 1px solid rgba(255, 255, 255, 30); border-radius: 12px;
        selection-background-color: rgba(255, 255, 255, 36); outline: none; padding: 6px;
    }}
    QPushButton {{
        background: rgba(255, 255, 255, 26); border: none; border-radius: 17px;
        padding: 8px 18px; min-height: 18px; font-size: 14px; font-weight: 600; color: {TEXT};
    }}
    QPushButton:hover {{ background: rgba(255, 255, 255, 48); }}
    QPushButton:pressed {{ background: rgba(255, 255, 255, 70); }}
    QPushButton:disabled {{ color: {MUTED}; background: rgba(255, 255, 255, 12); }}
    QPushButton[accent="true"] {{ background: {TEXT}; color: {DARK}; font-weight: 700; }}
    QPushButton[accent="true"]:hover {{ background: white; }}
    QPushButton[accent="true"]:disabled {{ background: rgba(255, 255, 255, 30); color: {MUTED}; }}
    QPushButton[chip="true"] {{ background: rgba(255, 255, 255, 16); padding: 7px 16px; border-radius: 16px; color: {TEXT2}; }}
    QPushButton[chip="true"]:hover {{ background: rgba(255, 255, 255, 34); color: {TEXT}; }}
    QPushButton[chip="true"]:checked {{ background: {TEXT}; color: {DARK}; font-weight: 700; }}
    QScrollArea {{ background: transparent; border: none; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 6px; margin: 6px 0; }}
    QScrollBar::handle:vertical {{ background: rgba(255, 255, 255, 40); border-radius: 3px; min-height: 36px; }}
    QScrollBar::handle:vertical:hover {{ background: rgba(255, 255, 255, 90); }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QSlider {{ background: transparent; }}
    QSlider::groove:horizontal {{ height: 6px; background: rgba(255, 255, 255, 45); border-radius: 3px; }}
    QSlider::sub-page:horizontal {{ background: {TEXT}; border-radius: 3px; }}
    QSlider::handle:horizontal {{
        background: white; width: 14px; height: 14px; margin: -4px 0; border-radius: 7px;
    }}
    QToolTip {{ background: {MENU}; color: {TEXT}; border: 1px solid #3a3350; padding: 6px; font-size: 13px; }}
    """


# ── movement ────────────────────────────────────────────────────────────
class Spring:
    """Slightly bouncy spring, stepped by a frame timer."""

    def __init__(self, value: float, stiffness: float = 320.0, damping: float = 26.0):
        self.value = float(value)
        self.target = float(value)
        self.velocity = 0.0
        self.stiffness = stiffness
        self.damping = damping

    def step(self, dt: float) -> None:
        force = (self.target - self.value) * self.stiffness - self.velocity * self.damping
        self.velocity += force * dt
        self.value += self.velocity * dt

    def settled(self) -> bool:
        return abs(self.target - self.value) < 0.05 and abs(self.velocity) < 0.05

    def snap(self) -> None:
        self.value, self.velocity = self.target, 0.0


def leaning(centre: QPointF, about_x: float, about_y: float, size: float = 1.0) -> QTransform:
    """A pane seen in perspective, turned by so many degrees about its own middle."""
    return QTransform().translate(centre.x(), centre.y()).rotate(about_x, Qt.Axis.XAxis).rotate(about_y, Qt.Axis.YAxis).scale(size, size).translate(-centre.x(), -centre.y())


class Lean(QGraphicsEffect):
    """A pane that leans towards the mouse, with a light that follows it. ``Depth`` moves it."""

    MARGIN = 16.0

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.x, self.y, self.lift, self.light = Spring(0.0, 170, 17), Spring(0.0, 170, 17), Spring(0.0, 170, 20), QPointF()

    def boundingRectFor(self, rect: QRectF) -> QRectF:
        return rect.adjusted(-self.MARGIN, -self.MARGIN, self.MARGIN, self.MARGIN)

    def draw(self, painter: QPainter) -> None:
        pixmap, offset = self.sourcePixmap()
        size = QSizeF(pixmap.width(), pixmap.height()) / pixmap.devicePixelRatio()
        box = QRectF(QPointF(offset), size)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setTransform(leaning(box.center(), self.x.value, self.y.value, 1 + 0.012 * self.lift.value), True)
        painter.drawPixmap(offset, pixmap)
        painter.setClipPath(art.squircle(box.adjusted(self.MARGIN, self.MARGIN, -self.MARGIN, -self.MARGIN), 26))
        art.glow(painter, self.light, 210, QColor("#ffffff"), 0.085 * self.lift.value)
        painter.restore()


class Depth(QObject):
    """Makes the panes under the mouse lean. ``panes`` gives the ones on show."""

    MOST = 2.6            # degrees
    FRAME_MS = 16

    def __init__(self, parent: QWidget, panes):
        super().__init__(parent)
        self._panes = panes
        self._leans: Dict[QWidget, Lean] = {}
        self._clock = QTimer(self)
        self._clock.setInterval(self.FRAME_MS)
        self._clock.timeout.connect(lambda: self.step(QCursor.pos(), self.FRAME_MS / 1000))

    def start(self) -> None:
        self._clock.start()

    def stop(self) -> None:
        self._clock.stop()
        for pane in list(self._leans):
            self._forget(pane)

    def _forget(self, pane: QWidget) -> None:
        lean = self._leans.pop(pane)
        try:
            if pane.graphicsEffect() is lean:
                pane.setGraphicsEffect(None)
        except RuntimeError:
            pass  # the pane or the effect is gone already

    def step(self, mouse, dt: float) -> None:
        """One frame, with the mouse at a point of the screen."""
        over = None
        for pane in self._panes():
            if pane.isVisible() and pane.window().isActiveWindow() and pane.rect().contains(pane.mapFromGlobal(mouse)):
                over = pane
                break
        if over is not None and over not in self._leans and over.graphicsEffect() is None:
            self._leans[over] = Lean(over)
            over.setGraphicsEffect(self._leans[over])
        for pane, lean in list(self._leans.items()):
            try:
                if pane.graphicsEffect() is not lean:  # an arrival took its place
                    del self._leans[pane]
                    continue
                inside = pane is over
                if inside:
                    at = QPointF(pane.mapFromGlobal(mouse))
                    share = min(1.0, 420 / max(1, pane.width()))  # a wide pane leans less
                    lean.y.target = (at.x() / pane.width() - 0.5) * 2 * self.MOST * share
                    lean.x.target = -(at.y() / pane.height() - 0.5) * 2 * self.MOST
                    lean.light = at
                else:
                    lean.x.target = lean.y.target = 0.0
                lean.lift.target = 1.0 if inside else 0.0
                springs = (lean.x, lean.y, lean.lift)
                resting = all(abs(s.target - s.value) < 0.01 and abs(s.velocity) < 0.02 for s in springs)
                if resting and not inside:
                    self._forget(pane)
                elif not resting:
                    for spring in springs:
                        spring.step(dt)
                    lean.update()
            except RuntimeError:
                self._leans.pop(pane, None)


class _Arrival(QGraphicsEffect):
    """The widget on its way in: a little to the side, leaning back, smaller and see-through."""

    def __init__(self, parent: QWidget, dx: float, dy: float):
        super().__init__(parent)
        self.dx, self.dy, self.k = dx, dy, 0.0

    def boundingRectFor(self, rect: QRectF) -> QRectF:
        return rect.adjusted(-abs(self.dx) - 10, -abs(self.dy) - 10, abs(self.dx) + 10, abs(self.dy) + 10)

    def draw(self, painter: QPainter) -> None:
        if self.k <= 0:
            return
        pixmap, offset = self.sourcePixmap()
        rest = 1 - self.k
        centre = QPointF(offset) + QPointF(pixmap.width(), pixmap.height()) / (2 * pixmap.devicePixelRatio())
        painter.save()
        painter.setOpacity(min(1.0, self.k * 1.25))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.translate(self.dx * rest, self.dy * rest)
        turned = 26 * rest
        painter.setTransform(leaning(centre, turned if abs(self.dy) > abs(self.dx) else 0.0, 0.0 if not self.dx else math.copysign(turned, self.dx), 1 - 0.07 * rest), True)
        painter.drawPixmap(offset, pixmap)
        painter.restore()


def arrive(widget: QWidget, delay_ms: int = 0, duration_ms: int = 420, dx: float = 0.0, dy: float = 14.0) -> None:
    """Bring a widget in, optionally after a delay. Nothing is left behind at the end."""
    effect = _Arrival(widget, dx, dy)
    widget.setGraphicsEffect(effect)
    anim = QVariantAnimation(widget)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setDuration(duration_ms)
    anim.setEasingCurve(QEasingCurve.Type.OutQuint)

    def on_value(value) -> None:
        try:
            effect.k = float(value)
            effect.update()
        except RuntimeError:
            anim.stop()

    def on_done() -> None:
        try:
            if widget.graphicsEffect() is effect:
                widget.setGraphicsEffect(None)
        except RuntimeError:
            pass

    anim.valueChanged.connect(on_value)
    anim.finished.connect(on_done)
    widget._dxs_arrival = anim  # keep a reference while it runs
    if delay_ms > 0:
        timer = QTimer(widget)
        timer.setSingleShot(True)
        timer.timeout.connect(anim.start)
        widget._dxs_arrival_timer = timer
        timer.start(delay_ms)
    else:
        anim.start()


class Living(QWidget):
    """A widget that can keep moving. Its clock stops while it is hidden."""

    FRAME_MS = 33

    def __init__(self, parent=None, live: bool = True):
        super().__init__(parent)
        self.live = live
        self._born = _time.monotonic()
        self._hover = 0.0
        self._clock = QTimer(self)
        self._clock.setInterval(self.FRAME_MS)
        self._clock.timeout.connect(self.update)
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(190)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._on_hover)

    def t(self) -> float:
        return _time.monotonic() - self._born

    def set_live(self, live: bool) -> None:
        """Start or stop moving, for widgets that only move now and then."""
        if live != self.live:
            self.live = live
            if live and self.isVisible():
                self._clock.start()
            elif not live:
                self._clock.stop()

    def showEvent(self, event) -> None:
        if self.live:
            self._clock.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._clock.stop()
        super().hideEvent(event)

    def _on_hover(self, value) -> None:
        self._hover = float(value)
        self.update()

    def _hover_to(self, end: float) -> None:
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(end)
        self._hover_anim.start()

    def enterEvent(self, event) -> None:
        self._hover_to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_to(0.0)
        super().leaveEvent(event)


def start_painting(widget: QWidget) -> QPainter:
    p = QPainter(widget)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                     | QPainter.RenderHint.SmoothPixmapTransform)
    return p


# ── drawing shared by several widgets ───────────────────────────────────
LEFT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
RIGHT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
CENTRE = Qt.AlignmentFlag.AlignCenter


def write(p: QPainter, area: QRectF, text: str, font, colour, align=LEFT) -> None:
    """One line of text, cut with an ellipsis when it does not fit."""
    p.setFont(font)
    p.setPen(QColor(colour))
    p.drawText(area, align, p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(area.width()) + 1))


def app_tile(p: QPainter, rect: QRectF, icon: str, first, second, lit: float = 0.0) -> None:
    """A coloured squircle with a white icon, like the island's shortcuts."""
    shape = art.squircle(rect, rect.width() * 0.33)
    g = QLinearGradient(rect.topLeft(), rect.bottomRight())
    g.setColorAt(0, QColor(first).lighter(100 + int(10 * lit)))
    g.setColorAt(1, QColor(second))
    p.fillPath(shape, g)
    art.glass_edge(p, shape, rect, 1.5)
    side = rect.width() * 0.52
    paint_icon(p, icon, QRectF(rect.center().x() - side / 2, rect.center().y() - side / 2, side, side), "#ffffff", 2.0)


def ring(p: QPainter, rect: QRectF, fraction: float, colours: Sequence[QColor], width: float) -> None:
    """A full circle that fills clockwise from the top, with a light at its tip."""
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(alpha("#ffffff", 0.1), width))
    p.drawEllipse(rect)
    fraction = max(0.0, min(1.0, fraction))
    if fraction < 0.004:
        return
    g = QConicalGradient(rect.center(), 90)
    g.setColorAt(0.0, QColor(colours[1 % len(colours)]))
    g.setColorAt(max(0.001, 1 - fraction), QColor(colours[0]).lighter(118))
    g.setColorAt(1.0, QColor(colours[1 % len(colours)]))
    p.setPen(QPen(QBrush(g), width, cap=Qt.PenCapStyle.RoundCap))
    p.drawArc(rect, 90 * 16, -int(360 * 16 * fraction))
    a = math.radians(90 - 360 * fraction)
    tip = QPointF(rect.center().x() + math.cos(a) * rect.width() / 2, rect.center().y() - math.sin(a) * rect.height() / 2)
    art.glow(p, tip, width * 1.6, QColor(colours[0]).lighter(140), 0.75)


# ── vector icons (24 × 24 design grid) ──────────────────────────────────
def icon_path(name: str) -> Tuple[QPainterPath, QPainterPath]:
    """Stroke and fill paths for ``name`` on a 24 × 24 grid."""
    s, f = QPainterPath(), QPainterPath()
    if name == "home":
        s.moveTo(4, 11)
        s.lineTo(12, 4)
        s.lineTo(20, 11)
        s.moveTo(6, 9.5)
        s.lineTo(6, 20)
        s.lineTo(18, 20)
        s.lineTo(18, 9.5)
        s.addRoundedRect(QRectF(10, 14, 4, 6), 1, 1)
    elif name == "chat":
        s.addRoundedRect(QRectF(3.5, 4.5, 17, 12), 4, 4)
        s.moveTo(8, 16.5)
        s.lineTo(7, 20.5)
        s.lineTo(12, 16.5)
        for x in (8.5, 12, 15.5):
            f.addEllipse(QPointF(x, 10.5), 1.2, 1.2)
    elif name == "memory":
        hub = QPointF(12, 12.5)
        pts = [QPointF(12 + 8 * math.cos(math.radians(a)), 12.5 + 8 * math.sin(math.radians(a)))
               for a in (-90, -18, 54, 126, 198)]
        for pt in pts:
            s.moveTo(hub)
            s.lineTo(pt)
        f.addEllipse(hub, 2.8, 2.8)
        for pt in pts:
            f.addEllipse(pt, 2.0, 2.0)
    elif name == "tasks":
        s.addRoundedRect(QRectF(4, 4, 16, 16), 4, 4)
        s.moveTo(8, 12.3)
        s.lineTo(11, 15.2)
        s.lineTo(16.2, 9)
    elif name == "bell":
        s.moveTo(6, 16.5)
        s.cubicTo(7.5, 14.5, 7, 12, 7, 10.5)
        s.cubicTo(7, 7, 9.2, 4.8, 12, 4.8)
        s.cubicTo(14.8, 4.8, 17, 7, 17, 10.5)
        s.cubicTo(17, 12, 16.5, 14.5, 18, 16.5)
        s.closeSubpath()
        s.moveTo(10, 19.3)
        s.quadTo(12, 21, 14, 19.3)
    elif name == "music":
        s.moveTo(9.5, 17)
        s.lineTo(9.5, 6)
        s.lineTo(19, 4)
        s.lineTo(19, 15)
        f.addEllipse(QPointF(7.2, 17.3), 2.6, 2.2)
        f.addEllipse(QPointF(16.7, 15.3), 2.6, 2.2)
    elif name == "copy":
        s.addRoundedRect(QRectF(8.5, 8.5, 11.5, 12), 3, 3)
        s.moveTo(15.5, 8.5)
        s.lineTo(15.5, 6.5)
        s.quadTo(15.5, 3.5, 12.5, 3.5)
        s.lineTo(7, 3.5)
        s.quadTo(4, 3.5, 4, 6.5)
        s.lineTo(4, 13)
        s.quadTo(4, 16, 7, 16)
        s.lineTo(8.5, 16)
    elif name == "pc":
        s.addRoundedRect(QRectF(3.5, 4.5, 17, 11.5), 2.5, 2.5)
        s.moveTo(12, 16)
        s.lineTo(12, 19.5)
        s.moveTo(8, 19.7)
        s.lineTo(16, 19.7)
    elif name == "brain":
        s.addRoundedRect(QRectF(6.5, 6.5, 11, 11), 3, 3)
        for k in (9.5, 12, 14.5):
            s.moveTo(k, 3.5)
            s.lineTo(k, 6.5)
            s.moveTo(k, 17.5)
            s.lineTo(k, 20.5)
            s.moveTo(3.5, k)
            s.lineTo(6.5, k)
            s.moveTo(17.5, k)
            s.lineTo(20.5, k)
        f.moveTo(12, 8.6)
        f.lineTo(13.1, 10.9)
        f.lineTo(15.4, 12)
        f.lineTo(13.1, 13.1)
        f.lineTo(12, 15.4)
        f.lineTo(10.9, 13.1)
        f.lineTo(8.6, 12)
        f.lineTo(10.9, 10.9)
        f.closeSubpath()
    elif name == "settings":
        for i in range(8):
            ang = i * math.pi / 4
            s.moveTo(12 + 6.2 * math.cos(ang), 12 + 6.2 * math.sin(ang))
            s.lineTo(12 + 8.6 * math.cos(ang), 12 + 8.6 * math.sin(ang))
        s.addEllipse(QPointF(12, 12), 6.2, 6.2)
        s.addEllipse(QPointF(12, 12), 2.6, 2.6)
    elif name == "mic":
        s.addRoundedRect(QRectF(9, 3.5, 6, 11), 3, 3)
        s.moveTo(6, 11.5)
        s.cubicTo(6, 19, 18, 19, 18, 11.5)
        s.moveTo(12, 17.6)
        s.lineTo(12, 20.5)
    elif name == "send":
        f.moveTo(4, 5)
        f.lineTo(20.5, 12)
        f.lineTo(4, 19)
        f.lineTo(6.5, 12)
        f.closeSubpath()
    elif name == "plus":
        s.moveTo(12, 5)
        s.lineTo(12, 19)
        s.moveTo(5, 12)
        s.lineTo(19, 12)
    elif name == "trash":
        s.moveTo(4.5, 7)
        s.lineTo(19.5, 7)
        s.moveTo(9.5, 7)
        s.lineTo(10, 4.5)
        s.lineTo(14, 4.5)
        s.lineTo(14.5, 7)
        s.moveTo(6.5, 7)
        s.lineTo(7.5, 19.5)
        s.lineTo(16.5, 19.5)
        s.lineTo(17.5, 7)
    elif name == "pin":
        s.moveTo(12, 15)
        s.lineTo(12, 21)
        f.moveTo(8, 4)
        f.lineTo(16, 4)
        f.lineTo(15, 9.5)
        f.lineTo(18, 13)
        f.lineTo(18, 15)
        f.lineTo(6, 15)
        f.lineTo(6, 13)
        f.lineTo(9, 9.5)
        f.closeSubpath()
    elif name == "check":
        s.moveTo(5.5, 12.5)
        s.lineTo(10, 17)
        s.lineTo(18.5, 7.5)
    elif name == "play":
        f.moveTo(8, 5)
        f.lineTo(19, 12)
        f.lineTo(8, 19)
        f.closeSubpath()
    elif name == "pause":
        f.addRoundedRect(QRectF(6.5, 5, 3.8, 14), 1.4, 1.4)
        f.addRoundedRect(QRectF(13.7, 5, 3.8, 14), 1.4, 1.4)
    elif name in ("next", "previous"):
        if name == "next":
            f.moveTo(5, 6)
            f.lineTo(15, 12)
            f.lineTo(5, 18)
            f.closeSubpath()
            f.addRoundedRect(QRectF(16, 6, 3, 12), 1.2, 1.2)
        else:
            f.moveTo(19, 6)
            f.lineTo(9, 12)
            f.lineTo(19, 18)
            f.closeSubpath()
            f.addRoundedRect(QRectF(5, 6, 3, 12), 1.2, 1.2)
    elif name == "search":
        s.addEllipse(QPointF(10.5, 10.5), 6, 6)
        s.moveTo(15, 15)
        s.lineTo(20, 20)
    elif name == "close":
        s.moveTo(6.5, 6.5)
        s.lineTo(17.5, 17.5)
        s.moveTo(17.5, 6.5)
        s.lineTo(6.5, 17.5)
    elif name == "refresh":
        s.arcMoveTo(QRectF(5, 5, 14, 14), 60)
        s.arcTo(QRectF(5, 5, 14, 14), 60, 290)
        f.moveTo(19.5, 3.5)
        f.lineTo(19.5, 9.5)
        f.lineTo(13.5, 9.5)
        f.closeSubpath()
    elif name == "external":
        s.moveTo(13, 4.5)
        s.lineTo(19.5, 4.5)
        s.lineTo(19.5, 11)
        s.moveTo(19.5, 4.5)
        s.lineTo(11, 13)
        s.moveTo(17, 14)
        s.lineTo(17, 19.5)
        s.lineTo(4.5, 19.5)
        s.lineTo(4.5, 7)
        s.lineTo(10, 7)
    elif name == "volume":
        f.moveTo(4, 9.5)
        f.lineTo(8, 9.5)
        f.lineTo(13, 5)
        f.lineTo(13, 19)
        f.lineTo(8, 14.5)
        f.lineTo(4, 14.5)
        f.closeSubpath()
        s.moveTo(16, 9)
        s.quadTo(18, 12, 16, 15)
        s.moveTo(18.5, 6.5)
        s.quadTo(22, 12, 18.5, 17.5)
    elif name == "broom":
        s.moveTo(18.5, 3.5)
        s.lineTo(12, 11)
        s.moveTo(8.5, 10)
        s.lineTo(14, 15)
        s.moveTo(8.5, 10)
        s.quadTo(4, 13, 3.5, 20.5)
        s.lineTo(9, 20.5)
        s.quadTo(13, 18, 14, 15)
    elif name == "spark":
        f.moveTo(12, 3)
        f.cubicTo(12.8, 9, 15, 11.2, 21, 12)
        f.cubicTo(15, 12.8, 12.8, 15, 12, 21)
        f.cubicTo(11.2, 15, 9, 12.8, 3, 12)
        f.cubicTo(9, 11.2, 11.2, 9, 12, 3)
    elif name == "folder":
        s.moveTo(3.5, 7)
        s.quadTo(3.5, 5, 5.5, 5)
        s.lineTo(9.5, 5)
        s.lineTo(11.5, 7.5)
        s.lineTo(18.5, 7.5)
        s.quadTo(20.5, 7.5, 20.5, 9.5)
        s.lineTo(20.5, 17)
        s.quadTo(20.5, 19, 18.5, 19)
        s.lineTo(5.5, 19)
        s.quadTo(3.5, 19, 3.5, 17)
        s.closeSubpath()
    elif name == "heart":
        f.moveTo(12, 20)
        f.cubicTo(4, 14.5, 3, 10, 5, 7)
        f.cubicTo(7, 4.5, 10.5, 5, 12, 8)
        f.cubicTo(13.5, 5, 17, 4.5, 19, 7)
        f.cubicTo(21, 10, 20, 14.5, 12, 20)
    elif name == "clock":
        s.addEllipse(QPointF(12, 12), 8, 8)
        s.moveTo(12, 7.5)
        s.lineTo(12, 12)
        s.lineTo(15.2, 14)
    elif name == "sun":
        s.addEllipse(QPointF(12, 12), 4.3, 4.3)
        for k in range(8):
            ax, ay = math.cos(k * math.pi / 4), math.sin(k * math.pi / 4)
            s.moveTo(12 + 7.4 * ax, 12 + 7.4 * ay)
            s.lineTo(12 + 9.4 * ax, 12 + 9.4 * ay)
    elif name == "key":
        s.addEllipse(QPointF(8.2, 15.8), 4.2, 4.2)
        s.moveTo(11.2, 12.8)
        s.lineTo(19.5, 4.5)
        s.moveTo(16.2, 7.8)
        s.lineTo(19, 10.6)
    elif name == "list":
        for y in (7, 12, 17):
            s.moveTo(9.5, y)
            s.lineTo(19.5, y)
            f.addEllipse(QPointF(5.4, y), 1.3, 1.3)
    elif name == "power":
        s.arcMoveTo(QRectF(5, 5.5, 14, 14), 60)
        s.arcTo(QRectF(5, 5.5, 14, 14), 60, 300)
        s.moveTo(12, 3.5)
        s.lineTo(12, 11)
    return s, f


def paint_icon(p: QPainter, name: str, rect: QRectF, colour, width: float = 1.8) -> None:
    stroke, fill = icon_path(name)
    side = min(rect.width(), rect.height())
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(rect.center().x() - side / 2, rect.center().y() - side / 2)
    p.scale(side / 24.0, side / 24.0)
    colour = QColor(colour)
    if not stroke.isEmpty():
        pen = QPen(colour)
        pen.setWidthF(width * 24.0 / max(side, 12.0))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(stroke)
    if not fill.isEmpty():
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour)
        p.drawPath(fill)
    p.restore()


# ── controls ────────────────────────────────────────────────────────────
class IconButton(QAbstractButton):
    """Round icon button. ``look``: glass, accent or light (white)."""

    def __init__(self, icon: str, tooltip: str = "", size: int = 38, accent: str = "#8b5cf6",
                 look: str = "glass", parent=None):
        super().__init__(parent)
        self.icon = icon
        self.accent = QColor(accent)
        self.look = look
        self.active = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip or icon)
        self._hover = Spring(0.0, 420, 24)
        self._press = 0.0
        self._last = _time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(12)
        self._timer.timeout.connect(self._tick)
        self.pressed.connect(self._on_pressed)

    def _wake(self) -> None:
        self._last = _time.monotonic()
        self._timer.start()

    def _on_pressed(self) -> None:
        self._press = 1.0
        self._hover.velocity -= 9
        self._wake()

    def _tick(self) -> None:
        now = _time.monotonic()
        dt, self._last = min(0.03, now - self._last), now
        self._hover.step(dt)
        self._press = max(0.0, self._press - dt * 2.4)
        if abs(self._hover.target - self._hover.value) < 0.01 and abs(self._hover.velocity) < 0.02 and self._press <= 0:
            self._hover.snap()
            self._timer.stop()
        self.update()

    def set_icon(self, icon: str) -> None:
        if icon != self.icon:
            self.icon = icon
            self._hover.velocity += 5
            self._wake()

    def enterEvent(self, event) -> None:
        self._hover.target = 1.0
        self._wake()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover.target = 0.0
        self._wake()
        super().leaveEvent(event)

    def hideEvent(self, event) -> None:
        self._hover.target = 0.0
        self._hover.snap()
        self._press = 0.0
        self._timer.stop()
        super().hideEvent(event)

    def sizeHint(self) -> QSize:
        return self.size()

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        k = self._hover.value
        c = QRectF(self.rect()).center()
        r = (self.width() / 2 - 2.5) * (0.92 + 0.08 * k)
        p.setPen(Qt.PenStyle.NoPen)
        ink = QColor(TEXT)
        if not self.isEnabled():
            p.setBrush(alpha("#ffffff", 0.06))
            ink = QColor(MUTED)
        elif self.look == "accent":
            g = QLinearGradient(c.x() - r, c.y() - r, c.x() + r, c.y() + r)
            g.setColorAt(0, self.accent.lighter(130))
            g.setColorAt(1, art.shift_hue(self.accent, 34))
            p.setBrush(g)
        elif self.look == "light" or self.active:
            p.setBrush(QColor(TEXT))
            ink = QColor(DARK)
        else:
            p.setBrush(alpha("#ffffff", 0.08 + 0.13 * max(0.0, k)))
        p.drawEllipse(c, r, r)
        if self._press > 0:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(alpha("#ffffff", 0.7 * self._press), 1.8 * self._press + 0.3))
            spread = r * (0.55 + 0.6 * (1 - self._press))
            p.drawEllipse(c, min(spread, self.width() / 2 - 1), min(spread, self.width() / 2 - 1))
        side = self.width() * 0.47 * (1 + 0.07 * k)
        paint_icon(p, self.icon, QRectF(c.x() - side / 2, c.y() - side / 2, side, side), ink)
        p.end()


class Toggle(QAbstractButton):
    """Animated on/off switch."""

    def __init__(self, accent: str = "#8b5cf6", parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.accent = QColor(accent)
        self.setFixedSize(50, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pos = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(300)
        self._anim.setEasingCurve(QEasingCurve.Type.OutBack)
        self._anim.valueChanged.connect(self._on_value)
        self.toggled.connect(self._on_toggled)

    def _on_value(self, value) -> None:
        self._pos = float(value)
        self.update()

    def _on_toggled(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def setChecked(self, checked: bool) -> None:  # noqa: N802 - Qt API
        super().setChecked(checked)
        self._anim.stop()
        self._pos = 1.0 if checked else 0.0
        self.update()

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        k = max(0.0, min(1.0, self._pos))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(alpha("#ffffff", 0.16))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        g = QLinearGradient(r.topLeft(), r.topRight())
        g.setColorAt(0, art.shift_hue(self.accent, 34))
        g.setColorAt(1, self.accent.lighter(120))
        p.setOpacity(k)
        p.setBrush(g)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setOpacity(1.0)
        d = r.height() - 6
        stretch = 6 * math.sin(math.pi * k)  # the knob stretches on its way
        x = r.left() + 3 + (r.width() - d - 6) * self._pos - stretch / 2
        p.setBrush(QColor("#ffffff"))
        p.drawRoundedRect(QRectF(x, r.top() + 3, d + stretch, d), d / 2, d / 2)
        p.end()


class Card(Living):
    """A pane of glass. Subclasses draw in ``paint_inside``, already clipped."""

    clicked = pyqtSignal()

    def __init__(self, accent: str = "#8b5cf6", clickable: bool = False, glow: bool = False, live: bool = False,
                 radius: float = 26, parent=None):
        super().__init__(parent, live)
        self.accent = QColor(accent)
        self.clickable = clickable
        self.glow = glow
        self.tint: Optional[QColor] = None
        self.radius = radius
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if self.clickable and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
                event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def paint_inside(self, p: QPainter, r: QRectF) -> None:
        """The card's own drawing."""

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        shape = art.squircle(r, min(self.radius, r.height() / 2))
        lift = self._hover * (1.0 if self.clickable else 0.35)
        p.save()
        p.setClipPath(shape)
        p.fillRect(r, alpha("#ffffff", 0.065 + 0.035 * lift))
        tint = self.tint if self.tint is not None else (self.accent if self.glow else None)
        if tint is not None:
            art.glow(p, QPointF(r.left() + r.width() * 0.12, r.top()), max(r.width() * 0.7, r.height()), tint, 0.3)
        self.paint_inside(p, r)
        p.restore()
        art.glass_edge(p, shape, r, 0.75 + 0.7 * lift)
        p.end()


class Orb(Living):
    """The Jarvis sphere. ``busy`` stirs it."""

    def __init__(self, accent: str = "#8b5cf6", size: int = 40, parent=None):
        super().__init__(parent)
        self.accent = QColor(accent)
        self.busy = False
        self._energy = 0.1
        self.setFixedSize(size, size)

    def paintEvent(self, event) -> None:
        self._energy += ((1.0 if self.busy else 0.1) - self._energy) * 0.12
        p = start_painting(self)
        art.orb(p, QRectF(self.rect()).center(), self.width() * 0.34, self.t(), art.companions(self.accent), self._energy)
        p.end()


class TypingDots(Living):
    """Three drops that hop while Jarvis is thinking."""

    def __init__(self, accent: str = "#8b5cf6", parent=None):
        super().__init__(parent)
        self.accent = QColor(accent)
        self.setFixedSize(76, 40)

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.fillPath(art.squircle(r, 19), alpha("#ffffff", 0.1))
        p.setPen(Qt.PenStyle.NoPen)
        for i, colour in enumerate(art.companions(self.accent)):
            hop = max(0.0, math.sin(self.t() * 7 - i * 0.8))
            p.setBrush(colour.lighter(125))
            p.drawEllipse(QPointF(r.center().x() + (i - 1) * 14, r.center().y() + 3 - 7 * hop), 4.2, 4.2 + 0.6 * hop)
        p.end()


class ActionRow(Living):
    """A thing to do: coloured tile, label and an arrow that leans forward."""

    clicked = pyqtSignal()

    def __init__(self, icon: str, text: str, first: str, second: str, parent=None):
        super().__init__(parent, live=False)
        self.icon, self.text, self.colours = icon, text, (first, second)
        self.setFixedHeight(46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(text)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        k = self._hover
        p.fillPath(art.squircle(r, 17), alpha("#ffffff", 0.05 + 0.08 * k))
        side = 32 + 2 * k
        app_tile(p, QRectF(r.left() + 25 - side / 2, r.center().y() - side / 2, side, side), self.icon, *self.colours, lit=k)
        write(p, r.adjusted(54, 0, -34, 0), self.text, sans(14, Weight.DemiBold), TEXT)
        x, y = r.right() - 20 + 4 * k, r.center().y()
        p.setPen(QPen(alpha("#ffffff", 0.35 + 0.5 * k), 1.8, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline([QPointF(x - 3, y - 5), QPointF(x + 2, y), QPointF(x - 3, y + 5)])
        p.end()


class Row(Living):
    """A line of a list: glass that lights up, with buttons that show under the mouse."""

    def __init__(self, accent: QColor, height: int, parent=None):
        super().__init__(parent, live=False)
        self.accent = QColor(accent)
        self.buttons: List[IconButton] = []
        self.setFixedHeight(height)

    def add_button(self, icon: str, tooltip: str) -> IconButton:
        button = IconButton(icon, tooltip, 34, self.accent.name(), parent=self)
        button.hide()
        self.buttons.append(button)
        return button

    def place_buttons(self) -> None:
        x = self.width() - 12
        for button in reversed(self.buttons):
            x -= button.width() + 2
            button.move(x, (self.height() - button.height()) // 2)

    def resizeEvent(self, event) -> None:
        self.place_buttons()
        super().resizeEvent(event)

    def enterEvent(self, event) -> None:
        for button in self.buttons:
            button.show()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        for button in self.buttons:
            button.setVisible(button.active)
        super().leaveEvent(event)

    def paint_glass(self, p: QPainter, base: float = 0.06) -> QRectF:
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        shape = art.squircle(r, 20)
        p.fillPath(shape, alpha("#ffffff", base + 0.06 * self._hover))
        art.glass_edge(p, shape, r, 0.5 + 0.7 * self._hover)
        return r


class EmptyState(QWidget):
    """What a list shows when it has nothing: a tile and two lines."""

    def __init__(self, icon: str, title: str, text: str, colours: Tuple[str, str], parent=None):
        super().__init__(parent)
        self.icon, self.title, self.text, self.colours = icon, title, text, colours
        self.setMinimumHeight(240)

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        r = QRectF(self.rect())
        c = QPointF(r.center().x(), r.top() + 92)
        art.glow(p, c, 92, QColor(self.colours[0]), 0.32)
        app_tile(p, QRectF(c.x() - 34, c.y() - 34, 68, 68), self.icon, *self.colours)
        write(p, QRectF(0, c.y() + 50, r.width(), 28), self.title, sans(19, Weight.Bold), TEXT, CENTRE)
        write(p, QRectF(0, c.y() + 78, r.width(), 24), self.text, sans(14), MUTED, CENTRE)
        p.end()


# ── dock ────────────────────────────────────────────────────────────────
class Dock(QWidget):
    """Every page as a coloured app. Icons swell near the mouse and hop when chosen."""

    selected = pyqtSignal(str)

    SLOT, SIDE, TRAY = 88, 42, 82

    def __init__(self, items: Sequence[tuple], accent: str = "#8b5cf6", parent=None):
        """``items``: (key, label, icon, first colour, second colour); empty colours follow the accent."""
        super().__init__(parent)
        self.items = list(items)
        self.accent = QColor(accent)
        self.current = self.items[0][0]
        self.badges: Dict[str, int] = {}
        self._mouse: Optional[float] = None
        self._swell = {key: 0.0 for key, *_ in self.items}
        self._hop = {key: Spring(0.0, 360, 13) for key, *_ in self.items}
        self._light = Spring(self._centre(self.current), 260, 24)
        self._last = _time.monotonic()
        self.setFixedHeight(self.TRAY + 18)
        self.setMinimumWidth(self.SLOT * len(self.items) + 20)
        self.setMouseTracking(True)
        self.setAccessibleName("Menu do painel")
        self._timer = QTimer(self)
        self._timer.setInterval(10)
        self._timer.timeout.connect(self._tick)

    def _centre(self, key: str) -> float:
        """Distance from the left of the tray to the middle of an icon."""
        index = next((i for i, item in enumerate(self.items) if item[0] == key), 0)
        return 10 + self.SLOT * (index + 0.5)

    def _tray(self) -> QRectF:
        width = self.SLOT * len(self.items) + 20
        return QRectF((self.width() - width) / 2, self.height() - self.TRAY - 1, width, self.TRAY)

    def key_at(self, pos: QPointF) -> Optional[str]:
        tray = self._tray()
        index = math.floor((pos.x() - tray.left() - 10) / self.SLOT)
        return self.items[index][0] if 0 <= index < len(self.items) and pos.y() > 4 else None

    def colours(self, key: str) -> Tuple[QColor, QColor]:
        _, _, _, first, second = next(item for item in self.items if item[0] == key)
        return (QColor(first or self.accent.lighter(125)), QColor(second or art.shift_hue(self.accent, 40).darker(115)))

    def set_current(self, key: str, animate: bool = True) -> None:
        if key != self.current and animate:
            self._hop[key].velocity = -230
        self.current = key
        self._light.target = self._centre(key)
        if not animate:
            self._light.snap()
        self._wake()

    def set_badge(self, key: str, count: int) -> None:
        count = max(0, int(count or 0))
        if count != self.badges.get(key, 0):
            self.badges[key] = count
            self.update()

    def _wake(self) -> None:
        if not self._timer.isActive():
            self._last = _time.monotonic()
            self._timer.start()

    def _tick(self) -> None:
        now = _time.monotonic()
        dt, self._last = min(0.03, now - self._last), now
        self._light.step(dt)
        moving = not self._light.settled()
        for key, *_ in self.items:
            goal = 0.0 if self._mouse is None else math.exp(-((self._mouse - self._centre(key)) / 84) ** 2)
            self._swell[key] += (goal - self._swell[key]) * (1 - math.exp(-dt * 16))
            self._hop[key].step(dt)
            moving = moving or abs(goal - self._swell[key]) > 0.004 or not self._hop[key].settled()
        if not moving or not self.isVisible():
            self._timer.stop()
        self.update()

    def mouseMoveEvent(self, event) -> None:
        self._mouse = event.position().x() - self._tray().left()
        self.setCursor(Qt.CursorShape.PointingHandCursor if self.key_at(event.position()) else Qt.CursorShape.ArrowCursor)
        self._wake()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._mouse = None
        self._wake()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        key = self.key_at(event.position())
        if key is not None and event.button() == Qt.MouseButton.LeftButton:
            self.set_current(key)
            self.selected.emit(key)
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        tray = self._tray()
        shape = art.squircle(tray, 28)
        p.fillPath(shape, alpha("#ffffff", 0.07))
        art.glass_edge(p, shape, tray, 0.9)
        # the light under the current page stretches like a drop while it travels
        stretch = min(46.0, abs(self._light.velocity) * 0.035)
        spot = QRectF(tray.left() + self._light.value - self.SLOT / 2 + 3 - stretch / 2, tray.top() + 5 + stretch * 0.08,
                      self.SLOT - 6 + stretch, tray.height() - 10 - stretch * 0.16)
        p.save()
        p.setClipPath(shape)
        first, _ = self.colours(self.current)
        art.glow(p, QPointF(spot.center().x(), tray.bottom()), 80, first, 0.5)
        p.fillPath(art.squircle(spot, 22), alpha("#ffffff", 0.13))
        p.restore()
        for key, label, icon, _, _ in self.items:
            x = tray.left() + self._centre(key)
            swell, active = self._swell[key], key == self.current
            side = self.SIDE * (1 + 0.3 * swell)
            tile = QRectF(x - side / 2, tray.top() + 10 + self.SIDE - side + self._hop[key].value, side, side)
            one, two = self.colours(key)
            if swell > 0.03:
                art.glow(p, tile.center() + QPointF(0, 6), side * 0.9, one, 0.45 * swell)
            app_tile(p, tile, icon, one, two, swell)
            write(p, QRectF(x - self.SLOT / 2, tray.top() + 57, self.SLOT, 18), label,
                  sans(12, Weight.Bold if active else Weight.Medium), alpha(INK, 1.0 if active else 0.62 + 0.3 * swell), CENTRE)
            count = self.badges.get(key, 0)
            if count:
                text = str(count) if count < 100 else "99"
                width = 12 + 7 * len(text)
                badge = QRectF(tile.right() - width * 0.62, tile.top() - 6, width, 19)
                p.setPen(QPen(QColor("#1a1526"), 2))
                p.setBrush(QColor("#ff4d5e"))
                p.drawRoundedRect(badge, 9.5, 9.5)
                write(p, badge.adjusted(0, -1, 0, 0), text, sans(12, Weight.Bold), "#ffffff", CENTRE)
        p.end()


class StatusPill(Living):
    """What Jarvis is doing, with a dot that breathes."""

    FRAME_MS = 60

    def __init__(self, parent=None):
        super().__init__(parent)
        self.text, self.colour = "Pronto", QColor(GREEN)
        self._fit()

    def _fit(self) -> None:
        self.setFixedSize(int(art.text_width(self.text, sans(13, Weight.DemiBold))) + 46, 36)

    def set_status(self, text: str, colour) -> bool:
        """True when its size changed."""
        colour = QColor(colour)
        if (text, colour) == (self.text, self.colour):
            return False
        self.text, self.colour = text, colour
        self._fit()
        self.update()
        return True

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(alpha("#ffffff", 0.08))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        c = QPointF(r.left() + 18, r.center().y())
        k = (self.t() * 0.6) % 1
        p.setBrush(alpha(self.colour, 0.5 * (1 - k)))
        p.drawEllipse(c, 4 + 7 * k, 4 + 7 * k)
        p.setBrush(self.colour)
        p.drawEllipse(c, 4, 4)
        write(p, r.adjusted(30, 0, -6, 0), self.text, sans(13, Weight.DemiBold), TEXT)
        p.end()


def card_title(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("cardTitle")
    return label


def muted_label(text: str = "", wrap: bool = True) -> QLabel:
    label = QLabel(text)
    label.setObjectName("muted")
    label.setWordWrap(wrap)
    return label


# ── tray / island menu ──────────────────────────────────────────────────
def menu_stylesheet(accent: str = "#8b5cf6") -> str:
    sans(14)
    return f"""
    QMenu {{
        background: {MENU}; border: 1px solid rgba(255, 255, 255, 34); border-radius: 18px;
        padding: 8px 6px; font-family: '{FONT}'; font-size: 14px; color: {TEXT};
    }}
    QMenu::item {{ padding: 8px 30px 8px 14px; margin: 1px 2px; border-radius: 12px; background: transparent; }}
    QMenu::item:selected {{ background: rgba(255, 255, 255, 30); color: white; }}
    QMenu::item:disabled {{ color: {MUTED}; }}
    QMenu::separator {{ height: 1px; background: rgba(255, 255, 255, 22); margin: 6px 14px; }}
    QMenu::right-arrow {{ width: 8px; height: 8px; }}
    """


def style_menu(menu, accent: str = "#8b5cf6") -> None:
    """Rounded, translucent DXS look for a QMenu."""
    menu.setWindowFlags(menu.windowFlags() | Qt.WindowType.FramelessWindowHint
                        | Qt.WindowType.NoDropShadowWindowHint)
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    menu.setStyleSheet(menu_stylesheet(accent))


class MenuHeader(Living):
    """Top of the tray menu: the sphere, the name and the live status."""

    def __init__(self, parent=None, accent: str = "#8b5cf6"):
        super().__init__(parent)
        self.accent = QColor(accent)
        self.status = "Desligado"
        self.status_colour = QColor(RED)
        self.setFixedSize(236, 60)

    def set_status(self, text: str, colour) -> None:
        self.status = text
        self.status_colour = QColor(colour)
        self.update()

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        art.orb(p, QPointF(33, 30), 17, self.t(), art.companions(self.accent), 0.1)
        write(p, QRectF(64, 9, 166, 22), "DXS Jarvis", sans(17, Weight.Bold), TEXT)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.status_colour)
        p.drawEllipse(QPointF(68, 41), 3.4, 3.4)
        write(p, QRectF(77, 31, 156, 20), self.status, sans(13), TEXT2)
        p.end()
