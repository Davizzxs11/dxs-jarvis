"""Full-screen "Bom dia, Jarvis" briefing.

``BriefingOverlay`` runs the show: it collects the data, speaks one sentence
at a time through the daemon's voice and tells the stage what to draw.
``WebStage`` is the stage, a local page (``desktop_assets/briefing``) rendered
by Qt WebEngine: a sphere of points on the GPU that moves with the loudness of
the voice, one animated card per subject and, at the end, every card at once.

The page gets events through ``dxs.<name>(payload)`` and answers with console
lines that start with ``__DXS__``. It has no network access: photos travel as
data URIs and links open in the browser only after the scheme is checked.
"""

from __future__ import annotations

import base64
import json
import time as _time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from PyQt6.QtCore import QBuffer, QIODevice, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QDesktopServices, QGuiApplication, QImage
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from jarvis.debug import debug_log
from jarvis.utils.briefing import Segment, build_briefing, estimate_seconds, greeting_word

PAGE = Path(__file__).resolve().parent / "desktop_assets" / "briefing" / "index.html"
MESSAGE_PREFIX = "__DXS__"
OPENING_SECONDS = 3.2       # the title animation, also the time the data has to arrive
COLLECT_TIMEOUT = 25.0
SOURCES = (("weather", "Clima"), ("money", "Dólar"), ("news", "Notícias"), ("games", "Jogos"), ("pc", "Seu PC"))
FINAL_LINE = "Tô por aqui. Clica no microfone se quiser falar comigo."


class BriefingHooks:
    """What the overlay asks the app for. Unset hooks are skipped."""

    def __init__(self, **kwargs):
        self.collect: Optional[Callable[[Callable[[str, bool], None]], Dict[str, Any]]] = None  # off the UI thread
        self.speak: Optional[Callable[[str, str], bool]] = None       # (id, text) -> sent?
        self.prepare: Optional[Callable[[str], None]] = None          # render a line ahead of time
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


# ── pictures ────────────────────────────────────────────────────────────
def image_uri(source: Any, width: int, photo: bool = True) -> str:
    """Picture bytes or a QImage as a data URI no wider than ``width``."""
    image = source if isinstance(source, QImage) else QImage.fromData(source or b"")
    if image.isNull():
        return ""
    if image.width() > width:
        image = image.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "JPEG" if photo else "PNG", 86 if photo else -1):
        return ""
    kind = "jpeg" if photo else "png"
    return f"data:image/{kind};base64,{base64.b64encode(bytes(buffer.data())).decode('ascii')}"


def embed_images(data: Dict[str, Any]) -> Dict[str, Any]:
    """Replace downloaded picture bytes with data URIs the page can show."""
    for item in data.get("news") or []:
        item["image"] = image_uri(item.pop("image_bytes", None), 1280)
    for game in data.get("games") or []:
        for side in ("home", "away"):
            game[f"{side}_logo"] = image_uri(game.pop(f"{side}_logo_bytes", None), 160, photo=False)
    return data


# ── the stage ───────────────────────────────────────────────────────────
class WebStage(QWidget):
    """The page, plus a queue for events sent before it has loaded."""

    message = pyqtSignal(dict)
    crashed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
        from PyQt6.QtWebEngineWidgets import QWebEngineView

        stage = self

        class Page(QWebEnginePage):
            def javaScriptConsoleMessage(self, level, text, line, source):  # noqa: N802 - Qt API
                if text.startswith(MESSAGE_PREFIX):
                    try:
                        payload = json.loads(text[len(MESSAGE_PREFIX):])
                    except ValueError:
                        return
                    if isinstance(payload, dict):
                        stage._received(payload)
                elif level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
                    debug_log(f"briefing page error line {line}: {text[:200]}", "desktop")

            def acceptNavigationRequest(self, url, kind, main_frame):  # noqa: N802 - Qt API
                return url == QUrl.fromLocalFile(str(PAGE))

        self._ready = False
        self._queue: List[str] = []
        self.view = QWebEngineView(self)
        page = Page(self.view)
        page.setBackgroundColor(QColor("#050309"))
        self.view.setPage(page)
        settings = page.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False)
        settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        page.renderProcessTerminated.connect(lambda *_: self.crashed.emit())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view)
        self.setFocusProxy(self.view)
        self.view.load(QUrl.fromLocalFile(str(PAGE)))

    def _received(self, payload: dict) -> None:
        if payload.get("action") == "ready":
            self._ready = True
            queued, self._queue = self._queue, []
            for script in queued:
                self.view.page().runJavaScript(script)
            self.message.emit(payload)
            return
        if payload.get("action") == "log":
            debug_log(f"briefing page: {str(payload.get('text'))[:200]}", "desktop")
            return
        self.message.emit(payload)

    def send(self, name: str, payload: Optional[dict] = None) -> None:
        script = f"dxs.{name}({json.dumps(payload or {})})"
        if self._ready:
            self.view.page().runJavaScript(script)
        else:
            self._queue.append(script)


