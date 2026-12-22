"""DXS notch: a living island at the top centre of the screen.

Collapsed, it shows the DXS mark, the clock and what Jarvis is doing. It
grows while Jarvis listens, thinks or speaks; while music plays it shows the
album art and an equaliser tinted with the cover's colour. Hovering opens a
panel (date, weather, the song with progress and buttons, status and the next
reminder) and a composer: type to Jarvis, or press the microphone to speak
without the wake word. Replies, spoken or typed, appear as a live activity,
typed out letter by letter. Reminders arrive with a swinging bell.

Size changes follow a spring, so the island overshoots a little and settles.
Panel rows fade in one after another. A light sweeps the border now and then,
and a rotating gradient runs around it while Jarvis thinks.
"""

from __future__ import annotations

import math
import time as _time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, List, Optional

from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor, QConicalGradient, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter,
    QPainterPath, QPen, QPixmap, QRadialGradient,
)
from PyQt6.QtWidgets import QApplication, QLineEdit, QMenu, QWidget

from jarvis.activity import JarvisState, get_jarvis_state
from jarvis.debug import debug_log
from desktop_app.themes import COLORS, apply_theme

# ── pure helpers (tested without a display) ─────────────────────────────

WEEKDAYS_PT = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
               "sexta-feira", "sábado", "domingo"]
MONTHS_PT = ["jan.", "fev.", "mar.", "abr.", "maio", "jun.", "jul.", "ago.",
             "set.", "out.", "nov.", "dez."]

STATE_LABELS = {
    JarvisState.ASLEEP: "Iniciando…",
    JarvisState.IDLE: "Diga “Jarvis”",
    JarvisState.LISTENING: "Ouvindo…",
    JarvisState.THINKING: "Pensando…",
    JarvisState.SPEAKING: "Falando…",
    JarvisState.DICTATING: "Ditando…",
    JarvisState.DICTATION_PROCESSING: "Transcrevendo…",
}

MARGIN_X = 16       # room on each side for the glow
MARGIN_BOTTOM = 18  # room below for the glow
COLLAPSED_H = 38
PANEL_W = 448
_ACTIVE_STATES = (JarvisState.LISTENING, JarvisState.THINKING,
                  JarvisState.SPEAKING, JarvisState.DICTATING)


def format_date_pt(now: datetime) -> str:
    """'sexta-feira, 18 de dez.'"""
    return f"{WEEKDAYS_PT[now.weekday()]}, {now.day} de {MONTHS_PT[now.month - 1]}"


def weather_symbol(code: Optional[int], is_day: bool = True) -> str:
    """Open-Meteo WMO weather code -> one symbol."""
    if code is None:
        return ""
    if code == 0:
        return "☀" if is_day else "☾"
    if code in (1, 2):
        return "⛅"
    if code == 3:
        return "☁"
    if code in (45, 48):
        return "🌫"
    if 51 <= code <= 67 or 80 <= code <= 82:
        return "🌧"
    if 71 <= code <= 77 or code in (85, 86):
        return "❄"
    if code >= 95:
        return "⛈"
    return "☁"


def notch_size(progress: float, music: float = 0.0) -> tuple[int, int]:
    """Island size for a hover progress in [0, 1].

    ``music`` in [0, 1] widens the collapsed island while a song plays.
    """
    progress = max(0.0, min(1.0, progress))
    music = max(0.0, min(1.0, music))
    collapsed = 232 + (350 - 232) * music
    width = collapsed + (PANEL_W - collapsed) * progress
    height = COLLAPSED_H + (168 - COLLAPSED_H) * progress
    return int(round(width)), int(round(height))


def equaliser_levels(t: float, bars: int = 4) -> list[float]:
    """Smooth pseudo-random bar heights in [0.15, 1] for the music animation."""
    levels = []
    for i in range(bars):
        a = math.sin(t * (5.1 + 1.7 * i) + i * 1.3)
        b = math.sin(t * (8.3 + 0.9 * i) + i * 2.1)
        c = math.sin(t * (2.2 + 0.4 * i) + i)
        value = 0.55 + 0.25 * a + 0.12 * b + 0.08 * c
        levels.append(max(0.15, min(1.0, value)))
    return levels


def centre_phase(t: float, period: float = 12.0) -> float:
    """Collapsed centre while music plays: 0 = clock, 1 = song, 0.5 s fades."""
    phase = t % period
    half = period / 2
    fade = 0.5
    if phase < half - fade:
        return 0.0
    if phase < half:
        return (phase - (half - fade)) / fade
    if phase < period - fade:
        return 1.0
    return 1.0 - (phase - (period - fade)) / fade


def song_title(track: str) -> str:
    """'Artist - Song' -> 'Song' (Spotify window titles use ' - ')."""
    return track.split(" - ", 1)[1].strip() if " - " in track else track


def elide(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: max(1, limit - 1)].rstrip() + "…"


