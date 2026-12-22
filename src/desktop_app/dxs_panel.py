"""DXS panel: the big window that drops from the island.

Clicking the island opens it under the top of the screen. A navigation rail
on the left switches between pages: Início, Conversa, Memória, Tarefas,
Lembretes, Música, Copiados, Meu PC, Cérebro and Configurações. Everything
the panel does goes through ``PanelHooks`` (set by the tray app), so the
panel itself never talks to the daemon, Spotify or Windows directly.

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
from typing import Any, Callable, Dict, List, Optional

from PyQt6.QtCore import (
    QEasingCurve, QPoint, QPointF, QRect, QRectF, QSize, Qt, QThread, QTimer,
    QVariantAnimation, pyqtSignal,
)
from PyQt6.QtGui import (
    QColor, QFont, QFontMetrics, QGuiApplication, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QRadialGradient,
)
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSlider, QStackedWidget, QVBoxLayout,
    QWidget,
)

from jarvis.debug import debug_log
from jarvis.utils.dxs_stores import (
    ClipboardHistory, ConversationLog, TaskStore, clipboard_path, conversation_path,
    format_bytes, format_uptime, parse_when_text, tasks_path, time_ago,
)
from jarvis.utils.reminders import ReminderStore, reminders_path

from desktop_app.dxs_ui import (
    ACCENT_CHOICES, AMBER, CARD, CARD_HI, GREEN, LINE, MUTED, RED, TEXT, TEXT2,
    Avatar, Card, IconButton, MiniBar, RingGauge, Sidebar, Toggle, TypingDots,
    fade_in, font, muted_label, paint_icon, panel_stylesheet, qcolor, section_label,
)

SHADOW = 22
PANEL_W = 1000
PANEL_H = 640
TOP_GAP = 58  # below the collapsed island

NAV_ITEMS = (
    ("home", "Início", "home"),
    ("chat", "Conversa", "chat"),
    ("memory", "Memória", "memory"),
    ("tasks", "Tarefas", "tasks"),
    ("reminders", "Lembretes", "bell"),
    ("music", "Música", "music"),
    ("clipboard", "Copiados", "copy"),
    ("pc", "Meu PC", "pc"),
)
NAV_BOTTOM = (
    ("brain", "Cérebro", "brain"),
    ("settings", "Configurações", "settings"),
)
PAGE_KEYS = tuple(k for k, _, _ in NAV_ITEMS + NAV_BOTTOM)

SUGGESTIONS = (
    "Que horas são em Tóquio?",
    "Toca minhas músicas curtidas",
    "Me lembra de beber água em 30 min",
    "Adiciona a tarefa revisar o relatório",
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


class IconBadge(QWidget):
    def __init__(self, icon: str, accent: str, size: int = 34, parent=None):
        super().__init__(parent)
        self.icon = icon
        self.accent = QColor(accent)
        self.setFixedSize(size, size)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        grad = QLinearGradient(r.topLeft(), r.bottomRight())
        grad.setColorAt(0, qcolor(self.accent.name(), 90))
        grad.setColorAt(1, qcolor(self.accent.name(), 30))
        p.setPen(QPen(qcolor(self.accent.lighter(140).name(), 80), 1))
        p.setBrush(grad)
        p.drawRoundedRect(r, 10, 10)
        side = r.width() * 0.52
        paint_icon(p, self.icon, QRectF(r.center().x() - side / 2, r.center().y() - side / 2, side, side),
                   self.accent.lighter(175))
        p.end()


def page_header(title: str, subtitle: str, *right: QWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    col = QVBoxLayout()
    col.setSpacing(2)
    t = QLabel(title)
    t.setObjectName("pageTitle")
    s = QLabel(subtitle)
    s.setObjectName("pageSubtitle")
    s.setWordWrap(True)
    col.addWidget(t)
    col.addWidget(s)
    row.addLayout(col, 1)
    for w in right:
        row.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
    return row


def make_bubble(role: str, text: str, accent: QColor, max_width: int, small: bool = False) -> QWidget:
    row = QWidget()
    h = QHBoxLayout(row)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(8)
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    size = 11 if small else 13
    pad = "6px 10px" if small else "9px 14px"
    fm = QFontMetrics(font(size * 0.75 + 0.5))
    longest = max((fm.horizontalAdvance(line) for line in text.splitlines() or [text]), default=40)
    label.setFixedWidth(int(min(max_width, longest + (24 if small else 34))))
    if role == "user":
        top, bottom = accent.lighter(125).name(), accent.darker(110).name()
        label.setStyleSheet(
            f"QLabel {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {top}, stop:1 {bottom});"
            f" color: white; border-radius: 14px; border-bottom-right-radius: 4px;"
            f" padding: {pad}; font-size: {size}px; }}")
        h.addStretch(1)
        h.addWidget(label)
    else:
        label.setStyleSheet(
            f"QLabel {{ background: {CARD_HI}; color: {TEXT}; border: 1px solid {LINE};"
            f" border-radius: 14px; border-bottom-left-radius: 4px; padding: {pad}; font-size: {size}px; }}")
        if not small:
            orb = Avatar(accent.name(), 26)
            h.addWidget(orb, 0, Qt.AlignmentFlag.AlignBottom)
        h.addWidget(label)
        h.addStretch(1)
    row.setProperty("role", role)
    return row


# ── shared widgets ──────────────────────────────────────────────────────
class ComposerBar(Card):
    submitted = pyqtSignal(str)
    listen = pyqtSignal()

    def __init__(self, accent: str, placeholder: str = "Escreva ou fale com o Jarvis…", parent=None):
        super().__init__(accent, glow=True, parent=parent)
        self.setFixedHeight(56)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 9, 8)
        row.setSpacing(8)
        self.orb = Avatar(accent, 30)
        self.input = QLineEdit()
        self.input.setProperty("flat", True)
        self.input.setPlaceholderText(placeholder)
        self.input.returnPressed.connect(self._send)
        self.mic = IconButton("mic", "Falar agora", 38, accent)
        self.mic.clicked.connect(self.listen.emit)
        self.send = IconButton("send", "Enviar", 38, accent, filled=True)
        self.send.clicked.connect(self._send)
        row.addWidget(self.orb)
        row.addWidget(self.input, 1)
        row.addWidget(self.mic)
        row.addWidget(self.send)

    def _send(self) -> None:
        text = self.input.text().strip()
        if text:
            self.input.clear()
            self.submitted.emit(text)

    def set_busy(self, busy: bool) -> None:
        self.orb.busy = busy


class CoverArt(QWidget):
    """Album cover with a glow in its own colour; a spinning record without one."""

    def __init__(self, size: int, accent: str, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.accent = QColor(accent)
        self.pixmap: Optional[QPixmap] = None
        self.colour = QColor(accent)
        self.playing = False
        self._angle = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._spin)

    def set_cover(self, pixmap: Optional[QPixmap], colour: QColor, playing: bool) -> None:
        self.pixmap = pixmap
        self.colour = QColor(colour) if colour is not None else QColor(self.accent)
        self.playing = playing
        if playing and pixmap is None and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def showEvent(self, event) -> None:
        if self.playing and self.pixmap is None:
            self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _spin(self) -> None:
        self._angle = (self._angle + 2.2) % 360
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect())
        inner = r.adjusted(6, 6, -6, -6)
        glow = QRadialGradient(r.center(), r.width() * 0.62)
        glow.setColorAt(0.55, qcolor(self.colour.name(), 120 if self.playing else 60))
        glow.setColorAt(1, qcolor(self.colour.name(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(r.center(), r.width() / 2, r.height() / 2)
        radius = inner.width() * 0.16
        path = QPainterPath()
        path.addRoundedRect(inner, radius, radius)
        if self.pixmap is not None and not self.pixmap.isNull():
            p.setClipPath(path)
            p.drawPixmap(inner.toRect(), self.pixmap)
            p.setClipping(False)
            p.setPen(QPen(qcolor("white", 40), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        else:
            p.fillPath(path, QColor(CARD_HI))
            c = inner.center()
            rad = inner.width() * 0.4
            p.save()
            p.translate(c)
            p.rotate(self._angle)
            disc = QRadialGradient(QPointF(0, 0), rad)
            disc.setColorAt(0, QColor("#1a1a1f"))
            disc.setColorAt(0.9, QColor("#0d0d10"))
            disc.setColorAt(1, QColor("#2a2a33"))
            p.setBrush(disc)
            p.drawEllipse(QPointF(0, 0), rad, rad)
            p.setPen(QPen(qcolor("white", 18), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            for k in (0.55, 0.7, 0.85):
                p.drawEllipse(QPointF(0, 0), rad * k, rad * k)
            p.setPen(QPen(qcolor("white", 60), 1.4))
            p.drawArc(QRectF(-rad * 0.78, -rad * 0.78, rad * 1.56, rad * 1.56), 30 * 16, 40 * 16)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self.accent)
            p.drawEllipse(QPointF(0, 0), rad * 0.3, rad * 0.3)
            p.setBrush(QColor("#0d0d10"))
            p.drawEllipse(QPointF(0, 0), rad * 0.06, rad * 0.06)
            p.restore()
        p.end()


class MusicCard(Card):
    def __init__(self, panel: "DxsPanel", big: bool = False, parent=None):
        super().__init__(panel.accent.name(), parent=parent)
        self.panel = panel
        self.big = big
        self._volume_known = False
        cover = 230 if big else 76
        self.cover = CoverArt(cover, panel.accent.name())
        self.title = QLabel("Nada tocando")
        self.title.setStyleSheet(f"font-size: {20 if big else 14}px; font-weight: 700;")
        self.artist = QLabel("Peça uma música pro Jarvis")
        self.artist.setStyleSheet(f"color: {TEXT2}; font-size: {13 if big else 11}px;")
        self.progress = MiniBar(panel.accent.name())
        self.elapsed = muted_label("0:00", wrap=False)
        self.total = muted_label("0:00", wrap=False)
        btn = 46 if big else 34
        self.prev = IconButton("previous", "Anterior", btn, panel.accent.name())
        self.play = IconButton("play", "Tocar / pausar", btn + (12 if big else 6), panel.accent.name(), filled=True)
        self.next = IconButton("next", "Próxima", btn, panel.accent.name())
        self.prev.clicked.connect(lambda: self._media("previous"))
        self.play.clicked.connect(lambda: self._media("play_pause"))
        self.next.clicked.connect(lambda: self._media("next"))
        self.vol_icon = IconButton("volume", "Volume do Spotify", 30, panel.accent.name())
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setFixedWidth(150 if big else 96)
        self.volume.setToolTip("Volume do Spotify")
        self.volume.sliderReleased.connect(self._volume_released)
        self.vol_icon.clicked.connect(self.load_volume)

        layout = QVBoxLayout(self)
        if big:
            layout.setContentsMargins(26, 24, 26, 22)
            layout.setSpacing(10)
            layout.addWidget(self.cover, 0, Qt.AlignmentFlag.AlignHCenter)
            layout.addSpacing(6)
            for w in (self.title, self.artist):
                w.setAlignment(Qt.AlignmentFlag.AlignHCenter)
                layout.addWidget(w)
            layout.addSpacing(4)
            layout.addWidget(self.progress)
            layout.addLayout(_hbox(self.elapsed, self.total, stretch_at=1))
            layout.addLayout(_hbox(self.prev, self.play, self.next, spacing=18, stretch_at=0))
            layout.itemAt(layout.count() - 1).layout().addStretch(1)
            layout.addLayout(_hbox(self.vol_icon, self.volume, spacing=8, stretch_at=0))
            layout.itemAt(layout.count() - 1).layout().addStretch(1)
        else:
            layout.setContentsMargins(16, 14, 16, 14)
            layout.setSpacing(8)
            layout.addWidget(section_label("Tocando agora"))
            text = QVBoxLayout()
            text.setSpacing(2)
            text.addStretch(1)
            text.addWidget(self.title)
            text.addWidget(self.artist)
            text.addStretch(1)
            layout.addLayout(_hbox(self.cover, text, spacing=12))
            layout.addWidget(self.progress)
            layout.addLayout(_hbox(self.elapsed, self.total, stretch_at=1))
            controls = _hbox(self.prev, self.play, self.next, spacing=8)
            controls.addStretch(1)
            controls.addWidget(self.vol_icon)
            controls.addWidget(self.volume)
            layout.addLayout(controls)

    def _media(self, action: str) -> None:
        self.panel.hooks.call("media", action)
        self.panel.refresh_music_soon()

    def load_volume(self) -> None:
        def got(level) -> None:
            if isinstance(level, int):
                self._volume_known = True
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
        playing = bool(info is not None and getattr(info, "playing", False))
        self.cover.set_cover(pixmap, colour if info is not None else self.panel.accent, playing)
        self.tint = QColor(colour) if info is not None and colour is not None else None
        limit = 34 if self.big else 26
        if info is None:
            self.title.setText("Nada tocando")
            self.artist.setText("Peça uma música pro Jarvis ou abra o Spotify")
            self.progress.set_value(0)
            self.elapsed.setText("0:00")
            self.total.setText("0:00")
        else:
            from desktop_app.notch import elide, format_ms

            self.title.setText(elide(info.title or "Spotify", limit))
            self.artist.setText(elide(info.artist or "", limit + 6))
            pos = info.position_ms(_time.monotonic())
            duration = info.duration_ms or 0
            self.progress.set_value(100.0 * pos / duration if duration else 0)
            self.elapsed.setText(format_ms(pos))
            self.total.setText(format_ms(duration) if duration else "--:--")
        self.play.set_icon("pause" if playing else "play")
        self.update()


class StatCard(Card):
    def __init__(self, panel: "DxsPanel", icon: str, title: str, target: str, parent=None):
        super().__init__(panel.accent.name(), clickable=True, parent=parent)
        self.clicked.connect(lambda: panel.show_page(target))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(6)
        self.badge = IconBadge(icon, panel.accent.name())
        head = QLabel(title)
        head.setStyleSheet(f"color: {TEXT2}; font-size: 12px; font-weight: 600;")
        arrow = QLabel("›")
        arrow.setStyleSheet(f"color: {MUTED}; font-size: 20px;")
        layout.addLayout(_hbox(self.badge, head, arrow, stretch_at=2))
        self.number = QLabel("0")
        self.number.setStyleSheet("font-size: 26px; font-weight: 700;")
        self.detail = muted_label("", wrap=False)
        layout.addWidget(self.number)
        layout.addWidget(self.detail)

    def set_values(self, number: str, detail: str) -> None:
        self.number.setText(number)
        fm = QFontMetrics(self.detail.font())
        self.detail.setText(fm.elidedText(detail, Qt.TextElideMode.ElideRight, max(80, self.width() - 34)))


class PcMiniCard(Card):
    def __init__(self, panel: "DxsPanel", parent=None):
        super().__init__(panel.accent.name(), clickable=True, parent=parent)
        self.clicked.connect(lambda: panel.show_page("pc"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)
        head = QLabel("Meu PC")
        head.setStyleSheet(f"color: {TEXT2}; font-size: 12px; font-weight: 600;")
        arrow = QLabel("›")
        arrow.setStyleSheet(f"color: {MUTED}; font-size: 20px;")
        layout.addLayout(_hbox(IconBadge("pc", panel.accent.name()), head, arrow, stretch_at=2))
        self.bars = {}
        for key, label in (("cpu", "CPU"), ("ram", "RAM")):
            name = muted_label(label, wrap=False)
            name.setFixedWidth(30)
            bar = MiniBar(panel.accent.name())
            value = QLabel("...")
            value.setStyleSheet("font-size: 12px; font-weight: 600;")
            value.setFixedWidth(38)
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row = _hbox(name, bar, value, spacing=8)
            row.setStretch(1, 1)
            layout.addLayout(row)
            self.bars[key] = (bar, value)
        layout.addStretch(1)

    def set_stats(self, stats: dict) -> None:
        for key in ("cpu", "ram"):
            bar, label = self.bars[key]
            value = float(stats.get(key) or 0)
            bar.set_value(value)
            label.setText(f"{value:.0f}%")


class Toast(QWidget):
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
        fm = QFontMetrics(font(10, QFont.Weight.DemiBold))
        w = fm.horizontalAdvance(text) + 56
        parent = self.parentWidget()
        self.setGeometry((parent.width() - w) // 2, parent.height() - 86, w, 44)
        self.show()
        self.raise_()
        self._anim.stop()
        self._anim.start()

    def paintEvent(self, event) -> None:
        t = self._t
        appear = min(1.0, t / 0.08)
        leave = 1.0 - max(0.0, (t - 0.85) / 0.15)
        alpha = max(0.0, min(appear, leave))
        ease = 1 - (1 - appear) ** 3
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(alpha)
        r = QRectF(self.rect()).adjusted(2, 2 + 10 * (1 - ease), -2, -2)
        p.setPen(QPen(qcolor(self.colour.name(), 150), 1))
        p.setBrush(QColor(CARD_HI))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.colour)
        p.drawEllipse(QPointF(r.left() + 20, r.center().y()), 4, 4)
        p.setPen(QColor(TEXT))
        p.setFont(font(10, QFont.Weight.DemiBold))
        p.drawText(r.adjusted(32, 0, -14, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text)
        p.end()


# ── pages ───────────────────────────────────────────────────────────────
class Page(QWidget):
    key = ""

    def __init__(self, panel: "DxsPanel", scroll: bool = False):
        super().__init__()
        self.panel = panel
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        if scroll:
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.Shape.NoFrame)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            inner = QWidget()
            area.setWidget(inner)
            outer.addWidget(area)
            self.body = QVBoxLayout(inner)
            self.body.setContentsMargins(0, 0, 10, 8)
            self.scroll_area = area
        else:
            self.body = QVBoxLayout()
            self.body.setContentsMargins(0, 0, 0, 0)
            outer.addLayout(self.body)
            self.scroll_area = None
        self.body.setSpacing(14)

    @property
    def accent(self) -> QColor:
        return self.panel.accent

    def on_show(self) -> None:
        self.refresh()

    def on_hide(self) -> None:
        pass

    def refresh(self) -> None:
        pass

    def reveal_widgets(self) -> List[QWidget]:
        return []


class HomePage(Page):
    key = "home"

    def __init__(self, panel):
        super().__init__(panel)
        self.greeting = QLabel()
        self.greeting.setStyleSheet("font-size: 26px; font-weight: 800;")
        sub = QLabel("Escreva, fale ou diga “Ei, Jarvis”")
        sub.setObjectName("pageSubtitle")
        left = QVBoxLayout()
        left.setSpacing(2)
        left.addWidget(self.greeting)
        left.addWidget(sub)
        self.clock = QLabel()
        self.clock.setStyleSheet("font-size: 26px; font-weight: 300;")
        self.clock.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.date = muted_label("", wrap=False)
        self.date.setAlignment(Qt.AlignmentFlag.AlignRight)
        right = QVBoxLayout()
        right.setSpacing(0)
        right.addWidget(self.clock)
        right.addWidget(self.date)
        self.morning = _button("☀  Bom dia, Jarvis", accent=True)
        self.morning.setToolTip("Resumo do dia em tela cheia: clima, agenda, notícias, PC e música")
        self.morning.clicked.connect(lambda: panel.hooks.call("briefing"))
        head = QHBoxLayout()
        head.addLayout(left, 1)
        head.addWidget(self.morning, 0, Qt.AlignmentFlag.AlignVCenter)
        head.addSpacing(14)
        head.addLayout(right)
        self.body.addLayout(head)

        self.composer = ComposerBar(panel.accent.name())
        self.composer.submitted.connect(panel.submit)
        self.composer.listen.connect(panel.listen)
        self.body.addWidget(self.composer)

        self.convo = Card(panel.accent.name())
        convo_layout = QVBoxLayout(self.convo)
        convo_layout.setContentsMargins(16, 14, 16, 14)
        convo_layout.setSpacing(8)
        more = _button("Ver conversa ›", chip=True)
        more.clicked.connect(lambda: panel.show_page("chat"))
        convo_layout.addLayout(_hbox(section_label("Conversa"), more, stretch_at=1))
        self.messages = QVBoxLayout()
        self.messages.setSpacing(6)
        convo_layout.addLayout(self.messages)
        convo_layout.addStretch(1)
        self.typing = TypingDots(panel.accent.name())
        self.typing.hide()
        convo_layout.addWidget(self.typing)

        self.music = MusicCard(panel)
        mid = QHBoxLayout()
        mid.setSpacing(14)
        mid.addWidget(self.convo, 11)
        mid.addWidget(self.music, 9)
        self.body.addLayout(mid, 1)

        self.reminders = StatCard(panel, "bell", "Lembretes", "reminders")
        self.tasks = StatCard(panel, "tasks", "Tarefas", "tasks")
        self.pc = PcMiniCard(panel)
        low = QHBoxLayout()
        low.setSpacing(14)
        for card in (self.reminders, self.tasks, self.pc):
            card.setFixedHeight(128)
            low.addWidget(card, 1)
        self.body.addLayout(low)

    def reveal_widgets(self):
        return [self.composer, self.convo, self.music, self.reminders, self.tasks, self.pc]

    def on_show(self) -> None:
        self.refresh()
        self.reload_messages()
        self.music.load_volume()

    def reload_messages(self) -> None:
        _clear_layout(self.messages)
        recent = self.panel.conversation[-3:]
        if not recent:
            empty = muted_label("Nenhuma conversa ainda. Manda um oi pro Jarvis!")
            self.messages.addWidget(empty)
            return
        for msg in recent:
            self.messages.addWidget(make_bubble(msg["role"], msg["text"], self.accent, 330, small=True))
        self.typing.setVisible(self.panel.busy)

    def refresh(self) -> None:
        from desktop_app.notch import format_date_pt, weather_symbol

        now = datetime.now()
        self.greeting.setText(greeting_for(now, self.panel.user_name()))
        self.clock.setText(now.strftime("%H:%M"))
        date = format_date_pt(now)
        weather = self.panel.hooks.call("weather")
        if weather and weather.get("temp") is not None:
            date += f"   {weather_symbol(weather.get('code'), weather.get('is_day', True))} {round(float(weather['temp']))}°"
        self.date.setText(date)
        pending = self.panel.reminder_store.pending()
        if pending:
            nxt = pending[0]
            self.reminders.set_values(str(len(pending)), f"Próximo: {nxt.due_dt:%H:%M}, {nxt.text}")
        else:
            self.reminders.set_values("0", "Nada agendado")
        tasks = self.panel.task_store.pending()
        self.tasks.set_values(str(len(tasks)), tasks[0].text if tasks else "Tudo em dia ✨")
        self.typing.setVisible(self.panel.busy)

    def update_music(self, info, pixmap, colour) -> None:
        self.music.update_music(info, pixmap, colour)


class ChatPage(Page):
    key = "chat"

    def __init__(self, panel):
        super().__init__(panel)
        clear = _button("Limpar")
        clear.clicked.connect(self._clear)
        self.body.addLayout(page_header("Conversa", "Tudo que você digitou ou falou com o Jarvis.", clear))
        self.card = Card(panel.accent.name())
        inner = QVBoxLayout(self.card)
        inner.setContentsMargins(6, 6, 6, 6)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        self.list = QVBoxLayout(holder)
        self.list.setContentsMargins(12, 12, 12, 12)
        self.list.setSpacing(10)
        self.list.addStretch(1)
        self.area.setWidget(holder)
        inner.addWidget(self.area)
        self.body.addWidget(self.card, 1)
        self.typing = TypingDots(panel.accent.name())
        self.typing.hide()
        self.suggestions = QHBoxLayout()
        self.suggestions.setSpacing(8)
        for text in SUGGESTIONS:
            chip = _button(text, chip=True)
            chip.clicked.connect(lambda _c=False, t=text: panel.submit(t))
            self.suggestions.addWidget(chip)
        self.suggestions.addStretch(1)
        self.body.addLayout(self.suggestions)
        self.composer = ComposerBar(panel.accent.name(), "Mande uma mensagem pro Jarvis…")
        self.composer.submitted.connect(panel.submit)
        self.composer.listen.connect(panel.listen)
        self.body.addWidget(self.composer)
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
        return [self.card, self.composer]

    def _clear(self) -> None:
        self.panel.clear_conversation()

    def on_show(self) -> None:
        self.rebuild()
        QTimer.singleShot(0, self.composer.input.setFocus)

    def rebuild(self) -> None:
        self.typing.setParent(None)
        _clear_layout(self.list)
        self.list.addStretch(1)
        for msg in self.panel.conversation:
            self.list.addWidget(make_bubble(msg["role"], msg["text"], self.accent, 470))
        self._shown = len(self.panel.conversation)
        self.list.addWidget(self.typing)
        self.typing.setVisible(self.panel.busy)
        self._set_suggestions_visible(not self.panel.conversation)
        self._jump_timer.start()

    def _set_suggestions_visible(self, visible: bool) -> None:
        for i in range(self.suggestions.count()):
            w = self.suggestions.itemAt(i).widget()
            if w is not None:
                w.setVisible(visible)

    def append_new(self) -> None:
        """Add the messages that arrived since the last build, with a fade."""
        if len(self.panel.conversation) < self._shown:
            return self.rebuild()
        for msg in self.panel.conversation[self._shown:]:
            bubble = make_bubble(msg["role"], msg["text"], self.accent, 470)
            self.list.insertWidget(self.list.count() - 1, bubble)
            fade_in(bubble, duration_ms=260)
        self._shown = len(self.panel.conversation)
        self.typing.setVisible(self.panel.busy)
        self._set_suggestions_visible(not self.panel.conversation)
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


BRANCH_COLOURS = ("#ec4899", "#06b6d4", "#22c55e", "#f59e0b", "#3b82f6", "#f43f5e", "#a3e635")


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
            return 13.0
        return 4.5 + min(7.0, math.log1p(int(node.get("access_count") or 0)) * 1.8) + (2 if info[1] == 1 else 0)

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
            p.setFont(font(10.5))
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
            p.setPen(QPen(grad, 1.3))
            p.drawLine(a, b)
            if lit:
                phase = (t * 0.32 + self._seeds.get(e["target"], 0)) % 1.0
                dot = QPointF(a.x() + (b.x() - a.x()) * phase, a.y() + (b.y() - a.y()) * phase)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(qcolor(colour.lighter(150).name(), int(200 * math.sin(phase * math.pi))))
                p.drawEllipse(dot, 1.8, 1.8)

        for n in self.nodes:
            pos = self._positions.get(n["id"])
            if pos is None:
                continue
            depth = self.layout_info.get(n["id"], (0, 0))[1]
            radius = self._node_radius(n)
            colour = self._colours.get(n["id"], self.accent)
            lit = not searching or self._matches(n)
            focus = n["id"] in (self._hover, self.selected) or (searching and lit)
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
                p.setFont(font(8.8 if depth else 9.5, QFont.Weight.DemiBold if focus or depth == 0 else QFont.Weight.Normal))
                fm = QFontMetrics(p.font())
                name = fm.elidedText(name, Qt.TextElideMode.ElideRight, 140)
                w = fm.horizontalAdvance(name) + 14
                box = QRectF(pos.x() - w / 2, pos.y() + radius + 5, w, 18)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(qcolor(CARD_HI, 210))
                p.drawRoundedRect(box, 9, 9)
                p.setPen(QColor(TEXT) if focus or depth == 0 else QColor(TEXT2))
                p.drawText(box, Qt.AlignmentFlag.AlignCenter, name)
            p.setOpacity(1.0)
        p.end()


class MemoryPage(Page):
    key = "memory"

    def __init__(self, panel):
        super().__init__(panel)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Procurar na memória…")
        self.search.setFixedWidth(220)
        self.search.textChanged.connect(lambda text: self.graph.set_query(text))
        reload_btn = IconButton("refresh", "Recarregar", 38, panel.accent.name())
        reload_btn.clicked.connect(self.load)
        self.body.addLayout(page_header("Memória", "O que o Jarvis aprendeu sobre você, organizado em assuntos.",
                                        self.search, reload_btn))
        self.graph_card = Card(panel.accent.name())
        g = QVBoxLayout(self.graph_card)
        g.setContentsMargins(4, 4, 4, 4)
        self.graph = MemoryGraph(panel.accent.name())
        self.graph.node_clicked.connect(self._show_node)
        g.addWidget(self.graph)

        self.detail = Card(panel.accent.name(), glow=True)
        self.detail.setFixedWidth(250)
        d = QVBoxLayout(self.detail)
        d.setContentsMargins(18, 18, 18, 18)
        d.setSpacing(8)
        d.addWidget(section_label("Detalhes"))
        self.d_name = QLabel("Clique num ponto")
        self.d_name.setWordWrap(True)
        self.d_name.setStyleSheet("font-size: 16px; font-weight: 700;")
        self.d_desc = muted_label("Cada ponto é um assunto que o Jarvis guardou. Os maiores são os mais usados.")
        self.d_meta = muted_label("")
        self.d_data = QLabel("")
        self.d_data.setWordWrap(True)
        self.d_data.setStyleSheet(f"color: {TEXT2}; font-size: 11px;")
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
        row.setSpacing(14)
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
        fade_in(self.detail, duration_ms=220)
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


class TaskRow(QWidget):
    toggled = pyqtSignal(str)
    removed = pyqtSignal(str)

    def __init__(self, task, accent: QColor, parent=None):
        super().__init__(parent)
        self.task = task
        self.accent = QColor(accent)
        self.setFixedHeight(52)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover = 0.0
        self._check = 1.0 if task.done else 0.0
        self.delete = IconButton("trash", "Apagar", 30, accent.name(), parent=self)
        self.delete.clicked.connect(lambda: self.removed.emit(self.task.id))
        self.delete.hide()
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(240)
        self._anim.setEasingCurve(QEasingCurve.Type.OutBack)
        self._anim.valueChanged.connect(self._on_check)
        self._anim.finished.connect(lambda: self.toggled.emit(self.task.id))

    def _on_check(self, value) -> None:
        self._check = float(value)
        self.update()

    def resizeEvent(self, event) -> None:
        self.delete.move(self.width() - 42, (self.height() - 30) // 2)
        super().resizeEvent(event)

    def enterEvent(self, event) -> None:
        self._hover = 1.0
        self.delete.show()
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = 0.0
        self.delete.hide()
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._anim.state() != QVariantAnimation.State.Running:
            self._anim.setStartValue(self._check)
            self._anim.setEndValue(0.0 if self.task.done else 1.0)
            self._anim.start()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 2, -1, -2)
        p.setPen(QPen(qcolor(self.accent.name(), 90) if self._hover else QColor(LINE), 1))
        p.setBrush(QColor(CARD_HI if self._hover else CARD))
        p.drawRoundedRect(r, 13, 13)
        c = QPointF(r.left() + 26, r.center().y())
        k = max(0.0, min(1.2, self._check))
        p.setPen(QPen(self.accent if k > 0.05 else QColor(MUTED), 1.6))
        p.setBrush(qcolor(self.accent.name(), int(255 * min(1.0, k))))
        p.drawEllipse(c, 9, 9)
        if k > 0.05:
            p.save()
            p.setClipRect(QRectF(c.x() - 10, c.y() - 10, 20 * min(1.0, k), 20))
            paint_icon(p, "check", QRectF(c.x() - 7, c.y() - 7, 14, 14), QColor("white"), 2.4)
            p.restore()
        f = font(10.5, QFont.Weight.Medium)
        f.setStrikeOut(self.task.done)
        p.setFont(f)
        p.setPen(QColor(MUTED if self.task.done else TEXT))
        fm = QFontMetrics(f)
        text_rect = QRectF(r.left() + 48, r.top(), r.width() - 48 - 140, r.height())
        p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(self.task.text, Qt.TextElideMode.ElideRight, int(text_rect.width())))
        if not self._hover:
            p.setFont(font(8.5))
            p.setPen(QColor(MUTED))
            stamp = self.task.done_at if self.task.done else self.task.created
            p.drawText(QRectF(r.right() - 130, r.top(), 116, r.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       ("feita " if self.task.done else "") + time_ago(stamp))
        p.end()


class TasksPage(Page):
    key = "tasks"

    def __init__(self, panel):
        super().__init__(panel)
        self.counter = muted_label("", wrap=False)
        self.body.addLayout(page_header("Tarefas", "Sua lista de afazeres. Também dá pra pedir: “Jarvis, adiciona a tarefa…”",
                                        self.counter))
        self.input = QLineEdit()
        self.input.setPlaceholderText("Nova tarefa… (Enter pra adicionar)")
        self.input.returnPressed.connect(self._add)
        add = IconButton("plus", "Adicionar", 40, panel.accent.name(), filled=True)
        add.clicked.connect(self._add)
        self.body.addLayout(_hbox(self.input, add))
        self.filters = {}
        chips = QHBoxLayout()
        chips.setSpacing(8)
        for key, label in (("pending", "Pendentes"), ("done", "Feitas"), ("all", "Todas")):
            chip = _button(label, chip=True, checkable=True)
            chip.clicked.connect(lambda _c=False, k=key: self._set_filter(k))
            chips.addWidget(chip)
            self.filters[key] = chip
        chips.addStretch(1)
        clear = _button("Limpar feitas")
        clear.clicked.connect(self._clear_done)
        chips.addWidget(clear)
        self.body.addLayout(chips)
        self.filter = "pending"
        self.filters["pending"].setChecked(True)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        holder = QWidget()
        self.list = QVBoxLayout(holder)
        self.list.setContentsMargins(0, 0, 8, 0)
        self.list.setSpacing(6)
        self.area.setWidget(holder)
        self.body.addWidget(self.area, 1)
        self._known: set = set()
        self._signature = None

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
        pending = sum(1 for t in tasks if not t.done)
        self.counter.setText(f"{pending} pendente{'s' if pending != 1 else ''}, {len(tasks) - pending} feita{'s' if len(tasks) - pending != 1 else ''}")
        shown = [t for t in tasks if self.filter == "all" or (t.done == (self.filter == "done"))]
        signature = (self.filter, tuple((t.id, t.done) for t in shown))
        if signature == self._signature:
            return
        self._signature = signature
        _clear_layout(self.list)
        if not shown:
            text = {"pending": "Nada pendente. Aproveita! ✨", "done": "Nenhuma tarefa feita ainda.",
                    "all": "Sua lista está vazia. Escreva uma tarefa acima."}[self.filter]
            empty = muted_label(text)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.list.addSpacing(40)
            self.list.addWidget(empty)
        for task in shown:
            row = TaskRow(task, self.accent)
            row.toggled.connect(self._toggle)
            row.removed.connect(self._remove)
            self.list.addWidget(row)
            if task.id not in self._known:
                fade_in(row, duration_ms=260)
        self._known = {t.id for t in tasks}
        self.list.addStretch(1)


class ReminderRow(QWidget):
    removed = pyqtSignal(str)

    def __init__(self, reminder, accent: QColor, parent=None):
        super().__init__(parent)
        self.reminder = reminder
        self.accent = QColor(accent)
        self.setFixedHeight(64)
        self._hover = False
        self.delete = IconButton("trash", "Cancelar lembrete", 30, accent.name(), parent=self)
        self.delete.clicked.connect(lambda: self.removed.emit(self.reminder.id))
        self.delete.hide()

    def resizeEvent(self, event) -> None:
        self.delete.move(self.width() - 42, (self.height() - 30) // 2)
        super().resizeEvent(event)

    def enterEvent(self, event) -> None:
        self._hover = True
        self.delete.show()
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.delete.hide()
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        now = datetime.now()
        due = self.reminder.due_dt
        soon = (due - now).total_seconds() < 3600
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 2, -1, -2)
        p.setPen(QPen(qcolor(self.accent.name(), 90) if self._hover else QColor(LINE), 1))
        p.setBrush(QColor(CARD_HI if self._hover else CARD))
        p.drawRoundedRect(r, 14, 14)
        chip = QRectF(r.left() + 10, r.top() + 8, 70, r.height() - 16)
        colour = QColor(AMBER) if soon else self.accent
        grad = QLinearGradient(chip.topLeft(), chip.bottomRight())
        grad.setColorAt(0, qcolor(colour.name(), 90))
        grad.setColorAt(1, qcolor(colour.name(), 35))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawRoundedRect(chip, 10, 10)
        p.setPen(QColor(TEXT))
        p.setFont(font(12, QFont.Weight.Bold))
        p.drawText(chip.adjusted(0, 3, 0, -14), Qt.AlignmentFlag.AlignCenter, due.strftime("%H:%M"))
        p.setFont(font(7.5, QFont.Weight.DemiBold))
        p.setPen(qcolor("white", 190))
        p.drawText(chip.adjusted(0, 22, 0, -2), Qt.AlignmentFlag.AlignCenter, day_label(due, now).upper())
        p.setFont(font(10.5, QFont.Weight.Medium))
        p.setPen(QColor(TEXT))
        fm = QFontMetrics(p.font())
        text_rect = QRectF(chip.right() + 14, r.top() + 10, r.width() - chip.width() - 150, 22)
        p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   fm.elidedText(self.reminder.text, Qt.TextElideMode.ElideRight, int(text_rect.width())))
        p.setFont(font(8.5))
        p.setPen(QColor(AMBER) if soon else QColor(MUTED))
        p.drawText(QRectF(text_rect.left(), r.top() + 32, 200, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "⏰ " + countdown(due, now))
        p.end()


class RemindersPage(Page):
    key = "reminders"

    def __init__(self, panel):
        super().__init__(panel)
        self.body.addLayout(page_header("Lembretes", "Na hora certa o Jarvis toca um alerta e mostra na ilha."))
        form = Card(panel.accent.name(), glow=True)
        f = QVBoxLayout(form)
        f.setContentsMargins(16, 14, 16, 14)
        f.setSpacing(8)
        self.what = QLineEdit()
        self.what.setPlaceholderText("Lembrar de… (ex.: tomar água)")
        self.when = QLineEdit()
        self.when.setPlaceholderText("Quando? 10 min, 15:30 ou amanhã 9h")
        self.when.setFixedWidth(240)
        self.what.returnPressed.connect(self.when.setFocus)
        self.when.returnPressed.connect(self._add)
        add = IconButton("plus", "Criar lembrete", 40, panel.accent.name(), filled=True)
        add.clicked.connect(self._add)
        f.addLayout(_hbox(self.what, self.when, add))
        self.error = QLabel("")
        self.error.setStyleSheet(f"color: {RED}; font-size: 11px;")
        self.error.hide()
        f.addWidget(self.error)
        self.form = form
        self.body.addWidget(form)
        self.body.addWidget(section_label("Próximos"))
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        holder = QWidget()
        self.list = QVBoxLayout(holder)
        self.list.setContentsMargins(0, 0, 8, 0)
        self.list.setSpacing(6)
        self.area.setWidget(holder)
        self.body.addWidget(self.area, 1)
        self._signature = None

    def reveal_widgets(self):
        return [self.form]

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
        fade_in(self.error, duration_ms=200)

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
            empty = muted_label("Nenhum lembrete. Crie um acima ou peça: “Jarvis, me lembra de… em 20 minutos”.")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.list.addSpacing(30)
            self.list.addWidget(empty)
        for i, reminder in enumerate(pending):
            row = ReminderRow(reminder, self.accent)
            row.removed.connect(self._remove)
            self.list.addWidget(row)
            fade_in(row, delay_ms=40 * min(i, 8), duration_ms=260)
        self.list.addStretch(1)


class MusicPage(Page):
    key = "music"

    def __init__(self, panel):
        super().__init__(panel)
        self.body.addLayout(page_header("Música", "O que está tocando no Spotify, com controles e volume."))
        self.player = MusicCard(panel, big=True)
        side = Card(panel.accent.name())
        s = QVBoxLayout(side)
        s.setContentsMargins(18, 16, 18, 16)
        s.setSpacing(10)
        s.addWidget(section_label("Pedir uma música"))
        self.ask = QLineEdit()
        self.ask.setPlaceholderText("Ex.: Into It, Chase Atlantic")
        self.ask.returnPressed.connect(self._play)
        go = IconButton("play", "Tocar", 40, panel.accent.name(), filled=True)
        go.clicked.connect(self._play)
        s.addLayout(_hbox(self.ask, go))
        s.addWidget(section_label("Atalhos"))
        for icon_text, command in (("❤  Minhas músicas curtidas", "toca minhas músicas curtidas"),
                                   ("📃  Minhas playlists", "quais são minhas playlists"),
                                   ("🎵  O que está tocando?", "que música está tocando")):
            btn = _button(icon_text)
            btn.setStyleSheet("text-align: left; padding-left: 14px;")
            btn.clicked.connect(lambda _c=False, c=command: self._say(c))
            s.addWidget(btn)
        s.addStretch(1)
        s.addWidget(muted_label("Tocar pedidos usa o Spotify Premium conectado. Pausar e pular funcionam sempre."))
        connect = _button("Conectar Spotify")
        connect.clicked.connect(lambda: panel.hooks.call("connect_spotify"))
        s.addWidget(connect)
        self.side = side
        row = QHBoxLayout()
        row.setSpacing(14)
        row.addWidget(self.player, 3)
        row.addWidget(side, 2)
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


class ClipRow(QWidget):
    copy_requested = pyqtSignal(object)
    pin_requested = pyqtSignal(str)
    removed = pyqtSignal(str)

    def __init__(self, clip, accent: QColor, parent=None):
        super().__init__(parent)
        self.clip = clip
        self.accent = QColor(accent)
        self.setFixedHeight(62)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover = False
        self._flash = 0.0
        self.pin = IconButton("pin", "Fixar", 28, accent.name(), parent=self)
        self.pin.active = clip.pinned
        self.pin.clicked.connect(lambda: self.pin_requested.emit(self.clip.id))
        self.delete = IconButton("trash", "Apagar", 28, accent.name(), parent=self)
        self.delete.clicked.connect(lambda: self.removed.emit(self.clip.id))
        self.pin.setVisible(clip.pinned)
        self.delete.hide()
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(1.0)
        self._anim.setEndValue(0.0)
        self._anim.setDuration(900)
        self._anim.valueChanged.connect(self._on_flash)

    def _on_flash(self, value) -> None:
        self._flash = float(value)
        self.update()

    def flash(self) -> None:
        self._anim.stop()
        self._anim.start()

    def resizeEvent(self, event) -> None:
        y = (self.height() - 28) // 2
        self.delete.move(self.width() - 38, y)
        self.pin.move(self.width() - 72, y)
        super().resizeEvent(event)

    def enterEvent(self, event) -> None:
        self._hover = True
        self.delete.show()
        self.pin.show()
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.delete.hide()
        self.pin.setVisible(self.clip.pinned)
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.copy_requested.emit(self)
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 2, -1, -2)
        border = qcolor(self.accent.name(), 90) if self._hover or self.clip.pinned else QColor(LINE)
        p.setPen(QPen(border, 1))
        p.setBrush(QColor(CARD_HI if self._hover else CARD))
        p.drawRoundedRect(r, 13, 13)
        if self._flash > 0:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcolor(self.accent.name(), int(90 * self._flash)))
            p.drawRoundedRect(r, 13, 13)
        text = " ".join(self.clip.text.split())
        p.setFont(font(10))
        p.setPen(QColor(TEXT))
        right_pad = 90 if self._hover else 90
        area = QRectF(r.left() + 16, r.top() + 8, r.width() - 16 - right_pad, 34)
        fm = QFontMetrics(p.font())
        first = fm.elidedText(text, Qt.TextElideMode.ElideRight, int(area.width()))
        p.drawText(QRectF(area.left(), area.top(), area.width(), 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, first)
        p.setFont(font(8.5))
        p.setPen(QColor(MUTED))
        info = "Copiado! ✓" if self._flash > 0.2 else f"{time_ago(self.clip.at)}, {len(self.clip.text)} caracteres"
        if self._flash > 0.2:
            p.setPen(self.accent.lighter(150))
        p.drawText(QRectF(area.left(), area.top() + 22, area.width(), 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, info)
        p.end()


class ClipboardPage(Page):
    key = "clipboard"

    def __init__(self, panel):
        super().__init__(panel)
        self.capture = Toggle(panel.accent.name())
        self.capture.setToolTip("Guardar o que eu copio")
        self.capture.toggled.connect(self._toggle_capture)
        label = muted_label("Guardar", wrap=False)
        self.body.addLayout(page_header("Copiados", "Tudo que você copiou com Ctrl+C. Clique pra copiar de novo.",
                                        label, self.capture))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Procurar no que você copiou…")
        self.search.textChanged.connect(lambda _t: self._rebuild(force=True))
        clear = _button("Limpar")
        clear.clicked.connect(self._clear)
        self.body.addLayout(_hbox(self.search, clear))
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        holder = QWidget()
        self.list = QVBoxLayout(holder)
        self.list.setContentsMargins(0, 0, 8, 0)
        self.list.setSpacing(6)
        self.area.setWidget(holder)
        self.body.addWidget(self.area, 1)
        self.body.addWidget(muted_label("Fica só neste PC. Senhas copiadas de gerenciadores de senha não são guardadas."))
        self._signature = None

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
            empty = muted_label("Nada por aqui ainda. Copie um texto com Ctrl+C e ele aparece aqui."
                                if not query else "Nada encontrado.")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.list.addSpacing(30)
            self.list.addWidget(empty)
        for clip in clips[:80]:
            row = ClipRow(clip, self.accent)
            row.copy_requested.connect(self._copy)
            row.pin_requested.connect(self._pin)
            row.removed.connect(self._remove)
            self.list.addWidget(row)
            if old and clip.id not in known:
                fade_in(row, duration_ms=280)
        self.list.addStretch(1)


class ProcessBars(QWidget):
    def __init__(self, accent: str, parent=None):
        super().__init__(parent)
        self.accent = QColor(accent)
        self.items: List[tuple] = []
        self.total = 1
        self.setMinimumHeight(150)

    def set_items(self, items, total) -> None:
        self.items = list(items or [])
        self.total = max(1, int(total or 1))
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.items:
            p.setPen(QColor(MUTED))
            p.setFont(font(9.5))
            p.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignCenter, "Medindo…")
            p.end()
            return
        top = max(rss for _, rss in self.items) or 1
        row_h = min(30.0, self.height() / max(1, len(self.items)))
        for i, (name, rss) in enumerate(self.items):
            y = i * row_h
            p.setFont(font(9.5, QFont.Weight.Medium))
            p.setPen(QColor(TEXT))
            fm = QFontMetrics(p.font())
            p.drawText(QRectF(0, y, 150, row_h - 8), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(name.replace(".exe", ""), Qt.TextElideMode.ElideRight, 146))
            bar = QRectF(156, y + row_h / 2 - 7, max(4.0, (self.width() - 236) * rss / top), 8)
            grad = QLinearGradient(bar.topLeft(), bar.topRight())
            grad.setColorAt(0, self.accent.darker(120))
            grad.setColorAt(1, self.accent.lighter(140))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad)
            p.drawRoundedRect(bar, 4, 4)
            p.setPen(QColor(TEXT2))
            p.setFont(font(8.5))
            p.drawText(QRectF(self.width() - 76, y, 76, row_h - 8),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, format_bytes(rss))
        p.end()


class PcPage(Page):
    key = "pc"

    def __init__(self, panel):
        super().__init__(panel)
        self.uptime = muted_label("", wrap=False)
        self.body.addLayout(page_header("Meu PC", "Como o seu computador está agora, ao vivo.", self.uptime))
        gauges = Card(panel.accent.name(), glow=True)
        g = QHBoxLayout(gauges)
        g.setContentsMargins(10, 12, 10, 6)
        self.gauges = {}
        for key, label in (("cpu", "Processador"), ("ram", "Memória RAM"), ("gpu", "Placa de vídeo"), ("disk", "Disco")):
            gauge = RingGauge(label, panel.accent.name())
            g.addWidget(gauge)
            self.gauges[key] = gauge
        self.gauge_card = gauges
        self.body.addWidget(gauges)
        heavy = Card(panel.accent.name())
        h = QVBoxLayout(heavy)
        h.setContentsMargins(18, 14, 18, 14)
        h.addWidget(section_label("Mais pesados agora"))
        self.procs = ProcessBars(panel.accent.name())
        h.addWidget(self.procs, 1)
        actions = Card(panel.accent.name())
        a = QVBoxLayout(actions)
        a.setContentsMargins(18, 14, 18, 14)
        a.setSpacing(8)
        a.addWidget(section_label("Ações rápidas"))
        clean = _button("🧹  Limpar arquivos temporários")
        clean.clicked.connect(self._clean_temp)
        recycle = _button("🗑  Esvaziar a lixeira")
        recycle.clicked.connect(self._empty_bin)
        taskmgr = _button("📊  Gerenciador de tarefas")
        taskmgr.clicked.connect(self._task_manager)
        for btn in (clean, recycle, taskmgr):
            btn.setStyleSheet("text-align: left; padding-left: 14px;")
            a.addWidget(btn)
        a.addStretch(1)
        self.heavy, self.actions = heavy, actions
        row = QHBoxLayout()
        row.setSpacing(14)
        row.addWidget(heavy, 3)
        row.addWidget(actions, 2)
        self.body.addLayout(row, 1)

    def reveal_widgets(self):
        return [self.gauge_card, self.heavy, self.actions]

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
        self.uptime.setText(f"Ligado há {format_uptime(stats.get('uptime', 0))}")
        self.procs.set_items(stats.get("top") or [], stats.get("ram_total"))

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
            "Lixeira vazia ✓" if ok is True else "Não deu pra esvaziar a lixeira", GREEN if ok is True else RED))

    def _task_manager(self) -> None:
        import subprocess
        import sys

        if sys.platform == "win32":
            try:
                subprocess.Popen(["taskmgr.exe"])
            except OSError as exc:
                debug_log(f"task manager failed: {exc}", "desktop")


class ModeCard(Card):
    def __init__(self, panel, icon: str, title: str, text: str, active: bool, parent=None):
        super().__init__(panel.accent.name(), clickable=not active, glow=active, parent=parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(6)
        head = QLabel(title)
        head.setStyleSheet("font-size: 13px; font-weight: 700;")
        tag = QLabel("ATIVO" if active else "")
        tag.setStyleSheet(f"background: {GREEN}; color: #052e16; border-radius: 8px; padding: 2px 8px;"
                          f" font-size: 9px; font-weight: 800;" if active else "")
        lay.addLayout(_hbox(IconBadge(icon, panel.accent.name(), 30), tag, stretch_at=1))
        lay.addWidget(head)
        lay.addWidget(muted_label(text))
        lay.addStretch(1)


class BrainPage(Page):
    key = "brain"

    def __init__(self, panel):
        super().__init__(panel, scroll=True)
        self.body.addLayout(page_header("Cérebro", "A inteligência que o Jarvis usa pra conversar e entender seus pedidos."))
        self.banner = Card(panel.accent.name())
        b = QHBoxLayout(self.banner)
        b.setContentsMargins(18, 14, 18, 14)
        self.banner_icon = IconBadge("spark", GREEN, 38)
        self.banner_title = QLabel("")
        self.banner_title.setStyleSheet("font-size: 14px; font-weight: 700;")
        self.banner_text = muted_label("")
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(self.banner_title)
        col.addWidget(self.banner_text)
        b.addWidget(self.banner_icon)
        b.addLayout(col, 1)
        self.body.addWidget(self.banner)

        self.body.addWidget(section_label("Como o Jarvis pensa"))
        self.modes = QHBoxLayout()
        self.modes.setSpacing(12)
        self.body.addLayout(self.modes)

        self.body.addWidget(section_label("Conexão e modelos"))
        conn = Card(panel.accent.name())
        c = QGridLayout(conn)
        c.setContentsMargins(18, 14, 18, 14)
        c.setHorizontalSpacing(12)
        c.setVerticalSpacing(10)
        self.key_status = QLabel("Verificando a chave…")
        self.key_status.setStyleSheet("font-weight: 600;")
        change_key = _button("Trocar chave")
        change_key.clicked.connect(lambda: panel.hooks.call("change_groq_key"))
        c.addWidget(self.key_status, 0, 0, 1, 2)
        c.addWidget(change_key, 0, 2)
        c.addWidget(muted_label("Conversa", wrap=False), 1, 0)
        self.chat_model = QComboBox()
        self.chat_model.setEditable(False)
        c.addWidget(self.chat_model, 1, 1, 1, 2)
        c.addWidget(muted_label("Rápido", wrap=False), 2, 0)
        self.fast_model = QComboBox()
        c.addWidget(self.fast_model, 2, 1, 1, 2)
        self.save_models = _button("Salvar modelos", accent=True)
        self.save_models.setEnabled(False)
        self.save_models.clicked.connect(self._save_models)
        c.addWidget(self.save_models, 3, 2)
        c.setColumnStretch(1, 1)
        self.chat_model.currentTextChanged.connect(self._models_changed)
        self.fast_model.currentTextChanged.connect(self._models_changed)
        self.body.addWidget(conn)
        self.conn = conn

        self.body.addWidget(section_label("Testar sua IA"))
        test = Card(panel.accent.name())
        t = QVBoxLayout(test)
        t.setContentsMargins(18, 14, 18, 14)
        t.setSpacing(8)
        self.test_input = QLineEdit()
        self.test_input.setPlaceholderText("Escreva qualquer coisa e veja a IA responder direto")
        self.test_input.returnPressed.connect(self._test)
        send = _button("Enviar", accent=True)
        send.clicked.connect(self._test)
        t.addLayout(_hbox(self.test_input, send))
        self.test_result = QLabel("")
        self.test_result.setWordWrap(True)
        self.test_result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.test_result.setStyleSheet(f"color: {TEXT2}; font-size: 12px;")
        t.addWidget(self.test_result)
        self.body.addWidget(test)
        self.body.addStretch(1)
        self._models_loaded = False
        self._current = ("", "")

    def on_show(self) -> None:
        cfg = self.panel.settings()
        from jarvis.dxs import uses_groq

        groq = bool(cfg is not None and uses_groq(cfg))
        provider = getattr(cfg, "llm_provider", "") if cfg is not None else ""
        self._current = (getattr(cfg, "llm_chat_model", ""), getattr(cfg, "fast_model", "")) if cfg else ("", "")
        if groq:
            self.banner_title.setText("Funcionando no automático grátis")
            self.banner_text.setText("Groq na nuvem, sem custo e com respostas rápidas")
        elif provider == "ollama":
            self.banner_title.setText("Rodando no seu PC")
            self.banner_text.setText("Ollama local, nada sai do computador")
        else:
            self.banner_title.setText("Usando a sua própria IA")
            self.banner_text.setText(getattr(cfg, "llm_base_url", "") or "Servidor compatível com OpenAI")
        self.banner.tint = QColor(GREEN)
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
            card.setMinimumHeight(140)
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
            self.key_status.setText("⚠️  Nenhuma chave salva")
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
                self.key_status.setText("✓  Conectada e funcionando")
                self.key_status.setStyleSheet(f"color: {GREEN}; font-weight: 600;")
            else:
                reason = result[1] if isinstance(result, tuple) else "Não consegui testar agora."
                self.key_status.setText(f"✗  {reason}")
                self.key_status.setStyleSheet(f"color: {RED}; font-weight: 600;")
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
                self.test_result.setText(f"✗  Não respondeu ({type(result).__name__}).")
                return
            reply, seconds = result
            self.test_result.setText(f"{reply}\n\n⚡ {seconds:.1f}s com {model}")
            fade_in(self.test_result, duration_ms=260)

        self.panel.run_job(ask, done)


class AccentSwatches(QWidget):
    chosen = pyqtSignal(str)

    def __init__(self, current: str, parent=None):
        super().__init__(parent)
        self.current = current.lower()
        self.setFixedHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(len(ACCENT_CHOICES) * 40)

    def _centre(self, i: int) -> QPointF:
        return QPointF(20 + i * 40, 20)

    def mousePressEvent(self, event) -> None:
        for i, colour in enumerate(ACCENT_CHOICES):
            c = self._centre(i)
            if math.hypot(c.x() - event.position().x(), c.y() - event.position().y()) < 16:
                self.current = colour
                self.update()
                self.chosen.emit(colour)
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, colour in enumerate(ACCENT_CHOICES):
            c = self._centre(i)
            col = QColor(colour)
            if colour == self.current:
                p.setPen(QPen(col.lighter(150), 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(c, 16, 16)
            grad = QRadialGradient(QPointF(c.x() - 4, c.y() - 4), 16)
            grad.setColorAt(0, col.lighter(150))
            grad.setColorAt(1, col.darker(120))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad)
            p.drawEllipse(c, 11, 11)
        p.end()


VOICES = (("Faber", "pt_BR-faber-medium"), ("Cadu", "pt_BR-cadu-medium"), ("Jeff", "pt_BR-jeff-medium"))
PACES = (("Calmo", 1.02), ("Normal", 0.9), ("Rápido", 0.78))
VOICE_SAMPLE = "Oi, eu sou o Jarvis. Agora são 10:30, faz 25° e você tem 2 tarefas pra hoje."


class SettingsPage(Page):
    key = "settings"

    def __init__(self, panel):
        super().__init__(panel, scroll=True)
        self.body.addLayout(page_header("Configurações", "Deixe o Jarvis do seu jeito."))
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)

        profile = self._card("Perfil")
        self.name = QLineEdit()
        self.name.setPlaceholderText("Como o Jarvis te chama")
        self.name.editingFinished.connect(self._save_name)
        profile.layout().addWidget(muted_label("Seu nome na saudação do Início"))
        profile.layout().addWidget(self.name)
        profile.layout().addStretch(1)

        look = self._card("Aparência")
        look.layout().addWidget(muted_label("Cor de destaque (ilha e painel)"))
        self.swatches = AccentSwatches(panel.accent.name())
        self.swatches.chosen.connect(self._accent)
        look.layout().addWidget(self.swatches)
        self.fullscreen = Toggle(panel.accent.name())
        self.fullscreen.toggled.connect(lambda on: self._save({"notch_hide_in_fullscreen": bool(on)},
                                                              "Ilha some em tela cheia" if on else "Ilha fica em tela cheia"))
        look.layout().addLayout(_hbox(QLabel("Esconder a ilha em jogos e vídeos"), self.fullscreen, stretch_at=1))

        voice = self._card("Voz do Jarvis")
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

        morning = self._card("Bom dia, Jarvis")
        self.city = QLineEdit()
        self.city.setPlaceholderText("Sua cidade, ex.: Ourinhos, São Paulo")
        self.city.editingFinished.connect(lambda: self._save_text("dxs_city", self.city, "Clima de {} a partir de agora"))
        self.team = QLineEdit()
        self.team.setPlaceholderText("Seu time, ex.: Corinthians")
        self.team.editingFinished.connect(lambda: self._save_text("dxs_team", self.team, "{} aparece primeiro nos jogos"))
        morning.layout().addWidget(muted_label("Cidade do clima e time do coração"))
        morning.layout().addWidget(self.city)
        morning.layout().addWidget(self.team)
        try_it = _button("☀  Ver o Bom dia agora", accent=True)
        try_it.clicked.connect(lambda: panel.hooks.call("briefing"))
        morning.layout().addWidget(try_it)
        morning.layout().addStretch(1)

        links = self._card("Integrações")
        spotify = _button("🎵  Conectar Spotify")
        spotify.clicked.connect(lambda: panel.hooks.call("connect_spotify"))
        key = _button("🔑  Trocar chave da IA")
        key.clicked.connect(lambda: panel.hooks.call("change_groq_key"))
        for btn in (spotify, key):
            btn.setStyleSheet("text-align: left; padding-left: 14px;")
            links.layout().addWidget(btn)
        links.layout().addStretch(1)

        system = self._card("Sistema")
        buttons = (("🔄  Procurar atualização", "check_update"), ("⚙️  Todas as configurações", "open_settings"),
                   ("📁  Pasta de dados", "open_data_dir"), ("♻️  Reiniciar o Jarvis", "restart_jarvis"))
        for text, hook in buttons:
            btn = _button(text)
            btn.setStyleSheet("text-align: left; padding-left: 14px;")
            btn.clicked.connect(lambda _c=False, h=hook: panel.hooks.call(h))
            system.layout().addWidget(btn)

        grid.addWidget(profile, 0, 0)
        grid.addWidget(look, 0, 1)
        grid.addWidget(voice, 1, 0)
        grid.addWidget(morning, 1, 1)
        grid.addWidget(links, 2, 0)
        grid.addWidget(system, 2, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.body.addLayout(grid)
        self.body.addStretch(1)
        self.cards = [profile, look, voice, morning, links, system]

    def reveal_widgets(self):
        return list(self.cards)

    def _card(self, title: str) -> Card:
        card = Card(self.panel.accent.name())
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 14, 18, 16)
        lay.setSpacing(8)
        lay.addWidget(section_label(title))
        return card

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
        model = Path(getattr(cfg, "tts_piper_model_path", None) or "").stem
        self._check(self.voice_buttons, model if model in self.voice_buttons else VOICES[0][1])
        pace = float(getattr(cfg, "tts_piper_length_scale", 0.9) or 0.9)
        self._check(self.pace_buttons, min(self.pace_buttons, key=lambda value: abs(value - pace)))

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
            self.panel.toast("Cor nova aplicada ✨")


PAGE_CLASSES = (HomePage, ChatPage, MemoryPage, TasksPage, RemindersPage, MusicPage,
                ClipboardPage, PcPage, BrainPage, SettingsPage)


# ── the window ──────────────────────────────────────────────────────────
class DxsPanel(QWidget):
    """The DXS panel window. Open with ``toggle()`` or ``open_panel(page)``."""

    visibility_changed = pyqtSignal(bool)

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

        root = QHBoxLayout(self)
        root.setContentsMargins(SHADOW, SHADOW, SHADOW, SHADOW)
        root.setSpacing(0)
        self.sidebar = Sidebar(NAV_ITEMS, NAV_BOTTOM, self.accent.name())
        self.sidebar.version = version
        self.sidebar.selected.connect(self.show_page)
        root.addWidget(self.sidebar)

        content = QWidget()
        self.content = content
        col = QVBoxLayout(content)
        col.setContentsMargins(24, 12, 22, 20)
        col.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addStretch(1)
        self.pin_button = IconButton("pin", "Fixar aberto", 32, self.accent.name())
        self.pin_button.clicked.connect(self._toggle_pin)
        close = IconButton("close", "Fechar (Esc)", 32, self.accent.name())
        close.clicked.connect(self.close_panel)
        top.addWidget(self.pin_button)
        top.addWidget(close)
        col.addLayout(top)
        self.stack = QStackedWidget()
        col.addWidget(self.stack, 1)
        root.addWidget(content, 1)

        self.pages: Dict[str, Page] = {}
        for cls in PAGE_CLASSES:
            page = cls(self)
            self.pages[cls.key] = page
            self.stack.addWidget(page)
        self.current_key = "home"
        self.toast_widget = Toast(content)

        self._open_anim = QVariantAnimation(self)
        self._open_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._open_anim.valueChanged.connect(self._on_open_value)
        self._open_anim.finished.connect(self._on_open_finished)
        self._slide = QVariantAnimation(self)
        self._slide.setDuration(300)
        self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide.valueChanged.connect(self._on_slide_value)
        self._base_pos = QPoint(0, 0)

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
        self._closing = False
        self._base_pos = self._target_pos()
        if not self.isVisible():
            self.setWindowOpacity(0.0)
            self.move(self._base_pos.x(), self._base_pos.y() - 18)
            self.show()
            self._open_anim.stop()
            self._open_anim.setDuration(300)
            self._open_anim.setStartValue(0.0)
            self._open_anim.setEndValue(1.0)
            self._open_anim.start()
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
        self._open_anim.stop()
        self._open_anim.setDuration(170)
        self._open_anim.setStartValue(1.0)
        self._open_anim.setEndValue(0.0)
        self._open_anim.start()

    def _on_open_value(self, value) -> None:
        v = float(value)
        self.setWindowOpacity(v)
        self.move(self._base_pos.x(), int(self._base_pos.y() - 18 * (1 - v)))

    def _on_open_finished(self) -> None:
        if self._closing:
            self._closing = False
            self.hide()
            self.setWindowOpacity(1.0)
            self._refresh_timer.stop()
            self._music_timer.stop()
            self._stats_timer.stop()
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
        self.current_key = key
        page = self.pages[key]
        self.sidebar.set_current(key, animate=self.isVisible())
        self.stack.setCurrentWidget(page)
        page.on_show()
        self._slide.stop()
        self._slide.setStartValue(28.0)
        self._slide.setEndValue(0.0)
        self._slide.start()
        for i, widget in enumerate(page.reveal_widgets()):
            fade_in(widget, delay_ms=45 * i, duration_ms=300)
        if key in ("home", "pc"):
            self._poll_stats()
            self._stats_timer.start()
        else:
            self._stats_timer.stop()
        if key in ("home", "music"):
            self._update_music()

    def _on_slide_value(self, value) -> None:
        page = self.pages.get(self.current_key)
        if page is not None:
            page.layout().setContentsMargins(int(float(value)), 0, 0, 0)

    def _periodic(self) -> None:
        self._refresh_status()
        self.update_badges()
        page = self.pages.get(self.current_key)
        if page is not None:
            page.refresh()

    def _refresh_status(self) -> None:
        state = self.hooks.call("state")
        if state:
            text, colour = state
            self.sidebar.set_status(text, colour)

    def update_badges(self) -> None:
        self.sidebar.set_badge("tasks", len(self.task_store.pending()))
        self.sidebar.set_badge("reminders", len(self.reminder_store.pending()))

    def refresh_music_soon(self) -> None:
        self._music_soon.start()

    def _update_music(self) -> None:
        if self.current_key not in ("home", "music") or not self.isVisible():
            return
        snapshot = self.hooks.call("music")
        info, pixmap, colour = snapshot if snapshot else (None, None, self.accent)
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
            self.toast("Pedido enviado pro Jarvis 🎵")
        if self.hooks.submit is None:
            self.receive_reply("O Jarvis ainda está iniciando. Tente de novo em instantes.")
            return
        self.hooks.call("submit", text)

    def listen(self) -> None:
        self.hooks.call("listen")
        self.toast("Pode falar, estou ouvindo 🎙️")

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
            if widget is self or isinstance(widget, Page):
                continue
            if isinstance(getattr(widget, "accent", None), QColor):
                widget.accent = QColor(accent)
                widget.update()
        self.update()

    def shutdown(self) -> None:
        for timer in (self._refresh_timer, self._music_timer, self._stats_timer):
            timer.stop()
        self.wait_for_jobs(3000)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        body = QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)
        for i in range(SHADOW, 0, -2):
            alpha = int(46 * (1 - i / SHADOW) ** 2)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, alpha))
            grow = body.adjusted(-i, -i + 6, i, i + 6)
            p.drawRoundedRect(grow, 24 + i, 24 + i)
        path = QPainterPath()
        path.addRoundedRect(body, 24, 24)
        grad = QLinearGradient(body.topLeft(), body.bottomLeft())
        grad.setColorAt(0, QColor("#15121e"))
        grad.setColorAt(1, QColor("#0b0a10"))
        p.fillPath(path, grad)
        wash = QRadialGradient(QPointF(body.right() - 120, body.top()), 420)
        wash.setColorAt(0, qcolor(self.accent.name(), 38))
        wash.setColorAt(1, qcolor(self.accent.name(), 0))
        p.fillPath(path, wash)
        side = QPainterPath()
        side.addRoundedRect(QRectF(body.left(), body.top(), self.sidebar.width() + 24, body.height()), 24, 24)
        side = side.intersected(path)
        clip = QPainterPath()
        clip.addRect(QRectF(body.left(), body.top(), self.sidebar.width(), body.height()))
        p.fillPath(side.intersected(clip), qcolor("white", 6))
        sep = QLinearGradient(0, body.top(), 0, body.bottom())
        sep.setColorAt(0, qcolor(LINE, 0))
        sep.setColorAt(0.5, QColor(LINE))
        sep.setColorAt(1, qcolor(LINE, 0))
        x = body.left() + self.sidebar.width()
        p.setPen(QPen(sep, 1))
        p.drawLine(QPointF(x, body.top() + 20), QPointF(x, body.bottom() - 20))
        border = QLinearGradient(body.topLeft(), body.bottomRight())
        border.setColorAt(0, qcolor(self.accent.lighter(130).name(), 140))
        border.setColorAt(0.5, qcolor(LINE, 200))
        border.setColorAt(1, qcolor(self.accent.name(), 90))
        p.setPen(QPen(border, 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()
