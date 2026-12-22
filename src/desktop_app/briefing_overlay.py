"""Full-screen "Bom dia, Jarvis" briefing.

A holographic HUD in the DXS accent colour: a grid, drifting particles and a
swirling orb. Jarvis says the day's summary one sentence at a time (through
the daemon's voice when it can speak) and each sentence brings its card:
the date, the weather, the agenda, news with photos, the PC and the music.
The newest card sits above the orb; earlier ones line up below it. At the end
every card spreads into a grid and the status changes to "OUVINDO".

Esc closes, M mutes, the right arrow skips a sentence. Clicking a news card
opens it in the browser; the music card plays or pauses.
"""

from __future__ import annotations

import math
import random
import time as _time
import uuid
from typing import Any, Callable, Dict, List, Optional

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import (
    QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QImage, QLinearGradient,
    QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
)
from PyQt6.QtWidgets import QWidget

from jarvis.debug import debug_log
from jarvis.utils.briefing import Segment, estimate_seconds

from desktop_app.dxs_ui import Spring, font, paint_icon, qcolor

FPS_MS = 20


class BriefingHooks:
    """What the overlay asks the app for. Unset hooks are skipped."""

    def __init__(self, **kwargs):
        self.collect: Optional[Callable[[], Dict[str, Any]]] = None   # runs off the UI thread
        self.speak: Optional[Callable[[str, str], bool]] = None       # (id, text) -> sent?
        self.hush: Optional[Callable[[], None]] = None
        self.listen: Optional[Callable[[], None]] = None
        self.submit: Optional[Callable[[str], None]] = None
        self.media: Optional[Callable[[str], None]] = None
        self.music: Optional[Callable[[], tuple]] = None              # (MusicInfo, QPixmap, QColor)
        self.user_name: Optional[Callable[[], str]] = None
        for key, value in kwargs.items():
            setattr(self, key, value)

    def call(self, name: str, *args):
        fn = getattr(self, name, None)
        if fn is None:
            return None
        try:
            return fn(*args)
        except Exception as exc:
            debug_log(f"briefing hook {name} failed: {type(exc).__name__}: {exc}", "desktop")
            return None


class _Card:
    def __init__(self, segment: Segment, pixmap: Optional[QPixmap] = None):
        self.kind = segment.kind
        self.data = dict(segment.card)
        self.pixmap = pixmap
        self.x = Spring(0, 170, 22)
        self.y = Spring(0, 170, 22)
        self.w = Spring(0, 170, 22)
        self.h = Spring(0, 170, 22)
        self.alpha = Spring(0, 90, 16)
        self.hover = 0.0
        self.born = _time.monotonic()
        self.hit = QRectF()
        self.button = QRectF()
        self.placed = False

    def place(self, rect: QRectF, snap: bool = False) -> None:
        for spring, value in ((self.x, rect.x()), (self.y, rect.y()), (self.w, rect.width()), (self.h, rect.height())):
            spring.target = value
            if snap or not self.placed:
                spring.value = value
        self.placed = True

    def rect(self) -> QRectF:
        return QRectF(self.x.value, self.y.value, max(1.0, self.w.value), max(1.0, self.h.value))

    def step(self, dt: float) -> None:
        for spring in (self.x, self.y, self.w, self.h, self.alpha):
            spring.step(dt)


FOCUS_SIZE = {"greet": (440, 180), "weather": (460, 200), "agenda": (500, 240), "news": (600, 390),
              "pc": (460, 200), "music": (480, 180)}
CARD_TITLE = {"greet": ("HOJE", "Resumo do dia"), "weather": ("CLIMA", "Agora"), "agenda": ("AGENDA", "Seu dia"),
              "news": ("NOTÍCIAS", ""), "pc": ("MEU PC", "Ao vivo"), "music": ("MÚSICA", "Spotify")}