def format_ms(ms: int) -> str:
    seconds = max(0, int(ms // 1000))
    return f"{seconds // 60}:{seconds % 60:02d}"


def typed_text(text: str, elapsed: float, cps: float = 45.0) -> str:
    """The part of ``text`` revealed after ``elapsed`` seconds of typing."""
    return text[: max(0, min(len(text), int(elapsed * cps)))]


def reading_seconds(text: str) -> float:
    """How long a live activity stays: typing plus time to read, 5-14 s."""
    return max(5.0, min(14.0, 2.5 + len(text) / 45.0 + len(text.split()) / 3.2))


def wrap_text(text: str, width: float, point_size: int = 10) -> list[str]:
    metrics = QFontMetricsF(QFont("Segoe UI", point_size))
    lines, current = [], ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if metrics.horizontalAdvance(trial) <= width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def vivid(colour: QColor) -> QColor:
    """A glow-friendly version of a cover's average colour."""
    h, s, v, _ = colour.getHsv()
    if h < 0:  # grey covers fall back to the DXS violet
        return QColor(COLORS["accent_primary"])
    return QColor.fromHsv(h, max(s, 150), max(v, 210))


class Spring:
    """Damped spring: moves ``value`` to ``target`` with a little overshoot."""

    def __init__(self, value: float, stiffness: float = 380.0, damping: float = 25.0):
        self.value = value
        self.target = value
        self.velocity = 0.0
        self.stiffness = stiffness
        self.damping = damping

    def step(self, dt: float) -> None:
        dt = min(dt, 1 / 30)
        for _ in range(2):  # two half steps keep it stable on slow frames
            h = dt / 2
            accel = self.stiffness * (self.target - self.value) - self.damping * self.velocity
            self.velocity += accel * h
            self.value += self.velocity * h

    def settled(self) -> bool:
        return abs(self.target - self.value) < 0.3 and abs(self.velocity) < 0.5

    def snap(self) -> None:
        self.value, self.velocity = self.target, 0.0


@dataclass
class MusicInfo:
    title: str
    artist: str = ""
    progress_ms: int = 0
    duration_ms: int = 0
    playing: bool = True
    art_url: Optional[str] = None
    fetched_at: float = 0.0

    def position_ms(self, now: float) -> int:
        if not self.duration_ms:
            return 0
        extra = (now - self.fetched_at) * 1000 if self.playing else 0
        return int(min(self.duration_ms, self.progress_ms + extra))


# ── background workers ──────────────────────────────────────────────────

class _WeatherWorker(QThread):
    """Fetch current temperature and weather code for the detected location."""

    done = pyqtSignal(object)

    def run(self):  # pragma: no cover - network
        try:
            import requests
            from jarvis.config import load_settings
            from jarvis.utils.location import get_location_info

            cfg = load_settings()
            if not getattr(cfg, "location_enabled", True):
                self.done.emit(None)
                return
            info = get_location_info(
                config_ip=cfg.location_ip_address,
                auto_detect=cfg.location_auto_detect,
                resolve_cgnat_public_ip=cfg.location_cgnat_resolve_public_ip,
                location_cache_minutes=cfg.location_cache_minutes,
            )
            lat, lon = info.get("latitude"), info.get("longitude")
            if lat is None or lon is None:
                self.done.emit(None)
                return
            resp = requests.get(
                "https://api.open-meteo.com/v1/forecast",
                params={"latitude": lat, "longitude": lon,
                        "current": "temperature_2m,weather_code,is_day"},
                timeout=8,
            )
            resp.raise_for_status()
            current = resp.json().get("current", {})
            self.done.emit({
                "temp": current.get("temperature_2m"),
                "code": current.get("weather_code"),
                "is_day": bool(current.get("is_day", 1)),
                "city": info.get("city") or "",
            })
        except Exception as exc:
            debug_log(f"notch weather failed ({type(exc).__name__})", "desktop")
            self.done.emit(None)


class _PcPollWorker(QThread):
    """Read the Spotify window title and the full-screen state off the GUI thread."""

    done = pyqtSignal(object, bool)

    def run(self):  # pragma: no cover - Windows only
        from jarvis.utils.windows_pc import get_pc_backend

        backend = get_pc_backend()
        try:
            track = backend.now_playing()
        except Exception:
            track = None
        try:
            fullscreen = backend.foreground_is_fullscreen()
        except Exception:
            fullscreen = False
        self.done.emit(track, fullscreen)


class _SpotifyNowWorker(QThread):
    """Ask the Spotify API what plays (with the cover) when Spotify is connected."""

    done = pyqtSignal(object, object)  # info dict or None, cover bytes or None
    _last_art: tuple = (None, None)

    def run(self):  # pragma: no cover - network
        try:
            from jarvis.config import load_settings
            from jarvis.utils.spotify_api import SpotifyClient, token_path

            cfg = load_settings()
            client = SpotifyClient(cfg.spotify_client_id, token_path(cfg))
            if not client.is_connected():
                self.done.emit(None, None)
                return
            info = client.currently_playing()
            art = None
            if info and info.get("art_url"):
                url = info["art_url"]
                cached_url, cached = _SpotifyNowWorker._last_art
                if url == cached_url:
                    art = cached
                else:
                    import requests
                    resp = requests.get(url, timeout=6)
                    if resp.status_code == 200:
                        art = resp.content
                        _SpotifyNowWorker._last_art = (url, art)
            self.done.emit(info, art)
        except Exception as exc:
            debug_log(f"notch spotify poll failed ({type(exc).__name__})", "desktop")
            self.done.emit(None, None)


class ReminderWatcher(QObject):
    """Checks the reminders file and emits each due reminder once."""

    due = pyqtSignal(str)

    def __init__(self, path_provider: Optional[Callable[[], object]] = None,
                 interval_ms: int = 5000, parent=None):
        super().__init__(parent)
        self._path_provider = path_provider
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.check)

    def start(self) -> None:
        self.check()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def _store(self):
        from jarvis.utils.reminders import ReminderStore, reminders_path

        path = self._path_provider() if self._path_provider else reminders_path()
        return ReminderStore(path)

    def next_pending(self):
        try:
            pending = self._store().pending()
        except Exception:
            return None
        return pending[0] if pending else None

    def check(self, now: Optional[datetime] = None) -> List[str]:
        try:
            fired = self._store().take_due(now or datetime.now())
        except Exception as exc:
            debug_log(f"reminder check failed ({type(exc).__name__})", "desktop")
            return []
        texts = [r.text for r in fired]
        for text in texts:
            self.due.emit(text)
        return texts


# ── the island ──────────────────────────────────────────────────────────

class NotchWindow(QWidget):
    """Top-centre island with spring physics and live activities."""

    _BUTTONS = ("previous", "play_pause", "next")

    def __init__(self, accent: str = "#8b5cf6", hide_in_fullscreen: bool = True,
                 reminder_watcher: Optional[ReminderWatcher] = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("DXS Jarvis")
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setAccessibleName("DXS Jarvis")

        # Composer: type to Jarvis right in the island
        self.submit_fn: Optional[Callable[[str], None]] = None
        self.listen_fn: Optional[Callable[[], None]] = None
        # Clicking the island opens the DXS panel (page key or None)
        self.open_panel_fn: Optional[Callable[[Optional[str]], None]] = None
        # "☀ Meu dia" pill in the date row starts the morning briefing
        self.briefing_fn: Optional[Callable[[], None]] = None
        self._briefing_rect = QRectF()
        self._panel_open = False
        self.input = QLineEdit(self)
        self.input.setPlaceholderText("Pergunte ao Jarvis…")
        self.input.setFrame(False)
        self.input.setStyleSheet(
            "QLineEdit { background: transparent; border: none; color: #f4f4f5;"
            " font-family: 'Segoe UI'; font-size: 13px; selection-background-color: #8b5cf6; }"
        )
        self.input.returnPressed.connect(self._submit)
        self.input.installEventFilter(self)
        self.input.hide()
        self._pinned = False          # opened by the hotkey: stays until used or Esc
        self._hover_blocked = False   # after sending, ignore hover until the mouse leaves
        self._pending: Optional[dict] = None
        self._composer_buttons: dict = {}
        # Owned by the island, so it never fires after the island is gone
        self._focus_timer = QTimer(self)
        self._focus_timer.setSingleShot(True)
        self._focus_timer.setInterval(180)
        self._focus_timer.timeout.connect(
            lambda: self.input.setFocus(Qt.FocusReason.ShortcutFocusReason))

        self.accent = QColor(accent if QColor(accent).isValid() else "#8b5cf6")
        self.hide_in_fullscreen = hide_in_fullscreen
        self._state_manager = get_jarvis_state()
        self._state = JarvisState.ASLEEP
        self._started = _time.monotonic()
        self._last_frame = self._started

        self._w = Spring(232)
        self._h = Spring(COLLAPSED_H)
        self._music = 0.0
        self._activity = 0.0
        self._reveal = 0.0
        self._hovered = False
        self._mouse: Optional[QPointF] = None
        self._ripple: Optional[tuple] = None

        self._alert_text: Optional[str] = None
        self._alert_until = 0.0
        self._alert_started = 0.0
        self._reply: Optional[dict] = None

        self._track: Optional[str] = None
        self._api_music: Optional[MusicInfo] = None
        self._art: Optional[QPixmap] = None
        self._art_url: Optional[str] = None
        self._art_colour = QColor(self.accent)
        self._weather: Optional[dict] = None
        self._upcoming = None
        self._suppressed_by_fullscreen = False
        self._wants_visible = False
        self._tray_menu: Optional[QMenu] = None
        self._button_rects: dict = {}

        self._reminders = reminder_watcher
        if self._reminders is not None:
            self._reminders.due.connect(self.show_alert)

        self._collapse_timer = QTimer(self)
        self._collapse_timer.setSingleShot(True)
        self._collapse_timer.setInterval(380)
        self._collapse_timer.timeout.connect(self._on_leave_settled)

        self._frame_timer = QTimer(self)
        self._frame_timer.setInterval(16)
        self._frame_timer.timeout.connect(self._on_frame)

        self._slow_timer = QTimer(self)
        self._slow_timer.setInterval(1500)
        self._slow_timer.timeout.connect(self._on_slow_tick)

        self._spotify_timer = QTimer(self)
        self._spotify_timer.setInterval(3000)
        self._spotify_timer.timeout.connect(self._poll_spotify)

        self._weather_timer = QTimer(self)
        self._weather_timer.setInterval(20 * 60 * 1000)
        self._weather_timer.timeout.connect(self._refresh_weather)

        self._refresh_soon = QTimer(self)
        self._refresh_soon.setSingleShot(True)
        self._refresh_soon.setInterval(800)
        self._refresh_soon.timeout.connect(self._on_slow_tick)
        self._refresh_soon.timeout.connect(self._poll_spotify)
        self._first_poll = QTimer(self)
        self._first_poll.setSingleShot(True)
        self._first_poll.setInterval(1200)
        self._first_poll.timeout.connect(self._poll_spotify)
        self._first_poll.timeout.connect(self._refresh_weather)

        self._pc_worker: Optional[_PcPollWorker] = None
        self._spotify_worker: Optional[_SpotifyNowWorker] = None
        self._weather_worker: Optional[_WeatherWorker] = None
        self._place()

    # ── public API ───────────────────────────────────────────────────
    def show(self) -> None:  # noqa: D401 - Qt override
        self._wants_visible = True
        if not self._suppressed_by_fullscreen:
            super().show()
            self.raise_()
        if not self._frame_timer.isActive():
            self._last_frame = _time.monotonic()
            self._frame_timer.start()
            self._slow_timer.start()
            self._spotify_timer.start()
            self._weather_timer.start()
            self._first_poll.start()

    def hide(self) -> None:  # noqa: D401 - Qt override
        self._wants_visible = False
        super().hide()

    def set_tray_menu(self, menu: QMenu) -> None:
        self._tray_menu = menu

    def show_alert(self, text: str, seconds: float = 12.0) -> None:
        """Open with a reminder until it times out or is clicked."""
        now = _time.monotonic()
        self._alert_text = text
        self._alert_started = now
        self._alert_until = now + seconds
        self._ensure_visible_for_event()
        self.update()

    def show_reply(self, heard: str, reply: str) -> None:
        """Live activity: what was heard and Jarvis's answer, typed out."""
        reply = " ".join((reply or "").split())
        if not reply:
            return
        now = _time.monotonic()
        self._pending = None
        self._reply = {"heard": " ".join((heard or "").split()), "text": reply,
                       "start": now, "until": now + reading_seconds(reply)}
        self._ensure_visible_for_event()
        self.update()

    def open_composer(self) -> None:
        """Open the island ready to type (global shortcut or tray)."""
        self._pinned = True
        self._hover_blocked = False
        self._ensure_visible_for_event()
        self.activateWindow()
        self.raise_()
        self._focus_timer.start()

    def close_composer(self) -> None:
        self._pinned = False
        self.input.clearFocus()
        if not self.underMouse():
            self._hovered = False

    def _submit(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self._pinned = False
        self._hovered = False
        self._hover_blocked = True
        self.input.clearFocus()
        self._pending = {"heard": text, "start": _time.monotonic(), "until": _time.monotonic() + 90}
        self._reply = None
        if self.submit_fn is not None:
            self.submit_fn(text)
        else:
            self.show_reply(text, "O Jarvis ainda não está pronto pra conversar.")

    def _listen(self) -> None:
        self._pinned = False
        self._hovered = False
        self._hover_blocked = True
        self.input.clearFocus()
        if self.listen_fn is not None:
            self.listen_fn()

    def eventFilter(self, obj, event) -> bool:
        from PyQt6.QtCore import QEvent

        if obj is self.input and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.input.clear()
            self.close_composer()
            return True
        return super().eventFilter(obj, event)

    def _composing(self) -> bool:
        return self._pinned or self.input.hasFocus() or bool(self.input.text().strip())

    def shape_size(self) -> tuple:
        return int(round(self._w.value)), int(round(self._h.value))

    def snap(self) -> None:
        """Jump straight to the current targets (tests, first show)."""
        self._state = self._state_manager.state
        self._update_targets()
        self._w.snap()
        self._h.snap()
        self._reveal = 1.0 if self._panel_mode() else 0.0
        self._music = 1.0 if self._music_info() else 0.0
        self._place()

    # ── modes and targets ────────────────────────────────────────────
    def _alert_active(self) -> bool:
        return self._alert_text is not None and _time.monotonic() < self._alert_until

    def _reply_active(self) -> bool:
        if self._pending is not None and _time.monotonic() < self._pending["until"]:
            return True
        return self._reply is not None and _time.monotonic() < self._reply["until"]

    def _music_info(self) -> Optional[MusicInfo]:
        if self._api_music is not None and self._api_music.playing:
            return self._api_music
        if self._track:
            artist, _, title = self._track.partition(" - ")
            return MusicInfo(title=title or artist, artist=artist if title else "")
        return None

    def _mode(self) -> str:
        if self._alert_active():
            return "alert"
        if self._panel_open:
            return "collapsed"  # the DXS panel is open right below
        if (self._hovered and not self._hover_blocked) or self._composing():
            return "panel"
        if self._reply_active():
            return "reply"
        return "collapsed"

    def _panel_mode(self) -> bool:
        return self._mode() in ("panel", "alert")

    def _reply_height(self) -> int:
        if self._reply is None:
            return 66  # waiting: what was asked plus the thinking dots
        lines = wrap_text(self._reply["text"], PANEL_W - 104, 10)
        return 50 + 19 * min(3, max(1, len(lines)))

    def _update_targets(self) -> None:
        mode = self._mode()
        if mode == "alert":
            self._w.target, self._h.target = PANEL_W, 150
        elif mode == "panel":
            self._w.target = PANEL_W
            self._h.target = 232 if self._music_info() else 208
        elif mode == "reply":
            self._w.target, self._h.target = PANEL_W - 28, self._reply_height()
        else:
            active = self._state in _ACTIVE_STATES
            music = 1.0 if self._music_info() else 0.0
            self._w.target = 232 + 118 * music + (44 if active else 0)
            self._h.target = COLLAPSED_H

    # ── geometry ─────────────────────────────────────────────────────
    def _place(self) -> None:
        w, h = self.shape_size()
        width, height = w + 2 * MARGIN_X, h + MARGIN_BOTTOM
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            geo = screen.geometry()
            self.setGeometry(geo.x() + (geo.width() - width) // 2, geo.y(), width, height)
        else:
            self.resize(width, height)

    def _shape_rect(self) -> QRectF:
        w, h = self._w.value, self._h.value
        return QRectF((self.width() - w) / 2, 0, w, h)

    # ── events ───────────────────────────────────────────────────────
    def enterEvent(self, event) -> None:
        self._hovered = True
        self._collapse_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._mouse = None
        self._hover_blocked = False
        self._collapse_timer.start()
        super().leaveEvent(event)

    def _on_leave_settled(self) -> None:
        self._hovered = False

    def mouseMoveEvent(self, event) -> None:
        self._mouse = event.position()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        pos = event.position()
        for name, rect in self._composer_buttons.items():
            if self._reveal > 0.8 and rect.adjusted(-3, -3, 3, 3).contains(pos):
                self._ripple = (rect.center(), _time.monotonic())
                if name == "mic":
                    self._listen()
                else:
                    self._submit()
                event.accept()
                return
        composer = self._composer_rect()
        if composer is not None and composer.contains(pos):
            self.activateWindow()
            self.input.setFocus(Qt.FocusReason.MouseFocusReason)
            event.accept()
            return
        if (self.briefing_fn is not None and self._reveal > 0.8 and not self._briefing_rect.isNull()
                and self._briefing_rect.adjusted(-3, -3, 3, 3).contains(pos)):
            self._hovered = False
            self.briefing_fn()
            event.accept()
            return
        for action, rect in self._button_rects.items():
            if self._reveal > 0.8 and rect.adjusted(-3, -3, 3, 3).contains(pos):
                self._ripple = (rect.center(), _time.monotonic())
                self._press_media(action)
                event.accept()
                return
        if self._alert_active():
            self._alert_until = 0.0
            event.accept()
            return
        if self.open_panel_fn is not None and (self._panel_open or self._reply_active()
                                               or pos.y() <= COLLAPSED_H + 4):
            page = "chat" if self._reply_active() and not self._panel_open else None
            if self._reply is not None:
                self._reply["until"] = 0.0
            self._pending = None
            self.close_composer()
            self.open_panel_fn(page)
            event.accept()
            return
        if self._reply is not None and self._reply_active():
            self._reply["until"] = 0.0
        self._hover_blocked = False
        self._hovered = True
        event.accept()

    def contextMenuEvent(self, event) -> None:
        from PyQt6.QtWidgets import QWidgetAction
        from desktop_app.dxs_ui import style_menu

        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        apply_theme(menu)
        style_menu(menu, self.accent.name())
        if self.open_panel_fn is not None:
            menu.addAction("✨ Abrir painel DXS", lambda: self.open_panel_fn(None))
        menu.addAction("🙈 Esconder a ilha", self.hide)
        if self._tray_menu is not None:
            menu.addSeparator()
            menu.addActions([a for a in self._tray_menu.actions()
                             if not isinstance(a, QWidgetAction) and a.text() not in ("✨ Abrir painel DXS",)])
        menu.popup(event.globalPos())
        event.accept()

    # ── DXS panel ────────────────────────────────────────────────────
    def set_panel_open(self, is_open: bool) -> None:
        """While the panel is open the island stays compact above it."""
        self._panel_open = bool(is_open)
        if is_open:
            self._hovered = False
            self.close_composer()

    def music_snapshot(self):
        """(MusicInfo or None, cover QPixmap or None, cover colour), paused songs included."""
        info = self._api_music if self._api_music is not None else self._music_info()
        art = self._art if self._api_music is not None and info is not None else None
        return info, art, QColor(self._art_colour)

    def weather_snapshot(self) -> Optional[dict]:
        return dict(self._weather) if self._weather else None

    def press_media(self, action: str) -> None:
        self._press_media(action)

    def set_accent(self, accent: str) -> None:
        if QColor(accent).isValid():
            self.accent = QColor(accent)
            if self._art is None:
                self._art_colour = QColor(self.accent)
            self.update()

    def _press_media(self, action: str) -> None:
        from jarvis.utils.windows_pc import PcControlError, get_pc_backend

        try:
            get_pc_backend().media_key(action)
        except PcControlError as exc:
            debug_log(f"notch media key failed: {exc}", "desktop")
        self._refresh_soon.start()

    def _ensure_visible_for_event(self) -> None:
        if self._wants_visible and not self.isVisible():
            QWidget.show(self)

    # ── timers ───────────────────────────────────────────────────────
    def _on_frame(self) -> None:
        now = _time.monotonic()
        dt = max(0.0, min(0.05, now - self._last_frame))
        self._last_frame = now
        self.advance(dt)
        if self.isVisible():
            self.update()

    def advance(self, dt: float) -> None:
        """One animation step (springs, fades, expiry of alerts and replies)."""
        self._state = self._state_manager.state
        if self._alert_text and not self._alert_active():
            self._alert_text = None
        if self._pending is not None and _time.monotonic() >= self._pending["until"]:
            self._pending = None
        if self._reply is not None and _time.monotonic() >= self._reply["until"]:
            self._reply = None
        self._update_targets()
        self._w.step(dt)
        self._h.step(dt)
        active = 1.0 if self._state in _ACTIVE_STATES else 0.0
        self._activity += (active - self._activity) * min(1.0, dt * 6)
        music_target = 1.0 if self._music_info() else 0.0
        self._music += (music_target - self._music) * min(1.0, dt * 5)
        reveal_target = 1.0 if self._panel_mode() else 0.0
        speed = 2.6 if reveal_target > self._reveal else 9.0
        self._reveal += max(-dt * speed, min(dt * speed, reveal_target - self._reveal))
        w, h = self.shape_size()
        if (w + 2 * MARGIN_X, h + MARGIN_BOTTOM) != (self.width(), self.height()):
            self._place()
        self._layout_input()

    def _composer_rect(self) -> Optional[QRectF]:
        if self._reveal <= 0.01 or self._alert_active():
            return None
        rect = self._shape_rect()
        top = rect.top() + (190 if self._music_info() else 166) + self._row_offset(3)
        return QRectF(rect.left() + 18, top, rect.width() - 36, 34)

    def _layout_input(self) -> None:
        composer = self._composer_rect()
        show = composer is not None and self._row_alpha(3) > 0.85 and self._panel_mode()
        if show:
            self.input.setGeometry(int(composer.left() + 16), int(composer.top() + 4),
                                   int(composer.width() - 104), int(composer.height() - 8))
        if show == self.input.isHidden():
            self.input.setVisible(show)

    def _on_slow_tick(self) -> None:
        if self._reminders is not None:
            self._upcoming = self._reminders.next_pending()
        if self._pc_worker is not None and self._pc_worker.isRunning():
            return
        self._pc_worker = _PcPollWorker()
        self._pc_worker.done.connect(self._on_pc_polled)
        self._pc_worker.start()

    def _on_pc_polled(self, track, fullscreen: bool) -> None:
        self._track = track
        busy = self._alert_active() or self._reply_active()
        suppress = bool(fullscreen and self.hide_in_fullscreen and not busy)
        if suppress != self._suppressed_by_fullscreen:
            self._suppressed_by_fullscreen = suppress
            if suppress:
                QWidget.hide(self)
            elif self._wants_visible:
                QWidget.show(self)
        if self.isVisible():
            self.raise_()

    def _poll_spotify(self) -> None:
        if self._spotify_worker is not None and self._spotify_worker.isRunning():
            return
        self._spotify_worker = _SpotifyNowWorker()
        self._spotify_worker.done.connect(self._on_spotify)
        self._spotify_worker.start()

    def _on_spotify(self, info, art_bytes) -> None:
        if not info:
            self._api_music = None
            return
        self.set_music(MusicInfo(
            title=info.get("title", ""), artist=info.get("artist", ""),
            progress_ms=info.get("progress_ms", 0), duration_ms=info.get("duration_ms", 0),
            playing=info.get("is_playing", False), art_url=info.get("art_url"),
            fetched_at=_time.monotonic(),
        ), art_bytes)

    def set_music(self, info: Optional[MusicInfo], art_bytes: Optional[bytes] = None) -> None:
        """Music from the Spotify API, with the cover when it changed."""
        self._api_music = info
        if info is None:
            return
        if not info.art_url:
            self._art, self._art_url = None, None
            self._art_colour = QColor(self.accent)
            return
        if art_bytes and info.art_url != self._art_url:
            image = QImage()
            if image.loadFromData(art_bytes):
                self._art = QPixmap.fromImage(image)
                self._art_url = info.art_url
                tiny = image.scaled(1, 1, Qt.AspectRatioMode.IgnoreAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation)
                self._art_colour = vivid(QColor(tiny.pixel(0, 0)))

    def _refresh_weather(self) -> None:
        if self._weather_worker is not None and self._weather_worker.isRunning():
            return
        self._weather_worker = _WeatherWorker()
        self._weather_worker.done.connect(self._on_weather)
        self._weather_worker.start()

    def _on_weather(self, data) -> None:
        if data:
            self._weather = data

    # ── painting helpers ─────────────────────────────────────────────
    @staticmethod
    def _island_path(rect: QRectF, radius: float) -> QPainterPath:
        """Flat top that melts into the screen edge, round bottom corners."""
        x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
        r = min(radius, h / 2, w / 2)
        ear = 7.0  # small outward curve where the island meets the top edge
        path = QPainterPath()
        path.moveTo(x - ear, y)
        path.quadTo(x, y, x, y + ear)
        path.lineTo(x, y + h - r)
        path.quadTo(x, y + h, x + r, y + h)
        path.lineTo(x + w - r, y + h)
        path.quadTo(x + w, y + h, x + w, y + h - r)
        path.lineTo(x + w, y + ear)
        path.quadTo(x + w, y, x + w + ear, y)
        path.closeSubpath()
        return path

    def _glow_colour(self) -> QColor:
        if self._alert_active():
            return QColor("#f5b041")
        if self._music > 0.5 and self._activity < 0.5 and self._art is not None:
            return QColor(self._art_colour)
        return QColor(self.accent)

    # ── painting ─────────────────────────────────────────────────────
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        t = _time.monotonic() - self._started
        rect = self._shape_rect()
        radius = 13 + 13 * min(1.0, max(0.0, (self._h.value - COLLAPSED_H) / 80))
        shape = self._island_path(rect, radius)

        self._paint_glow(p, shape, t)
        fill = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        fill.setColorAt(0.0, QColor(3, 3, 5, 252))
        fill.setColorAt(1.0, QColor(11, 10, 16, 250))
        p.fillPath(shape, fill)
        self._paint_border(p, shape, rect, t)

        p.save()
        p.setClipPath(shape)
        replying = (self._reply is not None or self._pending is not None) and not self._panel_mode()
        if replying:
            self._paint_reply(p, rect, t)
        else:
            self._paint_header(p, rect, t)
        self._button_rects = {}
        self._composer_buttons = {}
        if self._reveal > 0.01:
            if self._alert_active():
                self._paint_alert(p, rect)
            else:
                self._paint_panel(p, rect, t)
        p.restore()
        p.end()

    def _paint_glow(self, p: QPainter, shape: QPainterPath, t: float) -> None:
        colour = self._glow_colour()
        pulse = 0.5 + 0.5 * math.sin(t * (4.0 if self._activity > 0.5 else 1.6))
        strength = 0.18 + 0.20 * self._music + 0.55 * self._activity * (0.6 + 0.4 * pulse)
        if self._alert_active():
            strength = 0.75 + 0.25 * pulse
        p.setBrush(Qt.BrushStyle.NoBrush)
        for width, alpha in ((22, 10), (14, 18), (8, 30), (4, 46)):
            c = QColor(colour)
            c.setAlpha(int(alpha * strength))
            p.setPen(QPen(c, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            p.drawPath(shape)

    def _paint_border(self, p: QPainter, shape: QPainterPath, rect: QRectF, t: float) -> None:
        colour = self._glow_colour()
        if self._state == JarvisState.THINKING:
            cone = QConicalGradient(rect.center(), (-t * 220) % 360)
            bright = QColor(colour).lighter(150)
            clear = QColor(colour)
            clear.setAlpha(25)
            cone.setColorAt(0.0, bright)
            cone.setColorAt(0.18, colour)
            cone.setColorAt(0.45, clear)
            cone.setColorAt(0.75, clear)
            cone.setColorAt(1.0, bright)
            p.setPen(QPen(cone, 1.8))
            p.drawPath(shape)
            return
        base = QColor(colour)
        base.setAlpha(int(60 + 140 * max(self._activity, 0.6 * self._music)))
        p.setPen(QPen(base, 1.2))
        p.drawPath(shape)
        cycle = t % 7.0  # a light sweeps the border every seven seconds
        if cycle < 1.4:
            pos = cycle / 1.4
            sweep = QLinearGradient(rect.left(), 0, rect.right(), 0)
            clear = QColor(255, 255, 255, 0)
            sweep.setColorAt(max(0.0, pos - 0.12), clear)
            sweep.setColorAt(pos, QColor(255, 255, 255, 170))
            sweep.setColorAt(min(1.0, pos + 0.12), clear)
            p.setPen(QPen(sweep, 1.4))
            p.drawPath(shape)

    def _paint_header(self, p: QPainter, rect: QRectF, t: float) -> None:
        now = datetime.now()
        y_mid = rect.top() + COLLAPSED_H / 2
        info = self._music_info()
        music = self._music if info else 0.0
        collapsed_weight = max(0.0, 1.0 - self._reveal * 2)

        # Left: the DXS mark, or the cover / spinning record while music plays
        mark = QFont("Segoe UI", 9)
        mark.setBold(True)
        mark.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.6)
        p.setFont(mark)
        show_cover = music * collapsed_weight
        if show_cover < 1.0:
            p.setOpacity(1.0 - show_cover)
            grad = QLinearGradient(rect.left() + 16, 0, rect.left() + 46, 0)
            grad.setColorAt(0, self.accent.lighter(135))
            grad.setColorAt(1, self.accent)
            p.setPen(QPen(grad, 1))
            p.drawText(QRectF(rect.left() + 16, rect.top(), 44, COLLAPSED_H),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "DXS")
        if show_cover > 0.0:
            p.setOpacity(show_cover)
            centre = QPointF(rect.left() + 24, y_mid)
            if self._art is not None:
                self._paint_cover(p, QRectF(centre.x() - 11, centre.y() - 11, 22, 22), 6)
            else:
                self._paint_record(p, centre, t, 9.0)
        p.setOpacity(1.0)

        # Centre: clock with a blinking colon, alternating with the song
        clock = QFont("Segoe UI", 11)
        clock.setBold(True)
        song_weight = centre_phase(t) * music * collapsed_weight
        p.setFont(clock)
        if song_weight < 1.0:
            p.setOpacity(1.0 - song_weight)
            p.setPen(QColor(COLORS["text_primary"]))
            colon = ":" if (t % 2.0) < 1.4 else " "
            p.drawText(QRectF(rect.left(), rect.top(), rect.width(), COLLAPSED_H),
                       Qt.AlignmentFlag.AlignCenter, now.strftime(f"%H{colon}%M"))
        if song_weight > 0.0 and info:
            p.setOpacity(song_weight)
            p.setPen(QColor(COLORS["text_primary"]))
            self._paint_marquee(p, QRectF(rect.left() + 52, rect.top(), rect.width() - 104, COLLAPSED_H),
                                info.title, t)
        p.setOpacity(1.0)

        # Right: Jarvis activity, else the music equaliser
        right = QPointF(rect.right() - 30, y_mid)
        if self._state not in _ACTIVE_STATES and music > 0.05:
            self._paint_equaliser(p, right, t, music, self._glow_colour())
        else:
            self._paint_indicator(p, right, t)

    def _paint_cover(self, p: QPainter, target: QRectF, radius: float) -> None:
        clip = QPainterPath()
        clip.addRoundedRect(target, radius, radius)
        p.save()
        p.setClipPath(clip, Qt.ClipOperation.IntersectClip)
        p.drawPixmap(target.toRect(), self._art)
        p.restore()
        p.setPen(QPen(QColor(255, 255, 255, 40), 0.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(clip)

    def _paint_record(self, p: QPainter, centre: QPointF, t: float, r: float) -> None:
        p.save()
        p.translate(centre)
        p.rotate((t * 140) % 360)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(22, 22, 28))
        p.drawEllipse(QPointF(0, 0), r, r)
        p.setPen(QPen(QColor(255, 255, 255, 40), 0.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(0, 0), r * 0.7, r * 0.7)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._glow_colour())
        p.drawEllipse(QPointF(0, 0), r * 0.36, r * 0.36)
        p.setBrush(QColor(255, 255, 255, 180))
        p.drawEllipse(QPointF(r * 0.62, 0), 1.2, 1.2)
        p.restore()

    def _paint_equaliser(self, p: QPainter, centre: QPointF, t: float, strength: float,
                         colour: QColor) -> None:
        top = QColor(colour).lighter(140)
        p.setPen(Qt.PenStyle.NoPen)
        for i, level in enumerate(equaliser_levels(t)):
            bar_h = (3 + 14 * level) * strength
            x = centre.x() - 9 + i * 5.5
            bar = QRectF(x - 1.6, centre.y() + 8 - bar_h, 3.2, bar_h)
            grad = QLinearGradient(bar.bottomLeft(), bar.topLeft())
            grad.setColorAt(0.0, colour)
            grad.setColorAt(1.0, top)
            p.setBrush(grad)
            p.drawRoundedRect(bar, 1.4, 1.4)

    def _paint_indicator(self, p: QPainter, centre: QPointF, t: float) -> None:
        colour = QColor(self.accent)
        light = colour.lighter(140)
        if self._state in (JarvisState.LISTENING, JarvisState.SPEAKING, JarvisState.DICTATING):
            speed = 9.0 if self._state == JarvisState.SPEAKING else 6.0
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(7):
                amp = 0.3 + 0.7 * abs(math.sin(t * speed + i * 0.75)) * (0.6 + 0.4 * math.sin(t * 2.3 + i))
                bar_h = 4 + 15 * max(0.1, amp)
                x = centre.x() - 15 + i * 5
                bar = QRectF(x - 1.5, centre.y() - bar_h / 2, 3, bar_h)
                grad = QLinearGradient(bar.bottomLeft(), bar.topLeft())
                grad.setColorAt(0, colour)
                grad.setColorAt(1, light)
                p.setBrush(grad)
                p.drawRoundedRect(bar, 1.5, 1.5)
        elif self._state == JarvisState.THINKING:
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(3):
                lift = max(0.0, math.sin(t * 7 - i * 0.7))
                c = QColor(light)
                c.setAlpha(int(110 + 145 * lift))
                p.setBrush(c)
                p.drawEllipse(QPointF(centre.x() - 9 + i * 9, centre.y() - 3 * lift), 2.8, 2.8)
        else:
            breath = 0.5 + 0.5 * math.sin(t * 1.6)
            halo = QRadialGradient(centre, 10)
            c = QColor(colour)
            c.setAlpha(int(90 * breath) if self._state != JarvisState.ASLEEP else 20)
            halo.setColorAt(0, c)
            c.setAlpha(0)
            halo.setColorAt(1, c)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(halo)
            p.drawEllipse(centre, 10, 10)
            dot = QColor(colour)
            dot.setAlpha(110 if self._state == JarvisState.ASLEEP else 230)
            p.setBrush(dot)
            p.drawEllipse(centre, 3.6, 3.6)

    def _paint_marquee(self, p: QPainter, area: QRectF, text: str, t: float,
                       centred: bool = True, bold: bool = True, size: int = 10) -> None:
        font = QFont("Segoe UI", size)
        font.setBold(bold)
        p.setFont(font)
        width = p.fontMetrics().horizontalAdvance(text)
        p.save()
        p.setClipRect(area, Qt.ClipOperation.IntersectClip)
        if width <= area.width():
            align = Qt.AlignmentFlag.AlignCenter if centred else (
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            p.drawText(area, align, text)
        else:
            gap = 46.0
            span = width + gap
            offset = max(0.0, (t * 30.0) % (span + 60) - 60)  # pause at the start
            for k in (0, 1):
                p.drawText(QRectF(area.left() - offset + k * span, area.top(), width + 2, area.height()),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        p.restore()

    def _row_alpha(self, index: int) -> float:
        """Rows fade in one after another while the panel opens."""
        return max(0.0, min(1.0, (self._reveal - index * 0.14) / 0.45))

    def _row_offset(self, index: int) -> float:
        return 8.0 * (1.0 - self._row_alpha(index))

    def _paint_panel(self, p: QPainter, rect: QRectF, t: float) -> None:
        left, right = rect.left() + 22, rect.right() - 22
        now = datetime.now()
        body = QFont("Segoe UI", 10)

        p.setOpacity(self._row_alpha(0))
        grad = QLinearGradient(left, 0, right, 0)
        faded = QColor(self._glow_colour())
        faded.setAlpha(0)
        grad.setColorAt(0.0, faded)
        grad.setColorAt(0.5, self._glow_colour())
        grad.setColorAt(1.0, faded)
        p.setPen(QPen(grad, 1))
        p.drawLine(QPointF(left, rect.top() + 40), QPointF(right, rect.top() + 40))

        y0 = rect.top() + 47 + self._row_offset(0)
        p.setFont(body)
        p.setPen(QColor(COLORS["text_secondary"]))
        date_text = format_date_pt(now)
        p.drawText(QRectF(left, y0, right - left, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   date_text)
        self._briefing_rect = QRectF()
        if self.briefing_fn is not None:
            date_w = QFontMetricsF(body).horizontalAdvance(date_text)
            pill = QRectF(left + date_w + 10, y0 + 1, 74, 18)
            self._briefing_rect = pill
            hovered = self._mouse is not None and pill.adjusted(-3, -3, 3, 3).contains(self._mouse)
            shimmer = 0.5 + 0.5 * math.sin(t * 2.2)
            fill = QColor(self.accent)
            fill.setAlpha(150 if hovered else int(60 + 40 * shimmer))
            p.setPen(QPen(self.accent.lighter(150), 1))
            p.setBrush(fill)
            p.drawRoundedRect(pill, 9, 9)
            p.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
            p.setPen(QColor("#ffffff"))
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, "☀ Meu dia")
            p.setFont(body)
        if self._weather and self._weather.get("temp") is not None:
            symbol = weather_symbol(self._weather.get("code"), self._weather.get("is_day", True))
            p.setPen(QColor(COLORS["text_primary"]))
            p.drawText(QRectF(left, y0, right - left, 20),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"{symbol} {round(float(self._weather['temp']))}°  "
                       f"{elide(self._weather.get('city') or '', 16)}".strip())

        info = self._music_info()
        p.setOpacity(self._row_alpha(1))
        card_h = 70.0 if info else 46.0
        card = QRectF(left - 4, rect.top() + 74 + self._row_offset(1), right - left + 8, card_h)
        path = QPainterPath()
        path.addRoundedRect(card, 14, 14)
        p.fillPath(path, QColor(255, 255, 255, 12))
        if info:
            tint = QColor(self._glow_colour())
            tint.setAlpha(42)
            wash = QLinearGradient(card.topLeft(), card.topRight())
            wash.setColorAt(0, tint)
            clear = QColor(tint)
            clear.setAlpha(0)
            wash.setColorAt(1, clear)
            p.fillPath(path, wash)
            self._paint_music_card(p, card, info, t)
        else:
            p.setFont(body)
            p.setPen(QColor(COLORS["text_muted"]))
            p.drawText(card.adjusted(14, 0, -112, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       "♪  Nada tocando no Spotify")
            self._paint_buttons(p, card)

        p.setOpacity(self._row_alpha(2))
        y2 = card.bottom() + 8 + self._row_offset(2)
        p.setFont(QFont("Segoe UI", 9))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.accent)
        p.drawEllipse(QPointF(left + 3, y2 + 13), 3, 3)
        p.setPen(self.accent.lighter(130))
        p.drawText(QRectF(left + 12, y2, right - left, 26), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   STATE_LABELS.get(self._state, ""))
        upcoming = self._upcoming
        if upcoming is not None:
            when = upcoming.due_dt
            stamp = when.strftime("%H:%M") if when.date() == now.date() else when.strftime("%d/%m %H:%M")
            p.setPen(QColor(COLORS["text_secondary"]))
            p.drawText(QRectF(left, y2, right - left, 26), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"⏰ {stamp} · {elide(upcoming.text, 24)}")
        p.setOpacity(1.0)
        self._paint_composer(p, t)

    def _paint_composer(self, p: QPainter, t: float) -> None:
        composer = self._composer_rect()
        if composer is None:
            return
        p.setOpacity(self._row_alpha(3))
        focused = self.input.hasFocus()
        pill = QPainterPath()
        pill.addRoundedRect(composer, composer.height() / 2, composer.height() / 2)
        p.fillPath(pill, QColor(255, 255, 255, 16 if focused else 10))
        edge_colour = QColor(self.accent)
        edge_colour.setAlpha(220 if focused else 70)
        if focused:
            edge = QConicalGradient(composer.center(), (-t * 120) % 360)
            bright = self.accent.lighter(150)
            edge.setColorAt(0.0, bright)
            edge.setColorAt(0.3, edge_colour)
            soft = QColor(self.accent)
            soft.setAlpha(60)
            edge.setColorAt(0.6, soft)
            edge.setColorAt(1.0, bright)
            p.setPen(QPen(edge, 1.4))
        else:
            p.setPen(QPen(edge_colour, 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(pill)
        if self.input.isHidden() and not self.input.text():
            p.setFont(QFont("Segoe UI", 10))
            p.setPen(QColor(COLORS["text_muted"]))
            p.drawText(composer.adjusted(16, 0, -100, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       "Pergunte ao Jarvis…")
        # Mic and send buttons
        mic = QRectF(composer.right() - 72, composer.top() + 3, 28, 28)
        send = QRectF(composer.right() - 38, composer.top() + 3, 28, 28)
        self._composer_buttons = {"mic": mic, "send": send}
        for name, rect in self._composer_buttons.items():
            hovered = self._mouse is not None and rect.adjusted(-3, -3, 3, 3).contains(self._mouse)
            p.setPen(Qt.PenStyle.NoPen)
            if name == "send":
                grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
                grad.setColorAt(0, self.accent.lighter(135 if hovered else 120))
                grad.setColorAt(1, self.accent.darker(120))
                p.setBrush(grad)
            else:
                listening = self._state == JarvisState.LISTENING
                if listening:
                    ring = 0.5 + 0.5 * math.sin(t * 6)
                    halo = QColor(self.accent)
                    halo.setAlpha(int(90 * ring))
                    p.setBrush(halo)
                    p.drawEllipse(rect.center(), 18 + 3 * ring, 18 + 3 * ring)
                p.setBrush(QColor(255, 255, 255, 46 if hovered or listening else 20))
            p.drawEllipse(rect)
            self._paint_glyph(p, name, rect)
        p.setOpacity(1.0)

    def _paint_glyph(self, p: QPainter, name: str, rect: QRectF) -> None:
        """Vector icons, so they look the same on every Windows font set."""
        c = rect.center()
        p.save()
        white = QColor("#ffffff")
        if name in ("play", "previous", "next"):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(white)

            def triangle(x: float, pointing_right: bool, size: float = 5.5) -> None:
                tri = QPainterPath()
                if pointing_right:
                    tri.moveTo(x - size * 0.8, c.y() - size)
                    tri.lineTo(x + size * 0.9, c.y())
                    tri.lineTo(x - size * 0.8, c.y() + size)
                else:
                    tri.moveTo(x + size * 0.8, c.y() - size)
                    tri.lineTo(x - size * 0.9, c.y())
                    tri.lineTo(x + size * 0.8, c.y() + size)
                tri.closeSubpath()
                p.drawPath(tri)

            if name == "play":
                triangle(c.x() + 1, True, 6.5)
            elif name == "next":
                triangle(c.x() - 2, True, 5)
                p.drawRoundedRect(QRectF(c.x() + 3.2, c.y() - 5, 2, 10), 1, 1)
            else:
                triangle(c.x() + 2, False, 5)
                p.drawRoundedRect(QRectF(c.x() - 5.2, c.y() - 5, 2, 10), 1, 1)
        elif name == "pause":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(white)
            p.drawRoundedRect(QRectF(c.x() - 5, c.y() - 6, 3.6, 12), 1.2, 1.2)
            p.drawRoundedRect(QRectF(c.x() + 1.4, c.y() - 6, 3.6, 12), 1.2, 1.2)
        elif name == "send":
            arrow = QPainterPath()
            arrow.moveTo(c.x() - 6, c.y() - 6)
            arrow.lineTo(c.x() + 7, c.y())
            arrow.lineTo(c.x() - 6, c.y() + 6)
            arrow.lineTo(c.x() - 3, c.y())
            arrow.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#ffffff"))
            p.drawPath(arrow)
        else:
            p.setPen(QPen(QColor("#ffffff"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(c.x() - 3, c.y() - 7.5, 6, 10), 3, 3)
            p.drawArc(QRectF(c.x() - 6, c.y() - 4.5, 12, 10), 200 * 16, 140 * 16)
            p.drawLine(QPointF(c.x(), c.y() + 5.5), QPointF(c.x(), c.y() + 8))
        p.restore()

    def _paint_music_card(self, p: QPainter, card: QRectF, info: MusicInfo, t: float) -> None:
        art = QRectF(card.left() + 10, card.top() + 10, card.height() - 20, card.height() - 20)
        if self._art is not None:
            scale = 1.0 + 0.025 * math.sin(t * 2.2) if info.playing else 1.0
            grown = QRectF(art.center().x() - art.width() * scale / 2, art.center().y() - art.height() * scale / 2,
                           art.width() * scale, art.height() * scale)
            self._paint_cover(p, grown, 10)
        else:
            self._paint_record(p, art.center(), t, art.width() / 2)
        text_left = art.right() + 12
        text_w = card.right() - 116 - text_left
        p.setPen(QColor(COLORS["text_primary"]))
        self._paint_marquee(p, QRectF(text_left, card.top() + 9, text_w, 20), info.title, t,
                            centred=False, bold=True, size=10)
        p.setFont(QFont("Segoe UI", 9))
        p.setPen(QColor(COLORS["text_secondary"]))
        metrics = p.fontMetrics()
        p.drawText(QRectF(text_left, card.top() + 28, text_w, 16), Qt.AlignmentFlag.AlignLeft,
                   metrics.elidedText(info.artist, Qt.TextElideMode.ElideRight, int(text_w)))
        if info.duration_ms:
            pos = info.position_ms(_time.monotonic())
            frac = pos / info.duration_ms
            bar = QRectF(text_left, card.bottom() - 14, text_w, 3)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 30))
            p.drawRoundedRect(bar, 1.5, 1.5)
            filled = QRectF(bar.left(), bar.top(), bar.width() * frac, bar.height())
            grad = QLinearGradient(filled.topLeft(), filled.topRight())
            grad.setColorAt(0, self._glow_colour().darker(120))
            grad.setColorAt(1, self._glow_colour().lighter(130))
            p.setBrush(grad)
            p.drawRoundedRect(filled, 1.5, 1.5)
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(QPointF(filled.right(), bar.center().y()), 3.2, 3.2)
            p.setFont(QFont("Segoe UI", 7))
            p.setPen(QColor(COLORS["text_muted"]))
            p.drawText(QRectF(text_left, card.bottom() - 28, text_w, 12),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
                       f"{format_ms(pos)} / {format_ms(info.duration_ms)}")
        self._paint_buttons(p, card)

    def _paint_buttons(self, p: QPainter, card: QRectF) -> None:
        info = self._music_info()
        playing = bool(info and info.playing)
        for i, action in enumerate(self._BUTTONS):
            rect = QRectF(card.right() - 108 + i * 35, card.center().y() - 15, 30, 30)
            self._button_rects[action] = rect
            hovered = self._mouse is not None and rect.adjusted(-3, -3, 3, 3).contains(self._mouse)
            scale = 1.1 if hovered else 1.0
            shown = QRectF(rect.center().x() - 15 * scale, rect.center().y() - 15 * scale, 30 * scale, 30 * scale)
            p.setPen(Qt.PenStyle.NoPen)
            if action == "play_pause":
                grad = QLinearGradient(shown.topLeft(), shown.bottomRight())
                grad.setColorAt(0, self._glow_colour().lighter(125))
                grad.setColorAt(1, self._glow_colour().darker(115))
                p.setBrush(grad)
            else:
                p.setBrush(QColor(255, 255, 255, 40 if hovered else 18))
            p.drawEllipse(shown)
            glyph = ("pause" if playing else "play") if action == "play_pause" else action
            self._paint_glyph(p, glyph, shown)
        if self._ripple is not None:
            centre, started = self._ripple
            age = _time.monotonic() - started
            if age > 0.5:
                self._ripple = None
            else:
                ring = QColor(self._glow_colour())
                ring.setAlpha(int(200 * (1 - age / 0.5)))
                p.setPen(QPen(ring, 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                r = 15 + 22 * (age / 0.5)
                p.drawEllipse(centre, r, r)

    def _paint_alert(self, p: QPainter, rect: QRectF) -> None:
        left, right = rect.left() + 22, rect.right() - 22
        age = _time.monotonic() - self._alert_started
        p.setOpacity(self._row_alpha(0))
        swing = math.sin(age * 18) * 24 * math.exp(-age * 1.6)  # the bell swings, then settles
        bell_c = QPointF(left + 22, rect.top() + 84)
        halo = QRadialGradient(bell_c, 30)
        c = QColor("#f5b041")
        c.setAlpha(90)
        halo.setColorAt(0, c)
        c.setAlpha(0)
        halo.setColorAt(1, c)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(bell_c, 30, 30)
        p.save()
        p.translate(bell_c.x(), bell_c.y() - 10)
        p.rotate(swing)
        p.setFont(QFont("Segoe UI Emoji", 20))
        p.setPen(QColor("#ffffff"))
        p.drawText(QRectF(-18, -6, 36, 36), Qt.AlignmentFlag.AlignCenter, "🔔")
        p.restore()
        p.setOpacity(self._row_alpha(1))
        eyebrow = QFont("Segoe UI", 8)
        eyebrow.setBold(True)
        eyebrow.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2)
        p.setFont(eyebrow)
        p.setPen(QColor("#f5b041"))
        p.drawText(QRectF(left + 54, rect.top() + 54, right - left - 54, 16),
                   Qt.AlignmentFlag.AlignLeft, "LEMBRETE")
        big = QFont("Segoe UI", 13)
        big.setBold(True)
        p.setFont(big)
        p.setPen(QColor("#ffffff"))
        metrics = p.fontMetrics()
        p.drawText(QRectF(left + 54, rect.top() + 72, right - left - 54, 28),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   metrics.elidedText(self._alert_text or "", Qt.TextElideMode.ElideRight,
                                      int(right - left - 54)))
        remaining = max(0.0, self._alert_until - _time.monotonic())
        total = max(0.1, self._alert_until - self._alert_started)
        line = QRectF(left, rect.bottom() - 22, right - left, 3)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 25))
        p.drawRoundedRect(line, 1.5, 1.5)
        p.setBrush(QColor("#f5b041"))
        p.drawRoundedRect(QRectF(line.left(), line.top(), line.width() * remaining / total, 3), 1.5, 1.5)
        p.setFont(QFont("Segoe UI", 8))
        p.setPen(QColor(COLORS["text_muted"]))
        p.drawText(QRectF(left, rect.bottom() - 18, right - left, 16), Qt.AlignmentFlag.AlignRight,
                   "clique pra dispensar")
        p.setOpacity(1.0)

    def _paint_reply(self, p: QPainter, rect: QRectF, t: float) -> None:
        reply = self._reply
        if reply is None and self._pending is not None:
            reply = {"heard": self._pending["heard"], "text": "", "start": self._pending["start"],
                     "until": self._pending["until"], "waiting": True}
        if reply is None:
            return
        age = _time.monotonic() - reply["start"]
        fade = min(1.0, age / 0.25) * min(1.0, max(0.0, reply["until"] - _time.monotonic()) / 0.4)
        p.setOpacity(fade)
        orb = QPointF(rect.left() + 30, rect.top() + 30)
        glow = QRadialGradient(orb, 18)
        c = QColor(self.accent)
        c.setAlpha(120)
        glow.setColorAt(0, c)
        c.setAlpha(0)
        glow.setColorAt(1, c)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(orb, 18, 18)
        p.setBrush(QColor("#120f1c"))
        p.setPen(QPen(self.accent, 1.2))
        p.drawEllipse(orb, 11, 11)
        p.setPen(QPen(self.accent.lighter(140), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        shown = typed_text(reply["text"], age)
        typing = len(shown) < len(reply["text"]) or reply.get("waiting", False)
        for i in range(4):
            h = (4 + 9 * abs(math.sin(t * 9 + i))) if typing else (5, 9, 11, 6)[i]
            x = orb.x() - 4.5 + i * 3
            p.drawLine(QPointF(x, orb.y() - h / 2), QPointF(x, orb.y() + h / 2))

        text_left = rect.left() + 54
        width = rect.width() - 76
        eyebrow = QFont("Segoe UI", 8)
        eyebrow.setBold(True)
        eyebrow.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5)
        p.setFont(eyebrow)
        p.setPen(self.accent.lighter(130))
        p.drawText(QRectF(text_left, rect.top() + 10, 60, 16), Qt.AlignmentFlag.AlignLeft, "JARVIS")
        if reply["heard"]:
            p.setFont(QFont("Segoe UI", 8))
            p.setPen(QColor(COLORS["text_muted"]))
            metrics = p.fontMetrics()
            p.drawText(QRectF(text_left + 56, rect.top() + 10, width - 56, 16), Qt.AlignmentFlag.AlignLeft,
                       metrics.elidedText(f"você: {reply['heard']}", Qt.TextElideMode.ElideRight,
                                          int(width - 56)))
        if reply.get("waiting"):
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(3):
                lift = max(0.0, math.sin(t * 7 - i * 0.7))
                dot = self.accent.lighter(140)
                dot.setAlpha(int(110 + 145 * lift))
                p.setBrush(dot)
                p.drawEllipse(QPointF(text_left + 6 + i * 12, rect.top() + 40 - 4 * lift), 3.4, 3.4)
            p.setOpacity(1.0)
            return
        lines = wrap_text(reply["text"], width, 10)
        p.setFont(QFont("Segoe UI", 10))
        p.setPen(QColor(COLORS["text_primary"]))
        consumed = 0
        for i, line in enumerate(lines[:3]):
            visible = shown[consumed:consumed + len(line)]
            consumed += len(line) + 1
            if i == 2 and len(lines) > 3 and visible == line:
                visible = elide(line, len(line))[:-1] + "…"
            p.drawText(QRectF(text_left, rect.top() + 28 + i * 19, width, 19),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, visible)
            if len(visible) < len(line):
                caret_x = text_left + p.fontMetrics().horizontalAdvance(visible) + 1
                if (t % 0.8) < 0.5:
                    p.fillRect(QRectF(caret_x, rect.top() + 31 + i * 19, 1.6, 13), self.accent.lighter(140))
                break
        p.setOpacity(1.0)