# ── the show ────────────────────────────────────────────────────────────
class BriefingOverlay(QWidget):
    closed = pyqtSignal()
    source_done = pyqtSignal(str, bool)

    def __init__(self, hooks: Optional[BriefingHooks] = None, accent: str = "#8b5cf6",
                 stage: Optional[QWidget] = None, parent=None):
        super().__init__(parent)
        self.hooks = hooks or BriefingHooks()
        self.accent = accent if QColor(accent).isValid() else "#8b5cf6"
        self.setWindowTitle("Bom dia, Jarvis")
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint)
        self.setStyleSheet("background: #050309;")
        self.phase = "idle"          # idle, loading, playing, done
        self.segments: List[Segment] = []
        self.index = -1
        self.muted = False
        self._speech_id: Optional[str] = None
        self._opened_at = 0.0
        self._estimate = 1.0
        self._segment_at = 0.0
        self._deadline = 0.0         # moves on by itself: no voice, or a voice that never answers
        self._advance_at = 0.0
        self._job = None
        self._run = 0
        self._stage = stage or WebStage(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._stage)
        self._stage.message.connect(self._on_message)
        self._stage.crashed.connect(self._on_crash)
        self.source_done.connect(lambda name, ok: self._stage.send("source", {"name": name, "ok": ok}))
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)
        self._closing = QTimer(self)
        self._closing.setSingleShot(True)
        self._closing.setInterval(300)
        self._closing.timeout.connect(self._closed)

    # ── lifecycle ────────────────────────────────────────────────────
    def start(self) -> None:
        """Show the overlay and run the briefing from the beginning."""
        self.hooks.call("hush")
        self._closing.stop()
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is not None:
            self.setGeometry(screen.geometry())
        self.segments, self.index, self._speech_id = [], -1, None
        self.phase = "loading"
        self._opened_at = _time.monotonic()
        self._run += 1
        self._stage.send("boot", {"hello": greeting_word(datetime.now()), "name": self.hooks.call("user_name") or "",
                                  "accent": self.accent, "sources": [list(s) for s in SOURCES]})
        self._stage.send("mute", {"on": self.muted})
        self.show()
        self.raise_()
        self.activateWindow()
        self._stage.setFocus()
        self._timer.start()
        self._collect(self._run)

    def _collect(self, run: int) -> None:
        from desktop_app.dxs_panel import _Job

        if self.hooks.collect is None:
            self.build({})
            return
        job = _Job(lambda: embed_images(self.hooks.collect(self.source_done.emit) or {}))
        job.done.connect(lambda data: self._collected(run, data))
        self._job = job
        job.start()

    def _collected(self, run: int, data: Any) -> None:
        if run != self._run or self.phase != "loading" or self.segments:
            return
        if not isinstance(data, dict):
            debug_log(f"briefing collect failed: {type(data).__name__}", "desktop")
            data = {}
        self.build(data)

    def close_briefing(self) -> None:
        if self.phase == "idle" or self._closing.isActive():
            return
        self.hooks.call("hush")
        self._timer.stop()
        self._speech_id = None
        self._stage.send("close")
        self._closing.start()

    def _closed(self) -> None:
        self.phase = "idle"
        self.hide()
        self.closed.emit()

    def _on_crash(self) -> None:
        debug_log("briefing page crashed", "desktop")
        self.hooks.call("hush")
        self._timer.stop()
        self._closed()

    def shutdown(self) -> None:
        self._timer.stop()
        self._closing.stop()
        if self._job is not None:
            self._job.wait(3000)

    # ── the script ───────────────────────────────────────────────────
    def build(self, data: dict) -> None:
        """Write the script; it starts when the opening animation ends."""
        data = dict(data or {})
        picture = colour = None
        music = self.hooks.call("music")
        if music and music[0] is not None:
            info, picture, colour = music
            data["music"] = {"title": info.title, "artist": info.artist, "playing": bool(info.playing)}
        self.segments = build_briefing(data, self.hooks.call("user_name") or "", datetime.now())
        for segment in self.segments:
            if segment.kind == "music" and picture is not None and not picture.isNull():
                segment.card["image"] = image_uri(picture.toImage(), 420)
                if colour is not None:
                    segment.card["colour"] = QColor(colour).name()
        self.hooks.call("prepare", self.segments[0].text)

    def _begin(self) -> None:
        self.phase = "playing"
        self._stage.send("start", {"total": len(self.segments)})
        self._start_segment(0)

    def _start_segment(self, i: int) -> None:
        if i >= len(self.segments):
            self._finish()
            return
        self.index = i
        segment = self.segments[i]
        now = _time.monotonic()
        self._estimate = estimate_seconds(segment.text)
        self._segment_at = now
        self._advance_at = 0.0
        self._speech_id = None
        self._stage.send("segment", {"index": i, "kind": segment.kind, "text": segment.text,
                                     "card": segment.card, "estimate": self._estimate})
        sent = False
        if not self.muted:
            speech_id = uuid.uuid4().hex[:10]
            self._speech_id = speech_id
            sent = bool(self.hooks.call("speak", speech_id, segment.text))
            if not sent:
                self._speech_id = None
            if i + 1 < len(self.segments):
                self.hooks.call("prepare", self.segments[i + 1].text)
        self._deadline = now + (self._estimate * 2.0 + 6.0 if sent else self._estimate + 0.8)

    def on_spoken(self, speech_id: str, outcome: str, seconds: float = 0.0, levels: Optional[list] = None) -> None:
        """News from the daemon: the line started, ended or could not be said."""
        if not speech_id or speech_id != self._speech_id or self.phase != "playing":
            return
        now = _time.monotonic()
        if outcome == "started":
            self._deadline = now + seconds + 4.0
            self._stage.send("voice", {"seconds": seconds, "levels": levels or [], "delay": 0.15})
        elif outcome == "completed":
            self._advance_at = now + 0.45
        else:
            self._speech_id = None
            self._deadline = max(now + 0.5, self._segment_at + self._estimate + 0.8)

    def skip(self) -> None:
        if self.phase == "playing":
            self._speech_id = None
            self.hooks.call("hush")
            self._start_segment(self.index + 1)

    def toggle_mute(self) -> None:
        self.muted = not self.muted
        self._stage.send("mute", {"on": self.muted})
        if self.muted:
            self._speech_id = None
            self.hooks.call("hush")
            if self.phase == "playing":
                self._deadline = max(_time.monotonic() + 0.8, self._segment_at + self._estimate + 0.8)

    def _finish(self) -> None:
        self.phase = "done"
        self.index = len(self.segments)
        self._timer.stop()
        self._stage.send("finish", {"text": FINAL_LINE})

    def _tick(self) -> None:
        now = _time.monotonic()
        if self.phase == "loading":
            waited = now - self._opened_at
            if self.segments and waited >= OPENING_SECONDS:
                self._begin()
            elif not self.segments and waited > COLLECT_TIMEOUT:
                self.build({})
        elif self.phase == "playing":
            if (self._advance_at and now >= self._advance_at) or now >= self._deadline:
                self._start_segment(self.index + 1)

    def show_reply(self, reply: str) -> bool:
        """Show an answer as the caption, since the overlay covers the island."""
        if self.phase != "done" or self._closing.isActive() or not reply:
            return False
        text = " ".join(str(reply).split())
        self._stage.send("reply", {"text": text[:220] + ("…" if len(text) > 220 else "")})
        return True

    def set_accent(self, accent: str) -> None:
        if QColor(accent).isValid():
            self.accent = accent
            self._stage.send("accent", {"colour": accent})

    # ── what the page asks for ───────────────────────────────────────
    def _on_message(self, payload: dict) -> None:
        action = payload.get("action")
        if action == "ready":  # the title starts now, not when the window opened
            self._opened_at = _time.monotonic()
            return
        if action == "open":
            url = QUrl(str(payload.get("url") or ""))
            if url.scheme() in ("http", "https"):
                self.close_briefing()
                QDesktopServices.openUrl(url)
            return
        handler = {
            "close": self.close_briefing, "skip": self.skip, "mute": self.toggle_mute, "replay": self.start,
            "mic": lambda: self.hooks.call("listen"), "media": lambda: self.hooks.call("media", "play_pause"),
            "play_liked": lambda: self.hooks.call("submit", "toca minhas músicas curtidas"),
        }.get(action)
        if handler is not None:
            handler()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_briefing()
        else:
            super().keyPressEvent(event)
