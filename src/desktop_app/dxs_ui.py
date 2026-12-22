"""Building blocks of the DXS panel: palette, vector icons and animated widgets.

Everything here is drawn with QPainter so the panel looks the same on every
machine (no icon fonts, no image files) and animates smoothly: springs for
movement, short eased fades for appearance.
"""

from __future__ import annotations

import math
import time as _time
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import (
    QEasingCurve, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation, pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush, QColor, QConicalGradient, QFont, QLinearGradient, QPainter, QPainterPath,
    QPen, QRadialGradient,
)
from PyQt6.QtWidgets import (
    QAbstractButton, QFrame, QGraphicsOpacityEffect, QLabel, QSizePolicy, QWidget,
)

from desktop_app.themes import COLORS

# ── palette (the shared theme, plus the panel's deeper surfaces) ────────
BG = "#0b0a10"
SURFACE = "#110f18"
CARD = "#17141f"
CARD_HI = "#1e1a29"
LINE = "#2a2537"
TEXT = COLORS["text_primary"]
TEXT2 = COLORS["text_secondary"]
MUTED = COLORS["text_muted"]
GREEN = COLORS["success"]
AMBER = COLORS["warning"]
RED = COLORS["error"]
FONT = "Segoe UI"

ACCENT_CHOICES = ("#8b5cf6", "#3b82f6", "#06b6d4", "#22c55e", "#f59e0b", "#ec4899", "#ef4444")


def qcolor(value, alpha: Optional[int] = None) -> QColor:
    colour = QColor(value)
    if alpha is not None:
        colour.setAlpha(max(0, min(255, int(alpha))))
    return colour


