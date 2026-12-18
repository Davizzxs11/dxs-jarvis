"""DXS notch: a small bar at the top centre of the screen.

Collapsed, it shows the DXS mark, the clock and what Jarvis is doing (a
waveform while it listens or speaks). Hovering expands it into a panel with
the date, the local weather, the Spotify track with media buttons, Jarvis's
status and the next reminder. Due reminders expand it with an alert.

The notch observes the same shared activity state as the face, reads the
reminders file written by the reminder tool, and sends media keys through
the shared PC backend. It never steals focus and hides while a game or video
runs in full screen.
"""

from __future__ import annotations

import math
import time as _time
from datetime import datetime
from typing import Callable, List, Optional

from PyQt6.QtCore import (
    QEasingCurve, QObject, QPointF, QRectF, Qt, QThread, QTimer,
    QVariantAnimation, pyqtSignal,
)
from PyQt6.QtGui import (
    QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen,
)
from PyQt6.QtWidgets import QApplication, QMenu, QWidget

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
    """Window size for an expansion progress in [0, 1].

    ``music`` in [0, 1] widens the collapsed bar while a song plays.
    """
    progress = max(0.0, min(1.0, progress))
    music = max(0.0, min(1.0, music))
    collapsed = 232 + (350 - 232) * music
    width = collapsed + (440 - collapsed) * progress
    height = 38 + (168 - 38) * progress
    return int(round(width)), int(round(height))


def song_title(track: str) -> str:
    """'Artist - Song' -> 'Song' (Spotify window titles use ' - ')."""
    return track.split(" - ", 1)[1].strip() if " - " in track else track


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
    """Collapsed centre text while music plays: 0 = clock, 1 = song.

    Shows the clock for half the period and the song for the other half,
    with 0.5 s cross-fades.
    """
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


def elide(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: max(1, limit - 1)].rstrip() + "…"


# ── background workers ──────────────────────────────────────────────────

class _WeatherWorker(QThread):
    """Fetch current temperature and weather code for the detected location."""

    done = pyqtSignal(object)  # dict or None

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
    """Read the Spotify track and the full-screen state off the GUI thread."""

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


# ── the notch window ────────────────────────────────────────────────────