class BriefingOverlay(QWidget):
    closed = pyqtSignal()

    def __init__(self, hooks: Optional[BriefingHooks] = None, accent: str = "#8b5cf6", parent=None):
        super().__init__(parent)
        self.hooks = hooks or BriefingHooks()
        self.accent = QColor(accent if QColor(accent).isValid() else "#8b5cf6")
        self.setWindowTitle("Bom dia, Jarvis")
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.phase = "idle"          # idle, loading, playing, done
        self.segments: List[Segment] = []
        self.index = -1
        self.cards: List[_Card] = []
        self.caption = ""
        self.muted = False
        self._speech_id: Optional[str] = None
        self._seg_started = 0.0
        self._seg_estimate = 1.0
        self._seg_deadline = 0.0
        self._seg_spoken = False
        self._advance_at = 0.0
        self._loading_since = 0.0
        self._data: Optional[dict] = None
        self._t0 = _time.monotonic()
        self._last = self._t0
        self._mouse: Optional[QPointF] = None
        self._background: Optional[QPixmap] = None
        self._buttons: Dict[str, QRectF] = {}
        rng = random.Random(3)
        self._particles = [(rng.random(), rng.random(), 0.4 + rng.random() * 1.6, rng.random() * 6.28,
                            0.004 + rng.random() * 0.012) for _ in range(80)]
        self._timer = QTimer(self)
        self._timer.setInterval(FPS_MS)
        self._timer.timeout.connect(self._tick)
        self._fade = QVariantAnimation(self)
        self._fade.valueChanged.connect(lambda v: self.setWindowOpacity(float(v)))
        self._fade.finished.connect(self._fade_done)
        self._closing = False
        self._job = None

    # ── lifecycle ────────────────────────────────────────────────────
    def start(self) -> None:
        """Show the overlay and run the briefing from the beginning."""
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            self.setGeometry(screen.geometry())
        self._background = None
        self.cards = []
        self.segments = []
        self.index = -1
        self.caption = "Preparando o seu dia…"
        self.phase = "loading"
        self._closing = False
        self._loading_since = _time.monotonic()
        self._data = None
        self._t0 = _time.monotonic()
        self._last = self._t0
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()
        self._fade.stop()
        self._fade.setDuration(450)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()
        self._timer.start()
        self._collect()

    def _collect(self) -> None:
        from desktop_app.dxs_panel import _Job

        if self.hooks.collect is None:
            self._data = {}
            return
        job = _Job(self.hooks.collect)
        job.done.connect(self._collected)
        self._job = job
        job.start()

    def _collected(self, data) -> None:
        self._data = data if isinstance(data, dict) else {}
        if isinstance(data, Exception):
            debug_log(f"briefing collect failed: {type(data).__name__}", "desktop")

    def close_briefing(self) -> None:
        if self._closing or not self.isVisible():
            return
        self._closing = True
        self.hooks.call("hush")
        self._fade.stop()
        self._fade.setDuration(260)
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(0.0)
        self._fade.start()

    def _fade_done(self) -> None:
        if self._closing:
            self._timer.stop()
            self.hide()
            self.setWindowOpacity(1.0)
            self.phase = "idle"
            self._closing = False
            self.closed.emit()

    def shutdown(self) -> None:
        self._timer.stop()
        if self._job is not None:
            self._job.wait(3000)

    # ── the script ───────────────────────────────────────────────────
    def build(self, data: dict) -> None:
        from datetime import datetime

        from jarvis.utils.briefing import build_briefing

        data = dict(data or {})
        music = self.hooks.call("music")
        art = None
        if music and music[0] is not None:
            info = music[0]
            data["music"] = {"title": info.title, "artist": info.artist, "playing": bool(info.playing)}
            art = music[1]
        name = self.hooks.call("user_name") or ""
        self.segments = build_briefing(data, name, datetime.now())
        self._pixmaps: Dict[int, QPixmap] = {}
        for i, seg in enumerate(self.segments):
            if seg.kind == "news" and seg.card.get("image_bytes"):
                image = QImage.fromData(seg.card["image_bytes"])
                if not image.isNull():
                    self._pixmaps[i] = QPixmap.fromImage(image)
            elif seg.kind == "music" and art is not None and not art.isNull():
                self._pixmaps[i] = art
        self.phase = "playing"
        self._start_segment(0)

    def _start_segment(self, i: int) -> None:
        if i >= len(self.segments):
            self._finish()
            return
        self.index = i
        seg = self.segments[i]
        if seg.kind != "close":
            self.cards.append(_Card(seg, self._pixmaps.get(i)))
        self._layout()
        now = _time.monotonic()
        self._seg_started = now
        self._seg_estimate = estimate_seconds(seg.text)
        self._seg_spoken = False
        self._speech_id = None
        self.caption = seg.text
        sent = False
        if not self.muted:
            speech_id = uuid.uuid4().hex[:10]
            sent = bool(self.hooks.call("speak", speech_id, seg.text))
            if sent:
                self._speech_id = speech_id
        # with a voice the end comes from the daemon; the deadline is a safety net
        self._seg_deadline = now + (self._seg_estimate * 2.2 + 4.0 if sent else self._seg_estimate)
        self._advance_at = 0.0

    def on_spoken(self, speech_id: str, outcome: str) -> None:
        """The daemon finished (or could not say) a line."""
        if speech_id != self._speech_id or self.phase != "playing":
            return
        if outcome in ("unavailable", "rejected", "failed"):
            self._speech_id = None
            self._seg_deadline = self._seg_started + self._seg_estimate
            return
        self._seg_spoken = True
        self._advance_at = _time.monotonic() + 0.35

    def skip(self) -> None:
        if self.phase == "playing":
            self.hooks.call("hush")
            self._start_segment(self.index + 1)

    def toggle_mute(self) -> None:
        self.muted = not self.muted
        if self.muted:
            self.hooks.call("hush")
            if self.phase == "playing":
                self._speech_id = None
                self._seg_deadline = max(_time.monotonic() + 0.8, self._seg_started + self._seg_estimate)

    def _finish(self) -> None:
        self.phase = "done"
        self.index = len(self.segments)
        self.caption = "Estou ouvindo. Clique no microfone pra falar comigo."
        self._layout()

    def show_reply(self, reply: str) -> bool:
        """Show an answer as the caption, since the overlay covers the island."""
        if self.phase != "done" or self._closing or not self.isVisible() or not reply:
            return False
        text = " ".join(str(reply).split())
        self.caption = text[:220] + ("…" if len(text) > 220 else "")
        return True

    def set_accent(self, accent: str) -> None:
        if QColor(accent).isValid():
            self.accent = QColor(accent)
            self._background = None
            self.update()

    # ── layout ───────────────────────────────────────────────────────
    def _orb_centre(self) -> QPointF:
        return QPointF(self.width() / 2, self.height() * 0.40)

    def _layout(self) -> None:
        w, h = float(self.width() or 1920), float(self.height() or 1080)
        scale = max(0.7, min(1.25, h / 1080))
        if self.phase == "done":
            per_row = 4
            cw, ch = 330 * scale, 186 * scale
            gap = 18 * scale
            rows = (len(self.cards) + per_row - 1) // per_row
            top = h * 0.5 - (rows * (ch + gap) - gap) / 2
            for i, card in enumerate(self.cards):
                row, col = divmod(i, per_row)
                in_row = min(per_row, len(self.cards) - row * per_row)
                left = w / 2 - (in_row * (cw + gap) - gap) / 2
                card.place(QRectF(left + col * (cw + gap), top + row * (ch + gap), cw, ch))
                card.alpha.target = 1.0
            return
        focus = self.cards[-1] if self.cards and self.segments[self.index].kind != "close" else None
        dock = [c for c in self.cards if c is not focus]
        if focus is not None:
            fw, fh = FOCUS_SIZE.get(focus.kind, (460, 200))
            fw, fh = fw * scale, fh * scale
            rect = QRectF(w / 2 - fw / 2, h * 0.36 - fh / 2, fw, fh)
            if not focus.placed:
                c = self._orb_centre()
                focus.place(QRectF(c.x() - fw * 0.3, c.y() - fh * 0.3, fw * 0.6, fh * 0.6), snap=True)
            focus.place(rect)
            focus.alpha.target = 1.0
        per_row = 5
        cw, ch = 250 * scale, 136 * scale
        gap = 14 * scale
        visible = dock[-10:]
        for card in dock[:-10]:
            card.alpha.target = 0.0
        rows = (len(visible) + per_row - 1) // per_row
        top = h * 0.64
        for i, card in enumerate(visible):
            row, col = divmod(i, per_row)
            in_row = min(per_row, len(visible) - row * per_row)
            left = w / 2 - (in_row * (cw + gap) - gap) / 2
            card.place(QRectF(left + col * (cw + gap), top + row * (ch + gap) - (rows - 1) * (ch + gap) * 0.35, cw, ch))
            card.alpha.target = 0.92

    def resizeEvent(self, event) -> None:
        self._background = None
        if self.cards:
            self._layout()
        super().resizeEvent(event)

    # ── input ────────────────────────────────────────────────────────
    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.close_briefing()
        elif key == Qt.Key.Key_M:
            self.toggle_mute()
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_Space):
            self.skip()
        else:
            super().keyPressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        self._mouse = event.position()
        over = any(r.contains(self._mouse) for r in self._buttons.values()) or any(
            c.hit.contains(self._mouse) and (c.kind == "news" or c.button.contains(self._mouse)) for c in self.cards)
        self.setCursor(Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        pos = event.position()
        for name, rect in self._buttons.items():
            if rect.contains(pos):
                if name == "close":
                    self.close_briefing()
                elif name == "mute":
                    self.toggle_mute()
                elif name == "mic":
                    self.hooks.call("listen")
                    self.caption = "Pode falar, estou ouvindo…"
                elif name == "skip":
                    self.skip()
                elif name == "replay":
                    self.start()
                return
        for card in reversed(self.cards):
            if card.button.contains(pos) and card.kind == "music":
                if card.data.get("title"):
                    self.hooks.call("media", "play_pause")
                    card.data["playing"] = not card.data.get("playing")
                else:
                    self.hooks.call("submit", "toca minhas músicas curtidas")
                    card.data["title"] = "Suas músicas curtidas"
                    card.data["artist"] = "Spotify"
                    card.data["playing"] = True
                return
            if card.hit.contains(pos):
                if card.kind == "news" and card.data.get("url"):
                    QDesktopServices.openUrl(QUrl(card.data["url"]))
                return
        super().mousePressEvent(event)

    # ── frame loop ───────────────────────────────────────────────────
    def _tick(self) -> None:
        now = _time.monotonic()
        dt = min(0.05, now - self._last)
        self._last = now
        if self.phase == "loading" and self._data is not None and now - self._loading_since > 1.4:
            self.build(self._data)
        elif self.phase == "playing":
            if self._advance_at and now >= self._advance_at:
                self._start_segment(self.index + 1)
            elif not self._seg_spoken and now >= self._seg_deadline:
                self._start_segment(self.index + 1)
        for card in self.cards:
            card.step(dt)
            hovered = self._mouse is not None and card.hit.contains(self._mouse)
            card.hover += ((1.0 if hovered else 0.0) - card.hover) * min(1.0, dt * 12)
        self.update()

    def _speaking_level(self, t: float) -> float:
        if self.phase != "playing" or self.muted:
            return 0.0
        return 0.45 + 0.3 * math.sin(t * 9.0) * math.sin(t * 3.1 + 1.0) + 0.25 * math.sin(t * 17.0)

    # ── painting ─────────────────────────────────────────────────────
    def _paint_background(self) -> QPixmap:
        w, h = max(1, self.width()), max(1, self.height())
        pix = QPixmap(w, h)
        pix.fill(QColor("#05040a"))
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = QLinearGradient(0, 0, 0, h)
        base.setColorAt(0, QColor(self.accent).darker(520))
        base.setColorAt(0.55, QColor("#07060d"))
        base.setColorAt(1, QColor(self.accent).darker(640))
        p.fillRect(0, 0, w, h, base)
        glow = QRadialGradient(QPointF(w / 2, h * 0.42), h * 0.75)
        glow.setColorAt(0, qcolor(self.accent.name(), 70))
        glow.setColorAt(1, qcolor(self.accent.name(), 0))
        p.fillRect(0, 0, w, h, glow)
        step = 48
        for x in range(0, w, step):
            major = (x // step) % 4 == 0
            p.setPen(QPen(qcolor(self.accent.lighter(130).name(), 26 if major else 11), 1))
            p.drawLine(x, 0, x, h)
        for y in range(0, h, step):
            major = (y // step) % 4 == 0
            p.setPen(QPen(qcolor(self.accent.lighter(130).name(), 26 if major else 11), 1))
            p.drawLine(0, y, w, y)
        vignette = QRadialGradient(QPointF(w / 2, h / 2), max(w, h) * 0.75)
        vignette.setColorAt(0.55, QColor(0, 0, 0, 0))
        vignette.setColorAt(1, QColor(0, 0, 0, 200))
        p.fillRect(0, 0, w, h, vignette)
        # HUD corner brackets
        p.setPen(QPen(qcolor(self.accent.lighter(150).name(), 110), 2))
        m, L = 28, 46
        for cx, cy, dx, dy in ((m, m, 1, 1), (w - m, m, -1, 1), (m, h - m, 1, -1), (w - m, h - m, -1, -1)):
            p.drawLine(cx, cy, cx + L * dx, cy)
            p.drawLine(cx, cy, cx, cy + L * dy)
        p.end()
        return pix

    def paintEvent(self, event) -> None:
        if self._background is None or self._background.size() != self.size():
            self._background = self._paint_background()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        t = _time.monotonic() - self._t0
        p.drawPixmap(0, 0, self._background)
        self._paint_particles(p, t)
        self._paint_orb(p, t)
        self._paint_header(p, t)
        for card in self.cards:
            if card.alpha.value > 0.01:
                self._paint_card(p, card, t)
        self._paint_caption(p, t)
        self._paint_controls(p, t)
        p.end()

    def _paint_particles(self, p: QPainter, t: float) -> None:
        w, h = self.width(), self.height()
        p.setPen(Qt.PenStyle.NoPen)
        light = self.accent.lighter(170)
        for x, y, size, phase, speed in self._particles:
            yy = (y - t * speed) % 1.0
            alpha = int(40 + 90 * (0.5 + 0.5 * math.sin(t * 1.3 + phase)))
            p.setBrush(qcolor(light.name(), alpha))
            p.drawEllipse(QPointF(x * w + 12 * math.sin(t * 0.3 + phase), yy * h), size, size)

    def _paint_orb(self, p: QPainter, t: float) -> None:
        c = self._orb_centre()
        base = min(self.width(), self.height()) * 0.2
        level = self._speaking_level(t)
        loading = self.phase == "loading"
        r = base * (1.0 + 0.06 * level)
        halo = QRadialGradient(c, r * 1.9)
        halo.setColorAt(0, qcolor(self.accent.name(), int(110 + 80 * level)))
        halo.setColorAt(0.45, qcolor(self.accent.name(), 40))
        halo.setColorAt(1, qcolor(self.accent.name(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(c, r * 1.9, r * 1.9)
        speed = 2.4 if loading else 1.0 + level
        bright = self.accent.lighter(160)
        for i in range(18):
            seed = i * 0.61
            angle = math.degrees(t * (0.25 + 0.05 * i) * speed + seed * 3.0)
            rx = r * (0.72 + 0.3 * math.sin(seed * 5.3))
            ry = r * (0.28 + 0.6 * abs(math.sin(t * 0.21 * speed + seed)))
            wob = 1.0 + 0.05 * level * math.sin(t * 7 + i)
            p.save()
            p.translate(c)
            p.rotate(angle)
            alpha = int(45 + 70 * (0.5 + 0.5 * math.sin(t * 1.7 + seed * 2)))
            p.setPen(QPen(qcolor(bright.name() if i % 3 else "#ffffff", alpha), 1.1 + (i % 4) * 0.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(0, 0), rx * wob, ry * wob)
            p.restore()
        core = QRadialGradient(QPointF(c.x() - r * 0.08, c.y() - r * 0.1), r * 0.28)
        core.setColorAt(0, qcolor("#ffffff", 230))
        core.setColorAt(0.4, qcolor(bright.name(), 200))
        core.setColorAt(1, qcolor(self.accent.name(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(core)
        p.drawEllipse(c, r * 0.28 * (1 + 0.25 * level), r * 0.28 * (1 + 0.25 * level))

    def _status(self) -> str:
        if self.phase == "loading":
            return "PREPARANDO"
        if self.phase == "done":
            return "OUVINDO"
        return "MUDO" if self.muted else "FALANDO"

    def _paint_header(self, p: QPainter, t: float) -> None:
        w = self.width()
        status = self._status()
        f = font(13, QFont.Weight.Bold)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 7)
        p.setFont(f)
        fm = QFontMetrics(f)
        tw = fm.horizontalAdvance(status)
        y = 62
        pulse = 0.5 + 0.5 * math.sin(t * 3)
        p.setPen(qcolor(self.accent.lighter(170).name(), int(170 + 85 * pulse)))
        p.drawText(QRectF(0, y - 14, w, 28), Qt.AlignmentFlag.AlignCenter, status)
        for side in (-1, 1):
            x0 = w / 2 + side * (tw / 2 + 18)
            grad = QLinearGradient(x0, 0, x0 + side * 140, 0)
            grad.setColorAt(0, qcolor(self.accent.lighter(150).name(), 180))
            grad.setColorAt(1, qcolor(self.accent.name(), 0))
            p.setPen(QPen(grad, 1.4))
            p.drawLine(QPointF(x0, y), QPointF(x0 + side * 140, y))
        small = font(8.5, QFont.Weight.DemiBold)
        small.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3)
        p.setFont(small)
        p.setPen(qcolor("#ffffff", 110))
        p.drawText(QRectF(0, y + 16, w, 18), Qt.AlignmentFlag.AlignCenter, "DXS JARVIS · BOM DIA")
        if self.phase == "playing" and self.segments:
            total = len(self.segments)
            bar_w = 220
            left = w / 2 - bar_w / 2
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(total):
                seg_w = bar_w / total - 4
                rect = QRectF(left + i * (bar_w / total), y + 40, seg_w, 3)
                done = i < self.index
                active = i == self.index
                p.setBrush(qcolor(self.accent.lighter(150).name(), 230 if done else (160 if active else 45)))
                p.drawRoundedRect(rect, 1.5, 1.5)
        from datetime import datetime

        now = datetime.now()
        p.setFont(font(22, QFont.Weight.Light))
        p.setPen(qcolor("#ffffff", 220))
        p.drawText(QRectF(56, 40, 200, 34), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, now.strftime("%H:%M"))
        from jarvis.utils.briefing import date_spoken

        p.setFont(font(9))
        p.setPen(qcolor("#ffffff", 130))
        p.drawText(QRectF(58, 74, 300, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, date_spoken(now))

    def _paint_caption(self, p: QPainter, t: float) -> None:
        if not self.caption:
            return
        w, h = self.width(), self.height()
        text = self.caption
        if self.phase == "playing" and self.index < len(self.segments):
            words = text.split()
            elapsed = _time.monotonic() - self._seg_started
            shown = len(words) if self._seg_spoken else int(len(words) * min(1.0, elapsed / max(0.5, self._seg_estimate))) + 1
            text = " ".join(words[:max(1, shown)])
        f = font(19, QFont.Weight.Bold)
        p.setFont(f)
        box = QRectF(w / 2 - 520, h * 0.86 - 40, 1040, 80)
        flags = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap
        p.setPen(QColor(0, 0, 0, 170))
        p.drawText(box.translated(0, 2), flags, text)
        p.setPen(QColor("#ffffff"))
        p.drawText(box, flags, text)

    def _circle_button(self, p: QPainter, name: str, centre: QPointF, radius: float, icon: str,
                       active: bool = False, glow: float = 0.0) -> None:
        rect = QRectF(centre.x() - radius, centre.y() - radius, radius * 2, radius * 2)
        self._buttons[name] = rect
        hovered = self._mouse is not None and rect.contains(self._mouse)
        if glow > 0:
            halo = QRadialGradient(centre, radius * 2.4)
            halo.setColorAt(0, qcolor(self.accent.name(), int(150 * glow)))
            halo.setColorAt(1, qcolor(self.accent.name(), 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(halo)
            p.drawEllipse(centre, radius * 2.4, radius * 2.4)
        p.setPen(QPen(qcolor(self.accent.lighter(160).name(), 220 if hovered or active else 120), 1.4))
        p.setBrush(qcolor(self.accent.name(), 150 if active else (90 if hovered else 45)))
        p.drawEllipse(centre, radius, radius)
        side = radius * 0.95
        paint_icon(p, icon, QRectF(centre.x() - side / 2, centre.y() - side / 2, side, side), QColor("#ffffff"))

    def _paint_controls(self, p: QPainter, t: float) -> None:
        w, h = self.width(), self.height()
        self._buttons = {}
        self._circle_button(p, "close", QPointF(w - 64, 58), 19, "close")
        self._circle_button(p, "mute", QPointF(w - 112, 58), 19, "volume", active=not self.muted)
        if self.muted:
            p.setPen(QPen(QColor("#ffffff"), 2))
            p.drawLine(QPointF(w - 124, 46), QPointF(w - 100, 70))
        if self.phase == "playing":
            self._circle_button(p, "skip", QPointF(w - 160, 58), 19, "next")
        if self.phase == "done":
            self._circle_button(p, "replay", QPointF(w - 160, 58), 19, "refresh")
        pulse = 0.5 + 0.5 * math.sin(t * (4 if self.phase == "done" else 2))
        self._circle_button(p, "mic", QPointF(w / 2, h - 58), 26, "mic", glow=0.4 + 0.6 * pulse if self.phase == "done" else 0.3)
        p.setFont(font(8))
        p.setPen(qcolor("#ffffff", 90))
        p.drawText(QRectF(0, h - 26, w, 16), Qt.AlignmentFlag.AlignCenter,
                   "Esc fecha  ·  M silencia  ·  → pula")

    # ── cards ────────────────────────────────────────────────────────
    def _paint_card(self, p: QPainter, card: _Card, t: float) -> None:
        rect = card.rect()
        card.hit = QRectF(rect)
        card.button = QRectF()
        lift = 3 * card.hover
        rect = rect.translated(0, -lift)
        alpha = max(0.0, min(1.0, card.alpha.value))
        p.save()
        p.setOpacity(alpha)
        compact = rect.width() < 360
        radius = 16
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        fill = QLinearGradient(rect.topLeft(), rect.bottomRight())
        fill.setColorAt(0, qcolor(self.accent.darker(330).name(), 225))
        fill.setColorAt(1, qcolor("#07060d", 215))
        p.fillPath(path, fill)
        wash = QRadialGradient(rect.topLeft(), rect.width())
        wash.setColorAt(0, qcolor(self.accent.name(), 60 + int(40 * card.hover)))
        wash.setColorAt(1, qcolor(self.accent.name(), 0))
        p.fillPath(path, wash)
        p.setPen(QPen(qcolor(self.accent.lighter(150).name(), 120 + int(100 * card.hover)), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        # scan line sweeping the newest card
        age = _time.monotonic() - card.born
        if age < 1.4:
            y = rect.top() + rect.height() * (age / 1.4)
            sweep = QLinearGradient(rect.left(), 0, rect.right(), 0)
            sweep.setColorAt(0, qcolor("#ffffff", 0))
            sweep.setColorAt(0.5, qcolor("#ffffff", int(160 * (1 - age / 1.4))))
            sweep.setColorAt(1, qcolor("#ffffff", 0))
            p.setPen(QPen(sweep, 1.5))
            p.drawLine(QPointF(rect.left() + 8, y), QPointF(rect.right() - 8, y))
        # header
        pad = 12 if compact else 18
        label, sub = CARD_TITLE.get(card.kind, ("", ""))
        if card.kind == "news":
            sub = card.data.get("source") or ""
            label = f"NOTÍCIA {card.data.get('index', '')}"
        hf = font(7.5 if compact else 8.5, QFont.Weight.Bold)
        hf.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2)
        p.setFont(hf)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.accent.lighter(160))
        p.drawEllipse(QPointF(rect.left() + pad + 3, rect.top() + pad + 7), 3, 3)
        p.setPen(qcolor(self.accent.lighter(170).name(), 230))
        head = QRectF(rect.left() + pad + 12, rect.top() + pad, rect.width() - 2 * pad, 14)
        p.drawText(head, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"{label}  ·  {sub}" if sub else label)
        body = QRectF(rect.left() + pad, rect.top() + pad + 22, rect.width() - 2 * pad, rect.height() - 2 * pad - 22)
        painter = getattr(self, f"_card_{card.kind}", None)
        if painter is not None:
            painter(p, card, body, compact)
        p.restore()

    def _text(self, p: QPainter, rect: QRectF, text: str, size: float, weight=QFont.Weight.Normal,
              colour="#ffffff", alpha: int = 255, flags=None, elide: bool = True) -> None:
        f = font(size, weight)
        p.setFont(f)
        p.setPen(qcolor(colour, alpha))
        if flags is None:
            flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        if elide and not (flags & Qt.TextFlag.TextWordWrap):
            text = QFontMetrics(f).elidedText(text, Qt.TextElideMode.ElideRight, int(rect.width()))
        p.drawText(rect, flags, text)

    def _card_greet(self, p, card, body, compact) -> None:
        d = card.data
        self._text(p, QRectF(body.left(), body.top(), body.width(), body.height() * 0.45),
                   d.get("weekday", ""), 16 if compact else 26, QFont.Weight.Bold)
        self._text(p, QRectF(body.left(), body.top() + body.height() * 0.45, body.width(), body.height() * 0.3),
                   d.get("date", ""), 10 if compact else 14, alpha=200)
        if not compact:
            self._text(p, QRectF(body.left(), body.bottom() - 22, body.width(), 22),
                       f"Começando às {d.get('time', '')}", 10, alpha=140)

    def _card_weather(self, p, card, body, compact) -> None:
        from desktop_app.notch import weather_symbol

        d = card.data
        temp = d.get("temp")
        symbol = weather_symbol(d.get("code"), d.get("is_day", True))
        big = 26 if compact else 40
        self._text(p, QRectF(body.left(), body.top(), body.width() * 0.6, body.height() * 0.6),
                   f"{round(float(temp))}°" if temp is not None else "—", big, QFont.Weight.Bold)
        self._text(p, QRectF(body.left() + body.width() * 0.55, body.top(), body.width() * 0.45, body.height() * 0.6),
                   symbol, big * 0.9, flags=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        city = d.get("city") or ""
        desc = (d.get("desc") or "").capitalize()
        self._text(p, QRectF(body.left(), body.top() + body.height() * 0.6, body.width(), 18),
                   " · ".join(x for x in (city, desc) if x), 9 if compact else 11, alpha=210)
        if d.get("max") is not None and not compact:
            rain = d.get("rain")
            extra = f"   💧 {round(float(rain))}%" if rain is not None else ""
            self._text(p, QRectF(body.left(), body.bottom() - 20, body.width(), 20),
                       f"↑ {round(float(d['max']))}°   ↓ {round(float(d.get('min') or 0))}°{extra}", 10, alpha=170)

    def _card_agenda(self, p, card, body, compact) -> None:
        d = card.data
        if d.get("free"):
            self._text(p, QRectF(body.left(), body.top(), body.width(), body.height() * 0.6),
                       "Agenda livre", 14 if compact else 20, QFont.Weight.Bold)
            self._text(p, QRectF(body.left(), body.top() + body.height() * 0.6, body.width(), 20),
                       "Nenhum compromisso registrado", 9 if compact else 11, alpha=170)
            return
        lines = [f"⏰ {r['time']}  {r['text']}" for r in d.get("reminders") or []]
        lines += [f"☐  {task}" for task in d.get("tasks") or []]
        row = 17 if compact else 24
        limit = max(1, int(body.height() // row))
        for i, line in enumerate(lines[:limit]):
            self._text(p, QRectF(body.left(), body.top() + i * row, body.width(), row), line,
                       8.5 if compact else 11.5, QFont.Weight.Medium if i == 0 else QFont.Weight.Normal,
                       alpha=240 if i == 0 else 190)

    def _card_news(self, p, card, body, compact) -> None:
        d = card.data
        image_h = body.height() * (0.38 if compact else 0.62)
        if card.pixmap is not None:
            frame = QRectF(body.left(), body.top(), body.width(), image_h)
            clip = QPainterPath()
            clip.addRoundedRect(frame, 10, 10)
            p.save()
            p.setClipPath(clip)
            pm = card.pixmap
            ratio = max(frame.width() / pm.width(), frame.height() / pm.height())
            dw, dh = pm.width() * ratio, pm.height() * ratio
            p.drawPixmap(QRectF(frame.center().x() - dw / 2, frame.center().y() - dh / 2, dw, dh), pm, QRectF(pm.rect()))
            shade = QLinearGradient(frame.topLeft(), frame.bottomLeft())
            shade.setColorAt(0.5, QColor(0, 0, 0, 0))
            shade.setColorAt(1, QColor(0, 0, 0, 150))
            p.fillRect(frame, shade)
            p.restore()
            text_top = body.top() + image_h + 8
        else:
            text_top = body.top()
        wrap = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap
        self._text(p, QRectF(body.left(), text_top, body.width(), body.bottom() - text_top - (0 if compact else 22)),
                   d.get("title", ""), 9 if compact else 15, QFont.Weight.Bold, flags=wrap, elide=False)
        if not compact:
            self._text(p, QRectF(body.left(), body.bottom() - 18, body.width(), 18),
                       "Clique para ler a matéria  ↗", 9, alpha=150)

    def _card_pc(self, p, card, body, compact) -> None:
        d = card.data
        gpu = d.get("gpu") or {}
        items = [("CPU", d.get("cpu")), ("RAM", d.get("ram"))]
        if gpu:
            items.append(("GPU", gpu.get("util")))
        bar_h = 6
        row = (body.height() - (18 if not compact else 0)) / max(1, len(items))
        for i, (label, value) in enumerate(items):
            y = body.top() + i * row
            value = float(value or 0)
            self._text(p, QRectF(body.left(), y, 44, row * 0.6), label, 8.5 if compact else 10, QFont.Weight.Bold, alpha=200)
            self._text(p, QRectF(body.right() - 50, y, 50, row * 0.6), f"{value:.0f}%", 8.5 if compact else 10,
                       flags=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            track = QRectF(body.left() + 48, y + row * 0.3 - bar_h / 2, body.width() - 104, bar_h)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcolor("#ffffff", 30))
            p.drawRoundedRect(track, 3, 3)
            fill = QRectF(track.left(), track.top(), track.width() * min(1.0, value / 100), bar_h)
            grad = QLinearGradient(fill.topLeft(), fill.topRight())
            grad.setColorAt(0, self.accent)
            grad.setColorAt(1, self.accent.lighter(160))
            p.setBrush(grad)
            p.drawRoundedRect(fill, 3, 3)
        if gpu.get("temp") is not None and not compact:
            self._text(p, QRectF(body.left(), body.bottom() - 18, body.width(), 18),
                       f"Placa de vídeo a {gpu['temp']:.0f}°C", 9.5, alpha=160)

    def _card_music(self, p, card, body, compact) -> None:
        d = card.data
        art = QRectF(body.left(), body.top(), body.height(), body.height())
        if card.pixmap is not None:
            clip = QPainterPath()
            clip.addRoundedRect(art, 10, 10)
            p.save()
            p.setClipPath(clip)
            p.drawPixmap(art, card.pixmap, QRectF(card.pixmap.rect()))
            p.restore()
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcolor(self.accent.name(), 70))
            p.drawRoundedRect(art, 10, 10)
            paint_icon(p, "music", art.adjusted(art.width() * 0.28, art.height() * 0.28, -art.width() * 0.28,
                                                -art.height() * 0.28), QColor("#ffffff"))
        left = art.right() + 12
        text_w = body.right() - left
        has = bool(d.get("title"))
        self._text(p, QRectF(left, body.top(), text_w, body.height() * 0.4),
                   d.get("title") if has else "Começar com música?", 10 if compact else 14, QFont.Weight.Bold)
        self._text(p, QRectF(left, body.top() + body.height() * 0.38, text_w, body.height() * 0.25),
                   d.get("artist") or ("Suas músicas curtidas" if not has else ""), 8.5 if compact else 11, alpha=180)
        size = min(34.0, body.height() * 0.36)
        button = QRectF(left, body.bottom() - size, size * (1 if has else 3.2), size)
        card.button = QRectF(button)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.accent)
        p.drawRoundedRect(button, size / 2, size / 2)
        icon = "pause" if d.get("playing") else "play"
        if has:
            paint_icon(p, icon, button.adjusted(size * 0.25, size * 0.25, -size * 0.25, -size * 0.25), QColor("#ffffff"))
        else:
            paint_icon(p, "play", QRectF(button.left() + size * 0.25, button.top() + size * 0.25, size * 0.5, size * 0.5),
                       QColor("#ffffff"))
            self._text(p, QRectF(button.left() + size * 0.85, button.top(), button.width() - size, size),
                       "Tocar", 8.5 if compact else 10, QFont.Weight.Bold)