def font(size: float = 10, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont(FONT)
    f.setPointSizeF(size)
    f.setWeight(weight)
    return f


def panel_stylesheet(accent: str) -> str:
    """Stylesheet for the stock controls used inside the panel."""
    soft = qcolor(accent, 60).name(QColor.NameFormat.HexArgb)
    return f"""
    QWidget {{ font-family: '{FONT}'; color: {TEXT}; }}
    QLabel {{ background: transparent; }}
    QLabel#pageTitle {{ font-size: 22px; font-weight: 700; }}
    QLabel#pageSubtitle {{ color: {TEXT2}; font-size: 12px; }}
    QLabel#muted {{ color: {MUTED}; font-size: 11px; }}
    QLabel#sectionLabel {{ color: {MUTED}; font-size: 10px; font-weight: 700; letter-spacing: 1.5px; }}
    QLineEdit, QComboBox {{
        background: {CARD}; border: 1px solid {LINE}; border-radius: 12px;
        padding: 9px 14px; font-size: 13px; color: {TEXT};
        selection-background-color: {accent};
    }}
    QLineEdit:focus, QComboBox:focus {{ border: 1px solid {accent}; background: {CARD_HI}; }}
    QLineEdit[flat="true"] {{ background: transparent; border: none; padding: 4px 2px; }}
    QComboBox::drop-down {{ border: none; width: 26px; }}
    QComboBox QAbstractItemView {{
        background: {CARD_HI}; border: 1px solid {LINE}; border-radius: 10px;
        selection-background-color: {soft}; outline: none; padding: 4px;
    }}
    QPushButton {{
        background: {CARD_HI}; border: 1px solid {LINE}; border-radius: 11px;
        padding: 8px 16px; font-size: 12px; font-weight: 600; color: {TEXT};
    }}
    QPushButton:hover {{ border: 1px solid {accent}; background: {soft}; }}
    QPushButton:pressed {{ background: {accent}; }}
    QPushButton:disabled {{ color: {MUTED}; border-color: {LINE}; background: {CARD}; }}
    QPushButton[accent="true"] {{ background: {accent}; border: 1px solid {accent}; color: white; }}
    QPushButton[accent="true"]:hover {{ background: {qcolor(accent).lighter(115).name()}; }}
    QPushButton[chip="true"] {{
        background: {CARD}; border-radius: 14px; padding: 6px 14px; font-weight: 500;
        color: {TEXT2};
    }}
    QPushButton[chip="true"]:checked {{ background: {soft}; border: 1px solid {accent}; color: {TEXT}; }}
    QScrollArea {{ background: transparent; border: none; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 8px; margin: 4px 0; }}
    QScrollBar::handle:vertical {{ background: {LINE}; border-radius: 4px; min-height: 30px; }}
    QScrollBar::handle:vertical:hover {{ background: {accent}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QSlider::groove:horizontal {{ height: 4px; background: {LINE}; border-radius: 2px; }}
    QSlider::sub-page:horizontal {{ background: {accent}; border-radius: 2px; }}
    QSlider::handle:horizontal {{
        background: white; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px;
    }}
    QToolTip {{ background: {CARD_HI}; color: {TEXT}; border: 1px solid {LINE}; padding: 6px; }}
    """


# ── easing helpers ──────────────────────────────────────────────────────
class Spring:
    """Critically-damped-ish spring, stepped by the frame timer."""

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


def fade_in(widget: QWidget, delay_ms: int = 0, duration_ms: int = 320,
            rise: int = 0) -> None:
    """Fade a widget in (optionally after a delay). The effect is removed at the end."""
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(0.0)
    widget.setGraphicsEffect(effect)
    anim = QVariantAnimation(widget)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setDuration(duration_ms)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def on_value(value) -> None:
        try:
            effect.setOpacity(float(value))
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
    widget._dxs_fade = anim  # keep a reference while it runs
    if delay_ms > 0:
        timer = QTimer(widget)
        timer.setSingleShot(True)
        timer.timeout.connect(anim.start)
        widget._dxs_fade_timer = timer
        timer.start(delay_ms)
    else:
        anim.start()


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


# ── widgets ─────────────────────────────────────────────────────────────
class IconButton(QAbstractButton):
    """Round icon button with a hover glow and a press ripple."""

    def __init__(self, icon: str, tooltip: str = "", size: int = 36, accent: str = "#8b5cf6",
                 filled: bool = False, parent=None):
        super().__init__(parent)
        self.icon = icon
        self.accent = QColor(accent)
        self.filled = filled
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip or icon)
        self._hover = 0.0
        self._ripple = -1.0
        self.active = False
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(160)
        self._anim.valueChanged.connect(self._on_hover_value)
        self._ripple_anim = QVariantAnimation(self)
        self._ripple_anim.setDuration(420)
        self._ripple_anim.setStartValue(0.0)
        self._ripple_anim.setEndValue(1.0)
        self._ripple_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._ripple_anim.valueChanged.connect(self._on_ripple_value)
        self._ripple_anim.finished.connect(self._on_ripple_done)
        self.pressed.connect(self._ripple_anim.start)

    def _on_hover_value(self, value) -> None:
        self._hover = float(value)
        self.update()

    def _on_ripple_value(self, value) -> None:
        self._ripple = float(value)
        self.update()

    def _on_ripple_done(self) -> None:
        self._ripple = -1.0
        self.update()

    def set_accent(self, accent: str) -> None:
        self.accent = QColor(accent)
        self.update()

    def set_icon(self, icon: str) -> None:
        self.icon = icon
        self.update()

    def _animate_hover(self, end: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(end)
        self._anim.start()

    def enterEvent(self, event) -> None:
        self._animate_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._animate_hover(0.0)
        super().leaveEvent(event)

    def sizeHint(self) -> QSize:
        return self.size()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        radius = r.height() / 2
        enabled = self.isEnabled()
        if self.filled:
            grad = QLinearGradient(r.topLeft(), r.bottomRight())
            grad.setColorAt(0, self.accent.lighter(118 + int(14 * self._hover)))
            grad.setColorAt(1, self.accent.darker(112))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad if enabled else QColor(LINE))
            p.drawRoundedRect(r, radius, radius)
            icon_colour = QColor("white")
        else:
            base = qcolor(CARD_HI if not self.active else self.accent.name(), 255 if not self.active else 70)
            p.setPen(QPen(qcolor(self.accent.name(), int(40 + 140 * self._hover)) if enabled else QColor(LINE), 1))
            p.setBrush(base)
            p.drawRoundedRect(r, radius, radius)
            icon_colour = QColor(TEXT) if enabled else QColor(MUTED)
            if self._hover > 0 or self.active:
                icon_colour = QColor(TEXT).lighter(100)
        if self._ripple >= 0:
            ring = qcolor(self.accent.lighter(140).name(), int(150 * (1 - self._ripple)))
            p.setPen(QPen(ring, 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            grow = r.adjusted(-6 * self._ripple, -6 * self._ripple, 6 * self._ripple, 6 * self._ripple)
            p.drawRoundedRect(grow, grow.height() / 2, grow.height() / 2)
        side = r.height() * 0.5
        paint_icon(p, self.icon, QRectF(r.center().x() - side / 2, r.center().y() - side / 2, side, side),
                   icon_colour)
        p.end()


class Toggle(QAbstractButton):
    """Animated on/off switch."""

    def __init__(self, accent: str = "#8b5cf6", parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.accent = QColor(accent)
        self.setFixedSize(44, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pos = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(220)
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
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        t = max(0.0, min(1.0, self._pos))
        off, on = QColor(LINE), self.accent
        track = QColor(
            int(off.red() + (on.red() - off.red()) * t),
            int(off.green() + (on.green() - off.green()) * t),
            int(off.blue() + (on.blue() - off.blue()) * t),
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 6
        x = r.left() + 3 + (r.width() - d - 6) * self._pos
        if t > 0.5:
            glow = QRadialGradient(QPointF(x + d / 2, r.center().y()), d)
            glow.setColorAt(0, qcolor("white", 90))
            glow.setColorAt(1, qcolor("white", 0))
            p.setBrush(glow)
            p.drawEllipse(QPointF(x + d / 2, r.center().y()), d, d)
        p.setBrush(QColor("white"))
        p.drawEllipse(QRectF(x, r.top() + 3, d, d))
        p.end()


class Card(QFrame):
    """Rounded panel card with an animated hover border; optionally clickable."""

    clicked = pyqtSignal()

    def __init__(self, accent: str = "#8b5cf6", clickable: bool = False, glow: bool = False, parent=None):
        super().__init__(parent)
        self.accent = QColor(accent)
        self.clickable = clickable
        self.glow = glow
        self.tint: Optional[QColor] = None
        self._hover = 0.0
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(200)
        self._anim.valueChanged.connect(self._on_value)

    def _on_value(self, value) -> None:
        self._hover = float(value)
        self.update()

    def set_accent(self, accent: str) -> None:
        self.accent = QColor(accent)
        self.update()

    def enterEvent(self, event) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(1.0)
        self._anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(0.0)
        self._anim.start()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self.clickable and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
                event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, 16, 16)
        grad = QLinearGradient(r.topLeft(), r.bottomLeft())
        grad.setColorAt(0, QColor(CARD_HI))
        grad.setColorAt(1, QColor(CARD))
        p.fillPath(path, grad)
        tint = self.tint if self.tint is not None else (self.accent if self.glow else None)
        if tint is not None:
            wash = QRadialGradient(QPointF(r.left() + r.width() * 0.15, r.top()), r.width() * 0.9)
            wash.setColorAt(0, qcolor(tint.name(), 46))
            wash.setColorAt(1, qcolor(tint.name(), 0))
            p.fillPath(path, wash)
        border = QColor(LINE)
        if self._hover > 0:
            mix = self._hover * (1.0 if self.clickable else 0.45)
            border = QColor(
                int(border.red() + (self.accent.red() - border.red()) * mix),
                int(border.green() + (self.accent.green() - border.green()) * mix),
                int(border.blue() + (self.accent.blue() - border.blue()) * mix),
            )
        p.setPen(QPen(border, 1))
        p.drawPath(path)
        # soft top highlight
        hi = QLinearGradient(r.left(), 0, r.right(), 0)
        hi.setColorAt(0, qcolor("white", 0))
        hi.setColorAt(0.5, qcolor("white", 22 + int(20 * self._hover)))
        hi.setColorAt(1, qcolor("white", 0))
        p.setPen(QPen(QBrush(hi), 1))
        p.drawLine(QPointF(r.left() + 16, r.top() + 0.5), QPointF(r.right() - 16, r.top() + 0.5))
        p.end()


class RingGauge(QWidget):
    """Animated circular gauge with a sweeping gradient."""

    def __init__(self, label: str, accent: str = "#8b5cf6", parent=None):
        super().__init__(parent)
        self.label = label
        self.accent = QColor(accent)
        self.detail = ""
        self.available = True
        self._value = Spring(0.0, stiffness=60, damping=14)
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._last = _time.monotonic()
        self.setMinimumSize(132, 150)

    def set_value(self, percent: Optional[float], detail: str = "") -> None:
        self.available = percent is not None
        self._value.target = max(0.0, min(100.0, float(percent or 0.0)))
        self.detail = detail
        self._last = _time.monotonic()
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def value(self) -> float:
        return self._value.target

    def _tick(self) -> None:
        now = _time.monotonic()
        self._value.step(min(0.05, now - self._last))
        self._last = now
        if self._value.settled():
            self._value.snap()
            self._timer.stop()
        self.update()

    def _colour(self) -> QColor:
        v = self._value.value
        if v >= 90:
            return QColor(RED)
        if v >= 75:
            return QColor(AMBER)
        return self.accent

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height() - 30)
        r = QRectF((self.width() - side) / 2 + 8, 8, side - 16, side - 16)
        p.setPen(QPen(QColor(LINE), 9, cap=Qt.PenCapStyle.RoundCap))
        p.drawArc(r, 225 * 16, -270 * 16)
        colour = self._colour()
        value = max(0.0, min(100.0, self._value.value))
        if self.available and value > 0.3:
            grad = QConicalGradient(r.center(), 225)
            grad.setColorAt(0.0, colour.lighter(135))
            grad.setColorAt(0.75, colour)
            grad.setColorAt(1.0, colour.darker(130))
            glow = QPen(qcolor(colour.name(), 60), 15, cap=Qt.PenCapStyle.RoundCap)
            p.setPen(glow)
            p.drawArc(r, 225 * 16, int(-270 * 16 * value / 100))
            p.setPen(QPen(QBrush(grad), 9, cap=Qt.PenCapStyle.RoundCap))
            p.drawArc(r, 225 * 16, int(-270 * 16 * value / 100))
        p.setPen(QColor(TEXT))
        p.setFont(font(17, QFont.Weight.Bold))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, f"{value:.0f}%" if self.available else "...")
        p.setFont(font(9.5, QFont.Weight.DemiBold))
        p.setPen(QColor(TEXT2))
        p.drawText(QRectF(0, r.bottom() - 6, self.width(), 18), Qt.AlignmentFlag.AlignCenter, self.label)
        if self.detail:
            p.setFont(font(8.5))
            p.setPen(QColor(MUTED))
            p.drawText(QRectF(0, r.bottom() + 12, self.width(), 16), Qt.AlignmentFlag.AlignCenter, self.detail)
        p.end()


class MiniBar(QWidget):
    """Thin animated progress bar (used in the home PC card)."""

    def __init__(self, accent: str = "#8b5cf6", parent=None):
        super().__init__(parent)
        self.accent = QColor(accent)
        self._value = Spring(0.0, stiffness=80, damping=16)
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._last = _time.monotonic()
        self.setFixedHeight(6)

    def set_value(self, percent: float) -> None:
        self._value.target = max(0.0, min(100.0, float(percent or 0)))
        self._last = _time.monotonic()
        self._timer.start()

    def _tick(self) -> None:
        now = _time.monotonic()
        self._value.step(min(0.05, now - self._last))
        self._last = now
        if self._value.settled():
            self._value.snap()
            self._timer.stop()
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(LINE))
        p.drawRoundedRect(r, 3, 3)
        w = r.width() * max(0.0, min(100.0, self._value.value)) / 100
        if w > 1:
            grad = QLinearGradient(r.left(), 0, r.left() + w, 0)
            grad.setColorAt(0, self.accent.darker(115))
            grad.setColorAt(1, self.accent.lighter(130))
            p.setBrush(grad)
            p.drawRoundedRect(QRectF(r.left(), r.top(), w, r.height()), 3, 3)
        p.end()


class TypingDots(QWidget):
    """Three bouncing dots while Jarvis is thinking."""

    def __init__(self, accent: str = "#8b5cf6", parent=None):
        super().__init__(parent)
        self.accent = QColor(accent)
        self.setFixedSize(64, 34)
        self._t0 = _time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self.update)

    def showEvent(self, event) -> None:
        self._t0 = _time.monotonic()
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(LINE), 1))
        p.setBrush(QColor(CARD_HI))
        p.drawRoundedRect(r, 14, 14)
        t = _time.monotonic() - self._t0
        for i in range(3):
            phase = (t * 2.4 - i * 0.22) % 1.0
            lift = math.sin(phase * math.pi) if phase < 1 else 0
            colour = qcolor(self.accent.lighter(130).name(), int(120 + 135 * lift))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(colour)
            p.drawEllipse(QPointF(r.center().x() + (i - 1) * 12, r.center().y() - 4 * lift + 1), 3.6, 3.6)
        p.end()


