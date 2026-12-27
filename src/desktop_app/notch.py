"""DXS island: a drop of dark glass floating at the top of the screen.

At rest it shows the Jarvis sphere, the clock and the weather. A song splits a
second drop from it, with the cover and an equaliser. It stretches into
ribbons of light while Jarvis listens or speaks, a light runs around the edge
while he thinks, and answers arrive word by word. The mouse opens it: a big
clock, living weather, the player, shortcuts and a box to type to Jarvis.

``island_art`` draws; this module holds the state, the physics and the layout.
Sizes, corners and the distance between the drops follow springs. The frame
rate rises only while something moves, so it stays cheap during games.
"""

from __future__ import annotations

import math
import time as _time
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Callable, Dict, List, Optional, Tuple

from PyQt6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QApplication, QLineEdit, QMenu, QWidget

from jarvis.activity import JarvisState, get_jarvis_state
from jarvis.debug import debug_log
from jarvis.utils.briefing import date_spoken
from jarvis.utils.game_watch import is_game
from jarvis.utils.lyrics import LyricBook, line_at
from jarvis.utils.scenes import theme_for
from jarvis.utils.video_extras import clock, song_of
from desktop_app import island_art as art
from desktop_app import island_effects as effects
from desktop_app import island_pet as pet
from desktop_app import island_themes as themes
from desktop_app.dxs_ui import app_tile, arrive, paint_icon
from desktop_app.island_art import AMBER, INK, Weight, alpha, sans, tight
from desktop_app.themes import apply_theme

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

_VOICE_STATES = (JarvisState.LISTENING, JarvisState.SPEAKING, JarvisState.DICTATING)
_BUSY_STATES = (JarvisState.THINKING, JarvisState.DICTATION_PROCESSING)

GAP = 8                      # air between the screen edge and the island
BAR_H = 40
DROP_GAP = 7                 # between the island and the music drop at rest
PANEL_W = 500
REPLY_W = 460
SMALL_WINDOW = (620, 104)    # room for the bar and its light
FULL_WINDOW = (680, 480)     # room for everything else
FAST_MS, MUSIC_MS, CALM_MS, HIDDEN_MS = 8, 33, 50, 250
ANNOUNCE_SECONDS = 4.5       # a new song shows its name for a moment
SNOOZE_MINUTES = 10
TIP_SECONDS = 12.0
VOLUME_SECONDS = 1.7
FRIGHT_REST = 60.0           # seconds before Pingo can be startled again
PULL, DRAG = 46.0, 6.0       # how far the island stretches, and how far the hand goes before it is not a click
PET_W = 34                   # room for Pingo at the end of the bar
LYRIC_W = 290                # the widest a line gets before it wraps

# name, label, icon, colours of its tile
SHORTCUTS = (
    ("briefing", "Meu dia", "sun", "#ffb224", "#ff7a3d"),
    ("panel", "Painel", "home", "", ""),
    ("tasks", "Tarefas", "tasks", "#4aa8ff", "#3565f0"),
    ("remind", "Lembrete", "bell", "#2dd4a0", "#0f9b8e"),
    ("liked", "Curtidas", "heart", "#ff5c8a", "#d93a9b"),
)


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


def elide(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: max(1, limit - 1)].rstrip() + "…"