class NotchWindow(QWidget):
    """Top-centre bar that expands on hover."""

    _BUTTONS = ("previous", "play_pause", "next")

    def __init__(self, accent: str = "#8b5cf6", hide_in_fullscreen: bool = True,
                 reminder_watcher: Optional[ReminderWatcher] = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("DXS Jarvis")
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setAccessibleName("DXS Jarvis")

        self.accent = QColor(accent if QColor(accent).isValid() else "#8b5cf6")
        self.hide_in_fullscreen = hide_in_fullscreen
        self._state_manager = get_jarvis_state()
        self._state = JarvisState.ASLEEP
        self._progress = 0.0
        self._hovered = False
        self._alert_text: Optional[str] = None
        self._alert_until = 0.0
        self._track: Optional[str] = None
        self._weather: Optional[dict] = None
        self._suppressed_by_fullscreen = False
        self._wants_visible = False
        self._started = _time.monotonic()
        self._tray_menu: Optional[QMenu] = None
        self._button_rects: dict[str, QRectF] = {}
        self._reminders = reminder_watcher
        self._upcoming = None
        if self._reminders is not None:
            self._reminders.due.connect(self.show_alert)

        self._music = 0.0
        self._music_anim = QVariantAnimation(self)
        self._music_anim.setDuration(420)
        self._music_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._music_anim.valueChanged.connect(self._apply_music)

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(240)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._apply_progress)

        self._collapse_timer = QTimer(self)
        self._collapse_timer.setSingleShot(True)
        self._collapse_timer.setInterval(350)
        self._collapse_timer.timeout.connect(self._maybe_collapse)

        self._frame_timer = QTimer(self)   # animation of the state indicator
        self._frame_timer.setInterval(40)
        self._frame_timer.timeout.connect(self._on_frame)

        self._slow_timer = QTimer(self)    # clock, Spotify, full screen
        self._slow_timer.setInterval(1500)
        self._slow_timer.timeout.connect(self._on_slow_tick)

        self._weather_timer = QTimer(self)
        self._weather_timer.setInterval(20 * 60 * 1000)
        self._weather_timer.timeout.connect(self._refresh_weather)

        self._pc_worker: Optional[_PcPollWorker] = None
        self._weather_worker: Optional[_WeatherWorker] = None
        self._apply_progress(0.0)

    # ── visibility ───────────────────────────────────────────────────
    def show(self) -> None:  # noqa: D401 - Qt override
        self._wants_visible = True
        if not self._suppressed_by_fullscreen:
            super().show()
            self.raise_()
        if not self._frame_timer.isActive():
            self._frame_timer.start()
            self._slow_timer.start()
            self._weather_timer.start()
            QTimer.singleShot(1500, self._refresh_weather)

    def hide(self) -> None:  # noqa: D401 - Qt override
        self._wants_visible = False
        super().hide()

    def set_tray_menu(self, menu: QMenu) -> None:
        self._tray_menu = menu

    # ── geometry ─────────────────────────────────────────────────────
    def _apply_music(self, value) -> None:
        self._music = float(value)
        self._apply_progress(self._progress)

    def _set_music_playing(self, playing: bool) -> None:
        target = 1.0 if playing else 0.0
        if abs(self._music - target) < 0.001:
            return
        self._music_anim.stop()
        self._music_anim.setStartValue(self._music)
        self._music_anim.setEndValue(target)
        self._music_anim.start()

    def _apply_progress(self, value) -> None:
        self._progress = float(value)
        width, height = notch_size(self._progress, self._music)
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            geo = screen.geometry()
            self.setGeometry(geo.x() + (geo.width() - width) // 2, geo.y(), width, height)
        else:
            self.resize(width, height)
        self.update()

    def _animate_to(self, target: float) -> None:
        if abs(self._progress - target) < 0.001 and self._anim.state() != QVariantAnimation.State.Running:
            return
        self._anim.stop()
        self._anim.setStartValue(self._progress)
        self._anim.setEndValue(target)
        self._anim.start()

    def _maybe_collapse(self) -> None:
        if not self._hovered and not self._alert_active():
            self._animate_to(0.0)

    # ── events ───────────────────────────────────────────────────────
    def enterEvent(self, event) -> None:
        self._hovered = True
        self._collapse_timer.stop()
        self._animate_to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._collapse_timer.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        pos = event.position()
        for action, rect in self._button_rects.items():
            if self._progress > 0.9 and rect.contains(pos):
                self._press_media(action)
                event.accept()
                return
        if self._alert_active():
            self._alert_until = 0.0
            self._collapse_timer.start()
        self._animate_to(1.0)
        event.accept()

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        apply_theme(menu)
        menu.addAction("Esconder a barra", self.hide)
        if self._tray_menu is not None:
            menu.addSeparator()
            menu.addActions(self._tray_menu.actions())
        menu.popup(event.globalPos())
        event.accept()

    def _press_media(self, action: str) -> None:
        from jarvis.utils.windows_pc import PcControlError, get_pc_backend

        try:
            get_pc_backend().media_key(action)
        except PcControlError as exc:
            debug_log(f"notch media key failed: {exc}", "desktop")
        QTimer.singleShot(700, self._on_slow_tick)

    # ── alerts ───────────────────────────────────────────────────────
    def _alert_active(self) -> bool:
        return self._alert_text is not None and _time.monotonic() < self._alert_until

    def show_alert(self, text: str, seconds: float = 12.0) -> None:
        """Expand with a reminder until it times out or is clicked."""
        self._alert_text = text
        self._alert_until = _time.monotonic() + seconds
        if self._wants_visible and not self.isVisible():
            super().show()
        self._animate_to(1.0)
        QTimer.singleShot(int(seconds * 1000) + 50, self._maybe_collapse)
        self.update()

    # ── timers ───────────────────────────────────────────────────────
    def _on_frame(self) -> None:
        self._state = self._state_manager.state
        if self.isVisible():
            self.update()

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
        self._set_music_playing(bool(track))
        suppress = bool(fullscreen and self.hide_in_fullscreen and not self._alert_active())
        if suppress != self._suppressed_by_fullscreen:
            self._suppressed_by_fullscreen = suppress
            if suppress:
                QWidget.hide(self)
            elif self._wants_visible:
                QWidget.show(self)
        if self.isVisible():
            self.raise_()
            self.update()

    def _refresh_weather(self) -> None:
        if self._weather_worker is not None and self._weather_worker.isRunning():
            return
        self._weather_worker = _WeatherWorker()
        self._weather_worker.done.connect(self._on_weather)
        self._weather_worker.start()

    def _on_weather(self, data) -> None:
        if data:
            self._weather = data
            self.update()

    # ── painting ─────────────────────────────────────────────────────
    def _shape(self, w: float, h: float) -> QPainterPath:
        r = 12 + 10 * self._progress
        path = QPainterPath()
        path.moveTo(0, 0)
        path.lineTo(w, 0)
        path.lineTo(w, h - r)
        path.quadTo(w, h, w - r, h)
        path.lineTo(r, h)
        path.quadTo(0, h, 0, h - r)
        path.closeSubpath()
        return path

    def _active(self) -> bool:
        return self._state in (JarvisState.LISTENING, JarvisState.SPEAKING,
                               JarvisState.THINKING, JarvisState.DICTATING)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        w, h = float(self.width()), float(self.height())
        shape = self._shape(w, h)

        p.fillPath(shape, QColor(8, 9, 12, 246))
        edge = QColor(self.accent)
        if self._active() or self._alert_active():
            edge.setAlpha(200)
        elif self._music > 0.01:
            t = _time.monotonic() - self._started
            edge.setAlpha(int(70 + 90 * self._music * (0.5 + 0.5 * math.sin(t * 2.4))))
        else:
            edge.setAlpha(70)
        p.setPen(QPen(edge, 1.2))
        p.drawPath(shape)

        self._paint_header(p, w)
        if self._progress > 0.35:
            p.setOpacity(min(1.0, (self._progress - 0.35) / 0.5))
            self._paint_panel(p, w, h)
            p.setOpacity(1.0)
        p.end()

    def _paint_header(self, p: QPainter, w: float) -> None:
        now = datetime.now()
        y_mid = 19.0
        # DXS mark
        mark = QFont("Segoe UI", 9)
        mark.setBold(True)
        mark.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5)
        p.setFont(mark)
        p.setPen(self.accent)
        p.drawText(QRectF(16, 0, 40, 38), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "DXS")

        t = _time.monotonic() - self._started
        music = self._music if self._track else 0.0

        # Spinning record next to the mark while music plays
        if music > 0.01:
            p.setOpacity(music)
            self._paint_record(p, QPointF(60, y_mid), t)
            p.setOpacity(1.0)

        # Centre: the clock, alternating with the song while it plays (collapsed)
        clock = QFont("Segoe UI", 11)
        clock.setBold(True)
        song_weight = centre_phase(t) * music * (1.0 - min(1.0, self._progress * 3))
        p.setFont(clock)
        p.setPen(QColor(COLORS["text_primary"]))
        if song_weight < 1.0:
            p.setOpacity(1.0 - song_weight)
            p.drawText(QRectF(0, 0, w, 38), Qt.AlignmentFlag.AlignCenter, now.strftime("%H:%M"))
        if song_weight > 0.0 and self._track:
            p.setOpacity(song_weight)
            self._paint_marquee(p, QRectF(78, 0, w - 156, 38), song_title(self._track), t)
        p.setOpacity(1.0)

        # Right: Jarvis activity wins; otherwise the music equaliser
        if self._state != JarvisState.IDLE or music <= 0.01:
            self._paint_indicator(p, QPointF(w - 30, y_mid))
        else:
            self._paint_equaliser(p, QPointF(w - 30, y_mid), t, music)

    def _paint_record(self, p: QPainter, centre: QPointF, t: float) -> None:
        r = 8.0
        p.save()
        p.translate(centre)
        p.rotate((t * 140) % 360)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(28, 28, 34))
        p.drawEllipse(QPointF(0, 0), r, r)
        groove = QColor(255, 255, 255, 40)
        p.setPen(QPen(groove, 0.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(0, 0), r - 2.5, r - 2.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.accent)
        p.drawEllipse(QPointF(0, 0), 3.0, 3.0)
        p.setBrush(QColor(255, 255, 255, 170))
        p.drawEllipse(QPointF(r - 3.2, 0), 1.1, 1.1)  # shine that shows the spin
        p.restore()

    def _paint_equaliser(self, p: QPainter, centre: QPointF, t: float, strength: float) -> None:
        top = QColor(self.accent).lighter(135)
        p.setPen(Qt.PenStyle.NoPen)
        for i, level in enumerate(equaliser_levels(t)):
            bar_h = (3 + 14 * level) * strength
            x = centre.x() - 9 + i * 5.5
            rect = QRectF(x - 1.6, centre.y() + 8 - bar_h, 3.2, bar_h)
            grad = QLinearGradient(rect.bottomLeft(), rect.topLeft())
            grad.setColorAt(0.0, self.accent)
            grad.setColorAt(1.0, top)
            p.setBrush(grad)
            p.drawRoundedRect(rect, 1.4, 1.4)

    def _paint_marquee(self, p: QPainter, area: QRectF, text: str, t: float,
                       centred: bool = True) -> None:
        font = QFont("Segoe UI", 10)
        font.setBold(True)
        p.setFont(font)
        width = p.fontMetrics().horizontalAdvance(text)
        p.save()
        p.setClipRect(area)
        if width <= area.width():
            align = Qt.AlignmentFlag.AlignCenter if centred else (
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            p.drawText(area, align, text)
        else:
            gap = 40.0
            span = width + gap
            offset = (t * 32.0) % span
            for k in (0, 1):
                p.drawText(QRectF(area.left() - offset + k * span, area.top(), width + 2, area.height()),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
            # Soft edges so the scrolling text fades in and out
            base = QColor(8, 9, 12, 246) if self._progress < 0.35 else QColor(22, 23, 27)
            clear = QColor(base)
            clear.setAlpha(0)
            for left_edge in (True, False):
                x0 = area.left() if left_edge else area.right() - 18
                fade = QLinearGradient(x0, 0, x0 + 18, 0)
                fade.setColorAt(0.0 if left_edge else 1.0, base)
                fade.setColorAt(1.0 if left_edge else 0.0, clear)
                p.fillRect(QRectF(x0, area.top(), 18, area.height()), fade)
        p.restore()

    def _paint_indicator(self, p: QPainter, centre: QPointF) -> None:
        t = _time.monotonic() - self._started
        colour = QColor(self.accent)
        if self._state in (JarvisState.LISTENING, JarvisState.SPEAKING, JarvisState.DICTATING):
            speed = 9.0 if self._state == JarvisState.SPEAKING else 6.0
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(colour)
            for i in range(5):
                amp = 0.35 + 0.65 * abs(math.sin(t * speed + i * 0.9))
                bar_h = 4 + 12 * amp
                x = centre.x() - 10 + i * 5
                p.drawRoundedRect(QRectF(x - 1.5, centre.y() - bar_h / 2, 3, bar_h), 1.5, 1.5)
        elif self._state == JarvisState.THINKING:
            p.setPen(QPen(colour, 2.2, cap=Qt.PenCapStyle.RoundCap))
            start = int((t * 360 * 1.4) % 360) * 16
            p.drawArc(QRectF(centre.x() - 7, centre.y() - 7, 14, 14), start, 100 * 16)
        else:
            alpha = 90 if self._state == JarvisState.ASLEEP else int(140 + 80 * (0.5 + 0.5 * math.sin(t * 1.6)))
            colour.setAlpha(alpha)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(colour)
            p.drawEllipse(centre, 4.0, 4.0)

    def _paint_panel(self, p: QPainter, w: float, h: float) -> None:
        left, right = 22.0, w - 22.0
        now = datetime.now()
        small = QFont("Segoe UI", 9)
        body = QFont("Segoe UI", 10)

        # Divider
        grad = QLinearGradient(left, 0, right, 0)
        faded = QColor(self.accent)
        faded.setAlpha(0)
        grad.setColorAt(0.0, faded)
        grad.setColorAt(0.5, self.accent)
        grad.setColorAt(1.0, faded)
        p.setPen(QPen(grad, 1))
        p.drawLine(QPointF(left, 40), QPointF(right, 40))

        # Row 1: date + weather
        p.setFont(body)
        p.setPen(QColor(COLORS["text_secondary"]))
        p.drawText(QRectF(left, 48, right - left, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   format_date_pt(now))
        if self._weather and self._weather.get("temp") is not None:
            symbol = weather_symbol(self._weather.get("code"), self._weather.get("is_day", True))
            temp = f"{symbol} {round(float(self._weather['temp']))}°"
            city = self._weather.get("city") or ""
            p.setPen(QColor(COLORS["text_primary"]))
            p.drawText(QRectF(left, 48, right - left, 20),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"{temp}  {elide(city, 16)}".strip())

        # Row 2: alert or music
        row2 = QRectF(left, 74, right - left, 44)
        card = QPainterPath()
        card.addRoundedRect(row2, 12, 12)
        p.fillPath(card, QColor(255, 255, 255, 14))
        self._button_rects = {}
        if self._alert_active():
            p.fillPath(card, QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 60))
            p.setPen(QColor(COLORS["text_primary"]))
            bold = QFont("Segoe UI", 11)
            bold.setBold(True)
            p.setFont(bold)
            p.drawText(row2.adjusted(14, 0, -14, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       f"⏰  {elide(self._alert_text or '', 40)}")
        else:
            p.setFont(body)
            p.setPen(QColor(COLORS["text_primary"] if self._track else COLORS["text_muted"]))
            if self._track:
                self._paint_equaliser(p, QPointF(row2.left() + 22, row2.center().y()),
                                      _time.monotonic() - self._started, 1.0)
                p.setFont(body)
                p.setPen(QColor(COLORS["text_primary"]))
                self._paint_marquee(p, row2.adjusted(40, 0, -112, 0), self._track,
                                    _time.monotonic() - self._started, centred=False)
            else:
                p.drawText(row2.adjusted(14, 0, -110, 0),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                           "♪  Nada tocando no Spotify")
            glyphs = {"previous": "⏮", "play_pause": "⏯", "next": "⏭"}
            p.setFont(QFont("Segoe UI Symbol", 13))
            for i, action in enumerate(self._BUTTONS):
                rect = QRectF(row2.right() - 104 + i * 34, row2.top() + 6, 32, 32)
                self._button_rects[action] = rect
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 18))
                p.drawEllipse(rect)
                p.setPen(QColor(COLORS["text_primary"]))
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, glyphs[action])

        # Row 3: Jarvis state + next reminder
        p.setFont(small)
        p.setPen(self.accent)
        p.drawText(QRectF(left, 126, right - left, 26), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   STATE_LABELS.get(self._state, ""))
        upcoming = self._upcoming
        if upcoming is not None:
            when = upcoming.due_dt
            stamp = when.strftime("%H:%M") if when.date() == now.date() else when.strftime("%d/%m %H:%M")
            p.setPen(QColor(COLORS["text_secondary"]))
            p.drawText(QRectF(left, 126, right - left, 26), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"⏰ {stamp} · {elide(upcoming.text, 24)}")
