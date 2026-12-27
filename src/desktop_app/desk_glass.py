"""The glass shared by the top bar, the dock and the quick panel (DXS edition).

It wears the theme of the island. Everything still is drawn once and kept, so
a repaint is one picture on the screen.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from PyQt6.QtCore import QFileInfo, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPixmap
from PyQt6.QtWidgets import QFileIconProvider, QWidget

from jarvis.utils.desk_pc import program_key
from desktop_app import island_art as art
from desktop_app import island_themes as themes
from desktop_app.dxs_ui import CENTRE, write
from desktop_app.island_art import Weight, alpha, sans

INK, DIM, FAINT = "#f5f3ff", "#b9b3cf", "#857f9c"
_icons: Dict[Tuple[str, int], Optional[QPixmap]] = {}


def floating(widget: QWidget, *, focus: bool = False) -> None:
    """A window of the desk: on top, out of the taskbar, and without taking the keyboard unless asked."""
    flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.NoDropShadowWindowHint
    widget.setWindowFlags(flags if focus else flags | Qt.WindowType.WindowDoesNotAcceptFocus)
    widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    if not focus:
        widget.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)


class Dress:
    """Theme and colours of the desk, the ones of the island."""

    def __init__(self, theme: str = "padrao", accent: str = "#8b5cf6"):
        self.theme = theme if theme in themes.LOOKS else "padrao"
        self.accent = QColor(accent)
        self.colours: List[QColor] = themes.palette(self.theme) or art.companions(self.accent)

    def __eq__(self, other) -> bool:
        return isinstance(other, Dress) and (self.theme, self.accent.rgb()) == (other.theme, other.accent.rgb())


def glass(p: QPainter, rect: QRectF, radius: float, dress: Dress, light: float = 0.24, opacity: float = 0.94) -> None:
    shape = art.squircle(rect, radius)
    fill = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    for stop, colour in enumerate(themes.LOOKS[dress.theme].glass):
        fill.setColorAt(stop, alpha(colour, opacity))
    p.fillPath(shape, fill)
    p.save()
    p.setClipPath(shape, Qt.ClipOperation.IntersectClip)
    art.aurora(p, rect, dress.colours, 1.7 + rect.x() * 0.01, light)
    p.restore()
    art.glass_edge(p, shape, rect)


def tile(p: QPainter, rect: QRectF, radius: float = 20, strength: float = 0.06, colour="#ffffff") -> None:
    """A pane inside the glass."""
    shape = art.squircle(rect, radius)
    p.fillPath(shape, alpha(colour, strength))
    art.glass_edge(p, shape, rect, 0.55)


def still(size: Tuple[int, int], ratio: float, draw) -> QPixmap:
    """``draw(painter)`` kept as a picture."""
    picture = QPixmap(round(size[0] * ratio), round(size[1] * ratio))
    picture.setDevicePixelRatio(ratio)
    picture.fill(Qt.GlobalColor.transparent)
    p = QPainter(picture)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    draw(p)
    p.end()
    return picture


def program_icon(path: str, size: int) -> Optional[QPixmap]:
    """The icon of a program at twice its size on screen, or None. Asked of Windows once."""
    key = (path.lower(), size)
    if key not in _icons:
        icon = QFileIconProvider().icon(QFileInfo(path)) if path and not path.lower().endswith("applicationframehost.exe") else None
        picture = icon.pixmap(size * 2, size * 2) if icon is not None and not icon.isNull() else None
        _icons[key] = None if picture is None or picture.isNull() else picture
    return _icons[key]


def paint_program(p: QPainter, rect: QRectF, path: str, name: str, dress: Dress) -> None:
    """Its icon, or a tile with its first letter when Windows has none to give."""
    picture = program_icon(path, 48)
    if picture is not None:
        p.drawPixmap(rect, picture, QRectF(picture.rect()))
        return
    first = dress.colours[sum(map(ord, program_key(path) or name)) % len(dress.colours)]
    fill = QLinearGradient(rect.topLeft(), rect.bottomRight())
    fill.setColorAt(0, first.lighter(125))
    fill.setColorAt(1, first.darker(150))
    p.fillPath(art.squircle(rect, rect.width() * 0.28), fill)
    write(p, rect, (name or "?")[0].upper(), sans(rect.width() * 0.5, Weight.Bold), "#ffffff", CENTRE)


def hover_light(p: QPainter, rect: QRectF, amount: float, radius: float = 12) -> None:
    if amount > 0.01:
        p.fillPath(art.squircle(rect, radius), alpha("#ffffff", 0.11 * amount))


def shadow(p: QPainter, size: Tuple[int, int], rect: QRectF, radius: float, dress: Dress) -> None:
    """Depth under the glass. Costly, so only inside ``still``."""
    shape = art.squircle(rect, radius)
    for colour, blur, down, strength in ((QColor(0, 0, 0, 165), 9, 5, 0.75), (dress.colours[0], 11, 3, 0.18)):
        p.setOpacity(strength)
        p.drawPixmap(QPointF(-art.SHADOW_PAD, down - art.SHADOW_PAD), art.soft_shadow(size, shape, colour, blur))
    p.setOpacity(1.0)
