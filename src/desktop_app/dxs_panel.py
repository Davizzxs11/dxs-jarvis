"""DXS panel: the big window that opens out of the island.

Clicking the island makes it grow into this pane of dark glass. A dock at the
bottom switches between pages: Início, Conversa, Memória, Tarefas, Lembretes,
Música, Copiados, Meu PC, Cérebro and Configurações, and each one lights the
glass with its own colours. Everything the panel does goes through
``PanelHooks`` (set by the tray app), so the panel itself never talks to the
daemon, Spotify or Windows directly.

Data lives in local JSON files next to the Jarvis database (see
``jarvis.utils.dxs_stores``); the memory map reads the graph memory database
read-only.
"""

from __future__ import annotations

import math
import os
import random
import time as _time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

from PyQt6.QtCore import (
    QEasingCurve, QPoint, QPointF, QRectF, Qt, QThread, QTimer, QVariantAnimation, pyqtSignal,
)
from PyQt6.QtGui import (
    QColor, QFontMetrics, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
    QRadialGradient,
)
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QScrollArea, QSlider, QStackedWidget, QVBoxLayout, QWidget,
)

from jarvis.debug import debug_log
from jarvis.utils.briefing import date_spoken
from jarvis.utils.dxs_stores import (
    ClipboardHistory, ConversationLog, TaskStore, clipboard_path, conversation_path,
    format_bytes, format_uptime, parse_when_text, tasks_path, time_ago,
)
from jarvis.utils.reminders import ReminderStore, reminders_path
from jarvis.utils.scenes import PERSONALITIES, THEMES, theme_for
from jarvis.utils.watchful import parse_leave_time

from desktop_app import island_art as art
from desktop_app import island_themes
from desktop_app.dxs_sounds import sounds
from desktop_app.dxs_ui import (
    ACCENT_CHOICES, AMBER, CENTRE, DARK, GREEN, MUTED, RED, RIGHT, TEXT, TEXT2,
    ActionRow, Card, Depth, Dock, EmptyState, IconButton, Living, Row, StatusPill, Toggle, TypingDots,
    app_tile, arrive, card_title, muted_label, paint_icon, panel_stylesheet, qcolor, ring, start_painting, write,
)
from desktop_app.island_art import Weight, alpha, sans, tight

SHADOW = 34
PANEL_W = 1040
PANEL_H = 700
TOP_GAP = 58  # below the collapsed island
GAP = 14

# key, label, icon and the two colours of its tile (empty: follow the accent)
NAV_ITEMS = (
    ("home", "Início", "home", "", ""),
    ("chat", "Conversa", "chat", "#38d0f5", "#1583e0"),
    ("memory", "Memória", "memory", "#ff7ac6", "#b836d6"),
    ("tasks", "Tarefas", "tasks", "#4aa8ff", "#3565f0"),
    ("reminders", "Lembretes", "bell", "#2dd4a0", "#0f9b8e"),
    ("music", "Música", "music", "#ff5c8a", "#d93a9b"),
    ("clipboard", "Copiados", "copy", "#ffb224", "#ff7a3d"),
    ("pc", "Meu PC", "pc", "#8be36b", "#1f9d5a"),
    ("brain", "Cérebro", "brain", "#c9a2ff", "#7c4df0"),
    ("settings", "Configurações", "settings", "#a3abc2", "#535b75"),
)
PAGE_KEYS = tuple(item[0] for item in NAV_ITEMS)
COLOURS = {key: (first, second) for key, _, _, first, second in NAV_ITEMS}

SUGGESTIONS = (
    ("clock", "Que horas são em Tóquio?"),
    ("music", "Toca minhas músicas curtidas"),
    ("search", "Que erro é esse na minha tela?"),
    ("folder", "Cadê a planilha que mexi ontem?"),
)


# ── pure helpers ────────────────────────────────────────────────────────

def greeting_for(now: datetime, name: str) -> str:
    hour = now.hour
    if 5 <= hour < 12:
        word = "Bom dia"
    elif 12 <= hour < 18:
        word = "Boa tarde"
    else:
        word = "Boa noite"
    return f"{word}, {name}!" if name else f"{word}!"


def default_user_name(configured: str = "") -> str:
    name = (configured or "").strip()
    if not name:
        raw = os.environ.get("USERNAME") or os.environ.get("USER") or ""
        name = raw.replace(".", " ").replace("_", " ").split(" ")[0] if raw else ""
    return name[:1].upper() + name[1:] if name else ""


def day_label(due: datetime, now: datetime) -> str:
    days = (due.date() - now.date()).days
    if days == 0:
        return "hoje"
    if days == 1:
        return "amanhã"
    if days == -1:
        return "ontem"
    return due.strftime("%d/%m")