def format_ms(ms: int) -> str:
    seconds = max(0, int(ms // 1000))
    return f"{seconds // 60}:{seconds % 60:02d}"


def reading_seconds(text: str) -> float:
    """How long a live activity stays: reveal plus time to read, 5-14 s."""
    return max(5.0, min(14.0, 2.5 + len(text) / 45.0 + len(text.split()) / 3.2))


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
    program: str = ""            # executable stem of a video's program, "" for Spotify

    def position_ms(self, now: float) -> int:
        if not self.duration_ms:
            return 0
        extra = (now - self.fetched_at) * 1000 if self.playing else 0
        return int(min(self.duration_ms, self.progress_ms + extra))


@dataclass
class Cover:
    """The picture of what plays: sharp, blurred for the background, and its colours."""
    key: Optional[str] = None
    picture: Optional[QPixmap] = None
    blur: Optional[QPixmap] = None
    colours: Optional[List[QColor]] = None

    @classmethod
    def of(cls, key: str, data: bytes, accent: QColor) -> "Cover":
        image = QImage()
        if not image.loadFromData(data):
            return cls(key)
        side = min(image.width(), image.height())  # a wide picture keeps its middle
        square = image.copy((image.width() - side) // 2, (image.height() - side) // 2, side, side)
        small = square.scaled(204, 204, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        return cls(key, QPixmap.fromImage(small), art.blurred(square), art.cover_palette(square, accent))


@dataclass
class Tip:
    """Something Jarvis says on his own, with what can be done about it."""
    kind: str
    title: str
    text: str
    icon: str = "bell"
    tones: tuple = ("#8b5cf6", "#5b3fd6")
    buttons: tuple = ()                                   # (key, label), the first one stands out
    act: Optional[Callable[[str], None]] = None           # called with the key of the button
    left: float = TIP_SECONDS                             # counts only while it can be read
    party: tuple = ()                                     # colours of confetti, for good news
    badge: Optional[Callable] = None                      # draws (p, centre, size, age, t) in place of the icon
    stage: Optional[Callable] = None                      # draws (p, rect, age) in place of everything, ``effects.GOAL_SIZE``
    sound: str = "aviso"
    age: float = 0.0                                      # seconds on show


# ── background workers ──────────────────────────────────────────────────

class _BeatWorker(QThread):
    """Listens to how loud the music program plays, and leaves the pulse in ``value``."""

    STEP = 0.033

    def __init__(self, program: str = "spotify"):
        super().__init__()
        self.program = program
        self.value, self._stop = 0.0, False
        self.heard = False           # there is a real sound to follow

    def stop(self) -> None:
        self._stop = True

    def run(self):
        from jarvis.utils.windows_pc import get_pc_backend

        average = 0.0
        try:
            level = get_pc_backend().sound_meter(self.program)
            while not self._stop:
                now = level()
                self.heard = now is not None
                now = now or 0.0
                average += (now - average) * 0.06
                push = max(0.0, now - average * 0.92) / max(0.08, average * 0.55)  # louder than the song has been
                self.value = max(min(1.0, push), self.value * 0.8)
                _time.sleep(self.STEP)
        except Exception as exc:
            debug_log(f"beat unavailable ({type(exc).__name__})", "desktop")
        self.value, self.heard = 0.0, False


class _VolumeWorker(QThread):
    """Follows the volume of the PC, and tells when a loud sound breaks a silence."""

    moved = pyqtSignal(float, bool)        # level 0 to 1, muted
    burst = pyqtSignal()
    STEP, HUSH, LOUD = 0.12, 8.0, 0.4      # seconds between looks, silence before a fright, how loud

    def __init__(self):
        super().__init__()
        self._stop = False
        self.level: Optional[float] = None
        self.muted = False

    def stop(self) -> None:
        self._stop = True

    def run(self):
        from jarvis.utils.windows_pc import get_pc_backend

        known, hushed, read, opened = None, 0.0, None, 0.0
        while not self._stop:
            try:
                if read is None or _time.monotonic() - opened > 6:  # another device may be in use by now
                    read, known, opened = get_pc_backend().speakers(), None, _time.monotonic()
                    if read is None:
                        return
                level, muted, peak = read()
                self.level, self.muted = level, muted
            except Exception as exc:  # the headphones were unplugged: look for the speakers again
                debug_log(f"volume not read ({type(exc).__name__})", "desktop")
                read = None
                self._rest(3.0)
                continue
            if known is not None and (abs(level - known[0]) > 0.004 or muted != known[1]):
                self.moved.emit(level, muted)
            known = (level, muted)
            if peak > self.LOUD and hushed >= self.HUSH:
                self.burst.emit()
            hushed = hushed + self.STEP if peak < 0.02 else 0.0
            self._rest(self.STEP)

    def _rest(self, seconds: float) -> None:
        end = _time.monotonic() + seconds
        while not self._stop and _time.monotonic() < end:
            _time.sleep(min(self.STEP, seconds))


class _LyricWorker(QThread):
    """Fetch the lyrics of one song into the book."""

    def __init__(self, book: LyricBook, info: MusicInfo):
        super().__init__()
        self._book, self._song = book, (info.title, info.artist, info.duration_ms)

    def run(self):  # pragma: no cover - network
        self._book.fetch(*self._song)


class _WeatherWorker(QThread):
    """Fetch the weather for the configured city or the detected location."""

    done = pyqtSignal(object)

    def run(self):  # pragma: no cover - network
        try:
            from jarvis.config import load_settings
            from jarvis.utils.briefing import fetch_weather

            self.done.emit(fetch_weather(load_settings()))
        except Exception as exc:
            debug_log(f"notch weather failed ({type(exc).__name__})", "desktop")
            self.done.emit(None)


class _PcPollWorker(QThread):
    """Read the Spotify window title and the full-screen state off the GUI thread."""

    done = pyqtSignal(object, bool, str)   # song, full screen, program in front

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
        try:
            front = backend.foreground_program() if fullscreen else ""
        except Exception:
            front = ""
        self.done.emit(track, fullscreen, front)


class _VideoWorker(QThread):
    """Read the video playing in the browser, with its picture when it is a new one, or send it a command."""

    done = pyqtSignal(object, object)      # Video or None, picture bytes or None
    refused = pyqtSignal()
    _pictures: Dict[str, bytes] = {}       # only the last one

    def __init__(self, command: Optional[tuple] = None):
        super().__init__()
        self._command = command

    def run(self):
        from jarvis.utils.windows_pc import get_pc_backend

        try:
            reader = get_pc_backend().video()
            if reader is None:
                self.done.emit(None, None)
                return
            if self._command is not None and not reader.command(*self._command):
                self.refused.emit()
            elif self._command is not None:
                _time.sleep(0.35)  # the browser takes a moment to report the change
            video = reader.now()
            picture = None
            if video is not None:
                key = f"{video.app}|{video.title}"
                picture = _VideoWorker._pictures.get(key)
                if picture is None:
                    picture = reader.picture(video)
                    if picture:
                        _VideoWorker._pictures = {key: picture}
            self.done.emit(video, picture)
        except Exception as exc:
            debug_log(f"video not read ({type(exc).__name__})", "desktop")
            self.done.emit(None, None)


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

    def snooze(self, text: str, minutes: int = 10) -> None:
        """Bring a reminder back in a while."""
        try:
            self._store().add(text, datetime.now() + timedelta(minutes=minutes))
        except Exception as exc:
            debug_log(f"reminder snooze failed ({type(exc).__name__})", "desktop")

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
    """The floating island: one drop, two while music plays."""

    MODES = ("bar", "voice", "think", "reply", "alert", "panel", "order", "tip", "fps", "volume")
    video_seen = pyqtSignal(object)        # media_sessions.Video or None, at every look
    state_seen = pyqtSignal(object)        # the JarvisState, when it changes
    volume_seen = pyqtSignal(float, bool)  # level 0 to 1, muted, when it changes
    front_seen = pyqtSignal(str, bool)     # program in front of a full screen ("" otherwise), full screen

    def __init__(self, accent: str = "#8b5cf6", hide_in_fullscreen: bool = True,
                 reminder_watcher: Optional[ReminderWatcher] = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("DXS Jarvis")
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setAccessibleName("DXS Jarvis")

        # What the app plugs in
        self.submit_fn: Optional[Callable[[str], None]] = None
        self.listen_fn: Optional[Callable[[], None]] = None
        self.open_panel_fn: Optional[Callable[[Optional[str]], None]] = None  # page key or None
        self.briefing_fn: Optional[Callable[[], None]] = None
        self.sound_fn: Callable[[str], None] = lambda name: None

        self.input = QLineEdit(self)
        self.input.setPlaceholderText("Pergunte ao Jarvis…")
        self.input.setFrame(False)
        self.input.setFont(sans(15))
        self.input.returnPressed.connect(self._submit)
        self.input.installEventFilter(self)
        self.input.hide()

        self.accent = QColor(accent if QColor(accent).isValid() else "#8b5cf6")
        self.hide_in_fullscreen = hide_in_fullscreen
        self._style_input()
        self._state_manager = get_jarvis_state()
        self._state = JarvisState.ASLEEP
        self._started = self._last_frame = _time.monotonic()

        # Physics
        self._w, self._h = Spring(BAR_H, 300, 24), Spring(BAR_H, 300, 24)
        self._r = Spring(BAR_H / 2, 300, 30)
        self._drop = Spring(0.0, 190, 17)       # falls from the top edge when it appears
        self._scale = Spring(1.0, 420, 17)      # swells near the mouse, squashes on a click
        self._split = Spring(0.0, 230, 19)      # 0: one drop, 1: the music drop is out
        self._drop_w = Spring(BAR_H, 260, 22)
        self._pull_x, self._pull_y = Spring(0.0, 330, 11), Spring(0.0, 330, 11)   # stretched by the hand
        self._grab: Optional[QPointF] = None    # where the hand took it, on the screen
        self._level = Spring(0.0, 150, 9)       # the liquid of the volume
        self._energy = 0.0
        self._playing = 0.0
        self._reveal = 0.0                      # rows of the open island, one after another
        self._mix: Dict[str, float] = {m: 0.0 for m in self.MODES}

        # Mouse and keyboard
        self._hovered = False
        self._near = False
        self._pinned = False          # opened by the shortcut: stays until used, Esc or a click elsewhere
        self._draft = ""
        self._hover_blocked = False   # after sending, ignore the mouse until it leaves
        self._mouse: Optional[QPointF] = None
        self._light = QPointF(0, 0)   # follows the mouse with a little delay
        self._hot: Dict[str, QRectF] = {}
        self._lift: Dict[str, float] = {}
        self._ripple: Optional[tuple] = None
        self._dress: Optional[tuple] = None     # (theme before, theme now, when it changed)
        self._flip: Optional[tuple] = None      # (cover before, when it changed)
        self._shown_cover = Cover()

        # What there is to show
        self._alert_text: Optional[str] = None
        self._alert_until = self._alert_started = 0.0
        self._reply: Optional[dict] = None
        self._pending: Optional[dict] = None
        self._sheet: Optional[QWidget] = None   # something to confirm, shown inside the island
        self._sheet_open = False
        self._track: Optional[str] = None
        self._api_music: Optional[MusicInfo] = None
        self._song_cover, self._video_cover = Cover(), Cover()
        self.video_on = self.video_in_fullscreen = False   # the app turns them on, from the config
        self._video: Optional[MusicInfo] = None            # playing or paused in the browser
        self._video_last = False                           # the video was the last thing playing
        self._video_worker: Optional[_VideoWorker] = None
        self._over_video = False                           # staying over a video in full screen
        self.fps_text = ""                                 # shown alone over a game while there is a number
        self._over_game = False
        self.game_in_front = False                         # a game covers the screen: read less, less often
        self._resting = 0                                  # polls left out since
        self.on_stage = False                              # the words of the song are on the whole screen
        self.live_since: Optional[float] = None            # on the air since (monotonic)
        self._last_song = ""
        self._announce_until = 0.0
        self._weather: Optional[dict] = None
        self._upcoming = None
        self._clock = ["", "", 0.0]   # previous, current, when it changed
        self._panel_open = False
        self._suppressed_by_fullscreen = False
        self._wants_visible = False
        self._tray_menu: Optional[QMenu] = None
        self._shadows: Dict[str, tuple] = {}
        self._cost = 0.0              # seconds one frame takes to paint

        self._reminders = reminder_watcher
        if self._reminders is not None:
            self._reminders.due.connect(self.show_alert)

        def timer(ms: int, *slots, once: bool = False) -> QTimer:
            made = QTimer(self)
            made.setInterval(ms)
            made.setSingleShot(once)
            for slot in slots:
                made.timeout.connect(slot)
            return made

        # Owned by the island, so none fires after it is gone
        self._focus_timer = timer(180, lambda: self.input.setFocus(Qt.FocusReason.ShortcutFocusReason), once=True)
        self._intent_timer = timer(110, self._open_on_hover, once=True)
        self._collapse_timer = timer(320, self._on_leave_settled, once=True)
        self._frame_timer = timer(CALM_MS, self._on_frame)
        self._frame_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._slow_timer = timer(1500, self._on_slow_tick)
        self._spotify_timer = timer(3000, self._poll_spotify)
        self._video_timer = timer(1500, self._poll_video)
        self._weather_timer = timer(20 * 60 * 1000, self.refresh_weather)
        self._refresh_soon = timer(800, self._on_slow_tick, self._poll_spotify, once=True)
        self._first_poll = timer(1200, self._poll_spotify, self.refresh_weather, once=True)

        # Clothes, lyrics and what Jarvis says on his own
        self._theme_choice, self._scene_theme = "auto", ""
        self.lyrics_on = False      # the app turns it on, from the config
        self._book = LyricBook()
        self._lyric_worker: Optional[_LyricWorker] = None
        self._lyric_asked: Dict[tuple, float] = {}
        self._tips: List[Tip] = []
        self.pet_on = self.beat_on = False   # the app turns them on too
        self.pet_quiet = False               # a scene put him to sleep
        self.pet_wear = "auto"
        self.pet_stage = 2
        self.gaming = False                  # the scene of the game is on
        self.leaves = ""                     # when the work day ends, "HH:MM"
        self._life = pet.PetLife()
        self._joy = self._fright = 0.0
        self.volume_on = False               # the app turns it on, from the config
        self._volume_worker: Optional[_VolumeWorker] = None
        self._volume_until, self._muted = 0.0, False
        self._beat = 0.0
        self._beat_worker: Optional[_BeatWorker] = None

        self._pc_worker: Optional[_PcPollWorker] = None
        self._spotify_worker: Optional[_SpotifyNowWorker] = None
        self._weather_worker: Optional[_WeatherWorker] = None
        self._place()

    # ── public API ───────────────────────────────────────────────────
    def show(self) -> None:  # noqa: D401 - Qt override
        if not self._wants_visible:  # comes in as a falling drop that opens up
            self._drop.value, self._drop.velocity = -70.0, 0.0
            self._w.value = self._h.value = BAR_H
            self._split.value = 0.0
            self._mix = {m: 0.0 for m in self.MODES}
        self._wants_visible = True
        if not self._suppressed_by_fullscreen:
            super().show()
            self.raise_()
        if not self._frame_timer.isActive():
            self._last_frame = _time.monotonic()
            for timer in (self._frame_timer, self._slow_timer, self._spotify_timer, self._video_timer, self._weather_timer,
                          self._first_poll):
                timer.start()

    def hide(self) -> None:  # noqa: D401 - Qt override
        self._wants_visible = False
        super().hide()

    def set_tray_menu(self, menu: QMenu) -> None:
        self._tray_menu = menu

    def show_alert(self, text: str, seconds: float = 20.0) -> None:
        """Open with a reminder until it is answered or times out."""
        self._alert_text = " ".join((text or "").split())
        self._alert_started = _time.monotonic()
        self._alert_until = self._alert_started + seconds
        self._ensure_visible_for_event()
        self.update()

    def show_reply(self, heard: str, reply: str) -> None:
        """What was heard and Jarvis's answer, word by word."""
        reply = " ".join((reply or "").split())
        if not reply:
            return
        now = _time.monotonic()
        self._pending = None
        self._reply = {"heard": " ".join((heard or "").split()), "text": reply,
                       "start": now, "until": now + reading_seconds(reply)}
        self._ensure_visible_for_event()
        self.update()

    def show_tip(self, tip: Tip) -> None:
        """Queue something to say. A newer one of the same kind takes its place."""
        self._tips = [old for old in self._tips if old.kind != tip.kind] + [tip]
        self.update()

    def drop_tip(self, kind: str) -> None:
        self._tips = [tip for tip in self._tips if tip.kind != kind]

    def set_theme(self, choice: str) -> None:
        """The configured theme ("auto" follows the calendar)."""
        self._theme_choice = choice
        self.update()

    def set_scene_theme(self, theme: str) -> None:
        """A scene dresses the island until another one, "" gives the configured theme back."""
        self._scene_theme = theme
        self.update()

    @property
    def theme(self) -> str:
        chosen = self._scene_theme or theme_for(self._theme_choice, datetime.now())
        return themes.weather_look(self._weather) if chosen == "clima" else chosen

    def _wear_theme(self, now: float) -> None:
        """Notice that the theme changed, whatever changed it."""
        theme = self.theme
        if self._dress is None:
            self._dress = (theme, theme, -99.0)
        elif self._dress[1] != theme:
            self._dress = (self._dress[1], theme, now)

    def _dressing(self) -> float:
        """How far the new theme got, 1 when it is all there."""
        return 1.0 if self._dress is None else min(1.0, (_time.monotonic() - self._dress[2]) / effects.THEME_SECONDS)

    def _notice_cover(self, now: float) -> None:
        cover = self._cover()
        if cover.key != self._shown_cover.key:
            self._flip, self._shown_cover = (self._shown_cover, now), cover

    def _flipping(self) -> float:
        return 1.0 if self._flip is None else min(1.0, (_time.monotonic() - self._flip[1]) / effects.SONG_SECONDS)

    def pc_volume(self) -> float:
        """The volume of the PC as last read, half when it cannot be read."""
        level = self._volume_worker.level if self._volume_worker is not None else None
        return 0.5 if level is None else level

    def show_volume(self, level: float, muted: bool) -> None:
        """The volume of the PC changed: the island fills up to it."""
        if self._mode() != "volume":
            self._level.value = self._level.target if self._volume_until else level
        self._level.target, self._muted = level, muted
        self.volume_seen.emit(level, muted)
        self._volume_until = _time.monotonic() + VOLUME_SECONDS
        self.update()

    def startle(self) -> None:
        """A loud noise out of nowhere. Not twice in a row."""
        if self.pet_on and self._fright <= -FRIGHT_REST:
            self._fright = pet.STARTLE_SECONDS

    def cheer(self) -> None:
        """Pingo is happy for a moment."""
        self._joy = pet.JOY_SECONDS

    def open_composer(self, draft: str = "") -> None:
        """Open the island ready to type (global shortcut or a shortcut button)."""
        self._pinned = True
        self._hover_blocked = False
        self._draft = draft
        if draft:
            self.input.setText(draft)
        self._ensure_visible_for_event()
        self.activateWindow()
        self.raise_()
        self._focus_timer.start()

    def open_sheet(self, sheet: QWidget) -> None:
        """Show ``sheet`` inside the island until ``close_sheet``. Its height leads the island's."""
        if self._sheet is not sheet:
            if self._sheet is not None:
                self._sheet.hide()
            self._sheet = sheet
            sheet.setParent(self)
            sheet.hide()
        self._sheet_open = True
        self._reply = self._pending = None
        self.close_composer()
        self._ensure_visible_for_event()
        self.activateWindow()
        self.raise_()

    def close_sheet(self) -> None:
        self._sheet_open = False
        self._hover_blocked = True
        if self._sheet is not None:
            self._sheet.hide()

    def close_composer(self) -> None:
        self._pinned = False
        self.input.clearFocus()
        if not self._near:
            self._hovered = False

    def set_panel_open(self, is_open: bool) -> None:
        """While the DXS panel is open the island stays small above it."""
        self._panel_open = bool(is_open)
        if is_open:
            self._hovered = False
            self.close_composer()

    def music_snapshot(self):
        """(MusicInfo or None, cover QPixmap or None, cover colour), paused songs included."""
        info = self._player_info()
        picture = self._cover().picture if info is not None else None
        return info, picture, QColor(self._palette(True)[0])

    def weather_snapshot(self) -> Optional[dict]:
        return dict(self._weather) if self._weather else None

    def volume_snapshot(self) -> Tuple[Optional[float], bool]:
        """(level 0 to 1 or None when nobody reads it, muted)."""
        worker = self._volume_worker
        return (worker.level, worker.muted) if worker is not None else (None, False)

    def song_on_stage(self) -> tuple:
        """(the song with words to follow or None, its ``Cover``)."""
        info = self._sung() or self._player_info()
        return info, self._cover() if info is not None else None

    def song_lines(self) -> Optional[list]:
        """The words of that song, [] when it has none, None while they are being looked up."""
        info = self._sung()
        if info is None or not info.duration_ms:
            return []
        found = self._book.known(info.title, info.artist)
        if found is None:
            self._ask_lyrics(True)
            if self._lyric_worker is None or not self._lyric_worker.isRunning():
                return []  # it could not be reached; tried again a minute later
        return found

    def press_media(self, action: str) -> None:
        from jarvis.utils.windows_pc import PcControlError, get_pc_backend

        if self._shows_video():
            self._command_video(action)
            return
        try:
            get_pc_backend().media_key(action)
        except PcControlError as exc:
            debug_log(f"notch media key failed: {exc}", "desktop")
        if action == "play_pause" and self._api_music is not None:  # answer at once, confirm later
            now = _time.monotonic()
            self._api_music.progress_ms = self._api_music.position_ms(now)
            self._api_music.fetched_at = now
            self._api_music.playing = not self._api_music.playing
        self._refresh_soon.start()

    def set_accent(self, accent: str) -> None:
        if QColor(accent).isValid():
            self.accent = QColor(accent)
            self._style_input()
            if self._sheet is not None:
                self._sheet.set_accent(accent)
            self.update()

    def shape_size(self) -> tuple:
        return int(round(self._w.value)), int(round(self._h.value))

    def snap(self) -> None:
        """Jump straight to the current targets (tests, previews)."""
        self._state = self._state_manager.state
        self._update_targets()
        for spring in self._springs():
            spring.snap()
        mode = self._mode()
        self._mix = {m: 1.0 if m == mode else 0.0 for m in self.MODES}
        self._reveal = 1.0 if mode in ("panel", "alert", "tip") else 0.0
        self._playing = 1.0 if self._music_info() else 0.0
        self._energy = 1.0 if self._state in _VOICE_STATES + _BUSY_STATES else 0.0
        self._tick_clock(0.0)
        self._place()
        self._layout_input()

    # ── talking to Jarvis ────────────────────────────────────────────
    def _submit(self) -> None:
        text = self.input.text().strip()
        if text:
            self.input.clear()
            self._ask(text)

    def _ask(self, text: str) -> None:
        self._dismiss()
        now = _time.monotonic()
        self._pending = {"heard": text, "start": now, "until": now + 90}
        self._reply = None
        if self.submit_fn is not None:
            self.submit_fn(text)
        else:
            self.show_reply(text, "O Jarvis ainda não está pronto pra conversar.")

    def _listen(self) -> None:
        self._dismiss()
        if self.listen_fn is not None:
            self.listen_fn()

    def _dismiss(self) -> None:
        """Close and stay closed until the mouse leaves and comes back."""
        self._pinned = False
        self._hovered = False
        self._hover_blocked = True
        self.input.clearFocus()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.input and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.input.clear()
            self._dismiss()
            return True
        if obj is self.input and event.type() == QEvent.Type.FocusOut:
            self._pinned = False
            if self.input.text() == self._draft:  # nothing was added to the suggestion
                self.input.clear()
        return super().eventFilter(obj, event)

    def _composing(self) -> bool:
        return self._pinned or self.input.hasFocus() or bool(self.input.text().strip())

    def _style_input(self) -> None:
        self.input.setStyleSheet(
            f"QLineEdit {{ background: transparent; border: none; color: {INK};"
            f" selection-background-color: {self.accent.name()}; }}")

    # ── modes and targets ────────────────────────────────────────────
    def _alert_active(self) -> bool:
        return self._alert_text is not None and _time.monotonic() < self._alert_until

    def _reply_active(self) -> bool:
        now = _time.monotonic()
        return ((self._pending is not None and now < self._pending["until"])
                or (self._reply is not None and now < self._reply["until"]))

    def _video_plays(self) -> bool:
        return self.video_on and self._video is not None and self._video.playing

    def _shows_video(self) -> bool:
        """What the player shows is the video, not the song."""
        if self._video is None or not self.video_on:
            return False
        song = (self._api_music is not None and self._api_music.playing) or bool(self._track)
        return self._video.playing or (not song and self._video_last)

    def _cover(self) -> Cover:
        return self._video_cover if self._shows_video() else self._song_cover

    def _music_info(self) -> Optional[MusicInfo]:
        """What plays right now. A video being watched comes before the music."""
        if self._video_plays():
            return self._video
        if self._api_music is not None and self._api_music.playing:
            return self._api_music
        if self._track:
            artist, _, title = self._track.partition(" - ")
            return MusicInfo(title=title or artist, artist=artist if title else "")
        return None

    def _player_info(self) -> Optional[MusicInfo]:
        """What the player shows: the song playing or the one that was paused."""
        return self._music_info() or (self._video if self._shows_video() else self._api_music)

    def _mode(self) -> str:
        if self._alert_active():
            return "alert"
        if self._sheet_open:
            return "order"
        if self._panel_open:
            return "bar"
        if self._over_game and self.fps_text:
            return "fps"
        if self._tips and not self._composing() and not self._reply_active() and self._state not in _VOICE_STATES + _BUSY_STATES:
            return "tip"
        if (self._hovered and not self._hover_blocked) or self._composing():
            return "panel"
        if self._reply_active():
            return "reply"
        if self._state in _VOICE_STATES:
            return "voice"
        if self._state in _BUSY_STATES:
            return "think"
        return "volume" if _time.monotonic() < self._volume_until else "bar"

    def _springs(self) -> tuple:
        return self._w, self._h, self._r, self._drop, self._scale, self._split, self._drop_w, self._pull_x, self._pull_y

    def _palette(self, music: bool = False) -> List[QColor]:
        if (music or self._music_info()) and self._cover().colours:
            return self._cover().colours
        return themes.palette(self.theme) or art.companions(self.accent)

    def _bar_width(self) -> float:
        width = 14 + 24 + 10 + art.clock_width(sans(17, Weight.Bold)) + 16
        if self._weather and self._weather.get("temp") is not None:
            width += 8 + 20 + 5 + art.text_width(self._temperature(), sans(15, Weight.DemiBold))
        if self.live_since is not None:
            width += 24 + art.text_width(self._live_text(), sans(14, Weight.Bold))
        return width + (PET_W if self.pet_on else 0)

    def _live_text(self) -> str:
        return clock(int((_time.monotonic() - (self.live_since or 0)) * 1000))

    def _temperature(self) -> str:
        return f"{round(float(self._weather['temp']))}°"

    def _reply_lines(self) -> list:
        return art.lay_out(self._reply["text"], sans(16), REPLY_W - 78 - 24, 5)

    def _tip_lines(self) -> list:
        return art.lay_out(self._tips[0].text, sans(14), REPLY_W - 82 - 46, 2) if self._tips else []

    # ── lyrics ───────────────────────────────────────────────────────
    def _ask_lyrics(self, wanted: bool = False) -> None:
        """Look the song up once; a failed connection is tried again a minute later."""
        info = self._sung()
        if not (wanted or self.lyrics_on) or info is None or not (wanted or info.playing) or not info.duration_ms:
            return
        song, now = (info.title, info.artist), _time.monotonic()
        busy = self._lyric_worker is not None and self._lyric_worker.isRunning()
        if busy or self._book.known(*song) is not None or now - self._lyric_asked.get(song, -99.0) < 60:
            return
        self._lyric_asked = {song: now}
        self._lyric_worker = _LyricWorker(self._book, info)
        self._lyric_worker.start()

    def _sung(self) -> Optional[MusicInfo]:
        """The song with lyrics to follow: Spotify's, or the one in the title of a music clip."""
        if not self._shows_video():
            return self._api_music
        song = song_of(self._video.title, self._video.artist)
        return replace(self._video, title=song[1], artist=song[0]) if song else None

    def _lyric(self) -> Optional[dict]:
        """The line being sung: its rows, how much has passed, how long it is on and the rows before it."""
        info = self._sung()
        if not self.lyrics_on or info is None or not info.playing or _time.monotonic() < self._announce_until:
            return None
        lines = self._book.known(info.title, info.artist)
        if not lines:
            return None
        position = info.position_ms(_time.monotonic()) + 120  # the eye reads a little ahead
        index, passed = line_at(lines, position)
        if index < 0 or not lines[index].text or position - lines[index].start_ms > 12000:
            return None
        return {"rows": self._lyric_rows(lines[index].text), "passed": passed, "age": (position - lines[index].start_ms) / 1000,
                "before": self._lyric_rows(lines[index - 1].text) if index and lines[index - 1].text else []}

    @staticmethod
    def _lyric_rows(text: str) -> list:
        """One big row, or two smaller ones: (text, font, width)."""
        font = sans(14, Weight.DemiBold)
        width = art.text_width(text, font)
        if width <= LYRIC_W:
            return [(text, font, width)]
        font = sans(12, Weight.DemiBold)
        rows = [" ".join(word for word, _x, _start in row) for row in art.lay_out(text, font, LYRIC_W, 2)]
        return [(row, font, art.text_width(row, font)) for row in rows]

    def _panel_height(self) -> int:
        return 14 + 98 + 10 + (92 if self._player_info() else 60) + 12 + 70 + 10 + 44 + 14

    def _update_targets(self) -> None:
        mode = self._mode()
        if mode == "alert":
            size, radius = (REPLY_W, 134), 36
        elif mode == "order":
            size, radius = (self._sheet.width(), self._sheet.height()), 34
        elif mode == "panel":
            size, radius = (PANEL_W, self._panel_height()), 34
        elif mode == "fps":
            size, radius = (34 + art.text_width(self.fps_text, sans(14, Weight.Bold)), 28), 14
        elif mode == "volume":
            size, radius = (250, 46), 23
        elif mode == "tip" and self._tips[0].stage is not None:
            size, radius = effects.GOAL_SIZE, 34
        elif mode == "tip":
            rows = len(self._tip_lines())
            size, radius = (REPLY_W, 50 + 19 * rows + (46 if self._tips[0].buttons else 2)), 32
        elif mode == "reply" and self._reply is None:
            size, radius = (min(REPLY_W, max(210, 86 + art.text_width(self._pending["heard"], sans(14)))), 62), 31
        elif mode == "reply":
            heard = 20 if self._reply["heard"] else 0
            size, radius = (REPLY_W, max(72, 36 + heard + 23 * len(self._reply_lines()))), 32
        elif mode == "voice":
            size, radius = (340, 66), 33
        elif mode == "think":
            size, radius = (64 + art.text_width(STATE_LABELS[self._state], sans(15, Weight.DemiBold)), BAR_H + 4), 22
        else:
            size, radius = (self._bar_width(), BAR_H), BAR_H / 2
        self._w.target, self._h.target = float(size[0]), float(size[1])
        self._r.target = float(radius)
        info = self._music_info()
        self._split.target = 1.0 if info and mode in ("bar", "think", "volume") else 0.0
        if info and _time.monotonic() < self._announce_until:
            name = max(art.text_width(info.title, sans(14, Weight.Bold)), art.text_width(info.artist, sans(12)))
            self._drop_w.target = min(290.0, 46 + name + 54)
        else:
            lyric = self._lyric() if self._split.target else None
            self._drop_w.target = 94.0 + max(width for _, _, width in lyric["rows"]) if lyric else 76.0
        self._scale.target = 1.05 if self._near and mode == "bar" and not self._panel_open else 1.0

    # ── geometry ─────────────────────────────────────────────────────
    def _place(self) -> None:
        big = max(self._h.value, self._h.target) > 62 or max(self._w.value, self._w.target) > 380
        width, height = FULL_WINDOW if big else SMALL_WINDOW
        if big:  # a tall form of the work orders still gets its shadow
            height = max(height, int(max(self._h.value, self._h.target)) + GAP + 56)
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            self.resize(width, height)
            return
        geo = screen.geometry()
        wanted = (geo.x() + (geo.width() - width) // 2, geo.y(), width, height)
        if (self.x(), self.y(), self.width(), self.height()) != wanted:
            self.setGeometry(*wanted)

    def _rects(self) -> tuple:
        """The island and, when it is out, the music drop."""
        split = max(0.0, self._split.value)
        drop_w = BAR_H * 0.7 + (self._drop_w.value - BAR_H * 0.7) * min(1.0, split)
        shift = (DROP_GAP + self._drop_w.value) / 2 * split
        w, h = max(10.0, self._w.value), max(10.0, self._h.value)
        pull_x, pull_y = self._pull_x.value, self._pull_y.value
        w, h = max(10.0, w + abs(pull_x) * 0.5 - pull_y * 0.3), max(10.0, h + pull_y)
        main = QRectF(self.width() / 2 - w / 2 - shift + pull_x * 0.6, GAP + self._drop.value, w, h)
        if split < 0.02:
            return main, None
        left = main.right() - BAR_H * 0.95 + (BAR_H * 0.95 + DROP_GAP) * split
        return main, QRectF(left, main.top(), max(10.0, drop_w), BAR_H)

    def _inside(self, pos: QPointF) -> bool:
        """On the island, or in the air between it and the screen edge."""
        return any(r is not None and QRectF(r.left() - 2, 0, r.width() + 4, r.bottom() + 3).contains(pos)
                   for r in self._rects())

    # ── events ───────────────────────────────────────────────────────
    def _open_on_hover(self) -> None:
        if self._near:
            self._hovered = True

    def _track_mouse(self, pos: QPointF) -> None:
        self._mouse = pos
        if self._inside(pos):
            self._collapse_timer.stop()
            if not self._near:
                self._near = True
                self._light = QPointF(pos)
                self._intent_timer.start()
        else:
            self._leave()

    def _leave(self) -> None:
        if self._near:
            self._near = False
            self._intent_timer.stop()
            self._collapse_timer.start()

    def _on_leave_settled(self) -> None:
        self._hovered = False
        self._hover_blocked = False

    def enterEvent(self, event) -> None:
        self._track_mouse(event.position())
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._mouse = None
        self._leave()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event) -> None:
        self._track_mouse(event.position())
        if self._grab is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._stretch(event.globalPosition())
        hot = self._hot_at(event.position())
        self.setCursor(Qt.CursorShape.IBeamCursor if hot == "composer" else
                       Qt.CursorShape.PointingHandCursor if hot else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def _hot_at(self, pos: Optional[QPointF]) -> Optional[str]:
        """The clickable thing under the mouse; later ones are on top."""
        if pos is None:
            return None
        return next((name for name in reversed(self._hot) if self._hot[name].contains(pos)), None)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        event.accept()
        if not self._inside(event.position()):
            return
        self._scale.velocity -= 1.6
        name = self._hot_at(event.position())
        if name is not None:
            if name != "composer":
                self._ripple = (self._hot[name], _time.monotonic())
            self._act(name)
        else:
            self._grab = event.globalPosition()

    def _stretch(self, at: QPointF) -> None:
        """Follow the hand, less and less the further it goes."""
        far = at - self._grab
        self._pull_x.target = math.copysign(PULL * (1 - math.exp(-abs(far.x()) / 130)), far.x())
        self._pull_y.target = PULL * (1 - math.exp(-far.y() / 110)) if far.y() > 0 else -5 * (1 - math.exp(far.y() / 60))

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._grab is None:
            return super().mouseReleaseEvent(event)
        event.accept()
        far = event.globalPosition() - self._grab
        self._grab = None
        self._pull_x.target = self._pull_y.target = 0.0  # lets go and bounces
        if math.hypot(far.x(), far.y()) < DRAG:
            self._click()
        elif self.pet_on and math.hypot(far.x(), far.y()) > 60:
            self.startle()

    def _click(self) -> None:
        """A click on the glass itself, not on one of its buttons."""
        mode = self._mode()
        if mode == "alert":
            self._alert_until = 0.0
        elif mode == "reply":
            self._open_panel("chat")
        elif mode == "tip":
            self._act("tip:")
        elif mode == "volume":
            self._volume_until = 0.0
        elif mode not in ("panel", "order"):
            self._open_panel(None)

    def _open_panel(self, page: Optional[str]) -> None:
        self._reply = self._pending = None
        self._dismiss()
        if self.open_panel_fn is not None:
            self.open_panel_fn(page)

    def _act(self, name: str) -> None:
        if name in ("previous", "play_pause", "next"):
            self.press_media(name)
        elif name == "composer":
            self.activateWindow()
            self.input.setFocus(Qt.FocusReason.MouseFocusReason)
        elif name == "mic":
            self._listen()
        elif name == "send":
            self._submit()
        elif name in ("liked", "liked_big"):
            self._ask("toca minhas músicas curtidas")
        elif name == "remind":
            self.open_composer("me lembra de ")
        elif name in ("briefing", "weather"):
            self._dismiss()
            if self.briefing_fn is not None:
                self.briefing_fn()
        elif name == "pet":
            self.cheer()
        elif name.startswith("tip:"):
            self._hover_blocked = True
            tip = self._tips.pop(0) if self._tips else None
            if tip is not None and tip.act is not None and name != "tip:":
                try:
                    tip.act(name[4:])
                except Exception as exc:  # a click never ends the app
                    debug_log(f"tip action failed ({type(exc).__name__}: {exc})", "desktop")
        elif name in ("done", "snooze"):
            if name == "snooze" and self._reminders is not None and self._alert_text:
                self._reminders.snooze(self._alert_text, SNOOZE_MINUTES)
            self._alert_until = 0.0
            self._hover_blocked = True
        else:
            self._open_panel({"tasks": "tasks", "cover": "music"}.get(name))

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

    def _ensure_visible_for_event(self) -> None:
        if self._wants_visible and not self.isVisible():
            QWidget.show(self)

    # ── time ─────────────────────────────────────────────────────────
    def _on_frame(self) -> None:
        now = _time.monotonic()
        dt = max(0.0, min(0.05, now - self._last_frame))
        self._last_frame = now
        self.advance(dt)
        smooth = max(FAST_MS, round(self._cost * 2200))  # never more than half of one core
        pace = HIDDEN_MS if not self.isVisible() else smooth if self._moving() else max(MUSIC_MS if self._music_info() or self.theme != "padrao" else CALM_MS, smooth)
        if self._frame_timer.interval() != pace:
            self._frame_timer.setInterval(pace)
        if self.isVisible():
            self.update()

    def _moving(self) -> bool:
        """Something needs a high frame rate right now."""
        return (self._mode() != "bar" or self._near or self._ripple is not None
                or _time.monotonic() - self._clock[2] < 1.0 or self._dressing() < 1 or self._flipping() < 1
                or (self.pet_on and (self._life.act or self._fright > 0 or self._joy > 0))
                or any(abs(s.target - s.value) > 0.004 * max(1.0, abs(s.target)) or abs(s.velocity) > 0.05
                       for s in self._springs()))

    def _tick_clock(self, now: float) -> None:
        text = datetime.now().strftime("%H:%M")
        if text != self._clock[1]:
            self._clock = [self._clock[1] or text, text, now if self._clock[1] else 0.0]

    def advance(self, dt: float) -> None:
        """One animation step (springs, fades, expiry of alerts and replies)."""
        now = _time.monotonic()
        state, self._state = self._state, self._state_manager.state
        if state != self._state:
            self.state_seen.emit(self._state)
        if self._alert_text and not self._alert_active():
            self._alert_text = None
        if self._pending is not None and now >= self._pending["until"]:
            self._pending = None
        if self._reply is not None and now >= self._reply["until"]:
            self._reply = None
        self._tick_clock(now)
        self._update_targets()
        for spring in (*self._springs(), self._level):
            spring.step(dt)
        self._wear_theme(now)
        self._notice_cover(now)
        mode = self._mode()
        for name in self.MODES:  # the old content leaves faster than the new one arrives
            goal = 1.0 if name == mode else 0.0
            self._mix[name] += (goal - self._mix[name]) * (1 - math.exp(-dt * (11 if goal else 24)))
            if abs(goal - self._mix[name]) < 0.004:
                self._mix[name] = goal
        if mode == "tip":
            tip = self._tips[0]
            if not tip.age and tip.sound:
                self.sound_fn(tip.sound)
            tip.age += dt
            if not self._near:
                tip.left -= dt
                if tip.left <= 0:
                    self._tips.pop(0)
        opened = mode in ("panel", "alert", "tip")
        self._reveal = min(1.0, self._reveal + dt * 1.9) if opened else max(0.0, self._reveal - dt * 7)
        active = 1.0 if self._state in _VOICE_STATES + _BUSY_STATES or self._pending else 0.0
        self._energy += (active - self._energy) * (1 - math.exp(-dt * 6))
        self._joy = max(0.0, self._joy - dt)
        self._fright = max(-FRIGHT_REST, self._fright - dt)
        if self.pet_on:
            self._life.step(dt, mode == "bar" and not self._near and self._pet_mood() in ("calm", *pet.PetLife.ACTS))
        self._follow_beat()
        self._follow_volume()
        self._playing += ((1.0 if self._music_info() else 0.0) - self._playing) * (1 - math.exp(-dt * 5))
        faint = 0.62 if self._over_video and mode == "bar" and not self._near else 1.0  # out of the way of the picture
        if abs(self.windowOpacity() - faint) > 0.01 and self.windowOpacity() > 0.05:  # 0 is the helper taking a picture
            self.setWindowOpacity(self.windowOpacity() + (faint - self.windowOpacity()) * min(1.0, dt * 6 + 0.02))
        if self._mouse is not None:
            self._track_mouse(self._mouse)  # the island moves under a still mouse
            follow = 1 - math.exp(-dt * 13)
            self._light += (self._mouse - self._light) * follow
        if self._ripple is not None and now - self._ripple[1] > 0.6:
            self._ripple = None
        self._place()
        self._layout_input()
        self._layout_sheet()

    def _follow_beat(self) -> None:
        """The listener runs only while there is a pulse to show."""
        wanted = (self.on_stage or self.beat_on and self.isVisible()) and self._music_info() is not None
        running = self._beat_worker is not None and self._beat_worker.isRunning()
        program = (self._video.program if self._shows_video() else "") or "spotify"
        if running and (not wanted or self._beat_worker.program != program):
            self._beat_worker.stop()  # a new one starts once this is gone
        elif wanted and not running:
            self._beat_worker = _BeatWorker(program)
            self._beat_worker.start()
        self._beat = self._beat_worker.value if wanted and running else 0.0

    def _follow_volume(self) -> None:
        wanted = self.volume_on and not self.game_in_front
        if wanted and self._volume_worker is None:
            self._volume_worker = _VolumeWorker()
            self._volume_worker.moved.connect(self.show_volume)
            self._volume_worker.burst.connect(self.startle)
            self._volume_worker.start()
        elif not wanted and self._volume_worker is not None:
            self._volume_worker.stop()
            if self._volume_worker.isFinished():
                self._volume_worker = None

    def stop_listening_to_music(self) -> None:
        """Before the app ends: the listeners must be gone first."""
        self.beat_on = self.volume_on = False
        if self._volume_worker is not None:
            self._volume_worker.stop()
            self._volume_worker.wait(1500)
        if self._beat_worker is not None and self._beat_worker.isRunning():
            self._beat_worker.stop()
            self._beat_worker.wait(1500)

    def _pet_mood(self) -> str:
        return pet.mood(datetime.now(), music=self._music_info() is not None, listening=self._state in _VOICE_STATES,
                        thinking=self._state in _BUSY_STATES or self._pending is not None, joy=self._joy, quiet=self.pet_quiet, near=self._near,
                        startled=self._fright, watching=self._video_plays() and self._sung() is None, act=self._life.act)

    def _pet_wears(self) -> str:
        temp = (self._weather or {}).get("temp")
        return pet.dressed(self.pet_wear, datetime.now(), theme=self.theme, temp=temp, gaming=self.gaming, leaves=self.leaves)

    def _paint_pet(self, p: QPainter, foot: QPointF, scale: float, t: float) -> None:
        look = look_y = 0.0
        if self._mouse is not None:
            look = max(-1.0, min(1.0, (self._mouse.x() - foot.x()) / 90))
            look_y = max(-0.6, min(0.9, (self._mouse.y() - foot.y() + 14) / 80))
        colours = themes.palette(self.theme) or art.companions(self.accent)  # his own colours, whatever plays
        if self.theme in ("natal", "carnaval"):
            colours = colours[1:] + colours[:1]
        how, k = self._pet_mood(), self._life.k
        if how == "startle":
            k = 1 - self._fright / pet.STARTLE_SECONDS
        elif how == "walk":
            look = -1.0 if k < 0.5 else 1.0
        pet.paint(p, foot, scale, t, colours, how, self._pet_wears(), self._beat, look, look_y, self.pet_stage, k)

    def _swings(self) -> bool:
        """He is hanging under the island, outside the glass."""
        return self.pet_on and self._mode() == "bar" and self._pet_mood() == "swing"

    def _paint_swing(self, p: QPainter, main: QRectF, t: float) -> None:
        k = self._life.k
        out = art.ease_out(min(1.0, k * 7, (1 - k) * 7))
        p.save()
        p.setClipRect(QRectF(main.left() - 30, main.bottom() + 1, main.width() + 60, 90))
        self._paint_pet(p, QPointF(main.center().x() + self._bar_width() / 2 - 40, main.bottom() + (pet.CORD + 26) * out), 1.0, t)
        p.restore()

    def _layout_sheet(self) -> None:
        """The sheet comes in once the glass is almost at its size."""
        if self._sheet is None:
            return
        main, _ = self._rects()
        self._sheet.move(int(main.center().x() - self._sheet.width() / 2), int(main.top()))
        show = self._mode() == "order" and abs(self._h.target - self._h.value) < 26 and self._w.value > self._w.target - 40
        if show and self._sheet.isHidden():
            self._sheet.show()
            arrive(self._sheet, duration_ms=300, dy=12)
            self._sheet.focus_first()
        elif self._mode() != "order" and not self._sheet.isHidden():
            self._sheet.hide()

    def _layout_input(self) -> None:
        box = self._composer_rect()
        show = self._mode() == "panel" and self._row(3) > 0.9
        if show:
            self.input.setGeometry(int(box.left() + 44), int(box.top() + 6), int(box.width() - 132), int(box.height() - 12))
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

    def _on_pc_polled(self, track, fullscreen: bool, front: str = "") -> None:
        self._track = track
        self._notice_song()
        busy = self._alert_active() or self._reply_active() or self._sheet_open
        watching = bool(fullscreen and self.video_in_fullscreen and self._video_plays() and self._video.program
                        and self._video.program in front.replace("/", "\\").rsplit("\\", 1)[-1].lower())
        self._over_video = watching
        self._over_game = bool(fullscreen and not watching and self.fps_text and not busy)
        self.game_in_front = bool(fullscreen and not watching and (not front or is_game(front)))
        self.front_seen.emit("" if watching else front, bool(fullscreen))
        suppress = bool(fullscreen and self.hide_in_fullscreen and not busy and not watching and not self._over_game)
        if suppress != self._suppressed_by_fullscreen:
            self._suppressed_by_fullscreen = suppress
            if suppress:
                QWidget.hide(self)
            elif self._wants_visible:
                QWidget.show(self)
        if self.isVisible():
            self.raise_()

    def _notice_song(self) -> None:
        """A new song stretches its drop to say its name."""
        info = self._music_info()
        name = info.title if info else ""
        if name and name != self._last_song:
            self._announce_until = _time.monotonic() + ANNOUNCE_SECONDS
        if name:
            self._last_song = name

    def _rests(self) -> bool:
        """With a game in front only one look in four is taken."""
        self._resting = self._resting + 1 if self.game_in_front else 0
        return self._resting % 4 != 0

    # ── the video in the browser ─────────────────────────────────────
    def _poll_video(self) -> None:
        if not self.video_on:
            self._video = None
        if self._rests() or not self.video_on:
            return
        if self._video_worker is None or not self._video_worker.isRunning():
            self._start_video(None)

    def _start_video(self, command: Optional[tuple]) -> None:
        self._video_worker = _VideoWorker(command)
        self._video_worker.done.connect(self._on_video)
        self._video_worker.refused.connect(self._video_refused)
        self._video_worker.start()

    def _command_video(self, action: str) -> None:
        """The player's buttons: jump ten seconds, or play and pause."""
        jump = {"previous": -10, "next": 10}.get(action)
        if self._video_worker is not None and self._video_worker.isRunning():
            self._video_worker.wait(400)
        now = _time.monotonic()
        self._video.progress_ms, self._video.fetched_at = self._video.position_ms(now), now  # answer at once, confirm later
        if jump is None:
            self._video.playing = not self._video.playing
        else:
            self._video.progress_ms = max(0, min(self._video.duration_ms, self._video.progress_ms + jump * 1000))
        self._start_video(("toggle", 0) if jump is None else ("jump", jump))

    def _video_refused(self) -> None:
        self.show_tip(Tip("video", "Esse site não deixa", "O player dele não aceita comando de fora.", "play", ("#ff5c8a", "#d93a9b"), (("ok", "Beleza"),), None, 5.0))

    def _on_video(self, video, picture) -> None:
        """What the worker read: a ``media_sessions.Video`` or None."""
        self.video_seen.emit(video)
        song = (self._api_music is not None and self._api_music.playing) or bool(self._track)
        if video is None or not self.video_on:
            self._video, self._video_last = None, False
            return
        self._video = MusicInfo(video.title, video.channel, video.position_ms, video.duration_ms, video.playing, None, _time.monotonic(), video.program)
        self._video_last = video.playing or (self._video_last and not song)
        key = f"{video.app}|{video.title}"
        if picture and self._video_cover.key != key:
            self._video_cover = Cover.of(key, picture, self.accent)
        elif self._video_cover.key != key:
            self._video_cover = Cover()
        self._notice_song()
        self._ask_lyrics()

    def _poll_spotify(self) -> None:
        if self._resting % 4 or self._spotify_worker is not None and self._spotify_worker.isRunning():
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
            self._song_cover = Cover()
        elif art_bytes and info.art_url != self._song_cover.key:
            self._song_cover = Cover.of(info.art_url, art_bytes, self.accent)
        self._notice_song()
        self._ask_lyrics()

    def refresh_weather(self) -> None:
        if self._weather_worker is not None and self._weather_worker.isRunning():
            return
        self._weather_worker = _WeatherWorker()
        self._weather_worker.done.connect(self._on_weather)
        self._weather_worker.start()

    def _on_weather(self, data) -> None:
        if data:
            self._weather = data

    # ── painting ─────────────────────────────────────────────────────
    def paintEvent(self, event) -> None:
        began = _time.perf_counter()
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                         | QPainter.RenderHint.SmoothPixmapTransform)
        t = _time.monotonic() - self._started
        main, drop = self._rects()
        self._hot = {}
        # nearly invisible, so the mouse is felt in the air above the island too
        p.fillRect(QRectF(main.left(), 0, main.width(), main.top()), QColor(0, 0, 0, 1))
        scale = self._scale.value
        if abs(scale - 1) > 0.001:
            p.translate(self.width() / 2, main.top())
            p.scale(scale, scale)
            p.translate(-self.width() / 2, -main.top())
        shape = art.squircle(main, self._r.value)
        colours = self._palette()
        whole = QPainterPath(shape)
        whole.setFillRule(Qt.FillRule.WindingFill)
        if drop is not None:
            whole.addPath(art.squircle(drop, BAR_H / 2))
            neck = art.liquid_neck(main, drop)
            if neck is not None:
                whole.addPath(neck)
        self._paint_shadow(p, whole, main, drop, colours, t)
        theme, dressing = self.theme, self._dressing()
        before = self._dress[0] if dressing < 1 else theme
        self._fill_glass(p, whole, main, before)
        region = None
        if dressing < 1:  # the new theme takes over a part at a time
            region = effects.front(theme, main if drop is None else main.united(drop), dressing)
            p.save()
            p.setClipPath(region)
            self._fill_glass(p, whole, main, theme)
            p.restore()

        p.save()
        p.setClipPath(shape)
        opened = self._mix["panel"]
        light = 0.2 + (0.22 + 0.3 * self._beat) * self._playing + 0.4 * self._energy + 0.12 * opened
        art.aurora(p, main, [QColor(AMBER), QColor("#ff7a3d")] if self._mix["alert"] > 0.5 else colours, t, light)
        if self._mix["tip"] > 0.3 and self._tips and self._tips[0].party:
            themes.party(p, main, t, self._tips[0].party)
        inside = 1.0 - 0.45 * (1.0 - self._mix["bar"])
        if region is None:
            themes.inside(p, theme, main, t, inside)
        else:
            themes.inside(p, before, main, t, inside * (1 - dressing))
            p.save()
            p.setClipPath(region, Qt.ClipOperation.IntersectClip)
            themes.inside(p, theme, main, t, inside)
            p.restore()
            effects.front_light(p, theme, main, dressing)
        effects.weather(p, main, self._weather, theme, datetime.now(), t, max(self._mix["bar"], 0.6 * opened))
        effects.spill(p, main, main.right(), self._flipping(), colours)
        if self._near and self._mouse is not None:
            art.glow(p, self._light, 150, QColor("#ffffff"), 0.1)
        painters = {"bar": self._paint_bar, "voice": self._paint_voice, "think": self._paint_think,
                    "reply": self._paint_reply, "alert": self._paint_alert, "panel": self._paint_panel,
                    "tip": self._paint_tip, "fps": self._paint_fps, "volume": self._paint_volume, "order": lambda *_: None}  # the sheet is a widget of its own
        for mode, amount in self._mix.items():
            if amount > 0.01:
                p.save()
                p.setOpacity(amount)
                p.translate(0, (1 - amount) * (5 if mode in ("bar", "voice", "think") else 10))
                painters[mode](p, main, t)
                p.restore()
        p.restore()
        art.glass_edge(p, shape, main)
        p.setOpacity(dressing)
        themes.edge(p, theme, shape, main, self._r.value, t)
        if dressing < 1:
            p.setOpacity(1 - dressing)
            themes.edge(p, before, shape, main, self._r.value, t)
        p.setOpacity(1.0)
        if self._swings():
            self._paint_swing(p, main, t)
        art.comet(p, shape, main.center(), colours, t,
                  max(self._mix["think"], self._mix["reply"] if self._pending is not None else 0.0))
        if drop is not None:
            self._paint_drop(p, drop, colours, t)
        self._paint_ripple(p)
        p.end()
        self._cost += (_time.perf_counter() - began - self._cost) * 0.1

    @staticmethod
    def _fill_glass(p: QPainter, whole: QPainterPath, main: QRectF, theme: str) -> None:
        fill = QLinearGradient(main.topLeft(), main.bottomLeft())
        for stop, colour in enumerate(themes.LOOKS[theme].glass):
            fill.setColorAt(stop, QColor(colour))
        p.fillPath(whole, fill)

    def _paint_shadow(self, p: QPainter, whole: QPainterPath, main: QRectF, drop: Optional[QRectF],
                      colours: List[QColor], t: float) -> None:
        """Dark depth plus a coloured light that breathes; blurred again only when the shape changes."""
        size = (self.width(), self.height())
        key = tuple(round(v) for r in (main, drop) if r is not None for v in (r.x(), r.y(), r.width(), r.height()))
        for name, colour, blur, dy in (("dark", QColor(0, 0, 0, 165), 17, 7), ("light", QColor(AMBER) if self._mix["alert"] > 0.5 else QColor(colours[0]), 21, 4)):
            full = (size, key, colour.rgb())
            cached = self._shadows.get(name)
            if cached is None or cached[0] != full:
                cached = self._shadows[name] = (full, art.soft_shadow(size, whole, colour, blur))
            strength = 0.8
            if name == "light":
                strength = min(0.9, 0.16 + (0.22 + 0.45 * self._beat) * self._playing + 0.4 * self._energy + 0.5 * self._mix["alert"]
                               + 0.12 * self._mix["panel"])
                strength *= 0.8 + 0.2 * math.sin(t * (3.4 if self._energy > 0.5 else 1.4))
            p.setOpacity(strength)
            p.drawPixmap(-art.SHADOW_PAD, dy - art.SHADOW_PAD, cached[1])
        p.setOpacity(1.0)

    def _roll(self) -> float:
        return min(1.0, (_time.monotonic() - self._clock[2]) / 0.8) if self._clock[2] else 1.0

    def _paint_bar(self, p: QPainter, rect: QRectF, t: float) -> None:
        middle = rect.top() + BAR_H / 2 + self._pull_y.value / 2  # stays put while the island opens below it
        x = rect.center().x() - self._bar_width() / 2 + 14
        art.orb(p, QPointF(x + 12, middle), 11.5, t, self._palette(), self._energy)
        x += 34
        font = sans(17, Weight.Bold)
        x += art.rolling_text(p, x, middle + 6.0, font, self._clock[0], self._clock[1], self._roll(), QColor(INK))
        if self._weather and self._weather.get("temp") is not None:
            art.weather_mark(p, QRectF(x + 8, middle - 10, 20, 20), self._weather.get("scene") or "clear",
                             self._weather.get("is_day", True), t)
            p.setFont(sans(15, Weight.DemiBold))
            p.setPen(alpha(INK, 0.82))
            p.drawText(QPointF(x + 33, middle + 5.4), self._temperature())
        right = rect.center().x() + self._bar_width() / 2
        if self.pet_on and not self._swings():
            walked = art.ease_out(self._life.away()) if self._life.act == "walk" else 0.0
            self._paint_pet(p, QPointF(right - 27 - (self._bar_width() - 74) * walked, middle + 14), 1.0, t)
        if self.live_since is not None:  # on the air: a red light that breathes and the time
            text, font = self._live_text(), sans(14, Weight.Bold)
            x = right - (PET_W if self.pet_on else 0) - 14 - art.text_width(text, font)
            art.glow(p, QPointF(x - 10, middle), 11, QColor("#ff2d46"), 0.45 + 0.35 * math.sin(t * 3))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#ff2d46"))
            p.drawEllipse(QPointF(x - 10, middle), 4, 4)
            p.setFont(font)
            p.setPen(QColor(INK))
            p.drawText(QPointF(x, middle + 5), text)

    def _paint_volume(self, p: QPainter, rect: QRectF, t: float) -> None:
        level = 0.0 if self._muted else self._level.value
        effects.liquid(p, rect, self._level.value, self._level.velocity, t, self._palette(), self._muted)
        middle = rect.center().y()
        icon = QRectF(rect.left() + 16, middle - 10, 20, 20)
        paint_icon(p, "volume", icon, QColor("#ffffff"))
        if self._muted or level < 0.005:
            p.setPen(QPen(QColor("#ffffff"), 2.2, cap=Qt.PenCapStyle.RoundCap))
            p.drawLine(icon.topLeft() + QPointF(1, 1), icon.bottomRight() - QPointF(1, 1))
        said = "Mudo" if self._muted else f"{max(0, min(100, round(self._level.target * 100)))}%"
        p.setFont(sans(17, Weight.Bold))
        p.setPen(alpha("#000000", 0.35))
        area = rect.adjusted(0, 0, -20, 0)
        p.drawText(area.translated(0, 1), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, said)
        p.setPen(QColor("#ffffff"))
        p.drawText(area, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, said)

    def _paint_fps(self, p: QPainter, rect: QRectF, t: float) -> None:
        p.setFont(sans(14, Weight.Bold))
        p.setPen(QColor(INK))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.fps_text)

    def _paint_drop(self, p: QPainter, rect: QRectF, colours: List[QColor], t: float) -> None:
        info = self._music_info()
        amount = max(0.0, min(1.0, self._split.value * 1.6 - 0.6)) * self._playing
        shape = art.squircle(rect, BAR_H / 2)
        out = max(0.0, min(1.0, self._split.value * 2 - 0.7))  # inside the island it leaves no mark
        if out <= 0:
            return
        p.save()
        p.setOpacity(out)
        p.setClipPath(shape)
        art.aurora(p, rect, colours, t * 1.4, 0.55 + 0.5 * self._beat)
        themes.inside(p, self.theme, rect, t + 40, 0.8)
        if info is not None and amount > 0.01:
            p.setOpacity(amount)
            grown = 1.6 * self._beat
            cover = QRectF(rect.left() + 6, rect.center().y() - 14, 28, 28).adjusted(-grown, -grown, grown, grown)
            self._paint_cover(p, cover, 14, t, spinning=not self._shows_video())
            if info.duration_ms:
                ring = cover.adjusted(-1.5, -1.5, 1.5, 1.5)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(alpha("#ffffff", 0.18), 2))
                p.drawEllipse(ring)
                p.setPen(QPen(colours[0].lighter(125), 2.2, cap=Qt.PenCapStyle.RoundCap))
                p.drawArc(ring, 90 * 16, -int(360 * 16 * info.position_ms(_time.monotonic()) / info.duration_ms))
            wide = max(0.0, min(1.0, (rect.width() - 120) / 60))
            lyric = self._lyric()
            if lyric is not None:
                self._paint_lyric(p, QRectF(cover.right() + 9, rect.top(), rect.width() - 92, rect.height()), lyric, colours)
                p.setOpacity(amount)
            elif wide > 0:
                p.setOpacity(amount * wide)
                area = QRectF(cover.right() + 9, rect.top() + 4, rect.width() - 92, 17)
                art.marquee(p, area, sans(14, Weight.Bold), info.title, t, INK)
                art.marquee(p, area.translated(0, 15), sans(12), info.artist, t, alpha(INK, 0.65))
                p.setOpacity(amount)
            art.equaliser(p, QRectF(rect.right() - 31, rect.center().y() - 8, 19, 16), t, colours,
                          gain=0.45 + 1.0 * self._beat if self._beat_worker is not None and self._beat_worker.heard and self.beat_on else 1.0)
        p.restore()
        p.setOpacity(out)
        art.glass_edge(p, shape, rect)
        themes.edge(p, self.theme, shape, rect, BAR_H / 2, t)
        p.setOpacity(1.0)

    def _paint_lyric(self, p: QPainter, area: QRectF, lyric: dict, colours: List[QColor]) -> None:
        """The old line leaves upwards, the new one rises and lights up as it is sung."""
        base, k = p.opacity(), art.ease_out(lyric["age"] / 0.38)
        p.save()
        p.setClipRect(area.adjusted(-3, 3, 3, -3), Qt.ClipOperation.IntersectClip)
        for rows, dy, strength, sung in ((lyric["before"], -26 * k, 1 - k, 1.0), (lyric["rows"], 26 * (1 - k), k, lyric["passed"])):
            if strength <= 0.01:
                continue
            p.setOpacity(base * strength)
            total = sum(width for _, _, width in rows) or 1.0
            told = sung * total
            for i, (text, font, width) in enumerate(rows):
                y = area.center().y() + 5 + dy + (i - (len(rows) - 1) / 2) * 15
                p.setFont(font)
                p.setPen(alpha(INK, 0.5))
                p.drawText(QPointF(area.left(), y), text)
                lit = max(0.0, min(width, told))
                told -= width
                if lit > 0:
                    p.save()
                    p.setClipRect(QRectF(area.left() - 1, y - 16, lit + 1, 22), Qt.ClipOperation.IntersectClip)
                    p.setPen(art.blend(colours[0].lighter(160), QColor(INK), 0.65))
                    p.drawText(QPointF(area.left(), y), text)
                    p.restore()
        p.restore()
        p.setOpacity(base)

    def _paint_cover(self, p: QPainter, rect: QRectF, radius: float, t: float, spinning: bool = False) -> None:
        clip, picture, flip = art.squircle(rect, radius), self._cover().picture, self._flipping()
        p.save()
        if flip < 1:  # the old cover turns over and the new one is behind it
            wide, new = effects.turn(flip)
            picture = picture if new else self._flip[0].picture
            p.translate(rect.center())
            p.scale(wide, 1 + 0.08 * math.sin(math.pi * flip))
            p.translate(-rect.center())
        p.setClipPath(clip, Qt.ClipOperation.IntersectClip)
        if picture is not None:
            if spinning:
                p.translate(rect.center())
                p.rotate(t * 24 % 360)
                p.translate(-rect.center())
            side = max(rect.width(), rect.height()) * (1.05 if spinning else 1.0)
            target = QRectF(rect.center().x() - side / 2, rect.center().y() - side / 2, side, side)
            p.drawPixmap(target, picture, QRectF(picture.rect()))
        else:
            colours = self._palette()
            wash = QLinearGradient(rect.topLeft(), rect.bottomRight())
            wash.setColorAt(0, colours[1])
            wash.setColorAt(1, colours[0].darker(150))
            p.fillRect(rect, wash)
            side = rect.width() * 0.56
            paint_icon(p, "play" if self._shows_video() else "music", QRectF(rect.center().x() - side / 2, rect.center().y() - side / 2, side, side), INK)
        p.restore()

    def _paint_voice(self, p: QPainter, rect: QRectF, t: float) -> None:
        """Listening or speaking: the island is the voice."""
        speaking = self._state == JarvisState.SPEAKING
        art.ribbons(p, rect.adjusted(136, 5, -8, -5), t * (1.25 if speaking else 1.0), self._palette(), 0.95 if speaking else 0.7)
        art.orb(p, QPointF(rect.left() + 34, rect.center().y()), 19, t, self._palette(), 0.6)
        p.setFont(sans(15, Weight.DemiBold))
        p.setPen(QColor(INK))
        p.drawText(QRectF(rect.left() + 66, rect.top(), 160, rect.height()), Qt.AlignmentFlag.AlignVCenter,
                   STATE_LABELS[self._state].rstrip("…"))

    def _paint_think(self, p: QPainter, rect: QRectF, t: float) -> None:
        art.orb(p, QPointF(rect.left() + 24, rect.center().y()), 12.5, t, self._palette(), 1.0)
        art.shimmer_text(p, rect.adjusted(46, 0, -8, 0), sans(15, Weight.DemiBold), STATE_LABELS[self._state], t, self.accent)

    def _paint_reply(self, p: QPainter, rect: QRectF, t: float) -> None:
        now = _time.monotonic()
        colours = self._palette()
        if self._reply is None:
            if self._pending is None:
                return
            art.orb(p, QPointF(rect.left() + 32, rect.center().y()), 17, t, colours, 1.0)
            area = QRectF(rect.left() + 62, rect.top() + 11, rect.width() - 80, 20)
            art.marquee(p, area, sans(14), self._pending["heard"], t, alpha(INK, 0.6))
            art.shimmer_text(p, area.translated(0, 20), sans(15, Weight.DemiBold), "Pensando…", t, self.accent)
            return
        age = now - self._reply["start"]
        text = self._reply["text"]
        speed = max(45.0, len(text) / 3.0)
        revealing = age < len(text) / speed
        p.setOpacity(p.opacity() * min(1.0, max(0.0, self._reply["until"] - now) / 0.35))
        art.orb(p, QPointF(rect.left() + 39, rect.top() + 36), 21, t, colours, 0.75 if revealing else 0.12)
        left, y = rect.left() + 78, rect.top() + 18
        if self._reply["heard"]:
            area = QRectF(left, y - 3, REPLY_W - 78 - 24, 18)
            art.marquee(p, area, sans(13), self._reply["heard"], t, alpha(INK, 0.55))
            y += 20
        p.setFont(sans(16))
        base = p.opacity()
        for i, line in enumerate(self._reply_lines()):
            for word, x, start in line:  # every word rises into place, lit by the accent
                k = art.ease_out((age - start / speed) / 0.45)
                if k > 0:
                    p.setOpacity(base * k)
                    p.setPen(art.blend(colours[0].lighter(150), QColor(INK), k * 1.3 - 0.3))
                    p.drawText(QPointF(left + x, y + 16 + i * 23 + (1 - k) * 9), word)
        p.setOpacity(base)

    def _paint_alert(self, p: QPainter, rect: QRectF, t: float) -> None:
        age = _time.monotonic() - self._alert_started
        c = QPointF(rect.left() + 58, rect.center().y())
        amber = QColor(AMBER)
        for i in range(3):  # sound leaving the bell
            k = (age * 0.75 + i / 3) % 1
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(alpha(amber, 0.5 * (1 - k)), 1.6))
            p.drawEllipse(c, 28 + 30 * k, 28 + 30 * k)
        disc = QLinearGradient(c.x() - 28, c.y() - 28, c.x() + 28, c.y() + 28)
        disc.setColorAt(0, QColor("#ffd166"))
        disc.setColorAt(1, QColor("#ff7a3d"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(disc)
        p.drawEllipse(c, 28, 28)
        ringing = math.exp(-(age % 3.2) * 1.5)
        art.bell(p, c, 30, math.sin(age * 19) * 26 * ringing, "#241203")
        total = max(0.1, self._alert_until - self._alert_started)
        left_over = max(0.0, 1 - age / total)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(alpha("#ffffff", 0.85), 2.4, cap=Qt.PenCapStyle.RoundCap))
        p.drawArc(QRectF(c.x() - 33, c.y() - 33, 66, 66), 90 * 16, int(360 * 16 * left_over))

        x, base = rect.left() + 112, p.opacity()
        p.setOpacity(base * self._row(0))
        lines = art.lay_out(self._alert_text or "", sans(18, Weight.Bold), REPLY_W - 112 - 22, 2)
        y = rect.top() + (37 if len(lines) > 1 else 48)
        p.setPen(QColor(INK))
        p.setFont(sans(18, Weight.Bold))
        for i, line in enumerate(lines):
            p.drawText(QPointF(x, y + i * 22), " ".join(word for word, _, _ in line))
        p.setOpacity(base * self._row(1))
        for name, label, strong in (("done", "Feito", True), ("snooze", f"Daqui a {SNOOZE_MINUTES} min", False)):
            font = sans(14, Weight.Bold)
            pill = QRectF(x, rect.bottom() - 52, art.text_width(label, font) + 32, 34)
            self._hot[name] = pill
            lift = self._lifted(name)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(INK) if strong else alpha("#ffffff", 0.12 + 0.12 * lift))
            shown = pill.adjusted(-2 * lift, -lift, 2 * lift, lift)
            p.drawRoundedRect(shown, shown.height() / 2, shown.height() / 2)
            p.setFont(font)
            p.setPen(QColor("#1a1030") if strong else QColor(INK))
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, label)
            x = pill.right() + 10
        p.setOpacity(base)

    def _paint_tip(self, p: QPainter, rect: QRectF, t: float) -> None:
        if not self._tips:
            return
        tip, base = self._tips[0], p.opacity()
        if tip.stage is not None:
            tip.stage(p, rect, tip.age)
            return
        arrived = self._row(0)
        side = 44 * (0.7 + 0.3 * arrived)
        centre = QPointF(rect.left() + 42, rect.top() + 40)
        art.glow(p, centre, 40, QColor(tip.tones[0]), 0.35 + 0.1 * math.sin(t * 2.4))
        if tip.badge is not None:
            effects.sweep(p, rect, (tip.age - 0.35) / 0.8)
            tip.badge(p, centre, 42, tip.age, t)
        else:
            p.save()
            p.translate(centre)
            p.rotate(math.sin(t * 1.8) * 4 - 18 * (1 - arrived))
            app_tile(p, QRectF(-side / 2, -side / 2, side, side), tip.icon, *tip.tones)
            p.restore()
        x, width = rect.left() + 78, REPLY_W - 82 - 46
        p.setOpacity(base * arrived)
        p.setFont(sans(16, Weight.Bold))
        p.setPen(QColor(INK))
        p.drawText(QPointF(x, rect.top() + 32), elide(tip.title, 40))
        lines = self._tip_lines()
        p.setFont(sans(14))
        p.setPen(alpha(INK, 0.72))
        for i, line in enumerate(lines):
            p.drawText(QPointF(x, rect.top() + 52 + i * 19), " ".join(word for word, _, _ in line))
        close = QRectF(rect.right() - 42, rect.top() + 14, 28, 28)
        self._hot["tip:"] = close
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(alpha("#ffffff", 0.08 + 0.14 * self._lifted("tip:")))
        p.drawEllipse(close)
        paint_icon(p, "close", close.adjusted(7, 7, -7, -7), alpha(INK, 0.8))
        p.setOpacity(base * self._row(1))
        y = rect.top() + 52 + 19 * len(lines)
        for i, (key, label) in enumerate(tip.buttons):
            font = sans(13, Weight.Bold)
            pill = QRectF(x, y, art.text_width(label, font) + 28, 32)
            name = f"tip:{key}"
            self._hot[name] = pill
            lift = self._lifted(name)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(INK) if i == 0 else alpha("#ffffff", 0.12 + 0.12 * lift))
            p.drawRoundedRect(pill.adjusted(-2 * lift, -lift, 2 * lift, lift), 17, 17)
            p.setFont(font)
            p.setPen(QColor("#1a1030") if i == 0 else QColor(INK))
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, label)
            x = pill.right() + 8
        p.setOpacity(base)
        p.setBrush(Qt.BrushStyle.NoBrush)  # the time left runs around the close button
        p.setPen(QPen(QColor(tip.tones[0]), 2, cap=Qt.PenCapStyle.RoundCap))
        p.drawArc(close, 90 * 16, int(360 * 16 * max(0.0, min(1.0, tip.left / TIP_SECONDS))))

    # ── the open island ──────────────────────────────────────────────
    def _row(self, index: int) -> float:
        """How far row ``index`` has arrived; each starts a little after the one before."""
        return art.ease_out((self._reveal - 0.08 - index * 0.13) / 0.42)

    def _lifted(self, name: str) -> float:
        """0 to 1 as the mouse rests on something."""
        goal = 1.0 if self._hot_name() == name else 0.0
        value = self._lift.get(name, 0.0)
        value += (goal - value) * 0.16
        self._lift[name] = value
        return value

    def _hot_name(self) -> Optional[str]:
        if self._mouse is None or self._mode() not in ("panel", "alert", "tip"):
            return None
        return self._hot_at(self._mouse)

    def _frame_rect(self) -> QRectF:
        """The open island at its final size: content never squeezes while it grows."""
        main, _ = self._rects()
        return QRectF(main.center().x() - PANEL_W / 2, main.top(), PANEL_W, self._panel_height())

    def _composer_rect(self) -> QRectF:
        frame = self._frame_rect()
        return QRectF(frame.left() + 14, frame.bottom() - 58, frame.width() - 28, 44)

    def _paint_panel(self, p: QPainter, rect: QRectF, t: float) -> None:
        frame = self._frame_rect()
        base = p.opacity()
        x, w = frame.left() + 14, frame.width() - 28
        player_h = 92 if self._player_info() else 60
        rows = (
            (self._paint_now, QRectF(x, frame.top() + 14, w, 98)),
            (self._paint_player, QRectF(x, frame.top() + 122, w, player_h)),
            (self._paint_shortcuts, QRectF(x, frame.top() + 134 + player_h, w, 70)),
            (self._paint_composer, self._composer_rect()),
        )
        for i, (paint, area) in enumerate(rows):
            k = self._row(i)
            if k <= 0.01:
                continue
            p.save()
            p.setOpacity(base * k)
            p.translate(0, 22 * (1 - k))
            paint(p, area, t)
            p.restore()

    def _paint_now(self, p: QPainter, area: QRectF, t: float) -> None:
        now = datetime.now()
        left = QRectF(area.left(), area.top(), area.width() - 236, area.height())
        self._hot["clock"] = left
        art.rolling_text(p, left.left() + 6, left.top() + 46, tight(62), self._clock[0], self._clock[1], self._roll(), QColor(INK))
        p.setFont(sans(14, Weight.DemiBold))
        p.setPen(alpha(INK, 0.9))
        p.drawText(QPointF(left.left() + 7, left.top() + 71), date_spoken(now))
        line = QRectF(left.left() + 7, left.top() + 77, left.width() - 14, 19)
        if self._upcoming is not None:
            due = self._upcoming.due_dt
            stamp = due.strftime("%H:%M") if due.date() == now.date() else due.strftime("%d/%m %H:%M")
            p.setFont(sans(13, Weight.Bold))
            p.setPen(QColor(AMBER))
            p.drawText(line, Qt.AlignmentFlag.AlignVCenter, stamp)
            offset = art.text_width(stamp, sans(13, Weight.Bold)) + 7
            art.marquee(p, line.adjusted(offset, 0, 0, 0), sans(13), self._upcoming.text, t, alpha(INK, 0.7))
        else:
            p.setFont(sans(13))
            p.setPen(alpha(INK, 0.55))
            p.drawText(line, Qt.AlignmentFlag.AlignVCenter, "Nenhum lembrete por agora")

        tile = QRectF(area.right() - 226, area.top(), 226, area.height())
        if self.pet_on:
            self._hot["pet"] = QRectF(tile.left() - 58, area.top() + 6, 50, 62)
            self._paint_pet(p, QPointF(tile.left() - 34, area.top() + 60), 1.75, t)
        self._hot["weather"] = tile
        lift = self._lifted("weather")
        shape = art.squircle(tile, 24)
        weather = self._weather
        p.save()
        p.setClipPath(shape, Qt.ClipOperation.IntersectClip)
        if weather and weather.get("temp") is not None:
            art.sky(p, tile, weather.get("scene") or "clear", weather.get("is_day", True), t)
            shade = QLinearGradient(tile.topLeft(), tile.topRight())
            shade.setColorAt(0, QColor(8, 10, 40, 95))
            shade.setColorAt(0.75, QColor(8, 10, 40, 0))
            p.fillRect(tile, shade)
            p.setPen(QColor("#ffffff"))
            p.setFont(tight(46))
            p.drawText(QPointF(tile.left() + 14, tile.top() + 46), self._temperature())
            p.setFont(sans(14, Weight.Bold))
            p.drawText(QPointF(tile.left() + 15, tile.top() + 69), elide(weather.get("city") or "Agora", 20))
            p.setFont(sans(13))
            p.setPen(alpha("#ffffff", 0.88))
            detail = (f"{round(weather['min'])}° a {round(weather['max'])}°"
                      if weather.get("min") is not None and weather.get("max") is not None else weather.get("desc") or "")
            p.drawText(QPointF(tile.left() + 15, tile.top() + 86), detail)
        else:
            p.fillPath(shape, alpha("#ffffff", 0.07))
            art.weather_mark(p, QRectF(tile.left() + 16, tile.top() + 18, 30, 30), "cloudy", True, t)
            p.setFont(sans(14, Weight.DemiBold))
            p.setPen(QColor(INK))
            p.drawText(QPointF(tile.left() + 16, tile.top() + 72), "Buscando o clima")
        p.fillPath(shape, alpha("#ffffff", 0.1 * lift))
        p.restore()
        art.glass_edge(p, shape, tile, 0.7 + 0.5 * lift)

    def _paint_player(self, p: QPainter, tile: QRectF, t: float) -> None:
        info = self._player_info()
        colours = self._palette(music=True)
        shape = art.squircle(tile, 24)
        p.save()
        p.setClipPath(shape, Qt.ClipOperation.IntersectClip)
        p.fillPath(shape, alpha("#ffffff", 0.07))
        if info is None:
            p.setPen(QColor(INK))
            p.setFont(sans(15, Weight.Bold))
            p.drawText(QPointF(tile.left() + 18, tile.top() + 27), "Nada tocando")
            p.setFont(sans(13))
            p.setPen(alpha(INK, 0.6))
            p.drawText(QPointF(tile.left() + 18, tile.top() + 45), "Bora de música?")
            p.restore()
            art.glass_edge(p, shape, tile, 0.6)
            font = sans(14, Weight.Bold)
            pill = QRectF(tile.right() - 124, tile.center().y() - 17, 112, 34)
            self._hot["liked_big"] = pill
            grow = self._lifted("liked_big")
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(INK))
            p.drawRoundedRect(pill.adjusted(-2 * grow, -grow, 2 * grow, grow), 18, 18)
            paint_icon(p, "play", QRectF(pill.left() + 14, pill.center().y() - 8, 16, 16), "#1a1030")
            p.setFont(font)
            p.setPen(QColor("#1a1030"))
            p.drawText(pill.adjusted(36, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, "Curtidas")
            return
        blur = self._cover().blur
        if blur is not None:
            p.setOpacity(p.opacity() * 0.9)
            drift = 26 * math.sin(t * 0.23)
            side = tile.width() * 1.15
            p.drawPixmap(QRectF(tile.center().x() - side / 2 + drift, tile.center().y() - side / 2, side, side),
                         blur, QRectF(blur.rect()))
            p.setOpacity(p.opacity() / 0.9)
            p.fillRect(tile, QColor(9, 6, 18, 128))
        else:
            wash = QLinearGradient(tile.topLeft(), tile.topRight())
            wash.setColorAt(0, alpha(colours[0], 0.38))
            wash.setColorAt(1, alpha(colours[1], 0.12))
            p.fillRect(tile, wash)
        p.restore()
        art.glass_edge(p, shape, tile, 0.8)

        cover = QRectF(tile.left() + 11, tile.top() + 11, 70, 70)
        self._hot["cover"] = cover
        lift = self._lifted("cover")
        beat = 0.012 * math.sin(t * 6.3) if info.playing else -0.04
        grow = cover.width() * (beat + 0.05 * lift) / 2
        cover = cover.adjusted(-grow, -grow, grow, grow)
        art.glow(p, cover.center(), 62, colours[0], 0.4 if info.playing else 0.12)
        self._paint_cover(p, cover, 18, t)
        art.glass_edge(p, art.squircle(cover, 18), cover)

        x = tile.left() + 95
        art.marquee(p, QRectF(x, tile.top() + 11, tile.right() - 136 - x, 22), sans(17, Weight.Bold), info.title, t, INK)
        art.marquee(p, QRectF(x, tile.top() + 32, tile.right() - 136 - x, 18), sans(13), info.artist, t, alpha(INK, 0.75))
        if info.duration_ms:
            position = info.position_ms(_time.monotonic())
            track = QRectF(x, tile.bottom() - 28, tile.right() - 16 - 40 - x, 16)
            art.progress_wave(p, track, position / info.duration_ms, t, QColor("#ffffff"), 1.0 if info.playing else 0.0)
            p.setFont(sans(12, Weight.DemiBold))
            p.setPen(alpha(INK, 0.75))
            p.drawText(QRectF(tile.right() - 60, track.top() - 1, 46, 18), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       format_ms(info.duration_ms - position))
        else:
            art.equaliser(p, QRectF(x, tile.bottom() - 30, 40, 18), t, colours, 6)
        middle = tile.top() + 31
        for name, cx, r in (("previous", tile.right() - 112, 16), ("play_pause", tile.right() - 70, 21), ("next", tile.right() - 28, 16)):
            c = QPointF(cx, middle)
            self._hot[name] = QRectF(cx - r - 3, middle - r - 3, 2 * r + 6, 2 * r + 6)
            k = self._lifted(name)
            size = r * (1 + 0.1 * k)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(INK) if name == "play_pause" else alpha("#ffffff", 0.02 + 0.2 * k))
            p.drawEllipse(c, size, size)
            if name != "play_pause" and self._shows_video():
                p.setFont(sans(13, Weight.Bold))
                p.setPen(QColor(INK))
                p.drawText(self._hot[name], Qt.AlignmentFlag.AlignCenter, "-10" if name == "previous" else "+10")
                continue
            half = 10 if name == "play_pause" else 9.5
            icon = ("pause" if info.playing else "play") if name == "play_pause" else name
            paint_icon(p, icon, QRectF(cx - half, middle - half, 2 * half, 2 * half), "#1a1030" if name == "play_pause" else INK)

    def _paint_shortcuts(self, p: QPainter, area: QRectF, t: float) -> None:
        """Five little apps that grow as the mouse comes near, like a dock."""
        slot = area.width() / len(SHORTCUTS)
        reach = self._light if self._near and self._mouse is not None and area.adjusted(0, -8, 0, 8).contains(self._mouse) else None
        for i, (name, label, icon, c1, c2) in enumerate(SHORTCUTS):
            cx = area.left() + slot * (i + 0.5)
            goal = math.exp(-((reach.x() - cx) / 62) ** 2) if reach is not None else 0.0
            near = self._lift.get(f"dock{i}", 0.0)
            near += (goal - near) * 0.2
            self._lift[f"dock{i}"] = near
            wave = art.ease_out((self._row(2) * 1.6) - i * 0.12)
            side = 46 * (1 + 0.2 * near) * (0.6 + 0.4 * wave)
            tile = QRectF(cx - side / 2, area.top() + 47 - side, side, side)
            self._hot[name] = QRectF(cx - slot / 2 + 4, area.top() - 4, slot - 8, area.height() + 4)
            first, second = QColor(c1 or self.accent.lighter(125)), QColor(c2 or art.shift_hue(self.accent, 40).darker(115))
            art.glow(p, tile.center() + QPointF(0, 8), side * 0.85, first, 0.22 + 0.4 * near)
            shape = art.squircle(tile, side * 0.33)
            g = QLinearGradient(tile.topLeft(), tile.bottomRight())
            g.setColorAt(0, first)
            g.setColorAt(1, second)
            p.fillPath(shape, g)
            art.glass_edge(p, shape, tile, 1.5)
            s = side * 0.5
            box = QRectF(cx - s / 2, tile.center().y() - s / 2, s, s)
            if icon == "sun":
                p.save()
                p.translate(box.center())
                p.rotate(t * 16)
                p.translate(-box.center())
                paint_icon(p, icon, box, "#ffffff", 2.0)
                p.restore()
            else:
                paint_icon(p, icon, box, "#ffffff", 2.0)
            p.setFont(sans(12, Weight.DemiBold))
            p.setPen(alpha(INK, 0.65 + 0.35 * near))
            p.drawText(QRectF(cx - slot / 2, area.top() + 51, slot, 18), Qt.AlignmentFlag.AlignCenter, label)

    def _paint_composer(self, p: QPainter, box: QRectF, t: float) -> None:
        self._hot["composer"] = box
        shape = art.squircle(box, 22)
        focused = self.input.hasFocus()
        p.fillPath(shape, alpha("#ffffff", 0.13 if focused else 0.08))
        if focused:
            art.comet(p, shape, box.center(), self._palette(), t * 0.45, 0.9)
        else:
            art.glass_edge(p, shape, box, 0.7)
        art.orb(p, QPointF(box.left() + 23, box.center().y()), 11, t, self._palette(), 0.8 if self.input.text() else 0.1)
        if self.input.isHidden() and not self.input.text():
            p.setFont(sans(15))
            p.setPen(alpha(INK, 0.5))
            p.drawText(box.adjusted(46, 0, -90, 0), Qt.AlignmentFlag.AlignVCenter, "Pergunte ao Jarvis…")
        for name, cx in (("mic", box.right() - 60), ("send", box.right() - 22)):
            self._hot[name] = QRectF(cx - 18, box.top() + 4, 36, 36)
            k = self._lifted(name)
            r = 16.5 * (1 + 0.08 * k)
            p.setPen(Qt.PenStyle.NoPen)
            if name == "send":
                g = QLinearGradient(cx - r, box.top(), cx + r, box.bottom())
                g.setColorAt(0, self.accent.lighter(130))
                g.setColorAt(1, art.shift_hue(self.accent, 34))
                p.setBrush(g)
            else:
                p.setBrush(alpha("#ffffff", 0.1 + 0.16 * k))
            p.drawEllipse(QPointF(cx, box.center().y()), r, r)
            paint_icon(p, name, QRectF(cx - 9, box.center().y() - 9, 18, 18), "#ffffff")

    def _paint_ripple(self, p: QPainter) -> None:
        if self._ripple is None:
            return
        rect, started = self._ripple
        k = min(1.0, (_time.monotonic() - started) / 0.6)
        grow = 16 * art.ease_out(k)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(alpha("#ffffff", 0.6 * (1 - k)), 2 * (1 - k) + 0.4))
        shown = rect.adjusted(-grow, -grow, grow, grow)
        p.drawPath(art.squircle(shown, min(shown.width(), shown.height()) / 2))