class Avatar(QWidget):
    """The Jarvis orb: a glowing sphere that breathes (and spins when busy)."""

    def __init__(self, accent: str = "#8b5cf6", size: int = 40, parent=None):
        super().__init__(parent)
        self.accent = QColor(accent)
        self.busy = False
        self.setFixedSize(size, size)
        self._t0 = _time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self.update)

    def showEvent(self, event) -> None:
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = _time.monotonic() - self._t0
        r = QRectF(self.rect())
        c = r.center()
        rad = r.width() / 2 - 3
        breathe = 0.5 + 0.5 * math.sin(t * (4.0 if self.busy else 1.6))
        halo = QRadialGradient(c, rad + 3)
        halo.setColorAt(0.55, qcolor(self.accent.name(), int(70 + 60 * breathe)))
        halo.setColorAt(1.0, qcolor(self.accent.name(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(c, rad + 3, rad + 3)
        body = QRadialGradient(QPointF(c.x() - rad * 0.35, c.y() - rad * 0.4), rad * 1.4)
        body.setColorAt(0, self.accent.lighter(170))
        body.setColorAt(0.45, self.accent)
        body.setColorAt(1, self.accent.darker(260))
        p.setBrush(body)
        p.drawEllipse(c, rad * 0.8, rad * 0.8)
        ring = QConicalGradient(c, -t * (240 if self.busy else 50))
        ring.setColorAt(0.0, qcolor("white", 200))
        ring.setColorAt(0.25, qcolor("white", 0))
        ring.setColorAt(0.6, qcolor(self.accent.lighter(150).name(), 120))
        ring.setColorAt(1.0, qcolor("white", 200))
        p.setPen(QPen(QBrush(ring), 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, rad * 0.92, rad * 0.92)
        p.end()


# ── sidebar ─────────────────────────────────────────────────────────────
class Sidebar(QWidget):
    """Navigation rail: animated selection pill, hover glow and count badges."""

    selected = pyqtSignal(str)

    ITEM_H = 40
    TOP = 82

    def __init__(self, items: Sequence[Tuple[str, str, str]], bottom: Sequence[Tuple[str, str, str]],
                 accent: str = "#8b5cf6", parent=None):
        super().__init__(parent)
        self.items = list(items)
        self.bottom = list(bottom)
        self.accent = QColor(accent)
        self.current = self.items[0][0] if self.items else ""
        self.badges: Dict[str, int] = {}
        self.status_text = "Pronto"
        self.status_colour = QColor(GREEN)
        self.version = ""
        self._hover_key: Optional[str] = None
        self._hover_y = Spring(0.0, stiffness=420, damping=30)
        self._hover_alpha = 0.0
        self._pill = Spring(self._y_for(self.current), stiffness=420, damping=28)
        self._pill_h = Spring(self.ITEM_H, stiffness=500, damping=26)
        self._t0 = _time.monotonic()
        self._last = self._t0
        self.setFixedWidth(208)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    # geometry
    def _bottom_start(self) -> float:
        return self.height() - 46 - self.ITEM_H * len(self.bottom)

    def _y_for(self, key: str) -> float:
        for i, (k, _, _) in enumerate(self.items):
            if k == key:
                return self.TOP + i * self.ITEM_H
        for i, (k, _, _) in enumerate(self.bottom):
            if k == key:
                return self._bottom_start() + i * self.ITEM_H
        return self.TOP

    def _key_at(self, y: float) -> Optional[str]:
        for k, _, _ in self.items + self.bottom:
            top = self._y_for(k)
            if top <= y < top + self.ITEM_H:
                return k
        return None

    def set_current(self, key: str, animate: bool = True) -> None:
        self.current = key
        self._pill.target = self._y_for(key)
        self._pill_h.value = self.ITEM_H * 0.72  # squash, then spring back
        if not animate:
            self._pill.snap()
            self._pill_h.snap()
        self._timer.start()

    def set_accent(self, accent: str) -> None:
        self.accent = QColor(accent)
        self.update()

    def set_status(self, text: str, colour) -> None:
        self.status_text = text
        self.status_colour = QColor(colour)
        self.update()

    def set_badge(self, key: str, count: int) -> None:
        self.badges[key] = max(0, int(count or 0))
        self.update()

    # events
    def showEvent(self, event) -> None:
        self._pill.target = self._y_for(self.current)
        self._pill.snap()
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def resizeEvent(self, event) -> None:
        self._pill.target = self._y_for(self.current)
        self._pill.snap()
        super().resizeEvent(event)

    def mouseMoveEvent(self, event) -> None:
        key = self._key_at(event.position().y())
        if key != self._hover_key:
            self._hover_key = key
            if key is not None:
                if self._hover_alpha < 0.05:
                    self._hover_y.value = self._y_for(key)
                self._hover_y.target = self._y_for(key)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_key = None
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        key = self._key_at(event.position().y())
        if key is not None and event.button() == Qt.MouseButton.LeftButton:
            if key != self.current:
                self.set_current(key)
            self.selected.emit(key)
        super().mousePressEvent(event)

    def _tick(self) -> None:
        now = _time.monotonic()
        dt = min(0.05, now - self._last)
        self._last = now
        self._pill.target = self._y_for(self.current)
        self._pill.step(dt)
        self._pill_h.target = self.ITEM_H
        self._pill_h.step(dt)
        self._hover_y.step(dt)
        target_alpha = 1.0 if self._hover_key and self._hover_key != self.current else 0.0
        self._hover_alpha += (target_alpha - self._hover_alpha) * min(1.0, dt * 14)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = _time.monotonic() - self._t0
        r = QRectF(self.rect())

        # aurora behind the brand
        for i, (dx, dy, size, alpha) in enumerate(((40, 30, 120, 70), (150, 60, 90, 40))):
            cx = dx + 18 * math.sin(t * 0.45 + i * 2.1)
            cy = dy + 10 * math.cos(t * 0.38 + i)
            blob = QRadialGradient(QPointF(cx, cy), size)
            blob.setColorAt(0, qcolor(self.accent.name(), alpha))
            blob.setColorAt(1, qcolor(self.accent.name(), 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(blob)
            p.drawRect(QRectF(0, 0, r.width(), 150))

        # brand: orb + name + status
        c = QPointF(36, 38)
        pulse = 0.5 + 0.5 * math.sin(t * 2.0)
        halo = QRadialGradient(c, 22)
        halo.setColorAt(0.4, qcolor(self.accent.name(), int(90 + 70 * pulse)))
        halo.setColorAt(1, qcolor(self.accent.name(), 0))
        p.setBrush(halo)
        p.drawEllipse(c, 22, 22)
        body = QRadialGradient(QPointF(c.x() - 5, c.y() - 6), 20)
        body.setColorAt(0, self.accent.lighter(175))
        body.setColorAt(0.5, self.accent)
        body.setColorAt(1, self.accent.darker(240))
        p.setBrush(body)
        p.drawEllipse(c, 14, 14)
        p.setPen(QColor("white"))
        p.setFont(font(8, QFont.Weight.Black))
        p.drawText(QRectF(c.x() - 14, c.y() - 14, 28, 28), Qt.AlignmentFlag.AlignCenter, "DXS")
        p.setFont(font(12.5, QFont.Weight.Bold))
        p.setPen(QColor(TEXT))
        p.drawText(QRectF(62, 20, 140, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "Jarvis")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qcolor(self.status_colour.name(), int(80 + 100 * pulse)))
        p.drawEllipse(QPointF(66, 47), 5, 5)
        p.setBrush(self.status_colour)
        p.drawEllipse(QPointF(66, 47), 3, 3)
        p.setFont(font(8.5))
        p.setPen(QColor(TEXT2))
        p.drawText(QRectF(75, 38, 130, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self.status_text)

        # hover ghost
        if self._hover_alpha > 0.02:
            ghost = QRectF(12, self._hover_y.value + 3, r.width() - 24, self.ITEM_H - 6)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcolor("white", int(14 * self._hover_alpha)))
            p.drawRoundedRect(ghost, 11, 11)

        # selection pill
        h = self._pill_h.value - 6
        pill = QRectF(12, self._pill.value + (self.ITEM_H - h) / 2, r.width() - 24, h)
        grad = QLinearGradient(pill.topLeft(), pill.topRight())
        grad.setColorAt(0, qcolor(self.accent.name(), 120))
        grad.setColorAt(1, qcolor(self.accent.name(), 30))
        p.setBrush(grad)
        p.setPen(QPen(qcolor(self.accent.lighter(140).name(), 90), 1))
        p.drawRoundedRect(pill, 11, 11)
        glow = QRadialGradient(QPointF(pill.left(), pill.center().y()), 40)
        glow.setColorAt(0, qcolor(self.accent.lighter(150).name(), 120))
        glow.setColorAt(1, qcolor(self.accent.name(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawRoundedRect(pill, 11, 11)
        p.setBrush(self.accent.lighter(150))
        p.drawRoundedRect(QRectF(pill.left() + 1, pill.top() + 8, 3, max(2.0, pill.height() - 16)), 1.5, 1.5)

        # separator above the bottom group
        sep_y = self._bottom_start() - 8
        sep = QLinearGradient(16, 0, r.width() - 16, 0)
        sep.setColorAt(0, qcolor(LINE, 0))
        sep.setColorAt(0.5, QColor(LINE))
        sep.setColorAt(1, qcolor(LINE, 0))
        p.setPen(QPen(QBrush(sep), 1))
        p.drawLine(QPointF(16, sep_y), QPointF(r.width() - 16, sep_y))

        for key, label, icon in self.items + self.bottom:
            y = self._y_for(key)
            active = key == self.current
            colour = QColor(TEXT) if active else QColor(TEXT2 if key == self._hover_key else MUTED)
            paint_icon(p, icon, QRectF(26, y + 11, 18, 18), colour if not active else self.accent.lighter(165))
            p.setFont(font(10, QFont.Weight.DemiBold if active else QFont.Weight.Medium))
            p.setPen(colour if not active else QColor(TEXT))
            p.drawText(QRectF(56, y, 110, self.ITEM_H), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       label)
            count = self.badges.get(key, 0)
            if count:
                text = str(count) if count < 100 else "99+"
                bw = 12 + 7 * len(text)
                badge = QRectF(r.width() - 26 - bw, y + 11, bw, 18)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(qcolor(self.accent.name(), 200 if active else 140))
                p.drawRoundedRect(badge, 9, 9)
                p.setPen(QColor("white"))
                p.setFont(font(8, QFont.Weight.Bold))
                p.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)

        if self.version:
            p.setFont(font(8))
            p.setPen(QColor(MUTED))
            p.drawText(QRectF(26, r.height() - 36, r.width() - 40, 20),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"DXS Jarvis v{self.version}")
        p.end()


def section_label(text: str) -> QLabel:
    label = QLabel(text.upper())
    label.setObjectName("sectionLabel")
    return label


def muted_label(text: str = "", wrap: bool = True) -> QLabel:
    label = QLabel(text)
    label.setObjectName("muted")
    label.setWordWrap(wrap)
    return label


def expanding() -> QSizePolicy:
    return QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)


# ── tray / island menu ──────────────────────────────────────────────────
def menu_stylesheet(accent: str = "#8b5cf6") -> str:
    strong = qcolor(accent, 150).name(QColor.NameFormat.HexArgb)
    soft = qcolor(accent, 40).name(QColor.NameFormat.HexArgb)
    rim = qcolor(accent, 110).name(QColor.NameFormat.HexArgb)
    return f"""
    QMenu {{
        background: #15121e; border: 1px solid {rim}; border-radius: 14px;
        padding: 8px 6px; font-family: '{FONT}'; font-size: 13px; color: {TEXT};
    }}
    QMenu::item {{ padding: 8px 30px 8px 14px; margin: 1px 2px; border-radius: 9px; background: transparent; }}
    QMenu::item:selected {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {strong}, stop:1 {soft});
        color: white;
    }}
    QMenu::item:disabled {{ color: {MUTED}; }}
    QMenu::separator {{ height: 1px; background: {LINE}; margin: 6px 12px; }}
    QMenu::right-arrow {{ width: 8px; height: 8px; }}
    """


def style_menu(menu, accent: str = "#8b5cf6") -> None:
    """Rounded, translucent DXS look for a QMenu."""
    menu.setWindowFlags(menu.windowFlags() | Qt.WindowType.FramelessWindowHint
                        | Qt.WindowType.NoDropShadowWindowHint)
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    menu.setStyleSheet(menu_stylesheet(accent))


class MenuHeader(QWidget):
    """Top of the tray menu: the DXS orb, the name and the live status."""

    def __init__(self, parent=None, accent: str = "#8b5cf6"):
        super().__init__(parent)
        self.accent = QColor(accent)
        self.status = "Desligado"
        self.status_colour = QColor(RED)
        self.setFixedSize(236, 56)

    def set_status(self, text: str, colour) -> None:
        self.status = text
        self.status_colour = QColor(colour)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QPointF(30, 28)
        halo = QRadialGradient(c, 20)
        halo.setColorAt(0.4, qcolor(self.accent.name(), 120))
        halo.setColorAt(1, qcolor(self.accent.name(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(c, 20, 20)
        body = QRadialGradient(QPointF(c.x() - 4, c.y() - 5), 16)
        body.setColorAt(0, self.accent.lighter(175))
        body.setColorAt(0.5, self.accent)
        body.setColorAt(1, self.accent.darker(240))
        p.setBrush(body)
        p.drawEllipse(c, 12, 12)
        p.setPen(QColor("white"))
        p.setFont(font(7, QFont.Weight.Black))
        p.drawText(QRectF(c.x() - 12, c.y() - 12, 24, 24), Qt.AlignmentFlag.AlignCenter, "DXS")
        p.setFont(font(11, QFont.Weight.Bold))
        p.setPen(QColor(TEXT))
        p.drawText(QRectF(54, 10, 170, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "DXS Jarvis")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.status_colour)
        p.drawEllipse(QPointF(58, 37), 3.2, 3.2)
        p.setFont(font(8.5))
        p.setPen(QColor(TEXT2))
        p.drawText(QRectF(66, 28, 160, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.status)
        line = QLinearGradient(12, 0, self.width() - 12, 0)
        line.setColorAt(0, qcolor(self.accent.name(), 0))
        line.setColorAt(0.5, qcolor(self.accent.name(), 140))
        line.setColorAt(1, qcolor(self.accent.name(), 0))
        p.setPen(QPen(QBrush(line), 1))
        p.drawLine(QPointF(12, self.height() - 1), QPointF(self.width() - 12, self.height() - 1))
        p.end()