def countdown(due: datetime, now: datetime) -> str:
    seconds = (due - now).total_seconds()
    if seconds <= 0:
        return "agora"
    minutes = int(math.ceil(seconds / 60))
    if minutes < 60:
        return f"em {minutes} min"
    hours, rest = divmod(minutes, 60)
    if hours < 24:
        return f"em {hours}h{rest:02d}" if rest else f"em {hours}h"
    return f"em {hours // 24} dia" + ("s" if hours // 24 > 1 else "")


def radial_layout(nodes: List[dict], edges: List[dict]) -> Dict[str, tuple]:
    """Place a tree on rings: id -> (angle, depth). Leaves share the circle."""
    children: Dict[str, List[str]] = {}
    for edge in edges:
        children.setdefault(edge["source"], []).append(edge["target"])
    ids = {n["id"] for n in nodes}
    parents = {e["target"] for e in edges}
    roots = [n["id"] for n in nodes if n["id"] not in parents] or ([nodes[0]["id"]] if nodes else [])
    leaves: Dict[str, int] = {}

    def count(nid: str, seen: set) -> int:
        if nid in seen:
            return 0
        seen.add(nid)
        kids = [k for k in children.get(nid, []) if k in ids]
        leaves[nid] = max(1, sum(count(k, seen) for k in kids)) if kids else 1
        return leaves[nid]

    seen: set = set()
    for root in roots:
        count(root, seen)
    out: Dict[str, tuple] = {}

    def place(nid: str, start: float, span: float, depth: int, done: set) -> None:
        if nid in done:
            return
        done.add(nid)
        out[nid] = (start + span / 2, depth)
        kids = [k for k in children.get(nid, []) if k in ids]
        total = sum(leaves.get(k, 1) for k in kids) or 1
        cursor = start
        for kid in kids:
            share = span * leaves.get(kid, 1) / total
            place(kid, cursor, share, depth + 1, done)
            cursor += share

    done: set = set()
    span = 2 * math.pi / max(1, len(roots))
    for i, root in enumerate(roots):
        place(root, i * span, span, 0, done)
    return out


def _write_config(values: Dict[str, Any]) -> bool:
    from jarvis.config import _load_json, _save_json, get_config_path

    path = get_config_path()
    data = _load_json(path)
    data.update(values)
    path.parent.mkdir(parents=True, exist_ok=True)
    return bool(_save_json(path, data))


# ── plumbing ────────────────────────────────────────────────────────────
class PanelHooks:
    """What the panel can ask the app to do. Unset hooks are simply skipped."""

    def __init__(self, **kwargs):
        self.submit: Optional[Callable[[str], None]] = None
        self.listen: Optional[Callable[[], None]] = None
        self.media: Optional[Callable[[str], None]] = None
        self.music: Optional[Callable[[], tuple]] = None          # (MusicInfo|None, QPixmap|None, QColor)
        self.weather: Optional[Callable[[], Optional[dict]]] = None
        self.state: Optional[Callable[[], tuple]] = None          # (text, colour)
        self.get_volume: Optional[Callable[[], Optional[int]]] = None
        self.set_volume: Optional[Callable[[int], None]] = None
        self.open_settings: Optional[Callable[[], None]] = None
        self.connect_spotify: Optional[Callable[[], None]] = None
        self.check_update: Optional[Callable[[], None]] = None
        self.open_memory_viewer: Optional[Callable[[], None]] = None
        self.change_groq_key: Optional[Callable[[], None]] = None
        self.restart_jarvis: Optional[Callable[[], None]] = None
        self.open_data_dir: Optional[Callable[[], None]] = None
        self.clipboard_enabled: Optional[Callable[[bool], None]] = None
        self.accent_changed: Optional[Callable[[str], None]] = None
        self.settings: Optional[Callable[[], Any]] = None         # loads Settings
        self.briefing: Optional[Callable[[], None]] = None        # "Bom dia, Jarvis"
        self.change_voice: Optional[Callable[[Optional[str], float, str], bool]] = None  # (model, pace, sample)
        self.weather_changed: Optional[Callable[[], None]] = None
        self.connect_orders: Optional[Callable[[], None]] = None
        self.island_changed: Optional[Callable[[], None]] = None  # theme, lyrics, notices
        self.island_tool: Optional[Callable[[str], None]] = None  # trophies, recap, broom, slow
        for key, value in kwargs.items():
            setattr(self, key, value)

    def call(self, name: str, *args):
        fn = getattr(self, name, None)
        if fn is None:
            return None
        try:
            return fn(*args)
        except Exception as exc:  # a hook failing never breaks the panel
            debug_log(f"panel hook {name} failed: {type(exc).__name__}: {exc}", "desktop")
            return None


class _Job(QThread):
    done = pyqtSignal(object)

    def __init__(self, fn: Callable[[], Any]):
        super().__init__()
        self._fn = fn

    def run(self):
        try:
            result = self._fn()
        except Exception as exc:
            result = exc
        self.done.emit(result)


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


def _hbox(*widgets, spacing: int = 10, stretch_at: Optional[int] = None) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(spacing)
    for i, w in enumerate(widgets):
        if i == stretch_at:
            row.addStretch(1)
        if isinstance(w, QWidget):
            row.addWidget(w)
        else:
            row.addLayout(w)
    if stretch_at is not None and stretch_at >= len(widgets):
        row.addStretch(1)
    return row


def _button(text: str, accent: bool = False, chip: bool = False, checkable: bool = False) -> QPushButton:
    btn = QPushButton(text)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    if accent:
        btn.setProperty("accent", True)
    if chip:
        btn.setProperty("chip", True)
    btn.setCheckable(checkable)
    return btn


def _scroller(spacing: int = 8) -> Tuple[QScrollArea, QVBoxLayout]:
    """A frameless scroll area and the column inside it."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    holder = QWidget()
    column = QVBoxLayout(holder)
    column.setContentsMargins(0, 0, 10, 0)
    column.setSpacing(spacing)
    area.setWidget(holder)
    return area, column


# ── shared widgets ──────────────────────────────────────────────────────
class Tile(QWidget):
    """A coloured app tile on its own."""

    def __init__(self, icon: str, colours: Tuple[str, str], size: int = 36, parent=None):
        super().__init__(parent)
        self.icon, self.colours = icon, colours
        self.setFixedSize(size, size)

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        app_tile(p, QRectF(self.rect()).adjusted(1, 1, -1, -1), self.icon, *self.colours)
        p.end()


class Bubble(QWidget):
    """One message. Yours in colour on the right, Jarvis's in glass on the left."""

    def __init__(self, role: str, text: str, accent: QColor, max_width: int, parent=None):
        super().__init__(parent)
        self.role = role
        self.accent = QColor(accent)
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.label.setStyleSheet("font-size: 15px;")
        longest = max((art.text_width(line, sans(15)) for line in text.splitlines()), default=30.0)
        self.label.setFixedWidth(int(min(max_width, longest + 6)))
        column = QVBoxLayout(self)
        column.setContentsMargins(17, 11, 17, 12)
        column.addWidget(self.label)

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        shape, corner = QPainterPath(), QPainterPath()
        shape.addRoundedRect(r, 20, 20)
        corner.addRoundedRect(QRectF(r.right() - 20 if self.role == "user" else r.left(), r.bottom() - 20, 20, 20), 6, 6)
        shape = shape.united(corner)  # the corner next to who said it
        if self.role == "user":
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            g.setColorAt(0, self.accent.lighter(112))
            g.setColorAt(1, art.shift_hue(self.accent, 30).darker(112))
            p.fillPath(shape, g)
        else:
            p.fillPath(shape, alpha("#ffffff", 0.1))
            art.glass_edge(p, shape, r, 0.7)
        p.end()


def bubble_row(role: str, text: str, accent: QColor, max_width: int = 520) -> QWidget:
    row = QWidget()
    line = QHBoxLayout(row)
    line.setContentsMargins(0, 0, 0, 0)
    bubble = Bubble(role, text, accent, max_width)
    if role == "user":
        line.addStretch(1)
    line.addWidget(bubble)
    if role != "user":
        line.addStretch(1)
    return row


class ComposerBar(Card):
    """Where you type to Jarvis. A light runs around it while he thinks."""

    submitted = pyqtSignal(str)
    listen = pyqtSignal()

    def __init__(self, accent: str, placeholder: str = "Pergunte ao Jarvis…", parent=None):
        super().__init__(accent, live=True, parent=parent)
        self.busy = False
        self.setFixedHeight(54)
        self.input = QLineEdit()
        self.input.setProperty("flat", True)
        self.input.setPlaceholderText(placeholder)
        self.input.returnPressed.connect(self._send)
        self.mic = IconButton("mic", "Falar agora", 40, accent)
        self.mic.clicked.connect(self.listen.emit)
        self.send = IconButton("send", "Enviar", 40, accent, look="accent")
        self.send.clicked.connect(self._send)
        row = QHBoxLayout(self)
        row.setContentsMargins(52, 7, 8, 7)
        row.setSpacing(6)
        row.addWidget(self.input, 1)
        row.addWidget(self.mic)
        row.addWidget(self.send)

    def _send(self) -> None:
        text = self.input.text().strip()
        if text:
            self.input.clear()
            self.submitted.emit(text)

    def set_busy(self, busy: bool) -> None:
        self.busy = busy

    def mouseReleaseEvent(self, event) -> None:
        self.input.setFocus()
        event.accept()  # typing is not a click on the card behind

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = start_painting(self)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        lights = art.companions(self.accent)
        art.orb(p, QPointF(29, r.center().y()), 12, self.t(), lights, 1.0 if self.busy else 0.1)
        if self.busy or self.input.hasFocus():
            art.comet(p, art.squircle(r, r.height() / 2), r.center(), lights, self.t() * (1.0 if self.busy else 0.4),
                      1.0 if self.busy else 0.7)
        p.end()


class MusicCard(Card):
    """The player: the cover, its blurred light behind, a wave for the progress."""

    def __init__(self, panel: "DxsPanel", big: bool = False, parent=None):
        super().__init__(panel.accent.name(), clickable=not big, live=True, radius=30 if big else 26, parent=parent)
        self.panel, self.big = panel, big
        self.info = None
        self._playing = 0.0
        self._cover: Optional[QPixmap] = None
        self._blur: Optional[QPixmap] = None
        self._lights = art.companions(panel.accent)
        if not big:
            self.clicked.connect(lambda: panel.show_page("music"))
        size = 52 if big else 42
        self.prev = IconButton("previous", "Anterior", size, panel.accent.name(), parent=self)
        self.play = IconButton("play", "Tocar / pausar", size + 14, panel.accent.name(), look="light", parent=self)
        self.next = IconButton("next", "Próxima", size, panel.accent.name(), parent=self)
        for button, action in ((self.prev, "previous"), (self.play, "play_pause"), (self.next, "next")):
            button.clicked.connect(lambda _c=False, a=action: self._media(a))
        self.vol_icon = IconButton("volume", "Volume do Spotify", 32, panel.accent.name(), parent=self)
        self.vol_icon.clicked.connect(self.load_volume)
        self.volume = QSlider(Qt.Orientation.Horizontal, self)
        self.volume.setRange(0, 100)
        self.volume.setToolTip("Volume do Spotify")
        self.volume.sliderReleased.connect(self._volume_released)

    def resizeEvent(self, event) -> None:
        w, h = self.width(), self.height()
        middle = h - (58 if self.big else 45)
        gap = 16 if self.big else 8
        total = self.prev.width() + self.play.width() + self.next.width() + 2 * gap
        x = (w - total) // 2 if self.big else 16
        for button in (self.prev, self.play, self.next):
            button.move(x, middle - button.height() // 2)
            x += button.width() + gap
        slider, edge = (116, 32) if self.big else (92, 20)
        self.volume.setGeometry(w - slider - edge, middle - 12, slider, 24)
        self.vol_icon.move(w - slider - edge - 38, middle - 16)
        super().resizeEvent(event)

    def _media(self, action: str) -> None:
        self.panel.hooks.call("media", action)
        self.panel.refresh_music_soon()

    def load_volume(self) -> None:
        def got(level) -> None:
            if isinstance(level, int):
                self.volume.blockSignals(True)
                self.volume.setValue(level)
                self.volume.blockSignals(False)
                self.volume.setEnabled(True)
            else:
                self.volume.setEnabled(False)
                self.volume.setToolTip("Abra o Spotify pra ajustar o volume dele aqui")
        if self.panel.hooks.get_volume is None:
            self.volume.setEnabled(False)
            return
        self.panel.run_job(lambda: self.panel.hooks.call("get_volume"), got)

    def _volume_released(self) -> None:
        level = self.volume.value()
        self.panel.run_job(lambda: self.panel.hooks.call("set_volume", level), lambda _r: None)

    def update_music(self, info, pixmap, colour) -> None:
        self.info = info
        fresh = pixmap if info is not None and pixmap is not None and not pixmap.isNull() else None
        if (fresh.cacheKey() if fresh else None) != (self._cover.cacheKey() if self._cover else None):
            self._cover = fresh
            image = fresh.toImage() if fresh else None
            self._blur = art.blurred(image) if image else None
            self._lights = art.cover_palette(image, self.panel.accent) if image else art.companions(self.panel.accent)
        self.play.set_icon("pause" if info is not None and getattr(info, "playing", False) else "play")

    def _paint_cover(self, p: QPainter, rect: QRectF) -> None:
        beat = math.sin(self.t() * 6.3) * 0.008 * self._playing - 0.03 * (1 - self._playing)
        grow = rect.width() * beat
        rect = rect.adjusted(-grow, -grow, grow, grow)
        shape = art.squircle(rect, rect.width() * 0.2)
        art.glow(p, rect.center(), rect.width() * 0.95, self._lights[0], 0.16 + 0.34 * self._playing)
        p.save()
        p.setClipPath(shape, Qt.ClipOperation.IntersectClip)
        if self._cover is not None:
            p.drawPixmap(rect, self._cover, QRectF(self._cover.rect()))
        else:
            g = QLinearGradient(rect.topLeft(), rect.bottomRight())
            g.setColorAt(0, self._lights[1])
            g.setColorAt(1, self._lights[0].darker(150))
            p.fillRect(rect, g)
            side = rect.width() * 0.5
            paint_icon(p, "music", QRectF(rect.center().x() - side / 2, rect.center().y() - side / 2, side, side), TEXT)
        p.restore()
        art.glass_edge(p, shape, rect)

    def paint_inside(self, p: QPainter, r: QRectF) -> None:
        info, t = self.info, self.t()
        playing = bool(info is not None and getattr(info, "playing", False))
        self._playing += ((1.0 if playing else 0.0) - self._playing) * 0.1
        if self._blur is not None:
            side = max(r.width(), r.height()) * 1.2
            drift = 30 * math.sin(t * 0.2)
            p.drawPixmap(QRectF(r.center().x() - side / 2 + drift, r.center().y() - side / 2, side, side),
                         self._blur, QRectF(self._blur.rect()))
            p.fillRect(r, QColor(9, 6, 18, 120))
        art.aurora(p, r, self._lights, t * 0.8, 0.12 + 0.3 * self._playing)
        title = (info.title or "Spotify") if info is not None else "Nada tocando"
        artist = (info.artist or "") if info is not None else "Dá o play ou peça uma música"
        if self.big:
            cover = QRectF(30, 30, 218, 218)
            x, width = cover.right() + 32, r.right() - 28 - cover.right() - 32
            lines = art.lay_out(title, sans(32, Weight.Bold), width, 3)
            y = cover.center().y() - (len(lines) * 38 + 30) / 2 + 30
            p.setFont(sans(32, Weight.Bold))
            p.setPen(QColor(TEXT))
            for i, line in enumerate(lines):
                p.drawText(QPointF(x, y + i * 38), " ".join(word for word, _, _ in line))
            art.marquee(p, QRectF(x, y + len(lines) * 38 - 24, width, 26), sans(18), artist, t, alpha(TEXT, 0.75))
            track = QRectF(32, r.bottom() - 146, r.width() - 64, 18)
            bars = 46  # a wide equaliser rising behind the progress
            step = track.width() / bars
            p.setPen(Qt.PenStyle.NoPen)
            for i, level in enumerate(art.equaliser_levels(t, bars)):
                tall = 6 + 64 * level * self._playing * (0.35 + 0.65 * math.sin(math.pi * (i + 0.5) / bars))
                p.setBrush(alpha(art.blend(self._lights[0], self._lights[1], i / bars).lighter(125), 0.34))
                p.drawRoundedRect(QRectF(track.left() + i * step + 2, track.top() - 10 - tall, step - 4, tall), 3, 3)
        else:
            cover = QRectF(18, 18, 92, 92)
            x, width = cover.right() + 18, r.right() - 18 - cover.right() - 18
            art.marquee(p, QRectF(x, 32, width, 28), sans(21, Weight.Bold), title, t, TEXT)
            art.marquee(p, QRectF(x, 60, width, 20), sans(14), artist, t, alpha(TEXT, 0.75))
            if playing:
                art.equaliser(p, QRectF(x, 87, 44, 18), t, self._lights, 6)
            track = QRectF(20, 134, r.width() - 40, 18)
        self._paint_cover(p, cover)
        if info is None or not info.duration_ms:
            return
        from desktop_app.notch import format_ms

        position = info.position_ms(_time.monotonic())
        art.progress_wave(p, track, position / info.duration_ms, t, QColor("#ffffff"), self._playing)
        times = QRectF(track.left(), track.bottom() + 2, track.width(), 18)
        write(p, times, format_ms(position), sans(13, Weight.DemiBold), alpha(TEXT, 0.75))
        write(p, times, format_ms(info.duration_ms), sans(13, Weight.DemiBold), alpha(TEXT, 0.75), RIGHT)


class Toast(QWidget):
    """A short message that pops up over the dock."""

    def __init__(self, parent):
        super().__init__(parent)
        self.text = ""
        self.colour = QColor(GREEN)
        self._t = 0.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(2600)
        self._anim.valueChanged.connect(self._on_value)
        self._anim.finished.connect(self.hide)
        self.hide()

    def _on_value(self, value) -> None:
        self._t = float(value)
        self.update()

    def show_text(self, text: str, colour) -> None:
        self.text = text
        self.colour = QColor(colour)
        width = int(art.text_width(text, sans(15, Weight.DemiBold))) + 62
        parent = self.parentWidget()
        self.setGeometry((parent.width() - width) // 2, parent.height() - 176, width, 62)
        self.show()
        self.raise_()
        self._anim.stop()
        self._anim.start()

    def paintEvent(self, event) -> None:
        rise = art.ease_out(self._t / 0.14)
        leave = 1.0 - max(0.0, (self._t - 0.88) / 0.12)
        p = start_painting(self)
        p.setOpacity(max(0.0, min(rise * 1.3, leave, 1.0)))
        r = QRectF(self.rect()).adjusted(4, 8, -4, -8).translated(0, 14 * (1 - rise) + 8 * (1 - leave))
        squeeze = r.width() * 0.2 * (1 - rise)
        r.adjust(squeeze, 0, -squeeze, 0)
        shape = art.squircle(r, r.height() / 2)
        p.fillPath(shape, QColor("#1c172b"))
        art.glass_edge(p, shape, r, 1.3)
        c = QPointF(r.left() + 22, r.center().y())
        art.glow(p, c, 18, self.colour, 0.6)
        p.setBrush(self.colour)
        p.drawEllipse(c, 4.5, 4.5)
        write(p, r.adjusted(38, 0, -10, 0), self.text, sans(15, Weight.DemiBold), TEXT)
        p.end()


# ── pages ───────────────────────────────────────────────────────────────
class Page(QWidget):
    """One page: a header, then its tiles in ``body``."""

    key = ""

    def __init__(self, panel: "DxsPanel", title: str, subtitle: str, *tools: QWidget, scroll: bool = False):
        super().__init__()
        self.panel = panel
        self.focus_first: Optional[QWidget] = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(16)
        self.title = QLabel(title)
        self.title.setObjectName("pageTitle")
        self.subtitle = QLabel(subtitle)
        self.subtitle.setObjectName("pageSubtitle")
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addWidget(self.title)
        words.addWidget(self.subtitle)
        header = QHBoxLayout()
        header.setSpacing(8)
        header.addLayout(words, 1)
        for tool in tools:
            header.addWidget(tool, 0, Qt.AlignmentFlag.AlignTop)
        self.corner = QWidget()  # keeps the header clear of the window buttons
        self.corner.setFixedSize(1, 58)
        header.addWidget(self.corner)
        outer.addLayout(header)
        self.scroll_area = None
        if scroll:
            self.scroll_area, self.body = _scroller(GAP)
            self.body.setContentsMargins(0, 0, 12, 6)
            outer.addWidget(self.scroll_area, 1)
        else:
            self.body = QVBoxLayout()
            self.body.setContentsMargins(0, 0, 0, 0)
            self.body.setSpacing(GAP)
            outer.addLayout(self.body, 1)

    @property
    def accent(self) -> QColor:
        return self.panel.accent

    @property
    def colours(self) -> Tuple[str, str]:
        first, second = self.panel.dock.colours(self.key)
        return first.name(), second.name()

    def on_show(self) -> None:
        self.refresh()

    def on_hide(self) -> None:
        pass

    def refresh(self) -> None:
        pass

    def reveal_widgets(self) -> List[QWidget]:
        return []


class JarvisCard(Card):
    """Jarvis on the home page: the sphere, the last exchange and the composer."""

    def __init__(self, panel: "DxsPanel", parent=None):
        super().__init__(panel.accent.name(), clickable=True, glow=True, live=True, parent=parent)
        self.panel = panel
        self.heard = self.reply = ""
        self._energy = 0.15
        self._since = -10.0
        self.clicked.connect(lambda: panel.show_page("chat"))
        self.setToolTip("Abrir a conversa")
        self.composer = ComposerBar(panel.accent.name())
        self.composer.set_live(False)  # it is painted again with this card
        column = QVBoxLayout(self)
        column.setContentsMargins(16, 0, 16, 16)
        column.addStretch(1)
        column.addWidget(self.composer)

    def set_exchange(self, heard: str, reply: str) -> None:
        if (heard, reply) != (self.heard, self.reply):
            self.heard, self.reply, self._since = heard, reply, self.t()

    def paint_inside(self, p: QPainter, r: QRectF) -> None:
        t, busy = self.t(), self.panel.busy
        self._energy += ((1.0 if busy else 0.15) - self._energy) * 0.08
        lights = art.companions(self.accent)
        art.aurora(p, r, lights, t * 0.8, 0.22 + 0.2 * self._energy)
        art.orb(p, QPointF(82, 72), 45, t, lights, self._energy)
        x, width = 162.0, r.width() - 162 - 26
        if busy:
            write(p, QRectF(x, 32, width, 22), self.heard, sans(15), alpha(TEXT, 0.6))
            art.shimmer_text(p, QRectF(x, 58, width, 32), sans(24, Weight.Bold), "Pensando…", t, self.accent)
            return
        if not self.reply:
            write(p, QRectF(x, 36, width, 34), "Oi! Como posso ajudar?", sans(26, Weight.Bold), TEXT)
            _, tip = SUGGESTIONS[int(t / 5) % len(SUGGESTIONS)]
            fade = min(1.0, (t % 5) / 0.5, (5 - t % 5) / 0.5)
            write(p, QRectF(x, 71 + 6 * (1 - fade), width, 24), f"Tenta: “{tip}”", sans(16), alpha(TEXT, 0.65 * fade))
            return
        if self.heard:
            write(p, QRectF(x, 18, width, 22), self.heard, sans(15), alpha(TEXT, 0.6))
        size = 21 if len(self.reply) < 60 else 17
        font = sans(size, Weight.DemiBold)
        base, y = p.opacity(), 40 + size
        count = 0
        for i, line in enumerate(art.lay_out(self.reply, font, width, 3)):
            for word, dx, _ in line:  # word by word, like in the island
                k = art.ease_out((t - self._since - count * 0.05) / 0.45)
                count += 1
                if k > 0:
                    p.setOpacity(base * k)
                    p.setFont(font)
                    p.setPen(QColor(TEXT))
                    p.drawText(QPointF(x + dx, y + i * size * 1.38 + 8 * (1 - k)), word)
        p.setOpacity(base)


class SkyCard(Card):
    """The clock under a living sky. Opens the morning briefing."""

    FRAME_MS = 60

    def __init__(self, panel: "DxsPanel", parent=None):
        super().__init__(panel.accent.name(), clickable=True, live=True, parent=parent)
        self.panel = panel
        self.weather: Optional[dict] = None
        self._clock_text = ["", "", -10.0]
        self.clicked.connect(lambda: panel.hooks.call("briefing"))
        self.setToolTip("Resumo do dia em tela cheia: clima, agenda, notícias, PC e música")

    def paint_inside(self, p: QPainter, r: QRectF) -> None:
        t, now = self.t(), datetime.now()
        text = now.strftime("%H:%M")
        if text != self._clock_text[1]:
            self._clock_text = [self._clock_text[1] or text, text, t]
        weather = self.weather if self.weather and self.weather.get("temp") is not None else None
        art.sky(p, r, (weather or {}).get("scene") or "clear",
                weather.get("is_day", True) if weather else 6 <= now.hour < 18, t)
        shade = QLinearGradient(r.topLeft(), r.topRight())
        shade.setColorAt(0, QColor(8, 10, 40, 110))
        shade.setColorAt(0.8, QColor(8, 10, 40, 0))
        p.fillRect(r, shade)
        floor = QLinearGradient(r.topLeft(), r.bottomLeft())
        floor.setColorAt(0.55, QColor(8, 10, 40, 0))
        floor.setColorAt(1, QColor(8, 10, 40, 120))
        p.fillRect(r, floor)
        art.rolling_text(p, 22, 74, tight(74), self._clock_text[0], text, (t - self._clock_text[2]) / 0.8, QColor("#ffffff"))
        write(p, QRectF(24, 88, r.width() - 48, 24), date_spoken(now), sans(15, Weight.DemiBold), "#ffffff")
        if weather:
            temperature = f"{round(float(weather['temp']))}°"
            write(p, QRectF(23, r.bottom() - 74, 90, 42), temperature, tight(40), "#ffffff")
            x = 23 + art.text_width(temperature, tight(40)) + 14
            write(p, QRectF(x, r.bottom() - 71, 150, 20), weather.get("city") or "Agora", sans(15, Weight.Bold), "#ffffff")
            if weather.get("min") is not None and weather.get("max") is not None:
                write(p, QRectF(x, r.bottom() - 52, 150, 20), f"{round(weather['min'])}° a {round(weather['max'])}°",
                      sans(14), alpha("#ffffff", 0.9))
        k = self._hover
        font = sans(15, Weight.Bold)
        pill = QRectF(r.right() - 130, r.bottom() - 58, 112, 40).adjusted(-3 * k, -1.5 * k, 3 * k, 1.5 * k)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(TEXT))
        p.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
        spot = QPointF(pill.left() + 25, pill.center().y())
        p.save()
        p.translate(spot)
        p.rotate(t * 20 + 90 * k)
        paint_icon(p, "sun", QRectF(-10, -10, 20, 20), "#ff8a1f", 2.2)
        p.restore()
        write(p, pill.adjusted(42, 0, 0, 0), "Meu dia", font, DARK)


class TodayCard(Card):
    """What is left for today: the next reminder and the first tasks, ready to tick."""

    ROWS = 4

    def __init__(self, panel: "DxsPanel", parent=None):
        super().__init__(panel.accent.name(), clickable=True, parent=parent)
        self.panel = panel
        self.clicked.connect(lambda: panel.show_page("tasks"))
        self.reminder = None
        self._signature = None
        self.pending = 0
        self.rows = QVBoxLayout()
        self.rows.setSpacing(4)
        column = QVBoxLayout(self)
        column.setContentsMargins(12, 58, 12, 12)
        column.addLayout(self.rows)
        column.addStretch(1)

    def refresh(self) -> None:
        reminders = self.panel.reminder_store.pending()
        tasks = self.panel.task_store.pending()
        self.reminder = reminders[0] if reminders else None
        self.pending = len(tasks) + len(reminders)
        self.update()
        room = self.ROWS - (1 if self.reminder else 0)
        signature = (tuple(t.id for t in tasks[:room]), self.reminder is not None)
        if signature == self._signature:
            return
        self._signature = signature
        _clear_layout(self.rows)
        if self.reminder:
            self.rows.addSpacing(50)
        for task in tasks[:room]:
            row = TaskRow(task, self.panel.accent, small=True)
            row.toggled.connect(self._toggle)
            self.rows.addWidget(row)

    def _toggle(self, task_id: str) -> None:
        self.panel.task_store.toggle(task_id)
        self.panel.update_badges()
        self.refresh()

    def paint_inside(self, p: QPainter, r: QRectF) -> None:
        now = datetime.now()
        write(p, QRectF(20, 16, 150, 28), "Pra hoje", sans(19, Weight.Bold), TEXT)
        if self.pending:
            write(p, QRectF(20, 16, r.width() - 40, 28), str(self.pending), tight(26), alpha(TEXT, 0.9), RIGHT)
        if self.reminder:
            due = self.reminder.due_dt
            box = QRectF(12, 56, r.width() - 24, 46)
            p.fillPath(art.squircle(box, 17), alpha(AMBER, 0.16))
            art.bell(p, QPointF(box.left() + 24, box.center().y()), 21, 0, AMBER)
            write(p, box.adjusted(46, 4, -12, -21), self.reminder.text, sans(14, Weight.DemiBold), TEXT)
            when = f"{due:%H:%M}, {countdown(due, now)}" if due.date() == now.date() else f"{day_label(due, now)} às {due:%H:%M}"
            write(p, box.adjusted(46, 22, -12, -4), when, sans(13), AMBER)
        if not self.pending:
            c = QPointF(r.center().x(), r.top() + 128)
            art.glow(p, c, 80, QColor(COLOURS["tasks"][0]), 0.3)
            app_tile(p, QRectF(c.x() - 27, c.y() - 27, 54, 54), "check", *COLOURS["tasks"])
            write(p, QRectF(0, c.y() + 40, r.width(), 24), "Tudo em dia", sans(17, Weight.Bold), TEXT, CENTRE)
            write(p, QRectF(0, c.y() + 63, r.width(), 22), "Nada pendente por aqui", sans(14), MUTED, CENTRE)


class PcMiniCard(Card):
    """Processor and memory at a glance."""

    def __init__(self, panel: "DxsPanel", parent=None):
        super().__init__(panel.accent.name(), clickable=True, live=True, parent=parent)
        self.clicked.connect(lambda: panel.show_page("pc"))
        self.goal = {"cpu": 0.0, "ram": 0.0}
        self.shown = dict(self.goal)
        self.foot = "Medindo…"

    def set_stats(self, stats: dict) -> None:
        for key in self.goal:
            self.goal[key] = float(stats.get(key) or 0)
        free = (stats.get("disk_total") or 0) - (stats.get("disk_used") or 0)
        self.foot = f"{format_bytes(free)} livres no disco" if free > 0 else ""
        self.set_live(True)
        self.update()

    def paint_inside(self, p: QPainter, r: QRectF) -> None:
        if all(abs(self.goal[key] - self.shown[key]) < 0.2 for key in self.goal):
            self.set_live(False)
        write(p, QRectF(20, 16, 200, 28), "Meu PC", sans(19, Weight.Bold), TEXT)
        side = min(96.0, (r.width() - 62) / 2)
        for i, (key, label, tones) in enumerate((("cpu", "CPU", COLOURS["pc"]), ("ram", "RAM", COLOURS["tasks"]))):
            self.shown[key] += (self.goal[key] - self.shown[key]) * 0.1
            value = self.shown[key]
            box = QRectF(r.center().x() + (i - 0.5) * (side + 26) - side / 2, 70, side, side)
            ring(p, box, value / 100, heat(value, tones), 10)
            write(p, box, f"{value:.0f}%", tight(27), TEXT, CENTRE)
            write(p, QRectF(box.left(), box.bottom() + 12, side, 20), label, sans(14, Weight.DemiBold), TEXT2, CENTRE)
        write(p, QRectF(0, r.bottom() - 38, r.width(), 20), self.foot, sans(13), MUTED, CENTRE)


def heat(value: float, tones: Tuple[str, str]) -> Tuple[QColor, QColor]:
    """The tones of a gauge: amber when it is high, red when it is full."""
    if value >= 90:
        return QColor("#ff6b6b"), QColor("#d92d4a")
    if value >= 75:
        return QColor("#ffc24d"), QColor("#ff8a3d")
    return QColor(tones[0]), QColor(tones[1])


class HomePage(Page):
    key = "home"

    def __init__(self, panel):
        super().__init__(panel, "", "Escreva, fale ou diga “Jarvis”")
        self.jarvis = JarvisCard(panel)
        self.composer = self.jarvis.composer
        self.composer.submitted.connect(panel.submit)
        self.composer.listen.connect(panel.listen)
        self.sky = SkyCard(panel)
        self.music = MusicCard(panel)
        self.today = TodayCard(panel)
        self.pc = PcMiniCard(panel)
        self.focus_first = self.composer.input
        first, second = QHBoxLayout(), QHBoxLayout()
        for row, cards in ((first, ((self.jarvis, 600), (self.sky, 374))),
                           (second, ((self.music, 374), (self.today, 322), (self.pc, 264)))):
            row.setSpacing(GAP)
            for card, share in cards:
                row.addWidget(card, share)
        self.jarvis.setFixedHeight(206)
        self.sky.setFixedHeight(206)
        self.body.addLayout(first)
        self.body.addLayout(second, 1)

    def reveal_widgets(self):
        return [self.jarvis, self.sky, self.music, self.today, self.pc]

    def on_show(self) -> None:
        self.refresh()
        self.reload_messages()
        self.music.load_volume()

    def reload_messages(self) -> None:
        heard = reply = ""
        for message in reversed(self.panel.conversation):
            if message["role"] == "user":
                heard = message["text"]
                break
            reply = reply or message["text"]
        self.jarvis.set_exchange(heard, reply)

    def refresh(self) -> None:
        self.title.setText(greeting_for(datetime.now(), self.panel.user_name()))
        self.sky.weather = self.panel.hooks.call("weather")
        self.today.refresh()

    def update_music(self, info, pixmap, colour) -> None:
        self.music.update_music(info, pixmap, colour)


class SuggestionCard(Card):
    """Something to say to Jarvis, one click away."""

    def __init__(self, panel: "DxsPanel", icon: str, text: str, colours: Tuple[str, str], parent=None):
        super().__init__(panel.accent.name(), clickable=True, parent=parent)
        self.icon, self.text, self.colours = icon, text, colours
        self.setFixedHeight(66)
        self.clicked.connect(lambda: panel.submit(text))

    def paint_inside(self, p: QPainter, r: QRectF) -> None:
        app_tile(p, QRectF(16, r.center().y() - 18, 36, 36), self.icon, *self.colours, lit=self._hover)
        write(p, r.adjusted(66, 0, -14, 0), self.text, sans(15, Weight.DemiBold), TEXT)


class ChatWelcome(Living):
    """The empty conversation: a big sphere and things to try."""

    def __init__(self, panel: "DxsPanel", parent=None):
        super().__init__(parent)
        self.panel = panel
        grid = QGridLayout(self)
        grid.setContentsMargins(70, 250, 70, 0)
        grid.setSpacing(12)
        tones = (COLOURS["chat"], COLOURS["music"], COLOURS["reminders"], COLOURS["tasks"])
        for i, ((icon, text), colours) in enumerate(zip(SUGGESTIONS, tones)):
            grid.addWidget(SuggestionCard(panel, icon, text, colours), i // 2, i % 2)
        grid.setRowStretch(2, 1)

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        middle = self.width() / 2
        art.orb(p, QPointF(middle, 106), 58, self.t(), art.companions(self.panel.accent), 0.25)
        write(p, QRectF(0, 180, self.width(), 34), "Sobre o que vamos falar?", sans(26, Weight.Bold), TEXT, CENTRE)
        write(p, QRectF(0, 212, self.width(), 24), "O que você digita aqui e o que fala com a voz ficam na mesma conversa",
              sans(15), MUTED, CENTRE)
        p.end()


class ChatPage(Page):
    key = "chat"

    def __init__(self, panel):
        clear = QPushButton("Limpar")
        clear.setCursor(Qt.CursorShape.PointingHandCursor)
        clear.clicked.connect(self._clear)
        super().__init__(panel, "Conversa", "Tudo que você digitou ou falou com o Jarvis", clear)
        self.clear_button = clear
        self.welcome = ChatWelcome(panel)
        self.area, self.list = _scroller(10)
        self.list.setContentsMargins(90, 4, 80, 8)
        self.list.addStretch(1)
        self.body.addWidget(self.welcome, 1)
        self.body.addWidget(self.area, 1)
        self.typing = TypingDots(panel.accent.name())
        self.typing.hide()
        self.composer = ComposerBar(panel.accent.name(), "Mande uma mensagem pro Jarvis…")
        self.composer.submitted.connect(panel.submit)
        self.composer.listen.connect(panel.listen)
        self.focus_first = self.composer.input
        line = QHBoxLayout()
        line.setContentsMargins(70, 0, 70, 0)
        line.addWidget(self.composer)
        self.body.addLayout(line)
        self._shown = 0
        self._scroll_anim = QVariantAnimation(self)
        self._scroll_anim.setDuration(320)
        self._scroll_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._scroll_anim.valueChanged.connect(self._on_scroll_value)
        self._end_timer = QTimer(self)
        self._end_timer.setSingleShot(True)
        self._end_timer.setInterval(30)
        self._end_timer.timeout.connect(self._scroll_to_end)
        self._jump_timer = QTimer(self)
        self._jump_timer.setSingleShot(True)
        self._jump_timer.setInterval(30)
        self._jump_timer.timeout.connect(self._jump_to_end)

    def _on_scroll_value(self, value) -> None:
        self.area.verticalScrollBar().setValue(int(value))

    def _jump_to_end(self) -> None:
        self._scroll_to_end(False)

    def reveal_widgets(self):
        return [self.area if self.panel.conversation else self.welcome, self.composer]

    def _clear(self) -> None:
        self.panel.clear_conversation()

    def on_show(self) -> None:
        self.rebuild()

    def _sync(self) -> None:
        """Show the conversation, or the welcome while there is none."""
        some = bool(self.panel.conversation)
        self.area.setVisible(some)
        self.welcome.setVisible(not some)
        self.clear_button.setVisible(some)
        self.typing.setVisible(self.panel.busy)
        self._shown = len(self.panel.conversation)

    def rebuild(self) -> None:
        self.typing.setParent(None)
        _clear_layout(self.list)
        self.list.addStretch(1)
        for msg in self.panel.conversation:
            self.list.addWidget(bubble_row(msg["role"], msg["text"], self.accent))
        self.list.addWidget(self.typing)
        self._sync()
        self._jump_timer.start()

    def append_new(self) -> None:
        """Add the messages that arrived since the last build, each popping in."""
        if len(self.panel.conversation) < self._shown:
            return self.rebuild()
        for msg in self.panel.conversation[self._shown:]:
            row = bubble_row(msg["role"], msg["text"], self.accent)
            self.list.insertWidget(self.list.count() - 1, row)
            arrive(row, dx=40 if msg["role"] == "user" else -40, dy=12)
        self._sync()
        self._end_timer.start()

    def _scroll_to_end(self, animate: bool = True) -> None:
        bar = self.area.verticalScrollBar()
        if not animate:
            bar.setValue(bar.maximum())
            return
        self._scroll_anim.stop()
        self._scroll_anim.setStartValue(bar.value())
        self._scroll_anim.setEndValue(bar.maximum())
        self._scroll_anim.start()


BRANCH_COLOURS = ("#ff7ac6", "#38d0f5", "#2dd4a0", "#ffb224", "#4aa8ff", "#ff6b6b", "#c9a2ff")


class MemoryGraph(QWidget):
    """Animated map of the memory tree: nodes on rings, pulses along the links."""

    node_clicked = pyqtSignal(dict)

    def __init__(self, accent: str, parent=None):
        super().__init__(parent)
        self.accent = QColor(accent)
        self.nodes: List[dict] = []
        self.edges: List[dict] = []
        self.layout_info: Dict[str, tuple] = {}
        self.query = ""
        self.selected: Optional[str] = None
        self._hover: Optional[str] = None
        self._positions: Dict[str, QPointF] = {}
        self._colours: Dict[str, QColor] = {}
        self._seeds: Dict[str, float] = {}
        self._t0 = _time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self.update)
        self.setMouseTracking(True)
        self.setMinimumHeight(300)

    def set_data(self, nodes: List[dict], edges: List[dict]) -> None:
        self.nodes = nodes
        self.edges = edges
        self.layout_info = radial_layout(nodes, edges)
        by_id = {n["id"]: n for n in nodes}
        self._colours.clear()
        rng = random.Random(7)
        self._seeds = {n["id"]: rng.random() * 6.28 for n in nodes}
        roots_children = [e["target"] for e in edges
                          if self.layout_info.get(e["source"], (0, 1))[1] == 0]
        branch_of: Dict[str, int] = {}
        for i, child in enumerate(roots_children):
            branch_of[child] = i
        parent_of = {e["target"]: e["source"] for e in edges}
        for n in nodes:
            nid, hops = n["id"], 0
            while nid in parent_of and nid not in branch_of and hops < 20:
                nid, hops = parent_of[nid], hops + 1
            idx = branch_of.get(nid)
            self._colours[n["id"]] = QColor(self.accent if idx is None else BRANCH_COLOURS[idx % len(BRANCH_COLOURS)])
        self._t0 = _time.monotonic()
        self.selected = None if self.selected not in by_id else self.selected
        self.update()

    def set_query(self, query: str) -> None:
        self.query = (query or "").strip().lower()
        self.update()

    def _matches(self, node: dict) -> bool:
        if not self.query:
            return True
        return self.query in (node.get("name") or "").lower() or self.query in (node.get("description") or "").lower()

    def showEvent(self, event) -> None:
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _compute_positions(self, t: float) -> None:
        centre = QPointF(self.width() / 2, self.height() / 2)
        depth_max = max((d for _, d in self.layout_info.values()), default=1) or 1
        ring = min(self.width(), self.height()) * 0.46 / depth_max
        spin = t * 0.025
        self._positions = {}
        for n in self.nodes:
            info = self.layout_info.get(n["id"])
            if info is None:
                continue
            angle, depth = info
            seed = self._seeds.get(n["id"], 0)
            grow = max(0.0, min(1.0, (t - depth * 0.18) / 0.7))
            grow = 1 - (1 - grow) ** 3
            radius = depth * ring * grow
            wobble = 3.0 * math.sin(t * 0.9 + seed) if depth else 0.0
            a = angle + spin
            self._positions[n["id"]] = QPointF(centre.x() + math.cos(a) * (radius + wobble),
                                               centre.y() + math.sin(a) * (radius + wobble) * 0.86)

    def _node_radius(self, node: dict) -> float:
        info = self.layout_info.get(node["id"], (0, 1))
        if info[1] == 0:
            return 26.0
        return 6.0 + min(7.0, math.log1p(int(node.get("access_count") or 0)) * 1.8) + (2 if info[1] == 1 else 0)

    def _node_at(self, pos: QPointF) -> Optional[str]:
        best, best_d = None, 18.0
        for n in self.nodes:
            p = self._positions.get(n["id"])
            if p is None:
                continue
            d = math.hypot(p.x() - pos.x(), p.y() - pos.y()) - self._node_radius(n)
            if d < best_d:
                best, best_d = n["id"], d
        return best

    def mouseMoveEvent(self, event) -> None:
        hover = self._node_at(event.position())
        if hover != self._hover:
            self._hover = hover
            self.setCursor(Qt.CursorShape.PointingHandCursor if hover else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        nid = self._node_at(event.position())
        if nid:
            self.selected = nid
            node = next((n for n in self.nodes if n["id"] == nid), None)
            if node is not None:
                self.node_clicked.emit(node)
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = _time.monotonic() - self._t0
        centre = QPointF(self.width() / 2, self.height() / 2)
        # backdrop rings
        depth_max = max((d for _, d in self.layout_info.values()), default=1) or 1
        ring = min(self.width(), self.height()) * 0.46 / depth_max
        for d in range(1, depth_max + 1):
            pen = QPen(qcolor("white", 12), 1, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(centre, ring * d, ring * d * 0.86)
        glow = QRadialGradient(centre, ring * 1.6)
        glow.setColorAt(0, qcolor(self.accent.name(), 50))
        glow.setColorAt(1, qcolor(self.accent.name(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(centre, ring * 1.6, ring * 1.6)

        if not self.nodes:
            p.setPen(QColor(MUTED))
            p.setFont(sans(16))
            p.drawText(QRectF(self.rect()).adjusted(40, 0, -40, 0), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       "A memória ainda está vazia.\nConverse com o Jarvis e ela vai crescendo aqui.")
            p.end()
            return

        self._compute_positions(t)
        by_id = {n["id"]: n for n in self.nodes}
        searching = bool(self.query)
        for e in self.edges:
            a, b = self._positions.get(e["source"]), self._positions.get(e["target"])
            if a is None or b is None:
                continue
            colour = self._colours.get(e["target"], self.accent)
            lit = not searching or self._matches(by_id.get(e["target"], {}))
            grad = QLinearGradient(a, b)
            grad.setColorAt(0, qcolor(colour.name(), 25 if lit else 8))
            grad.setColorAt(1, qcolor(colour.name(), 120 if lit else 18))
            p.setPen(QPen(grad, 1.8))
            p.drawLine(a, b)
            if lit:
                phase = (t * 0.32 + self._seeds.get(e["target"], 0)) % 1.0
                dot = QPointF(a.x() + (b.x() - a.x()) * phase, a.y() + (b.y() - a.y()) * phase)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(qcolor(colour.lighter(150).name(), int(200 * math.sin(phase * math.pi))))
                p.drawEllipse(dot, 2.3, 2.3)

        for n in self.nodes:
            pos = self._positions.get(n["id"])
            if pos is None:
                continue
            depth = self.layout_info.get(n["id"], (0, 0))[1]
            radius = self._node_radius(n)
            colour = self._colours.get(n["id"], self.accent)
            lit = not searching or self._matches(n)
            focus = n["id"] in (self._hover, self.selected) or (searching and lit)
            if depth == 0:
                art.orb(p, pos, radius, t, art.companions(self.accent), 0.3)
            else:
                pulse = 0.5 + 0.5 * math.sin(t * 2.2 + self._seeds.get(n["id"], 0))
                halo = QRadialGradient(pos, radius * (2.6 + (0.8 if focus else 0)))
                halo.setColorAt(0, qcolor(colour.name(), int((70 + 50 * pulse) * (1 if lit else 0.2))))
                halo.setColorAt(1, qcolor(colour.name(), 0))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(halo)
                p.drawEllipse(pos, radius * 3, radius * 3)
                body = QRadialGradient(QPointF(pos.x() - radius * 0.35, pos.y() - radius * 0.4), radius * 1.6)
                body.setColorAt(0, colour.lighter(170))
                body.setColorAt(1, colour.darker(140))
                p.setOpacity(1.0 if lit else 0.28)
                p.setBrush(body)
                p.drawEllipse(pos, radius, radius)
            if focus:
                p.setPen(QPen(qcolor("white", 200), 1.4))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(pos, radius + 3.5, radius + 3.5)
            if depth <= 1 or focus:
                name = n.get("name") or ""
                if depth == 0:
                    name = "Você"
                p.setFont(sans(14 if depth else 16, Weight.Bold if focus or depth == 0 else Weight.Medium))
                fm = QFontMetrics(p.font())
                name = fm.elidedText(name, Qt.TextElideMode.ElideRight, 160)
                w = fm.horizontalAdvance(name) + 20
                box = QRectF(pos.x() - w / 2, pos.y() + radius + 6, w, 24)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(TEXT) if focus and depth else QColor(20, 15, 34, 200))
                p.drawRoundedRect(box, 12, 12)
                p.setPen(QColor(DARK) if focus and depth else QColor(TEXT) if depth == 0 else QColor(TEXT2))
                p.drawText(box, Qt.AlignmentFlag.AlignCenter, name)
            p.setOpacity(1.0)
        p.end()


class MemoryPage(Page):
    key = "memory"

    def __init__(self, panel):
        self.search = QLineEdit()
        self.search.setPlaceholderText("Procurar na memória…")
        self.search.setFixedWidth(230)
        self.search.textChanged.connect(lambda text: self.graph.set_query(text))
        reload_btn = IconButton("refresh", "Recarregar", 38, panel.accent.name())
        reload_btn.clicked.connect(self.load)
        super().__init__(panel, "Memória", "O que o Jarvis aprendeu sobre você", self.search, reload_btn)
        self.graph_card = Card(panel.accent.name())
        g = QVBoxLayout(self.graph_card)
        g.setContentsMargins(4, 4, 4, 4)
        self.graph = MemoryGraph(panel.accent.name())
        self.graph.node_clicked.connect(self._show_node)
        g.addWidget(self.graph)

        self.detail = Card(panel.accent.name())
        self.detail.setFixedWidth(270)
        d = QVBoxLayout(self.detail)
        d.setContentsMargins(20, 20, 20, 18)
        d.setSpacing(8)
        d.addWidget(Tile("memory", COLOURS["memory"], 46))
        self.d_name = QLabel("Clique num ponto")
        self.d_name.setWordWrap(True)
        self.d_name.setStyleSheet("font-size: 21px; font-weight: 700;")
        self.d_desc = muted_label("Cada ponto é um assunto que o Jarvis guardou. Os maiores são os mais usados.")
        self.d_meta = muted_label("")
        self.d_data = QLabel("")
        self.d_data.setWordWrap(True)
        self.d_data.setStyleSheet(f"color: {TEXT2}; font-size: 14px;")
        self.d_data.setAlignment(Qt.AlignmentFlag.AlignTop)
        for w in (self.d_name, self.d_desc, self.d_meta, self.d_data):
            d.addWidget(w)
        d.addStretch(1)
        self.stats = muted_label("")
        d.addWidget(self.stats)
        full = _button("Abrir explorador completo")
        full.clicked.connect(lambda: panel.hooks.call("open_memory_viewer"))
        d.addWidget(full)
        row = QHBoxLayout()
        row.setSpacing(GAP)
        row.addWidget(self.graph_card, 1)
        row.addWidget(self.detail)
        self.body.addLayout(row, 1)
        self._loaded = False

    def reveal_widgets(self):
        return [self.graph_card, self.detail]

    def on_show(self) -> None:
        if not self._loaded:
            self.load()

    def load(self) -> None:
        db = self.panel.db_path()

        def fetch():
            if not db or not Path(db).exists():
                return {"nodes": [], "edges": []}
            from jarvis.memory.graph import GraphMemoryStore

            store = GraphMemoryStore(db, read_only=True)
            try:
                return store.get_graph_data("root", max_depth=4)
            finally:
                store.close()

        self.panel.run_job(fetch, self._loaded_data)

    def _loaded_data(self, data) -> None:
        if isinstance(data, Exception):
            debug_log(f"memory map load failed: {type(data).__name__}", "desktop")
            data = {"nodes": [], "edges": []}
        nodes = list(data.get("nodes") or [])[:140]
        keep = {n["id"] for n in nodes}
        edges = [e for e in data.get("edges") or [] if e["source"] in keep and e["target"] in keep]
        self._loaded = True
        self.graph.set_data(nodes, edges)
        count = max(0, len(nodes) - 1)
        self.stats.setText(f"{count} assunto{'s' if count != 1 else ''} guardado{'s' if count != 1 else ''}")

    def _show_node(self, node: dict) -> None:
        depth = self.graph.layout_info.get(node["id"], (0, 0))[1]
        self.d_name.setText("Você" if depth == 0 else node.get("name") or "")
        self.d_desc.setText(node.get("description") or "")
        uses = int(node.get("access_count") or 0)
        self.d_meta.setText(f"Usado {uses} vez{'es' if uses != 1 else ''}, {time_ago(str(node.get('last_accessed') or '')[:19])}")
        arrive(self.d_name, dx=16, dy=0)
        db = self.panel.db_path()
        nid = node["id"]

        def fetch():
            from jarvis.memory.graph import GraphMemoryStore

            store = GraphMemoryStore(db, read_only=True)
            try:
                found = store.get_node(nid)
                return found.data if found is not None else ""
            finally:
                store.close()

        def got(text) -> None:
            if isinstance(text, Exception) or not text:
                self.d_data.setText("")
                return
            text = " ".join(str(text).split())
            self.d_data.setText(text[:320] + ("…" if len(text) > 320 else ""))

        if db and Path(db).exists():
            self.panel.run_job(fetch, got)


class TaskRow(Row):
    """A task to tick. ``small`` is the version of the home page."""

    toggled = pyqtSignal(str)
    removed = pyqtSignal(str)

    def __init__(self, task, accent: QColor, small: bool = False, parent=None):
        super().__init__(accent, 40 if small else 58, parent)
        self.task = task
        self.small = small
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._check = 1.0 if task.done else 0.0
        if not small:
            self.add_button("trash", "Apagar").clicked.connect(lambda: self.removed.emit(self.task.id))
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(360)
        self._anim.setEasingCurve(QEasingCurve.Type.OutBack)
        self._anim.valueChanged.connect(self._on_check)
        self._anim.finished.connect(lambda: self.toggled.emit(self.task.id))

    def _on_check(self, value) -> None:
        self._check = float(value)
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._anim.state() != QVariantAnimation.State.Running:
            self._anim.setStartValue(self._check)
            self._anim.setEndValue(0.0 if self.task.done else 1.0)
            self._anim.start()
        event.accept()

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        if self.small:
            r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            p.fillPath(art.squircle(r, 15), alpha("#ffffff", 0.1 * self._hover))
        else:
            r = self.paint_glass(p)
        c = QPointF(r.left() + (20 if self.small else 32), r.center().y())
        size = 10 if self.small else 12.5
        k = max(0.0, self._check)
        lit = min(1.0, k)
        p.setPen(QPen(alpha("#ffffff", 0.38 + 0.4 * self._hover), 1.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, size, size)
        if k > 0.02:
            g = QLinearGradient(c.x() - size, c.y() - size, c.x() + size, c.y() + size)
            g.setColorAt(0, QColor(COLOURS["tasks"][0]))
            g.setColorAt(1, QColor(COLOURS["tasks"][1]))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(g)
            p.drawEllipse(c, (size + 1) * k, (size + 1) * k)
            side = size * 1.3 * lit
            paint_icon(p, "check", QRectF(c.x() - side / 2, c.y() - side / 2, side, side), "#ffffff", 3.0)
            if 0.02 < k < 1 and not self.task.done:  # sparks leave the circle
                p.setPen(QPen(alpha(COLOURS["tasks"][0], 1 - lit), 2.2, cap=Qt.PenCapStyle.RoundCap))
                for i in range(8):
                    a = i * math.pi / 4
                    p.drawPoint(QPointF(c.x() + math.cos(a) * size * (1 + lit), c.y() + math.sin(a) * size * (1 + lit)))
        font = sans(15 if self.small else 17, Weight.DemiBold)
        x = c.x() + size + (11 if self.small else 16)
        area = QRectF(x, r.top(), r.right() - x - (10 if self.small else 140), r.height())
        write(p, area, self.task.text, font, alpha(TEXT, 1 - 0.55 * lit))
        if lit > 0:  # the line crosses the words
            width = min(area.width(), art.text_width(self.task.text, font)) * lit
            p.setPen(QPen(alpha(TEXT, 0.6), 1.6, cap=Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(x, r.center().y() + 1), QPointF(x + width, r.center().y() + 1))
        if not self.small and self._hover < 0.5:
            stamp = self.task.done_at if self.task.done else self.task.created
            write(p, r.adjusted(0, 0, -20, 0), ("feita " if self.task.done else "") + time_ago(stamp), sans(13),
                  alpha(MUTED, 1 - 2 * self._hover), RIGHT)
        p.end()


class ProgressCard(Card):
    """How much of the list is done."""

    def __init__(self, panel: "DxsPanel", parent=None):
        super().__init__(panel.accent.name(), live=True, parent=parent)
        self.done = self.total = 0
        self._value = 0.0

    def set_counts(self, done: int, total: int) -> None:
        self.done, self.total = done, total
        self.set_live(True)
        self.update()

    def paint_inside(self, p: QPainter, r: QRectF) -> None:
        tones = [QColor(c) for c in COLOURS["tasks"]]
        goal = self.done / self.total if self.total else 0.0
        self._value += (goal - self._value) * 0.09
        if abs(goal - self._value) < 0.002:
            self.set_live(False)
        side = 150.0
        box = QRectF(r.center().x() - side / 2, 34, side, side)
        art.glow(p, box.center(), 120, tones[0], 0.12 + 0.2 * self._value)
        ring(p, box, self._value, tones, 15)
        write(p, box.adjusted(0, -8, 0, -12), f"{self.done}", tight(56), TEXT, CENTRE)
        write(p, box.adjusted(0, 62, 0, 0), f"de {self.total}", sans(14, Weight.DemiBold), TEXT2, CENTRE)
        left = self.total - self.done
        title = "Sua lista está livre" if not self.total else "Tudo feito!" if not left else f"Falta{'m' if left > 1 else ''} {left}"
        write(p, QRectF(0, box.bottom() + 24, r.width(), 30), title, sans(21, Weight.Bold), TEXT, CENTRE)
        write(p, QRectF(0, box.bottom() + 54, r.width(), 22), "Bora anotar a primeira?" if not self.total else "Lista zerada, parabéns" if not left else "pra fechar a lista",
              sans(14), MUTED, CENTRE)


class TasksPage(Page):
    key = "tasks"

    def __init__(self, panel):
        super().__init__(panel, "Tarefas", "Também dá pra pedir: “Jarvis, adiciona a tarefa…”")
        self.input = QLineEdit()
        self.input.setPlaceholderText("Nova tarefa… (Enter pra adicionar)")
        self.input.returnPressed.connect(self._add)
        self.focus_first = self.input
        add = IconButton("plus", "Adicionar", 40, panel.accent.name(), look="accent")
        add.clicked.connect(self._add)
        self.filters = {}
        chips = QHBoxLayout()
        chips.setSpacing(8)
        for key, label in (("pending", "Pendentes"), ("done", "Feitas"), ("all", "Todas")):
            chip = _button(label, chip=True, checkable=True)
            chip.clicked.connect(lambda _c=False, k=key: self._set_filter(k))
            chips.addWidget(chip)
            self.filters[key] = chip
        chips.addStretch(1)
        self.filter = "pending"
        self.filters["pending"].setChecked(True)
        self.area, self.list = _scroller()
        left = QVBoxLayout()
        left.setSpacing(12)
        left.addLayout(_hbox(self.input, add))
        left.addLayout(chips)
        left.addWidget(self.area, 1)
        self.progress = ProgressCard(panel)
        self.progress.setFixedWidth(270)
        side = QVBoxLayout(self.progress)
        side.setContentsMargins(20, 0, 20, 20)
        side.addStretch(1)
        self.clear_button = _button("Limpar as feitas")
        self.clear_button.clicked.connect(self._clear_done)
        side.addWidget(self.clear_button)
        row = QHBoxLayout()
        row.setSpacing(18)
        row.addLayout(left, 1)
        row.addWidget(self.progress)
        self.body.addLayout(row, 1)
        self._known: set = set()
        self._signature = None

    def reveal_widgets(self):
        return [self.area, self.progress]

    def _set_filter(self, key: str) -> None:
        self.filter = key
        for k, chip in self.filters.items():
            chip.setChecked(k == key)
        self._signature = None
        self.refresh()

    def _add(self) -> None:
        if self.panel.task_store.add(self.input.text()):
            self.input.clear()
            self.refresh()
            self.panel.update_badges()

    def _toggle(self, task_id: str) -> None:
        self.panel.task_store.toggle(task_id)
        QTimer.singleShot(120, self.refresh)
        self.panel.update_badges()

    def _remove(self, task_id: str) -> None:
        self.panel.task_store.remove(task_id)
        self.refresh()
        self.panel.update_badges()

    def _clear_done(self) -> None:
        removed = self.panel.task_store.clear_done()
        if removed:
            self.panel.toast(f"{removed} tarefa{'s' if removed > 1 else ''} removida{'s' if removed > 1 else ''}")
        self.refresh()

    def refresh(self) -> None:
        tasks = self.panel.task_store.all()
        done = sum(1 for t in tasks if t.done)
        self.progress.set_counts(done, len(tasks))
        self.clear_button.setEnabled(done > 0)
        shown = [t for t in tasks if self.filter == "all" or (t.done == (self.filter == "done"))]
        signature = (self.filter, tuple((t.id, t.done) for t in shown))
        if signature == self._signature:
            return
        self._signature = signature
        _clear_layout(self.list)
        if not shown:
            title, text = {"pending": ("Nada pendente", "Aproveita! Ou escreva a próxima tarefa ali em cima."),
                           "done": ("Nenhuma tarefa feita ainda", "Marque uma e ela aparece aqui."),
                           "all": ("Sua lista está vazia", "Escreva a primeira tarefa ali em cima.")}[self.filter]
            self.list.addSpacing(30)
            self.list.addWidget(EmptyState("tasks", title, text, COLOURS["tasks"]))
        for task in shown:
            row = TaskRow(task, self.accent)
            row.toggled.connect(self._toggle)
            row.removed.connect(self._remove)
            self.list.addWidget(row)
            if task.id not in self._known:
                arrive(row, dx=-30, dy=0)
        self._known = {t.id for t in tasks}
        self.list.addStretch(1)


class ReminderRow(Row):
    removed = pyqtSignal(str)

    def __init__(self, reminder, accent: QColor, parent=None):
        super().__init__(accent, 76, parent)
        self.reminder = reminder
        self.add_button("trash", "Cancelar lembrete").clicked.connect(lambda: self.removed.emit(self.reminder.id))

    def paintEvent(self, event) -> None:
        now, due = datetime.now(), self.reminder.due_dt
        left = (due - now).total_seconds()
        soon = left < 3600
        tones = (AMBER, "#ff7a3d") if soon else COLOURS["reminders"]
        p = start_painting(self)
        r = self.paint_glass(p)
        write(p, QRectF(22, r.top() + 9, 92, 38), due.strftime("%H:%M"), tight(33), TEXT)
        write(p, QRectF(23, r.top() + 46, 92, 18), day_label(due, now), sans(13, Weight.DemiBold), tones[0])
        g = QLinearGradient(0, r.top() + 16, 0, r.bottom() - 16)
        g.setColorAt(0, QColor(tones[0]))
        g.setColorAt(1, QColor(tones[1]))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(QRectF(118, r.top() + 16, 4, r.height() - 32), 2, 2)
        write(p, QRectF(138, r.top() + 14, r.width() - 138 - 110, 26), self.reminder.text, sans(17, Weight.DemiBold), TEXT)
        write(p, QRectF(138, r.top() + 41, 240, 20), countdown(due, now), sans(14), tones[0] if soon else MUTED)
        if self._hover < 0.5:
            p.setOpacity(1 - 2 * self._hover)
            box = QRectF(r.right() - 58, r.center().y() - 18, 36, 36)
            if soon:  # the last hour empties like a timer
                ring(p, box, max(0.0, left) / 3600, [QColor(c) for c in tones], 4)
                art.bell(p, box.center(), 17, 10 * math.sin(self.t() * 5) if left < 300 else 0, AMBER)
            else:
                art.bell(p, box.center(), 21, 0, alpha("#ffffff", 0.3))
        p.end()


class RemindersPage(Page):
    key = "reminders"

    WHEN = ("10 min", "30 min", "1 hora", "amanhã 8h")

    def __init__(self, panel):
        super().__init__(panel, "Lembretes", "Na hora certa o Jarvis toca um alerta e mostra na ilha")
        self.area, self.list = _scroller()
        form = Card(panel.accent.name(), glow=True)
        form.tint = QColor(COLOURS["reminders"][0])
        form.setFixedWidth(330)
        f = QVBoxLayout(form)
        f.setContentsMargins(22, 22, 22, 20)
        f.setSpacing(10)
        f.addLayout(_hbox(Tile("bell", COLOURS["reminders"], 40), card_title("Novo lembrete"), spacing=12, stretch_at=2))
        f.addSpacing(4)
        self.what = QLineEdit()
        self.what.setPlaceholderText("Lembrar de… ex.: tomar água")
        self.focus_first = self.what
        self.when = QLineEdit()
        self.when.setPlaceholderText("Quando? 10 min, 15:30…")
        self.what.returnPressed.connect(self.when.setFocus)
        self.when.returnPressed.connect(self._add)
        f.addWidget(self.what)
        f.addWidget(self.when)
        chips = QGridLayout()
        chips.setSpacing(8)
        for i, text in enumerate(self.WHEN):
            chip = _button(text, chip=True)
            chip.clicked.connect(lambda _c=False, value=text: self.when.setText(value))
            chips.addWidget(chip, i // 2, i % 2)
        f.addLayout(chips)
        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color: #ff8b8b; font-size: 13px;")
        self.error.hide()
        f.addWidget(self.error)
        f.addStretch(1)
        add = _button("Criar lembrete", accent=True)
        add.clicked.connect(self._add)
        f.addWidget(add)
        self.form = form
        row = QHBoxLayout()
        row.setSpacing(18)
        row.addWidget(self.area, 1)
        row.addWidget(form)
        self.body.addLayout(row, 1)
        self._signature = None

    def reveal_widgets(self):
        return [self.area, self.form]

    def _add(self) -> None:
        text = self.what.text().strip()
        if not text:
            self._fail("Escreva do que é o lembrete.")
            return
        try:
            due = parse_when_text(datetime.now(), self.when.text())
        except ValueError as exc:
            self._fail(str(exc))
            return
        self.panel.reminder_store.add(text, due)
        self.error.hide()
        self.what.clear()
        self.when.clear()
        self.panel.toast(f"Lembrete pras {due:%H:%M} ({day_label(due, datetime.now())})")
        self._signature = None
        self.refresh()
        self.panel.update_badges()

    def _fail(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()
        arrive(self.error, dx=-14, dy=0)

    def _remove(self, reminder_id: str) -> None:
        self.panel.reminder_store.cancel(reminder_id)
        self._signature = None
        self.refresh()
        self.panel.update_badges()

    def refresh(self) -> None:
        pending = self.panel.reminder_store.pending()
        signature = tuple((r.id, r.due) for r in pending)
        if signature == self._signature:
            for i in range(self.list.count()):
                w = self.list.itemAt(i).widget()
                if w is not None:
                    w.update()  # countdowns
            return
        self._signature = signature
        _clear_layout(self.list)
        if not pending:
            self.list.addSpacing(70)
            self.list.addWidget(EmptyState("bell", "Nenhum lembrete", "Crie um ao lado ou peça: “Jarvis, me lembra de…”",
                                           COLOURS["reminders"]))
        for i, reminder in enumerate(pending):
            row = ReminderRow(reminder, self.accent)
            row.removed.connect(self._remove)
            self.list.addWidget(row)
            arrive(row, delay_ms=45 * min(i, 8), dx=-30, dy=0)
        self.list.addStretch(1)


class MusicPage(Page):
    key = "music"

    def __init__(self, panel):
        super().__init__(panel, "Música", "O que está tocando no Spotify")
        self.player = MusicCard(panel, big=True)
        side = Card(panel.accent.name())
        side.setFixedWidth(320)
        s = QVBoxLayout(side)
        s.setContentsMargins(20, 22, 20, 20)
        s.setSpacing(10)
        s.addWidget(card_title("Pedir uma música"))
        self.ask = QLineEdit()
        self.ask.setPlaceholderText("Ex.: Into It, Chase Atlantic")
        self.ask.returnPressed.connect(self._play)
        self.focus_first = self.ask
        go = IconButton("play", "Tocar", 40, panel.accent.name(), look="accent")
        go.clicked.connect(self._play)
        s.addLayout(_hbox(self.ask, go, spacing=8))
        s.addSpacing(10)
        s.addWidget(card_title("Atalhos"))
        for icon, text, command in (("heart", "Músicas curtidas", "toca minhas músicas curtidas"),
                                    ("list", "Minhas playlists", "quais são minhas playlists"),
                                    ("music", "O que está tocando?", "que música está tocando")):
            row = ActionRow(icon, text, *COLOURS["music"])
            row.clicked.connect(lambda c=command: self._say(c))
            s.addWidget(row)
        s.addStretch(1)
        s.addWidget(muted_label("Tocar pedidos usa o Spotify Premium conectado. Pausar e pular funcionam sempre."))
        connect = _button("Conectar Spotify")
        connect.clicked.connect(lambda: panel.hooks.call("connect_spotify"))
        s.addWidget(connect)
        self.side = side
        row = QHBoxLayout()
        row.setSpacing(GAP)
        row.addWidget(self.player, 1)
        row.addWidget(side)
        self.body.addLayout(row, 1)

    def reveal_widgets(self):
        return [self.player, self.side]

    def on_show(self) -> None:
        self.player.load_volume()

    def _say(self, command: str) -> None:
        self.panel.submit(command, quiet=True)

    def _play(self) -> None:
        text = self.ask.text().strip()
        if text:
            self.ask.clear()
            self._say(f"toca {text}")

    def update_music(self, info, pixmap, colour) -> None:
        self.player.update_music(info, pixmap, colour)


def clip_kind(text: str) -> Tuple[str, str, Tuple[str, str]]:
    """What a copied text is: (name, icon, colours of its tile)."""
    text = text.strip()
    if text.startswith(("http://", "https://", "www.")) and len(text.split()) == 1:
        return "Link", "external", COLOURS["chat"]
    if any(mark in text for mark in ("()", "();", " = ", "{", "</", "=>")) or text.startswith(("Sub ", "def ", "=")):
        return "Código", "list", COLOURS["brain"]
    return "Texto", "copy", COLOURS["clipboard"]


class ClipRow(Row):
    """A copied text as a small card. A click copies it again."""

    copy_requested = pyqtSignal(object)
    pin_requested = pyqtSignal(str)
    removed = pyqtSignal(str)

    def __init__(self, clip, accent: QColor, parent=None):
        super().__init__(accent, 130, parent)
        self.clip = clip
        self.kind, self.icon, self.colours = clip_kind(clip.text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._flash = 0.0
        self.pin = self.add_button("pin", "Fixar")
        self.pin.active = clip.pinned
        self.pin.setVisible(clip.pinned)
        self.pin.clicked.connect(lambda: self.pin_requested.emit(self.clip.id))
        self.add_button("trash", "Apagar").clicked.connect(lambda: self.removed.emit(self.clip.id))
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(1.0)
        self._anim.setEndValue(0.0)
        self._anim.setDuration(1100)
        self._anim.valueChanged.connect(self._on_flash)

    def place_buttons(self) -> None:
        self.buttons[1].move(self.width() - 46, 11)
        self.buttons[0].move(self.width() - 82, 11)

    def _on_flash(self, value) -> None:
        self._flash = float(value)
        self.update()

    def flash(self) -> None:
        self._anim.stop()
        self._anim.start()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.copy_requested.emit(self)
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        r = self.paint_glass(p)
        if self._flash > 0:
            p.fillPath(art.squircle(r, 20), alpha(self.colours[0], 0.35 * self._flash))
        app_tile(p, QRectF(14, 13, 30, 30), self.icon, *self.colours, lit=self._hover)
        copied = self._flash > 0.15
        write(p, QRectF(54, 12, r.width() - 54 - 84, 17), "Copiado!" if copied else self.kind, sans(14, Weight.Bold), TEXT)
        write(p, QRectF(54, 28, r.width() - 54 - 84, 17), time_ago(self.clip.at), sans(12), MUTED)
        font = sans(14)
        p.setFont(font)
        p.setPen(alpha(TEXT, 0.86))
        text = " ".join(self.clip.text[:600].split())
        words = text.split() if self.kind != "Link" else [text]
        if any(art.text_width(word, font) > r.width() - 32 for word in words):  # no spaces to break at
            write(p, QRectF(16, 54, r.width() - 32, 20), text, font, alpha(TEXT, 0.86))
        else:
            for i, line in enumerate(art.lay_out(text, font, r.width() - 32, 3)):
                p.drawText(QPointF(16, 70 + i * 21), " ".join(word for word, _, _ in line))
        p.end()


class ClipboardPage(Page):
    key = "clipboard"

    COLUMNS = 3

    def __init__(self, panel):
        self.capture = Toggle(panel.accent.name())
        self.capture.setToolTip("Guardar o que eu copio")
        self.capture.toggled.connect(self._toggle_capture)
        super().__init__(panel, "Copiados", "Clique num cartão pra copiar de novo")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Procurar no que você copiou…")
        self.search.textChanged.connect(lambda _t: self._rebuild(force=True))
        self.focus_first = self.search
        clear = _button("Limpar")
        clear.clicked.connect(self._clear)
        label = QLabel("Guardar o que eu copio")
        line = _hbox(self.search, label, self.capture, clear, spacing=12)
        line.setStretch(0, 1)
        self.body.addLayout(line)
        self.area, column = _scroller()
        self.list = QGridLayout()
        self.list.setSpacing(12)
        for i in range(self.COLUMNS):
            self.list.setColumnStretch(i, 1)
        column.addLayout(self.list)
        column.addStretch(1)
        self.body.addWidget(self.area, 1)
        self.body.addWidget(muted_label("Fica só neste PC. Senhas copiadas de gerenciadores de senha não são guardadas."))
        self._signature = None

    def reveal_widgets(self):
        return [self.area]

    def on_show(self) -> None:
        cfg = self.panel.settings()
        self.capture.blockSignals(True)
        self.capture.setChecked(bool(getattr(cfg, "dxs_clipboard_history", True)))
        self.capture.blockSignals(False)
        self.refresh()

    def _toggle_capture(self, on: bool) -> None:
        _write_config({"dxs_clipboard_history": bool(on)})
        self.panel.hooks.call("clipboard_enabled", bool(on))
        self.panel.toast("Guardando o que você copia" if on else "Parei de guardar o que você copia",
                         GREEN if on else AMBER)

    def _clear(self) -> None:
        removed = self.panel.clip_store.clear()
        self.panel.toast(f"{removed} item{'s' if removed != 1 else ''} apagado{'s' if removed != 1 else ''} (fixados ficam)")
        self._rebuild(force=True)

    def _copy(self, row: ClipRow) -> None:
        self.panel.copy_to_clipboard(row.clip.text)
        row.flash()

    def _pin(self, clip_id: str) -> None:
        self.panel.clip_store.toggle_pin(clip_id)
        self._rebuild(force=True)

    def _remove(self, clip_id: str) -> None:
        self.panel.clip_store.remove(clip_id)
        self._rebuild(force=True)

    def refresh(self) -> None:
        self._rebuild()

    def _rebuild(self, force: bool = False) -> None:
        clips = self.panel.clip_store.all()
        query = self.search.text().strip().lower()
        if query:
            clips = [c for c in clips if query in c.text.lower()]
        signature = (query, tuple((c.id, c.pinned) for c in clips))
        if signature == self._signature and not force:
            return
        old = self._signature
        self._signature = signature
        known = {cid for cid, _ in old[1]} if old else set()
        _clear_layout(self.list)
        if not clips:
            title, text = (("Nada encontrado", "Tenta outra palavra.") if query else
                           ("Nada por aqui ainda", "Copie um texto com Ctrl+C e ele aparece aqui."))
            self.list.addWidget(EmptyState("copy", title, text, COLOURS["clipboard"]), 0, 0, 1, self.COLUMNS)
        for i, clip in enumerate(clips[:80]):
            row = ClipRow(clip, self.accent)
            row.copy_requested.connect(self._copy)
            row.pin_requested.connect(self._pin)
            row.removed.connect(self._remove)
            self.list.addWidget(row, i // self.COLUMNS, i % self.COLUMNS)
            if old and clip.id not in known:
                arrive(row)


class ProcessBars(Living):
    """The programs that use the most memory."""

    def __init__(self, accent: str, parent=None):
        super().__init__(parent)
        self.accent = QColor(accent)
        self.items: List[tuple] = []
        self._widths: Dict[str, float] = {}
        self.setMinimumHeight(150)

    def set_items(self, items) -> None:
        self.items = list(items or [])
        self.set_live(True)
        self.update()

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        if not self.items:
            write(p, QRectF(self.rect()), "Medindo…", sans(15), MUTED, CENTRE)
            p.end()
            return
        top = max(rss for _, rss in self.items) or 1
        if all(abs(rss / top - self._widths.get(name, 0.0)) < 0.003 for name, rss in self.items):
            self.set_live(False)
        height = min(40.0, self.height() / len(self.items))
        for i, (name, rss) in enumerate(self.items):
            y = i * height
            goal = rss / top
            width = self._widths[name] = self._widths.get(name, 0.0) + (goal - self._widths.get(name, 0.0)) * 0.1
            write(p, QRectF(0, y, 170, height), name.replace(".exe", ""), sans(15, Weight.DemiBold), TEXT)
            bar = QRectF(180, y + height / 2 - 5, self.width() - 180 - 90, 10)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(alpha("#ffffff", 0.08))
            p.drawRoundedRect(bar, 5, 5)
            fill = QRectF(bar.left(), bar.top(), max(10.0, bar.width() * width), 10)
            g = QLinearGradient(bar.topLeft(), bar.topRight())
            g.setColorAt(0, QColor(COLOURS["pc"][1]))
            g.setColorAt(1, QColor(COLOURS["pc"][0]))
            p.setBrush(g)
            p.drawRoundedRect(fill, 5, 5)
            write(p, QRectF(self.width() - 84, y, 84, height), format_bytes(rss), sans(14), TEXT2, RIGHT)
        p.end()


class GaugeCard(Card):
    """One reading: a ring, a number and the last few minutes as a wave."""

    HISTORY = 40

    def __init__(self, label: str, tones: Tuple[str, str], accent: str, parent=None):
        super().__init__(accent, live=True, parent=parent)
        self.label, self.tones, self.detail = label, tones, ""
        self.goal: Optional[float] = None
        self._value = 0.0
        self.history: List[float] = []

    def set_value(self, percent: Optional[float], detail: str = "") -> None:
        self.goal = None if percent is None else max(0.0, min(100.0, float(percent)))
        self.detail = detail
        if self.goal is not None:
            self.history = (self.history + [self.goal])[-self.HISTORY:]
        self.set_live(True)
        self.update()

    def value(self) -> float:
        return self.goal or 0.0

    def paint_inside(self, p: QPainter, r: QRectF) -> None:
        self._value += (self.value() - self._value) * 0.1
        if abs(self.value() - self._value) < 0.2:
            self.set_live(False)
        tones = heat(self._value, self.tones)
        if len(self.history) > 1:
            floor, tall = r.bottom(), r.height() * 0.34
            step = r.width() / (self.HISTORY - 1)
            start = r.right() - step * (len(self.history) - 1)
            points = [QPointF(start + i * step, floor - 6 - tall * v / 100) for i, v in enumerate(self.history)]
            path = art.smooth_line(points)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(alpha(tones[0], 0.55), 2))
            p.drawPath(path)
            path.lineTo(r.right(), floor)
            path.lineTo(start, floor)
            g = QLinearGradient(0, floor - tall, 0, floor)
            g.setColorAt(0, alpha(tones[0], 0.3))
            g.setColorAt(1, alpha(tones[1], 0.02))
            p.fillPath(path, g)
        side = min(108.0, r.width() - 60)
        box = QRectF(r.center().x() - side / 2, 22, side, side)
        ring(p, box, self._value / 100, tones, 11)
        write(p, box, f"{self._value:.0f}%" if self.goal is not None else "?", tight(31), TEXT, CENTRE)
        write(p, QRectF(0, box.bottom() + 14, r.width(), 22), self.label, sans(16, Weight.Bold), TEXT, CENTRE)
        write(p, QRectF(8, box.bottom() + 37, r.width() - 16, 20), self.detail, sans(13), TEXT2, CENTRE)


class PcPage(Page):
    key = "pc"

    def __init__(self, panel):
        super().__init__(panel, "Meu PC", "Como o seu computador está agora")
        self.gauges = {}
        top = QHBoxLayout()
        top.setSpacing(GAP)
        for key, label, tones in (("cpu", "Processador", COLOURS["pc"]), ("ram", "Memória RAM", COLOURS["tasks"]),
                                  ("gpu", "Placa de vídeo", COLOURS["brain"]), ("disk", "Disco", COLOURS["clipboard"])):
            gauge = GaugeCard(label, tones, panel.accent.name())
            gauge.setFixedHeight(232)
            top.addWidget(gauge, 1)
            self.gauges[key] = gauge
        self.body.addLayout(top)
        heavy = Card(panel.accent.name())
        h = QVBoxLayout(heavy)
        h.setContentsMargins(22, 18, 22, 16)
        h.addWidget(card_title("Mais pesados agora"))
        self.procs = ProcessBars(panel.accent.name())
        h.addWidget(self.procs, 1)
        actions = Card(panel.accent.name())
        actions.setFixedWidth(320)
        a = QVBoxLayout(actions)
        a.setContentsMargins(20, 18, 20, 16)
        a.setSpacing(8)
        a.addWidget(card_title("Ações rápidas"))
        for icon, text, tones, action in (
                ("broom", "Limpar temporários", COLOURS["reminders"], self._clean_temp),
                ("trash", "Esvaziar a lixeira", ("#ff7b7b", "#d92d4a"), self._empty_bin),
                ("pc", "Gerenciador de tarefas", COLOURS["pc"], self._task_manager)):
            row = ActionRow(icon, text, *tones)
            row.clicked.connect(action)
            a.addWidget(row)
        a.addStretch(1)
        self.heavy, self.actions = heavy, actions
        low = QHBoxLayout()
        low.setSpacing(GAP)
        low.addWidget(heavy, 1)
        low.addWidget(actions)
        self.body.addLayout(low, 1)

    def reveal_widgets(self):
        return [*self.gauges.values(), self.heavy, self.actions]

    def set_stats(self, stats: dict) -> None:
        self.gauges["cpu"].set_value(stats.get("cpu"), "")
        self.gauges["ram"].set_value(stats.get("ram"),
                                     f"{format_bytes(stats.get('ram_used', 0))} de {format_bytes(stats.get('ram_total', 0))}")
        gpu = stats.get("gpu")
        if gpu:
            self.gauges["gpu"].set_value(gpu.get("util"),
                                         f"{gpu.get('temp', 0):.0f}°C, {gpu.get('vram_used', 0) / 1024:.1f}/{gpu.get('vram_total', 0) / 1024:.0f} GB")
        else:
            self.gauges["gpu"].set_value(None, "sem dados da NVIDIA")
        self.gauges["disk"].set_value(stats.get("disk"), f"{format_bytes(stats.get('disk_total', 0) - stats.get('disk_used', 0))} livres")
        self.subtitle.setText(f"Ligado há {format_uptime(stats.get('uptime', 0))}")
        self.procs.set_items(stats.get("top"))

    def _confirm(self, title: str, text: str) -> bool:
        return self.panel.confirm(title, text)

    def _clean_temp(self) -> None:
        if not self._confirm("Limpar temporários",
                             "Apagar os arquivos temporários com mais de um dia?\n"
                             "Arquivos em uso são pulados. Isso não dá pra desfazer."):
            return
        from jarvis.utils.dxs_stores import clean_temp

        def done(result) -> None:
            if isinstance(result, Exception):
                self.panel.toast("Não deu pra limpar agora", RED)
                return
            self.panel.toast(f"{result['removed']} itens apagados, {format_bytes(result['freed'])} liberados")

        self.panel.toast("Limpando…", AMBER)
        self.panel.run_job(lambda: clean_temp(24), done)

    def _empty_bin(self) -> None:
        if not self._confirm("Esvaziar a lixeira", "Apagar de vez tudo que está na lixeira?\nIsso não dá pra desfazer."):
            return
        from jarvis.utils.dxs_stores import empty_recycle_bin

        self.panel.run_job(empty_recycle_bin, lambda ok: self.panel.toast(
            "Lixeira vazia" if ok is True else "Não deu pra esvaziar a lixeira", GREEN if ok is True else RED))

    def _task_manager(self) -> None:
        import subprocess
        import sys

        if sys.platform == "win32":
            try:
                subprocess.Popen(["taskmgr.exe"])
            except OSError as exc:
                debug_log(f"task manager failed: {exc}", "desktop")


class ModeCard(Card):
    """A way for Jarvis to think. The one in use is lit."""

    def __init__(self, panel, icon: str, title: str, text: str, active: bool, parent=None):
        super().__init__(panel.accent.name(), clickable=not active, glow=active, parent=parent)
        self.active = active
        if active:
            self.tint = QColor(GREEN)
        self.icon, self.title, self.text = icon, title, text
        self.setFixedHeight(172)

    def paint_inside(self, p: QPainter, r: QRectF) -> None:
        app_tile(p, QRectF(18, 18, 40, 40), self.icon, *(COLOURS["brain"] if self.active else COLOURS["settings"]),
                 lit=self._hover)
        if self.active:
            tag = QRectF(r.right() - 84, 24, 66, 27)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(TEXT))
            p.drawRoundedRect(tag, 13.5, 13.5)
            write(p, tag, "Em uso", sans(13, Weight.Bold), DARK, CENTRE)
        write(p, QRectF(18, 70, r.width() - 36, 24), self.title, sans(17, Weight.Bold), TEXT)
        p.setFont(sans(14))
        p.setPen(QColor(TEXT2))
        for i, line in enumerate(art.lay_out(self.text, sans(14), r.width() - 36, 3)):
            p.drawText(QPointF(18, 112 + i * 20), " ".join(word for word, _, _ in line))


class BrainPage(Page):
    key = "brain"

    def __init__(self, panel):
        super().__init__(panel, "Cérebro", "A inteligência que o Jarvis usa pra entender seus pedidos", scroll=True)
        self.modes = QHBoxLayout()
        self.modes.setSpacing(GAP)
        self.body.addLayout(self.modes)

        conn = Card(panel.accent.name())
        c = QGridLayout(conn)
        c.setContentsMargins(22, 20, 22, 20)
        c.setHorizontalSpacing(14)
        c.setVerticalSpacing(12)
        c.addWidget(card_title("Conexão e modelos"), 0, 0, 1, 2)
        change_key = _button("Trocar chave")
        change_key.clicked.connect(lambda: panel.hooks.call("change_groq_key"))
        c.addWidget(change_key, 0, 2)
        self.key_status = QLabel("Verificando a chave…")
        self.key_status.setStyleSheet("font-weight: 600;")
        c.addWidget(self.key_status, 1, 0, 1, 3)
        c.addWidget(muted_label("Conversa", wrap=False), 2, 0)
        self.chat_model = QComboBox()
        self.chat_model.setEditable(False)
        c.addWidget(self.chat_model, 2, 1, 1, 2)
        c.addWidget(muted_label("Rápido", wrap=False), 3, 0)
        self.fast_model = QComboBox()
        c.addWidget(self.fast_model, 3, 1, 1, 2)
        self.save_models = _button("Salvar modelos", accent=True)
        self.save_models.setEnabled(False)
        self.save_models.clicked.connect(self._save_models)
        c.addWidget(self.save_models, 4, 2)
        c.setColumnStretch(1, 1)
        self.chat_model.currentTextChanged.connect(self._models_changed)
        self.fast_model.currentTextChanged.connect(self._models_changed)
        self.conn = conn

        test = Card(panel.accent.name())
        t = QVBoxLayout(test)
        t.setContentsMargins(22, 20, 22, 20)
        t.setSpacing(12)
        t.addWidget(card_title("Testar sua IA"))
        self.test_input = QLineEdit()
        self.test_input.setPlaceholderText("Escreva qualquer coisa e veja a resposta direta")
        self.test_input.returnPressed.connect(self._test)
        send = IconButton("send", "Enviar", 40, panel.accent.name(), look="accent")
        send.clicked.connect(self._test)
        t.addLayout(_hbox(self.test_input, send, spacing=8))
        self.test_result = QLabel("A resposta aparece aqui, com o tempo que levou.")
        self.test_result.setWordWrap(True)
        self.test_result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.test_result.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.test_result.setStyleSheet(f"color: {TEXT2}; font-size: 14px;")
        t.addWidget(self.test_result, 1)
        self.test_card = test
        row = QHBoxLayout()
        row.setSpacing(GAP)
        row.addWidget(conn, 1)
        row.addWidget(test, 1)
        self.body.addLayout(row)
        self.body.addStretch(1)
        self._models_loaded = False
        self._current = ("", "")

    def reveal_widgets(self):
        cards = [self.modes.itemAt(i).widget() for i in range(self.modes.count())]
        return cards + [w for w in (self.conn, self.test_card) if not w.isHidden()]

    def on_show(self) -> None:
        cfg = self.panel.settings()
        from jarvis.dxs import uses_groq

        groq = bool(cfg is not None and uses_groq(cfg))
        provider = getattr(cfg, "llm_provider", "") if cfg is not None else ""
        self._current = (getattr(cfg, "llm_chat_model", ""), getattr(cfg, "fast_model", "")) if cfg else ("", "")
        _clear_layout(self.modes)
        modes = (
            ("spark", "Automático grátis", "Groq na nuvem. Rápido e sem pagar nada; só precisa da chave grátis.", groq),
            ("brain", "Eu escolho a IA", "Use o servidor e a chave que você quiser (compatível com OpenAI).",
             provider == "openai_compatible" and not groq),
            ("pc", "No meu PC", "Ollama rodando local. Tudo fica no computador, precisa de uma boa placa.",
             provider == "ollama"),
        )
        for icon, title, text, active in modes:
            card = ModeCard(self.panel, icon, title, text, active)
            if not active:
                card.clicked.connect(lambda: self.panel.hooks.call("open_settings"))
                card.setToolTip("Abre as configurações completas pra trocar")
            self.modes.addWidget(card, 1)
        remote = groq or provider == "openai_compatible"
        self.conn.setVisible(remote)
        if remote:
            self._check_key(cfg)
            self._load_models(cfg)

    def _check_key(self, cfg) -> None:
        key = str(getattr(cfg, "llm_api_key", "") or "") if cfg is not None else ""
        base = str(getattr(cfg, "llm_base_url", "") or "") if cfg is not None else ""
        if not key:
            self.key_status.setText("Nenhuma chave salva")
            self.key_status.setStyleSheet(f"color: {AMBER}; font-weight: 600;")
            return

        from jarvis.dxs import uses_groq

        groq = uses_groq(cfg)

        def check():
            if groq:
                from desktop_app.dxs_key_dialog import check_groq_key
                reason = check_groq_key(key)
                return ("ok", "") if reason is None else ("bad", reason)
            from jarvis.llm import OpenAICompatibleBackend
            models = OpenAICompatibleBackend(base, api_key=key).list_models(timeout_sec=8.0)
            return ("ok", "") if models else ("bad", "O servidor não respondeu com modelos.")

        def done(result) -> None:
            if isinstance(result, tuple) and result[0] == "ok":
                self.key_status.setText("Conectada e funcionando")
                self.key_status.setStyleSheet(f"color: {GREEN}; font-weight: 600;")
            else:
                reason = result[1] if isinstance(result, tuple) else "Não consegui testar agora."
                self.key_status.setText(reason)
                self.key_status.setStyleSheet("color: #ff8b8b; font-weight: 600;")
                self.key_status.setWordWrap(True)

        self.panel.run_job(check, done)

    def _load_models(self, cfg) -> None:
        if cfg is None or self._models_loaded:
            self._fill_models(None)
            return

        def fetch():
            from jarvis.llm import OpenAICompatibleBackend
            backend = OpenAICompatibleBackend(cfg.llm_base_url, api_key=cfg.llm_api_key)
            return backend.list_models(timeout_sec=8.0)

        self._fill_models(None)
        self.panel.run_job(fetch, self._fill_models)

    def _fill_models(self, models) -> None:
        chat, fast = self._current
        names = [chat, fast]
        if isinstance(models, (list, tuple)):
            from jarvis.dxs import _is_chat_model
            self._models_loaded = True
            for m in models:
                name = m if isinstance(m, str) else str(getattr(m, "id", "") or (m.get("id") if isinstance(m, dict) else ""))
                if name and _is_chat_model(name) and name not in names:
                    names.append(name)
        names = [n for n in dict.fromkeys(names) if n]
        for combo, value in ((self.chat_model, chat), (self.fast_model, fast)):
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(names)
            if value:
                combo.setCurrentText(value)
            combo.blockSignals(False)
        self._models_changed()

    def _models_changed(self, *_a) -> None:
        self.save_models.setEnabled((self.chat_model.currentText(), self.fast_model.currentText()) != self._current
                                    and bool(self.chat_model.currentText()))

    def _save_models(self) -> None:
        chat, fast = self.chat_model.currentText(), self.fast_model.currentText()
        if _write_config({"llm_chat_model": chat, "fast_model": fast, "llm_fallback_model": fast}):
            self._current = (chat, fast)
            self._models_changed()
            self.panel.toast("Modelos salvos. Reiniciando o Jarvis…")
            self.panel.hooks.call("restart_jarvis")

    def _test(self) -> None:
        text = self.test_input.text().strip()
        cfg = self.panel.settings()
        if not text or cfg is None:
            return
        self.test_result.setText("Pensando…")
        model = self.chat_model.currentText() or getattr(cfg, "llm_chat_model", "")

        def ask():
            import requests

            started = _time.monotonic()
            response = requests.post(
                str(cfg.llm_base_url).rstrip("/") + "/chat/completions",
                headers={"Authorization": f"Bearer {cfg.llm_api_key}"} if cfg.llm_api_key else {},
                json={"model": model, "max_tokens": 300,
                      "messages": [{"role": "system", "content": "Responda em português do Brasil, curto."},
                                   {"role": "user", "content": text}]},
                timeout=30,
            )
            response.raise_for_status()
            reply = response.json()["choices"][0]["message"]["content"]
            return reply.strip(), _time.monotonic() - started

        def done(result) -> None:
            if isinstance(result, Exception):
                self.test_result.setText(f"Não respondeu ({type(result).__name__}).")
                return
            reply, seconds = result
            self.test_result.setText(f"{reply}\n\n{seconds:.1f}s com {model}")
            arrive(self.test_result)

        self.panel.run_job(ask, done)


class AccentSwatches(QWidget):
    chosen = pyqtSignal(str)

    def __init__(self, current: str, parent=None):
        super().__init__(parent)
        self.current = current.lower()
        self.setFixedHeight(44)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(len(ACCENT_CHOICES) * 40)

    def _centre(self, i: int) -> QPointF:
        return QPointF(20 + i * 40, 22)

    def mousePressEvent(self, event) -> None:
        for i, colour in enumerate(ACCENT_CHOICES):
            c = self._centre(i)
            if math.hypot(c.x() - event.position().x(), c.y() - event.position().y()) < 16:
                self.current = colour
                self.update()
                self.chosen.emit(colour)
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        for i, colour in enumerate(ACCENT_CHOICES):
            c = self._centre(i)
            col = QColor(colour)
            if colour == self.current:
                p.setPen(QPen(QColor(TEXT), 2.4))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(c, 18, 18)
            grad = QRadialGradient(QPointF(c.x() - 4, c.y() - 4), 16)
            grad.setColorAt(0, col.lighter(150))
            grad.setColorAt(1, col.darker(120))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad)
            p.drawEllipse(c, 13, 13)
        p.end()


class ThemePicker(Living):
    """The themes of the island as small living islands."""

    chosen = pyqtSignal(str)
    COLUMNS, ROW = 2, 55

    def __init__(self, accent: QColor, parent=None):
        super().__init__(parent)
        self.accent, self.current, self._over = QColor(accent), "auto", ""
        self.setFixedHeight(self.ROW * -(-len(THEMES) // self.COLUMNS))
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _places(self) -> Dict[str, QRectF]:
        width = self.width() / self.COLUMNS
        return {key: QRectF(i % self.COLUMNS * width + 5, i // self.COLUMNS * self.ROW + 9, width - 12, 38) for i, key in enumerate(THEMES)}

    def _at(self, pos: QPointF) -> str:
        return next((key for key, r in self._places().items() if r.contains(pos)), "")

    def mouseMoveEvent(self, event) -> None:
        self._over = self._at(event.position())
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        key = self._at(event.position())
        if key:
            self.current = key
            self.update()
            self.chosen.emit(key)
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        p, t = start_painting(self), self.t()
        for key, r in self._places().items():
            theme = "chuva" if key == "clima" else theme_for(key, datetime.now())  # the weather one shows its rain
            shape = art.squircle(r, r.height() / 2)
            glass = QLinearGradient(r.topLeft(), r.bottomLeft())
            for stop, colour in enumerate(island_themes.LOOKS[theme].glass):
                glass.setColorAt(stop, QColor(colour))
            colours = island_themes.palette(theme) or art.companions(self.accent)
            if key == self.current:
                art.glow(p, r.center(), r.width() * 0.6, colours[0], 0.35)
            p.fillPath(shape, glass)
            p.save()
            p.setClipPath(shape)
            art.aurora(p, r, colours, t, 0.45 if key == self.current or key == self._over else 0.25)
            island_themes.inside(p, theme, r, t)
            p.restore()
            art.glass_edge(p, shape, r)
            island_themes.edge(p, theme, shape, r, r.height() / 2, t)
            art.orb(p, QPointF(r.left() + 20, r.center().y()), 9, t, colours, 0.3)
            write(p, r.adjusted(37, 0, -10, 0), THEMES[key], sans(14, Weight.Bold), TEXT if key == self.current else TEXT2)
            if key == self.current:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(TEXT), 2))
                p.drawPath(shape)
        p.end()


VOICES = (("Faber", "pt_BR-faber-medium"), ("Cadu", "pt_BR-cadu-medium"), ("Jeff", "pt_BR-jeff-medium"))
PACES = (("Calmo", 1.02), ("Normal", 0.9), ("Rápido", 0.78))
VOICE_SAMPLE = "Oi, eu sou o Jarvis. Agora são 10:30, faz 25° e você tem 2 tarefas pra hoje."


class AboutCard(Card):
    """Which Jarvis this is."""

    def __init__(self, panel: "DxsPanel", parent=None):
        super().__init__(panel.accent.name(), glow=True, live=True, parent=parent)
        self.version = panel.version
        self.setMinimumHeight(96)

    def paint_inside(self, p: QPainter, r: QRectF) -> None:
        art.aurora(p, r, art.companions(self.accent), self.t() * 0.7, 0.25)
        y = r.center().y()
        art.orb(p, QPointF(64, y), 32, self.t(), art.companions(self.accent), 0.15 + 0.5 * self._hover)
        write(p, QRectF(118, y - 25, r.width() - 130, 26), "DXS Jarvis", sans(20, Weight.Bold), TEXT)
        write(p, QRectF(118, y + 2, r.width() - 130, 20), f"Versão {self.version}" if self.version else "Feito pra você",
              sans(14), TEXT2)


class SettingsPage(Page):
    key = "settings"

    def __init__(self, panel):
        super().__init__(panel, "Configurações", "Deixe o Jarvis do seu jeito", scroll=True)

        profile = self._card("Você", "home", COLOURS["chat"])
        self.name = QLineEdit()
        self.name.setPlaceholderText("Como o Jarvis te chama")
        self.name.editingFinished.connect(self._save_name)
        self.city = QLineEdit()
        self.city.setPlaceholderText("Sua cidade, ex.: Ourinhos, São Paulo")
        self.city.editingFinished.connect(lambda: self._save_text("dxs_city", self.city, "Clima de {} a partir de agora"))
        self.team = QLineEdit()
        self.team.setPlaceholderText("Seu time, ex.: Corinthians")
        self.team.editingFinished.connect(lambda: self._save_text("dxs_team", self.team, "{} aparece primeiro nos jogos"))
        for label, field in (("Nome na saudação", self.name), ("Cidade do clima", self.city), ("Time do coração", self.team)):
            field.setToolTip(label)
            field.setAccessibleName(label)
            profile.layout().addWidget(field)
        profile.layout().addStretch(1)

        look = self._card("Aparência", "spark", COLOURS["memory"])
        look.layout().addWidget(muted_label("Cor da ilha e do painel"))
        self.swatches = AccentSwatches(panel.accent.name())
        self.swatches.chosen.connect(self._accent)
        look.layout().addWidget(self.swatches)
        self.fullscreen = Toggle(panel.accent.name())
        self.fullscreen.toggled.connect(lambda on: self._save({"notch_hide_in_fullscreen": bool(on)},
                                                              "Ilha some em tela cheia" if on else "Ilha fica em tela cheia"))
        look.layout().addLayout(_hbox(QLabel("Sumir em jogos e vídeos"), self.fullscreen, stretch_at=1))
        look.layout().addStretch(1)

        voice = self._card("Voz do Jarvis", "mic", COLOURS["music"])
        self.voice_buttons: Dict[str, QPushButton] = {}
        self.pace_buttons: Dict[float, QPushButton] = {}
        for label, options, buttons in (("Quem fala", VOICES, self.voice_buttons), ("Ritmo", PACES, self.pace_buttons)):
            voice.layout().addWidget(muted_label(label))
            row = QHBoxLayout()
            row.setSpacing(8)
            for text, value in options:
                btn = _button(text, chip=True, checkable=True)
                btn.clicked.connect(lambda _c=False, v=value, group=buttons: self._voice_chosen(group, v))
                buttons[value] = btn
                row.addWidget(btn)
            row.addStretch(1)
            voice.layout().addLayout(row)
        voice.layout().addStretch(1)

        links = self._card("Atalhos", "external", COLOURS["clipboard"])
        self._rows(links, (("sun", "Ver o Bom dia agora", COLOURS["clipboard"], "briefing"),
                           ("music", "Conectar Spotify", ("#1ed760", "#128c3e"), "connect_spotify"),
                           ("key", "Trocar chave da IA", COLOURS["brain"], "change_groq_key")))

        system = self._card("Sistema", "settings", COLOURS["settings"])
        self._rows(system, (("refresh", "Procurar atualização", COLOURS["tasks"], "check_update"),
                            ("list", "Sistema de O.S.", COLOURS["clipboard"], "connect_orders"),
                            ("settings", "Todas as configurações", COLOURS["settings"], "open_settings"),
                            ("folder", "Pasta de dados", COLOURS["clipboard"], "open_data_dir"),
                            ("power", "Reiniciar o Jarvis", ("#ff7b7b", "#d92d4a"), "restart_jarvis")))

        self.body.addLayout(self._ways())
        columns = QHBoxLayout()
        columns.setSpacing(GAP)
        about = AboutCard(panel)
        for cards in ((profile, links), (look, voice), (system, about)):
            column = QVBoxLayout()
            column.setSpacing(GAP)
            column.addWidget(cards[0])
            column.addWidget(cards[1], 1)
            columns.addLayout(column, 1)
        self.body.addLayout(columns, 1)
        self.cards += [profile, look, system, links, voice, about]

    def _ways(self) -> QHBoxLayout:
        """How the island dresses, how Jarvis speaks and what he does on his own."""
        clothes = self._card("Tema da ilha", "spark", COLOURS["music"])
        self.themes = ThemePicker(self.panel.accent)
        self.themes.chosen.connect(lambda key: self._island({"dxs_island_theme": key}, f"Ilha no tema {THEMES[key].lower()}"))
        clothes.layout().addWidget(self.themes)
        clothes.layout().addSpacing(10)
        clothes.layout().addWidget(muted_label("Em volta da ilha"))
        self.switches: Dict[str, Toggle] = {}
        self._switch_rows(clothes, (
            ("dxs_bar", "Barra no topo", "Barra ligada", "Só a ilha no topo"),
            ("dxs_dock", "Dock embaixo", "Dock ligado", "Sem dock"),
            ("dxs_hide_taskbar", "Esconder a barra do Windows", "Encosta o mouse embaixo pra ver", "A barra do Windows voltou"),
            ("dxs_game_mode", "Voz leve no jogo", "Vale quando o Jarvis reiniciar", "Vale quando o Jarvis reiniciar")))
        clothes.layout().addStretch(1)

        manner = self._card("Jeito de falar", "chat", COLOURS["chat"])
        self.manner_buttons: Dict[str, QPushButton] = {}
        row = QHBoxLayout()
        row.setSpacing(8)
        for key, name in PERSONALITIES.items():
            button = _button(name, chip=True, checkable=True)
            button.clicked.connect(lambda _c=False, k=key: self._manner(k))
            self.manner_buttons[key] = button
            row.addWidget(button)
        row.addStretch(1)
        manner.layout().addLayout(row)
        self.manner_text = muted_label()
        manner.layout().addWidget(self.manner_text)
        manner.layout().addSpacing(6)
        self.dictation = Toggle(self.panel.accent.name())
        self.dictation.toggled.connect(self._dictation)
        manner.layout().addLayout(_hbox(QLabel("Ditado em qualquer lugar"), self.dictation, stretch_at=1))
        self.dictation_text = muted_label()
        manner.layout().addWidget(self.dictation_text)
        manner.layout().addSpacing(6)
        for icon, text, tones, tool in (("play", "Ver todas as animações", ("#ff3d9a", "#7a5cff"), "tour"),
                                        ("heart", "Guarda-roupa do Pingo", COLOURS["memory"], "wardrobe"),
                                        ("check", "Minhas conquistas", ("#ffd166", "#ffb224"), "trophies"),
                                        ("spark", "Retrospectiva do mês", COLOURS["music"], "recap"),
                                        ("pc", "Teste de FPS", ("#7a5cff", "#4aa8ff"), "fps_test"),
                                        ("music", "Letra grande", COLOURS["music"], "big_lyrics"),
                                        ("broom", "Faxina no PC", COLOURS["reminders"], "broom"),
                                        ("chat", "Ligar o celular", ("#38bdf8", "#1583e0"), "phone"),
                                        ("heart", "Alertas da live", ("#ff5c6e", "#d91c3c"), "alerts")):
            row = ActionRow(icon, text, *tones)
            row.clicked.connect(lambda t=tool: self.panel.hooks.call("island_tool", t))
            manner.layout().addWidget(row)
        manner.layout().addStretch(1)

        alone = self._card("Por conta própria", "bell", COLOURS["reminders"])
        self._switch_rows(alone, (
                ("dxs_notices", "Avisar calor, chuva e downloads", "Te aviso quando precisar", "Sem avisos meus"),
                ("dxs_copy_help", "Ajudar com o que eu copio", "Copiou um texto, eu apareço", "Não apareço mais quando você copia"),
                ("dxs_video", "Acompanhar o vídeo", "A ilha segue o vídeo do navegador", "Não sigo mais o vídeo"),
                ("dxs_video_pauses_music", "Vídeo pausa a música", "O Spotify espera o vídeo acabar", "Vídeo e música juntos"),
                ("dxs_duck", "Abaixar o som quando eu falo", "Abaixo o som pra você me ouvir", "Não mexo mais no som"),
                ("dxs_score", "Gols do meu time", "Te aviso de cada gol", "Sem avisos de gol"),
                ("dxs_fps", "FPS no jogo", "Precisa do RivaTuner aberto", "Sem FPS na ilha"),
                ("dxs_video_fullscreen", "Ficar no vídeo em tela cheia", "Fico por cima do vídeo, bem de leve", "Sumo em qualquer tela cheia"),
                ("dxs_pet", "Pingo na ilha", "O Pingo tá na ilha", "O Pingo foi descansar"),
                ("dxs_volume", "Volume na ilha", "Mexe no volume pra ver", "Volume só no Windows"),
                ("dxs_sounds", "Sons DXS", "Sons ligados", "Fiquei em silêncio"),
                ("dxs_shows", "Animações na tela toda", "Fala modo jogo pra ver", "Sem animação na tela"),
                ("dxs_beat", "Ilha na batida da música", "A ilha segue o som do Spotify", "Ilha sem batida"),
                ("dxs_opening", "Abertura DXS", "Toca na primeira vez que eu ligar no dia", "Sem abertura"),
                ("dxs_lyrics", "Letra da música na ilha", "Letra ligada, precisa do Spotify conectado", "Letra desligada")))
        self.leave = QLineEdit()
        self.leave.setPlaceholderText("17:15")
        self.leave.setFixedWidth(82)
        self.leave.setAccessibleName("Hora de sair")
        self.leave.editingFinished.connect(self._save_leave)
        alone.layout().addLayout(_hbox(QLabel("Hora que eu saio"), self.leave, stretch_at=1))
        alone.layout().addStretch(1)

        line = QHBoxLayout()
        line.setSpacing(GAP)
        self.cards = [clothes, manner, alone]
        for card in self.cards:
            line.addWidget(card, 1)
        return line

    def reveal_widgets(self):
        return list(self.cards)

    def _switch_rows(self, card: Card, rows) -> None:
        """One switch per (config key, text, what to say when on, when off)."""
        for key, text, on, off in rows:
            switch = Toggle(self.panel.accent.name())
            switch.toggled.connect(lambda state, k=key, a=on, b=off: self._island({k: bool(state)}, a if state else b))
            self.switches[key] = switch
            card.layout().addLayout(_hbox(QLabel(text), switch, stretch_at=1))

    def _card(self, title: str, icon: str, colours: Tuple[str, str]) -> Card:
        card = Card(self.panel.accent.name())
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(7)
        lay.addLayout(_hbox(Tile(icon, colours, 34), card_title(title), spacing=12, stretch_at=2))
        lay.addSpacing(4)
        return card

    def _rows(self, card: Card, rows) -> None:
        for icon, text, colours, hook in rows:
            row = ActionRow(icon, text, *colours)
            row.clicked.connect(lambda h=hook: self.panel.hooks.call(h))
            card.layout().addWidget(row)

    def on_show(self) -> None:
        cfg = self.panel.settings()
        self.name.setText(getattr(cfg, "dxs_user_name", "") if cfg is not None else "")
        self.fullscreen.blockSignals(True)
        self.fullscreen.setChecked(bool(getattr(cfg, "notch_hide_in_fullscreen", True)) if cfg is not None else True)
        self.fullscreen.blockSignals(False)
        self.swatches.current = self.panel.accent.name().lower()
        self.swatches.update()
        self.city.setText(getattr(cfg, "dxs_city", "") or "")
        self.team.setText(getattr(cfg, "dxs_team", "") or "")
        self.themes.current = getattr(cfg, "dxs_island_theme", "auto")
        self._show_manner(getattr(cfg, "dxs_personality", "mordomo"))
        for key, switch in self.switches.items():
            self._set(switch, bool(getattr(cfg, key, True)))
        self.leave.setText(getattr(cfg, "dxs_leave_time", "") or "")
        self._set(self.dictation, bool(getattr(cfg, "dictation_enabled", True)))
        combo = str(getattr(cfg, "dictation_hotkey", "") or "ctrl+cmd").replace("cmd", "Win").replace("ctrl", "Ctrl").replace("alt", "Alt").replace("shift", "Shift")
        self.dictation_text.setText(f"Segura {combo.replace('+', ' + ')}, fala e solta. O texto sai onde estiver o cursor.")
        model = Path(getattr(cfg, "tts_piper_model_path", None) or "").stem
        self._check(self.voice_buttons, model if model in self.voice_buttons else VOICES[0][1])
        pace = float(getattr(cfg, "tts_piper_length_scale", 0.9) or 0.9)
        self._check(self.pace_buttons, min(self.pace_buttons, key=lambda value: abs(value - pace)))

    @staticmethod
    def _set(switch: Toggle, on: bool) -> None:
        switch.blockSignals(True)
        switch.setChecked(on)
        switch.blockSignals(False)

    def _island(self, values: dict, message: str) -> None:
        self._save(values, message)
        self.panel.invalidate_settings()
        self.panel.hooks.call("island_changed")

    def _show_manner(self, key: str) -> None:
        self._check(self.manner_buttons, key)
        self.manner_text.setText({"mordomo": "Educado, com um humor seco.", "zoeiro": "Fala como um amigo e solta umas piadas.",
                                  "serio": "Direto ao ponto, sem gracinha."}.get(key, ""))

    def _manner(self, key: str) -> None:
        self._show_manner(key)
        self._save({"dxs_personality": key}, f"Jarvis no modo {PERSONALITIES[key].lower()}")
        self.panel.invalidate_settings()

    def _dictation(self, on: bool) -> None:
        self._save({"dictation_enabled": bool(on)}, "Ligando o ditado…" if on else "Desligando o ditado…")
        self.panel.invalidate_settings()
        self.panel.hooks.call("restart_jarvis")

    def _save_leave(self) -> None:
        text, cfg = self.leave.text().strip(), self.panel.settings()
        if text == (getattr(cfg, "dxs_leave_time", "") or ""):
            return
        if text and parse_leave_time(text) is None:
            self.panel.toast("Escreve assim: 17:15", AMBER)
            return
        self._island({"dxs_leave_time": text}, f"Aviso de chuva antes das {text}" if text else "Sem aviso de chuva na saída")

    @staticmethod
    def _check(buttons: dict, chosen) -> None:
        for value, btn in buttons.items():
            btn.setChecked(value == chosen)

    def _voice_chosen(self, group: dict, value) -> None:
        """Save the voice and the pace, and let Jarvis say a line with them."""
        from jarvis.output.tts import PIPER_DEFAULT_VOICE, piper_voice_path

        self._check(group, value)
        voice = next(v for v, btn in self.voice_buttons.items() if btn.isChecked())
        pace = next(v for v, btn in self.pace_buttons.items() if btn.isChecked())
        model = None if voice == PIPER_DEFAULT_VOICE else piper_voice_path(voice)
        if not _write_config({"tts_piper_model_path": model, "tts_piper_length_scale": pace}):
            return
        self.panel.invalidate_settings()
        if self.panel.hooks.call("change_voice", model, pace, VOICE_SAMPLE):
            new = model is not None and not Path(model).exists()
            self.panel.toast("Baixando essa voz, ela já fala com você" if new else "Escuta só como ficou")
        else:
            self.panel.toast("Salvo. Vale quando o Jarvis ligar", AMBER)

    def _save_text(self, key: str, field: QLineEdit, message: str) -> None:
        text = field.text().strip()
        cfg = self.panel.settings()
        if cfg is not None and text == (getattr(cfg, key, "") or ""):
            return
        self._save({key: text}, message.format(text) if text else "Removido")
        self.panel.invalidate_settings()
        if key == "dxs_city":
            self.panel.hooks.call("weather_changed")

    def _save(self, values: dict, message: str) -> None:
        if _write_config(values):
            self.panel.toast(message)

    def _save_name(self) -> None:
        name = self.name.text().strip()[:40]
        cfg = self.panel.settings()
        if cfg is not None and name == (getattr(cfg, "dxs_user_name", "") or ""):
            return
        self._save({"dxs_user_name": name}, f"Prazer, {default_user_name(name)}!" if name else "Nome removido")
        self.panel.invalidate_settings()

    def _accent(self, colour: str) -> None:
        if _write_config({"notch_accent_colour": colour}):
            self.panel.set_accent(colour)
            self.panel.hooks.call("accent_changed", colour)
            self.panel.toast("Cor nova aplicada")


PAGE_CLASSES = (HomePage, ChatPage, MemoryPage, TasksPage, RemindersPage, MusicPage,
                ClipboardPage, PcPage, BrainPage, SettingsPage)


# ── the window ──────────────────────────────────────────────────────────
class HourLight(NamedTuple):
    colour: QColor
    where: float           # across the panel, 0 to 1
    height: float          # 0 at the top
    strength: float
    night: bool


def hour_light(now: datetime) -> HourLight:
    """The light outside at this hour: dawn on one side, noon above, sunset on the other, stars at night."""
    hour = now.hour + now.minute / 60
    marks = ((0, "#3a45b8", 0.7), (5, "#5a4fb8", 0.7), (6.5, "#ff9a6b", 0.9), (9, "#7cc4ff", 0.55), (13, "#bfe3ff", 0.45), (16.5, "#ffc46b", 0.6), (18.3, "#ff6a4d", 0.95),
             (19.6, "#a044c0", 0.8), (21.5, "#3a45b8", 0.7), (24, "#3a45b8", 0.7))
    after = next(i for i, mark in enumerate(marks) if mark[0] >= hour)
    first, second = marks[max(0, after - 1)], marks[after]
    k = (hour - first[0]) / (second[0] - first[0]) if second[0] > first[0] else 0.0
    day = (hour - 5.5) / 13.5
    where, height = (min(1.0, max(0.0, day)), 1 - 1.05 * math.sin(math.pi * day)) if 0 <= day <= 1 else (0.82, 0.05)
    return HourLight(art.blend(QColor(first[1]), QColor(second[1]), k), where, height, first[2] + (second[2] - first[2]) * k, hour >= 19.8 or hour < 5.2)


class DxsPanel(QWidget):
    """The DXS panel window. Open with ``toggle()`` or ``open_panel(page)``."""

    visibility_changed = pyqtSignal(bool)

    SEED = (240.0, 40.0)   # the size of the island it grows from
    CONTENT_AT = 0.94      # how open the glass is when the page starts to arrive

    def __init__(self, hooks: Optional[PanelHooks] = None, accent: str = "#8b5cf6",
                 data_dir: Optional[Path] = None, version: str = "", parent=None):
        super().__init__(parent)
        self.hooks = hooks or PanelHooks()
        self.accent = QColor(accent if QColor(accent).isValid() else "#8b5cf6")
        self.setWindowTitle("DXS Jarvis")
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(PANEL_W + 2 * SHADOW, PANEL_H + 2 * SHADOW)
        self.setStyleSheet(panel_stylesheet(self.accent.name()))

        self._settings_cache = None
        self._data_dir = Path(data_dir) if data_dir is not None else None
        base = self._data_dir
        self.task_store = TaskStore(base / "tarefas.json" if base else tasks_path(self.settings()))
        self.reminder_store = ReminderStore(base / "reminders.json" if base else reminders_path(self.settings()))
        self.clip_store = ClipboardHistory(base / "copiados.json" if base else clipboard_path(self.settings()))
        self.conversation_log = ConversationLog(base / "conversa_painel.json" if base else conversation_path(self.settings()))
        self.conversation: List[Dict[str, str]] = self.conversation_log.recent()
        self.busy = False
        self.pinned = False
        self._jobs: set = set()
        self._closing = False
        self._auto_closed_at = 0.0
        self._modal = 0

        self.version = version
        self.content = QWidget(self)
        self.content.setGeometry(SHADOW, SHADOW, PANEL_W, PANEL_H)
        col = QVBoxLayout(self.content)
        col.setContentsMargins(26, 20, 26, 12)
        col.setSpacing(4)
        self.stack = QStackedWidget()
        col.addWidget(self.stack, 1)
        self.dock = Dock(NAV_ITEMS, self.accent.name())
        self.dock.selected.connect(self.show_page)
        col.addWidget(self.dock)

        self.pages: Dict[str, Page] = {}
        for cls in PAGE_CLASSES:
            page = cls(self)
            self.pages[cls.key] = page
            self.stack.addWidget(page)
        self.current_key = "home"

        self.status = StatusPill(self.content)
        self.pin_button = IconButton("pin", "Fixar aberto", 38, self.accent.name(), parent=self.content)
        self.pin_button.clicked.connect(self._toggle_pin)
        self.close_button = IconButton("close", "Fechar (Esc)", 38, self.accent.name(), parent=self.content)
        self.close_button.clicked.connect(self.close_panel)
        self._place_corner()
        self.toast_widget = Toast(self.content)

        self._opened = 0.0                   # 0: still the island, 1: the whole panel
        self._mood = [QColor(self.accent)] * 3   # the light in the glass, drifting to the page's colours
        self._born = _time.monotonic()
        self._glass: Optional[QPixmap] = None
        self._shadow: Optional[QPixmap] = None
        self._light_timer = QTimer(self)
        self._light_timer.setInterval(125)
        self._light_timer.timeout.connect(self._move_light)
        self._song: Optional[Tuple[QColor, ...]] = None    # colours of what plays
        self._depth = Depth(self, lambda: self.pages[self.current_key].reveal_widgets())

        self._open_anim = QVariantAnimation(self)
        self._open_anim.valueChanged.connect(self._on_open_value)
        self._open_anim.finished.connect(self._on_open_finished)

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(2000)
        self._refresh_timer.timeout.connect(self._periodic)
        self._music_timer = QTimer(self)
        self._music_timer.setInterval(500)
        self._music_timer.timeout.connect(self._update_music)
        self._stats_timer = QTimer(self)
        self._stats_timer.setInterval(2500)
        self._stats_timer.timeout.connect(self._poll_stats)
        self._music_soon = QTimer(self)
        self._music_soon.setSingleShot(True)
        self._music_soon.setInterval(900)
        self._music_soon.timeout.connect(self._update_music)
        self._close_check = QTimer(self)
        self._close_check.setSingleShot(True)
        self._close_check.setInterval(160)
        self._close_check.timeout.connect(self._maybe_auto_close)
        try:
            import psutil
            psutil.cpu_percent(interval=None)  # prime: the next reading is meaningful
        except Exception:
            pass

    def _place_corner(self) -> None:
        """Status, pin and close, on the right of every header."""
        x = PANEL_W - 24
        for widget in (self.close_button, self.pin_button, self.status):
            x -= widget.width()
            widget.move(x, 20 + (38 - widget.height()) // 2)
            widget.raise_()
            x -= 8
        for page in self.pages.values():
            page.corner.setFixedWidth(PANEL_W - 26 - x)

    # ── settings / paths ─────────────────────────────────────────────
    def settings(self):
        if self._settings_cache is None:
            loaded = self.hooks.call("settings")
            if loaded is None and self.hooks.settings is None:
                try:
                    from jarvis.config import load_settings
                    loaded = load_settings()
                except Exception:
                    loaded = None
            self._settings_cache = loaded
        return self._settings_cache

    def invalidate_settings(self) -> None:
        self._settings_cache = None

    def db_path(self) -> str:
        cfg = self.settings()
        return os.path.expanduser(str(getattr(cfg, "db_path", "") or "")) if cfg is not None else ""

    def user_name(self) -> str:
        cfg = self.settings()
        return default_user_name(getattr(cfg, "dxs_user_name", "") if cfg is not None else "")

    # ── background jobs ──────────────────────────────────────────────
    def run_job(self, fn: Callable[[], Any], callback: Callable[[Any], None]) -> None:
        job = _Job(fn)
        job.done.connect(callback)
        job.finished.connect(lambda: self._jobs.discard(job))
        self._jobs.add(job)
        job.start()

    def wait_for_jobs(self, timeout_ms: int = 5000) -> None:
        for job in list(self._jobs):
            job.wait(timeout_ms)
        QApplication.processEvents()

    # ── open / close ─────────────────────────────────────────────────
    def _target_pos(self) -> QPoint:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return QPoint(0, 0)
        geo = screen.availableGeometry()
        full = screen.geometry()
        x = full.x() + (full.width() - self.width()) // 2
        y = full.y() + TOP_GAP - SHADOW
        y = max(geo.y() - SHADOW, min(y, geo.bottom() - self.height() + SHADOW))
        return QPoint(max(geo.x() - SHADOW, x), y)

    def toggle(self, page: Optional[str] = None) -> None:
        if self.isVisible() and not self._closing:
            if page and page != self.current_key:
                self.show_page(page)
            else:
                self.close_panel()
            return
        if _time.monotonic() - self._auto_closed_at < 0.35:
            return  # the click that closed it by focus loss
        self.open_panel(page)

    def open_panel(self, page: Optional[str] = None) -> None:
        self.invalidate_settings()
        reopening = self._closing
        self._closing = False
        if not self.isVisible() or reopening:
            self.move(self._target_pos())
            self._animate(1.0, 520, QEasingCurve.Type.OutQuint)
            self.content.setVisible(self._opened >= self.CONTENT_AT)
            self.show()
            self._light_timer.start()
            self._depth.start()
            sounds.play("abre")
            self.visibility_changed.emit(True)
        self.raise_()
        self.activateWindow()
        self.update_badges()
        self._refresh_status()
        self._refresh_timer.start()
        self._music_timer.start()
        self.show_page(page or self.current_key, force=True)

    def close_panel(self) -> None:
        if not self.isVisible() or self._closing:
            return
        self._closing = True
        self._depth.stop()
        sounds.play("fecha")
        self.content.hide()
        self._animate(0.0, 260, QEasingCurve.Type.InOutCubic)

    def _animate(self, end: float, duration: int, curve: QEasingCurve.Type) -> None:
        self._open_anim.stop()
        self._open_anim.setEasingCurve(curve)
        self._open_anim.setDuration(duration)
        self._open_anim.setStartValue(self._opened)
        self._open_anim.setEndValue(end)
        self._open_anim.start()

    def _on_open_value(self, value) -> None:
        self._opened = float(value)
        if self._opened >= self.CONTENT_AT and not self._closing and self.content.isHidden():
            self.content.show()
            self._reveal(self.pages[self.current_key], 0.0)
        self.update()

    def _on_open_finished(self) -> None:
        if self._closing:
            self._closing = False
            self.hide()
            for timer in (self._refresh_timer, self._music_timer, self._stats_timer, self._light_timer):
                timer.stop()
            page = self.pages.get(self.current_key)
            if page is not None:
                page.on_hide()
            self.visibility_changed.emit(False)

    def _toggle_pin(self) -> None:
        self.pinned = not self.pinned
        self.pin_button.active = self.pinned
        self.pin_button.update()
        self.toast("Painel fixado: só fecha no X ou Esc" if self.pinned else "Painel fecha ao clicar fora")

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_panel()
            return
        super().keyPressEvent(event)

    def changeEvent(self, event) -> None:
        if event.type() == event.Type.ActivationChange and not self.isActiveWindow():
            self._close_check.start()
        super().changeEvent(event)

    def _maybe_auto_close(self) -> None:
        if (self.pinned or self._modal or not self.isVisible() or self.isActiveWindow()
                or QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None):
            return
        active = QApplication.activeWindow()
        if active is not None and active is not self:
            return  # one of our own windows took focus (dialogs, settings)
        self._auto_closed_at = _time.monotonic()
        self.close_panel()

    def confirm(self, title: str, text: str) -> bool:
        self._modal += 1
        try:
            box = QMessageBox(self)
            box.setWindowTitle(title)
            box.setText(text)
            box.setIcon(QMessageBox.Icon.Question)
            box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            box.setDefaultButton(QMessageBox.StandardButton.No)
            box.button(QMessageBox.StandardButton.Yes).setText("Sim")
            box.button(QMessageBox.StandardButton.No).setText("Não")
            return box.exec() == QMessageBox.StandardButton.Yes
        finally:
            self._modal -= 1
            self.activateWindow()

    # ── pages ────────────────────────────────────────────────────────
    def show_page(self, key: str, force: bool = False) -> None:
        if key not in self.pages:
            return
        previous = self.pages.get(self.current_key)
        if key == self.current_key and not force:
            return
        if previous is not None and previous.key != key:
            previous.on_hide()
        side = PAGE_KEYS.index(key) - PAGE_KEYS.index(self.current_key)
        self.current_key = key
        page = self.pages[key]
        self.dock.set_current(key, animate=self.isVisible())
        self.stack.setCurrentWidget(page)
        page.on_show()
        if not self.content.isHidden():
            self._reveal(page, 46.0 if side > 0 else -46.0 if side < 0 else 0.0)
        if key in ("home", "pc"):
            self._poll_stats()
            self._stats_timer.start()
        else:
            self._stats_timer.stop()
        if key in ("home", "music"):
            self._update_music()

    def _reveal(self, page: Page, dx: float) -> None:
        """The tiles of a page come in one after another, from the side of its icon in the dock."""
        for i, widget in enumerate(page.reveal_widgets()):
            arrive(widget, delay_ms=45 * i, dx=dx, dy=0.0 if dx else 26.0)
        if page.focus_first is not None:
            page.focus_first.setFocus()

    def _periodic(self) -> None:
        self._refresh_status()
        self.update_badges()
        page = self.pages.get(self.current_key)
        if page is not None:
            page.refresh()

    def _refresh_status(self) -> None:
        state = self.hooks.call("state")
        if state and self.status.set_status(*state):
            self._place_corner()

    def update_badges(self) -> None:
        self.dock.set_badge("tasks", len(self.task_store.pending()))
        self.dock.set_badge("reminders", len(self.reminder_store.pending()))

    def refresh_music_soon(self) -> None:
        self._music_soon.start()

    def _update_music(self) -> None:
        if not self.isVisible():
            return
        snapshot = self.hooks.call("music")
        info, pixmap, colour = snapshot if snapshot else (None, None, self.accent)
        playing = info is not None and getattr(info, "playing", False)
        self._song = tuple(art.companions(colour)) if playing else None
        self._light_timer.setInterval(66 if playing else 125)
        if self.current_key not in ("home", "music"):
            return
        page = self.pages[self.current_key]
        page.update_music(info, pixmap, colour)

    def _poll_stats(self) -> None:
        if getattr(self, "_stats_running", False):
            return
        self._stats_running = True
        with_gpu = self.current_key == "pc"

        def fetch():
            from jarvis.utils.dxs_stores import pc_stats
            return pc_stats(with_gpu=with_gpu)

        def done(stats) -> None:
            self._stats_running = False
            if isinstance(stats, Exception) or not isinstance(stats, dict):
                return
            if self.current_key == "pc":
                self.pages["pc"].set_stats(stats)
            elif self.current_key == "home":
                self.pages["home"].pc.set_stats(stats)

        self.run_job(fetch, done)

    # ── conversation ─────────────────────────────────────────────────
    def submit(self, text: str, quiet: bool = False) -> None:
        text = (text or "").strip()
        if not text:
            return
        if self.busy:
            self.toast("O Jarvis ainda está respondendo, um segundinho…", AMBER)
            return
        self._add_message("user", text)
        self.busy = True
        self._conversation_changed()
        if quiet:
            self.toast("Pedido enviado pro Jarvis")
        if self.hooks.submit is None:
            self.receive_reply("O Jarvis ainda está iniciando. Tente de novo em instantes.")
            return
        self.hooks.call("submit", text)

    def listen(self) -> None:
        self.hooks.call("listen")
        self.toast("Pode falar, estou ouvindo")

    def receive_reply(self, text: str) -> None:
        """The answer to what was typed in the panel."""
        self.busy = False
        if text:
            self._add_message("jarvis", str(text))
        self._conversation_changed()

    def cancel_busy(self, reason: str = "") -> None:
        self.busy = False
        if reason:
            self._add_message("jarvis", reason)
        self._conversation_changed()

    def log_exchange(self, heard: str, reply: str) -> None:
        """An exchange that happened by voice or in the island."""
        if heard:
            self._add_message("user", heard)
        if reply:
            self._add_message("jarvis", reply)
        self._conversation_changed()

    def clear_conversation(self) -> None:
        self.conversation = []
        self.conversation_log.clear()
        self._conversation_changed(rebuild=True)
        self.toast("Conversa limpa")

    def _add_message(self, role: str, text: str) -> None:
        self.conversation.append({"role": role, "text": text})
        self.conversation = self.conversation[-80:]
        try:
            self.conversation_log.add(role, text)
        except Exception as exc:
            debug_log(f"panel conversation save failed: {exc}", "desktop")

    def _conversation_changed(self, rebuild: bool = False) -> None:
        home = self.pages["home"]
        home.composer.set_busy(self.busy)
        chat = self.pages["chat"]
        chat.composer.set_busy(self.busy)
        if self.current_key == "home":
            home.reload_messages()
        if self.current_key == "chat":
            chat.rebuild() if rebuild else chat.append_new()

    # ── misc ─────────────────────────────────────────────────────────
    def copy_to_clipboard(self, text: str) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)

    def toast(self, text: str, colour=None) -> None:
        self.toast_widget.show_text(text, colour or GREEN)

    def set_accent(self, accent: str) -> None:
        if not QColor(accent).isValid():
            return
        self.accent = QColor(accent)
        self.setStyleSheet(panel_stylesheet(self.accent.name()))
        for widget in [self] + self.findChildren(QWidget):
            if widget is self or isinstance(widget, (Page, Bubble)):
                continue
            if isinstance(getattr(widget, "accent", None), QColor):
                widget.accent = QColor(accent)
                widget.update()
        self.update()

    def shutdown(self) -> None:
        for timer in (self._refresh_timer, self._music_timer, self._stats_timer, self._light_timer):
            timer.stop()
        self._depth.stop()
        self.wait_for_jobs(3000)

    # ── the glass ────────────────────────────────────────────────────
    def _move_light(self) -> None:
        first, second = self.dock.colours(self.current_key)
        hour = hour_light(datetime.now())
        goal = (first, second, art.shift_hue(self.accent, -30))
        if self._song is not None:
            goal = tuple(art.blend(page, song, 0.6) for page, song in zip(goal, self._song))
        goal = tuple(art.blend(colour, hour.colour, hour.strength * share) for colour, share in zip(goal, (0.25, 0.5, 0.75)))
        self._mood = [art.blend(have, want, 0.24) for have, want in zip(self._mood, goal)]
        self._glass = None
        self.update()

    def _paint_glass(self) -> QPixmap:
        """The whole background, drawn small and scaled up: it is all soft light."""
        scale = 5
        small = QImage(PANEL_W // scale, PANEL_H // scale, QImage.Format.Format_RGB32)
        r = QRectF(small.rect())
        p = QPainter(small)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, QColor("#120d20"))
        g.setColorAt(1, QColor("#08060f"))
        p.fillRect(r, g)
        t = _time.monotonic() - self._born
        art.aurora(p, r, self._mood, t * 0.7, 0.34)
        art.glow(p, QPointF(r.width() * (0.8 + 0.08 * math.sin(t * 0.3)), 0), r.width() * 0.42, self._mood[0], 0.17)
        hour = hour_light(datetime.now())  # the light of this hour comes in from where the sun is
        art.glow(p, QPointF(r.width() * hour.where, r.height() * hour.height), r.width() * 0.46, hour.colour, 0.3 * hour.strength)
        p.end()
        return QPixmap.fromImage(small.scaled(PANEL_W, PANEL_H, Qt.AspectRatioMode.IgnoreAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))

    def _paint_alive(self, p: QPainter, r: QRectF) -> None:
        """Over the light: stars at night and slow waves along the floor while music plays."""
        t = _time.monotonic() - self._born
        if hour_light(datetime.now()).night:
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(46):
                x, y = (i * 0.618034) % 1, ((i * 0.381966 + 0.13) % 1) ** 1.5 * 0.8
                p.setBrush(alpha("#e6e7ff", 0.3 + 0.25 * math.sin(t * (0.6 + 0.1 * (i % 5)) + i)))
                size = 0.8 + 0.45 * (i % 4)
                p.drawEllipse(QPointF(r.left() + r.width() * x, r.top() + r.height() * y), size, size)
        if self._song is not None:
            for i, colour in enumerate(self._song[:3]):
                points = [QPointF(r.left() + r.width() * j / 10, r.top() + r.height() * (0.87 - 0.045 * i + 0.034 * math.sin(j * 0.95 + t * (1.5 + 0.35 * i) + i * 1.9))) for j in range(11)]
                wave = art.smooth_line(points)
                wave.lineTo(r.bottomRight())
                wave.lineTo(r.bottomLeft())
                p.fillPath(wave, alpha(colour, 0.1))

    def paintEvent(self, event) -> None:
        if self._glass is None:
            self._glass = self._paint_glass()
        body = QRectF(SHADOW, SHADOW, PANEL_W, PANEL_H)
        k = max(0.0, self._opened)
        width = self.SEED[0] + (PANEL_W - self.SEED[0]) * min(1.0, k * 1.25)
        height = self.SEED[1] + (PANEL_H - self.SEED[1]) * k
        shown = QRectF(body.center().x() - width / 2, body.top() - 30 * (1 - k), width, height)
        shape = art.squircle(shown, 20 + 18 * k)
        p = start_painting(self)
        if self._shadow is None:
            whole = art.squircle(body, 38)
            self._shadow = art.soft_shadow((self.width(), self.height()), whole, QColor(0, 0, 0, 190), 18)
        if k > self.CONTENT_AT:  # nothing above the glass: the island lives there
            p.save()
            p.setClipRect(QRectF(0, body.top() - 6, self.width(), self.height()))
            p.setOpacity((k - self.CONTENT_AT) / (1 - self.CONTENT_AT))
            p.drawPixmap(-art.SHADOW_PAD, 8 - art.SHADOW_PAD, self._shadow)
            p.restore()
        p.setOpacity(min(1.0, k * 5))
        p.save()
        p.setClipPath(shape)
        p.drawPixmap(QPointF(body.left(), shown.top()), self._glass)
        if k > self.CONTENT_AT:
            self._paint_alive(p, body)
        p.restore()
        art.glass_edge(p, shape, shown, 1.1)
        p.end()
