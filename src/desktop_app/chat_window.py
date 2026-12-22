"""
💬 Chat Window

A text chat interface for Jarvis, alongside the existing voice path. Voice
and text share one conversation (the daemon's global dialogue memory). See
``chat_window.spec.md`` for the full contract.

The window is created lazily by the system tray and kept alive for the
session. Daemon callback signals are marshalled onto the Qt main thread via
``ChatSignals`` so UI updates never touch the worker thread directly.

There is exactly one conversation, like a text-message thread with a single
contact: no session list, no new-session button, nothing written to disk.
Every sent message carries a subtle rewind button that rolls the
conversation back to that message and regenerates a fresh reply.
"""

from __future__ import annotations

import math
import time as _time
from datetime import datetime
from typing import Callable, Optional

from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject, QRectF, QPointF
from PyQt6.QtGui import (
    QCloseEvent, QShowEvent, QPainter, QColor, QPen, QLinearGradient,
    QRadialGradient, QShortcut, QKeySequence, QFont, QPainterPath,
)
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLayout,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
    QSizeGrip,
)

from jarvis.debug import debug_log
from desktop_app.themes import COLORS, JARVIS_THEME_STYLESHEET, CHAT_THEME_STYLESHEET


class PhoneShell(QWidget):
    """DXS phone chassis: graphite frame with a violet rim light."""

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        accent = QColor(COLORS['accent_primary'])
        # Outer glow
        for i, alpha in enumerate((18, 10, 5)):
            glow = QColor(accent)
            glow.setAlpha(alpha)
            painter.setPen(QPen(glow, 2 + i * 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(i, i, -i, -i), 38, 38)
        # Frame
        metal = QLinearGradient(rect.topLeft(), rect.bottomRight())
        metal.setColorAt(0.0, QColor('#3a3346'))
        metal.setColorAt(0.25, QColor('#15141b'))
        metal.setColorAt(0.6, QColor('#0d0d12'))
        metal.setColorAt(1.0, QColor('#2b2536'))
        rim = QLinearGradient(rect.topLeft(), rect.bottomRight())
        bright = QColor(accent)
        bright.setAlpha(190)
        soft = QColor(accent)
        soft.setAlpha(35)
        rim.setColorAt(0.0, bright)
        rim.setColorAt(0.45, soft)
        rim.setColorAt(1.0, bright)
        painter.setPen(QPen(rim, 1.4))
        painter.setBrush(metal)
        painter.drawRoundedRect(rect, 38, 38)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#07070a'))
        painter.drawRoundedRect(rect.adjusted(5, 5, -5, -5), 33, 33)


class JarvisOrb(QWidget):
    """Animated DXS core. It breathes when idle and reacts to the assistant:
    a ripple while listening, an orbiting arc while thinking, live bars while
    speaking."""

    def __init__(self, size: int, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAccessibleName('Jarvis')
        self._busy = False
        self._started = _time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self.update)

    def set_busy(self, busy: bool) -> None:
        self._busy = busy

    def _activity(self) -> str:
        if self._busy:
            return 'thinking'
        try:
            from jarvis.activity import get_jarvis_state
            return get_jarvis_state().state.value
        except Exception:
            return 'idle'

    def showEvent(self, event) -> None:
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(self.width() / 100, self.height() / 100)
        t = _time.monotonic() - self._started
        state = self._activity()
        accent = QColor(COLORS['accent_primary'])
        light = QColor(COLORS['accent_secondary'])

        breath = 0.5 + 0.5 * math.sin(t * 1.8)
        glow = QRadialGradient(50, 50, 50)
        inner = QColor(accent)
        inner.setAlpha(int(70 + 50 * breath))
        glow.setColorAt(0, inner)
        inner.setAlpha(0)
        glow.setColorAt(1, inner)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QRectF(0, 0, 100, 100))

        core = QRadialGradient(42, 38, 34)
        core.setColorAt(0, QColor('#2a2140'))
        core.setColorAt(1, QColor('#0c0b12'))
        painter.setBrush(core)
        painter.setPen(QPen(QColor(COLORS['accent_muted']), 1.0))
        painter.drawEllipse(QRectF(18, 18, 64, 64))

        if state == 'listening':
            for k in range(2):
                phase = (t * 0.9 + k * 0.5) % 1.0
                ring = QColor(light)
                ring.setAlpha(int(160 * (1 - phase)))
                painter.setPen(QPen(ring, 1.6))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                r = 32 + 16 * phase
                painter.drawEllipse(QPointF(50, 50), r, r)
        if state == 'thinking':
            painter.setPen(QPen(light, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            start = int((t * 300) % 360)
            painter.drawArc(QRectF(20, 20, 60, 60), start * 16, 110 * 16)
            painter.drawArc(QRectF(20, 20, 60, 60), (start + 180) * 16, 50 * 16)
        else:
            painter.setPen(QPen(light, 1.6))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            spin = int((t * 40) % 360)
            painter.drawArc(QRectF(24, 24, 52, 52), (25 + spin) * 16, 120 * 16)
            painter.drawArc(QRectF(24, 24, 52, 52), (205 + spin) * 16, 120 * 16)

        speaking = state == 'speaking'
        painter.setPen(QPen(light, 3.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for i, x in enumerate((38, 46, 54, 62)):
            if speaking:
                h = 8 + 24 * abs(math.sin(t * 8 + i * 0.9))
            else:
                h = (10, 22, 28, 14)[i] * (0.85 + 0.15 * math.sin(t * 2 + i))
            painter.drawLine(QPointF(x, 50 - h / 2), QPointF(x, 50 + h / 2))


class DynamicIsland(QWidget):
    """The black pill at the top of the phone. It pulses while Jarvis works."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(132, 30)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._busy = False
        self._started = _time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self.update)

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        if busy:
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(QColor(255, 255, 255, 18), 1))
        painter.setBrush(QColor('#000000'))
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        font = QFont('Segoe UI', 8)
        font.setBold(True)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.6)
        painter.setFont(font)
        painter.setPen(QColor(COLORS['accent_secondary']))
        painter.drawText(QRectF(14, 0, 40, rect.height() + 2), Qt.AlignmentFlag.AlignVCenter, 'DXS')
        if self._busy:
            t = _time.monotonic() - self._started
            painter.setPen(Qt.PenStyle.NoPen)
            for i in range(3):
                a = 0.35 + 0.65 * max(0.0, math.sin(t * 6 - i * 0.8))
                c = QColor(COLORS['accent_primary'])
                c.setAlpha(int(255 * a))
                painter.setBrush(c)
                painter.drawEllipse(QPointF(rect.right() - 40 + i * 9, rect.center().y()), 2.6, 2.6)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#14131c'))
            painter.drawEllipse(QPointF(rect.right() - 16, rect.center().y()), 5.5, 5.5)
            painter.setBrush(QColor('#2a2650'))
            painter.drawEllipse(QPointF(rect.right() - 16, rect.center().y()), 2.4, 2.4)


class TypingBubble(QWidget):
    """Jarvis's bubble with three bouncing dots while a reply is on its way."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(74, 40)
        self.setObjectName('typingBubble')
        self._started = _time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self.update)
        self._timer.start()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect, 18, 18)
        painter.fillPath(path, QColor('#16161d'))
        edge = QColor(COLORS['accent_primary'])
        edge.setAlpha(60)
        painter.setPen(QPen(edge, 1))
        painter.drawPath(path)
        t = _time.monotonic() - self._started
        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(3):
            lift = max(0.0, math.sin(t * 7 - i * 0.7))
            c = QColor(COLORS['accent_secondary'])
            c.setAlpha(int(110 + 145 * lift))
            painter.setBrush(c)
            painter.drawEllipse(QPointF(22 + i * 15, rect.center().y() - 4 * lift), 3.6, 3.6)


class NowPlayingCard(QWidget):
    """Compact Spotify card shown while a song plays (title from the window)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('nowPlaying')
        self.setFixedHeight(58)
        self.track: Optional[str] = None
        self._started = _time.monotonic()
        self._anim = QTimer(self)
        self._anim.setInterval(40)
        self._anim.timeout.connect(self.update)
        self._buttons: dict[str, QRectF] = {}
        self.hide()

    def set_track(self, track: Optional[str]) -> None:
        self.track = track
        self.setVisible(bool(track))
        if track:
            self._anim.start()
        else:
            self._anim.stop()
        self.update()

    def mousePressEvent(self, event) -> None:
        for action, rect in self._buttons.items():
            if rect.contains(event.position()):
                from jarvis.utils.windows_pc import PcControlError, get_pc_backend
                try:
                    get_pc_backend().media_key(action)
                except PcControlError as exc:
                    debug_log(f"chat media key failed: {exc}", "chat")
                event.accept()
                return
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        bg = QLinearGradient(rect.topLeft(), rect.topRight())
        bg.setColorAt(0, QColor('#1d1730'))
        bg.setColorAt(1, QColor('#121118'))
        path = QPainterPath()
        path.addRoundedRect(rect, 16, 16)
        painter.fillPath(path, bg)
        edge = QColor(COLORS['accent_primary'])
        edge.setAlpha(80)
        painter.setPen(QPen(edge, 1))
        painter.drawPath(path)
        t = _time.monotonic() - self._started
        # Spinning record
        centre = QPointF(rect.left() + 29, rect.center().y())
        painter.save()
        painter.translate(centre)
        painter.rotate((t * 120) % 360)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#0b0b0f'))
        painter.drawEllipse(QPointF(0, 0), 17, 17)
        painter.setPen(QPen(QColor(255, 255, 255, 30), 0.8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for r in (13, 10):
            painter.drawEllipse(QPointF(0, 0), r, r)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS['accent_primary']))
        painter.drawEllipse(QPointF(0, 0), 5.5, 5.5)
        painter.setBrush(QColor(255, 255, 255, 190))
        painter.drawEllipse(QPointF(11, 0), 1.3, 1.3)
        painter.restore()
        # Texts
        artist, _, title = (self.track or '').partition(' - ')
        if not title:
            title, artist = artist, ''
        eyebrow = QFont('Segoe UI', 7)
        eyebrow.setBold(True)
        eyebrow.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5)
        painter.setFont(eyebrow)
        painter.setPen(QColor(COLORS['accent_secondary']))
        text_left = rect.left() + 56
        text_width = rect.width() - 56 - 112
        painter.drawText(QRectF(text_left, rect.top() + 7, text_width, 14),
                         Qt.AlignmentFlag.AlignLeft, 'TOCANDO AGORA')
        title_font = QFont('Segoe UI', 10)
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(QColor(COLORS['text_primary']))
        metrics = painter.fontMetrics()
        painter.drawText(QRectF(text_left, rect.top() + 20, text_width, 18), Qt.AlignmentFlag.AlignLeft,
                         metrics.elidedText(title, Qt.TextElideMode.ElideRight, int(text_width)))
        painter.setFont(QFont('Segoe UI', 8))
        painter.setPen(QColor(COLORS['text_secondary']))
        metrics = painter.fontMetrics()
        painter.drawText(QRectF(text_left, rect.top() + 37, text_width, 14), Qt.AlignmentFlag.AlignLeft,
                         metrics.elidedText(artist, Qt.TextElideMode.ElideRight, int(text_width)))
        # Buttons
        glyphs = {'previous': '⏮', 'play_pause': '⏯', 'next': '⏭'}
        painter.setFont(QFont('Segoe UI Symbol', 11))
        self._buttons = {}
        for i, action in enumerate(('previous', 'play_pause', 'next')):
            button = QRectF(rect.right() - 108 + i * 35, rect.center().y() - 15, 30, 30)
            self._buttons[action] = button
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLORS['accent_primary']) if action == 'play_pause'
                             else QColor(255, 255, 255, 16))
            painter.drawEllipse(button)
            painter.setPen(QColor('#ffffff'))
            painter.drawText(button, Qt.AlignmentFlag.AlignCenter, glyphs[action])


class ChatTitleBar(QWidget):
    """Desktop window movement, with a fallback for unsupported platforms."""

    def mousePressEvent(self, event) -> None:
        self._drag_offset = None
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            if handle is None or not handle.startSystemMove():
                self._drag_offset = event.globalPosition().toPoint() - self.window().pos()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        offset = getattr(self, '_drag_offset', None)
        if offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.window().move(event.globalPosition().toPoint() - offset)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            window = self.window()
            if window.isMaximized():
                window.showNormal()
            else:
                window.showMaximized()


class ChatSizeGrip(QSizeGrip):
    """A visible resize affordance, including on platforms with blank grips."""

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(
            QColor(COLORS['text_muted']), 1,
            Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
        ))
        painter.drawLine(5, 12, 12, 5)
        painter.drawLine(10, 12, 12, 10)


def get_hot_window_messages() -> list:
    """Thin wrapper around ``jarvis.daemon.get_hot_window_messages``.

    Lives at module scope so tests can monkeypatch
    ``desktop_app.chat_window.get_hot_window_messages`` without touching the
    daemon module (which the bundled and subprocess paths resolve
    differently).
    """
    from jarvis import daemon
    return daemon.get_hot_window_messages()


# ---------------------------------------------------------------------------
# Thread-safe signal bridge
# ---------------------------------------------------------------------------


class ChatSignals(QObject):
    """Marshals daemon-worker-thread callbacks onto the Qt main thread.

    The daemon fires ``on_start`` / ``on_complete`` / ``on_busy`` from its
    worker thread. The window connects these signals to slots so the actual
    UI mutation happens on the main thread.
    """

    started = pyqtSignal(str)
    completed = pyqtSignal(object)  # Optional[str]
    busy = pyqtSignal()


class ChatIpcSignals(QObject):
    """Marshals a raw ``__CHAT__:`` log line from the log-reader worker thread
    onto the Qt main thread.

    The desktop app's log reader runs on a plain ``threading.Thread`` and must
    not create widgets or parse IPC into widget mutations directly. It emits
    ``line_received`` (a queued cross-thread connection) and the main-thread
    slot calls ``ChatWindow.process_ipc_line``.
    """

    line_received = pyqtSignal(str)


# ---------------------------------------------------------------------------
# Window
# ---------------------------------------------------------------------------

_TRANSCRIPT_AREA_STYLE = """
    QScrollArea { background: transparent; border: none; }
    QScrollArea > QWidget > QWidget { background: transparent; }
"""

_INPUT_STYLE = f"""
    QPlainTextEdit {{
        background-color: transparent;
        color: {COLORS['text_primary']};
        border: none;
        border-radius: 14px;
        padding: 9px 4px;
        selection-background-color: {COLORS['accent_primary']};
        font-family: '.AppleSystemUIFont', 'Segoe UI', sans-serif;
        font-size: 14px;
    }}
    QPlainTextEdit:focus {{
        border-color: {COLORS['accent_primary']};
    }}
"""

_SEND_BTN_STYLE = f"""
    QPushButton {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {COLORS['accent_secondary']}, stop:1 #6d28d9);
        color: #ffffff;
        border: none;
        border-radius: 19px;
        padding: 0 0 2px 2px;
        font-weight: 700;
        font-size: 16px;
    }}
    QPushButton:hover {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #c4b5fd, stop:1 {COLORS['accent_primary']});
    }}
    QPushButton:disabled {{
        background-color: {COLORS['accent_muted']};
        color: {COLORS['text_muted']};
    }}
"""

_STOP_BTN_STYLE = f"""
    QPushButton {{
        background-color: {COLORS['error']};
        color: {COLORS['text_primary']};
        border: none;
        border-radius: 18px;
        padding: 0;
        font-weight: 600;
        font-size: 14px;
    }}
    QPushButton:hover {{
        background-color: {COLORS['error_light']};
    }}
"""

# A subtle ghost button: SMS threads don't advertise actions, but the rewind
# affordance stays reachable next to each sent message.
_REWIND_BTN_STYLE = f"""
    QPushButton {{
        background-color: transparent;
        color: {COLORS['text_muted']};
        border: none;
        border-radius: 12px;
        font-size: 13px;
        padding: 2px;
    }}
    QPushButton:hover {{
        background-color: {COLORS['bg_hover']};
        color: {COLORS['accent_secondary']};
    }}
    QPushButton:disabled {{
        color: {COLORS['border']};
    }}
"""

_STATUS_STYLE = f"""
    QLabel {{
        color: {COLORS['text_secondary']};
        font-size: 12px;
        padding: 2px 4px;
    }}
"""

_HEADER_STATUS_STYLE = f"""
    QLabel {{
        color: {COLORS['text_muted']};
        font-size: 12px;
    }}
"""

# SMS-style bubbles: the user's messages sit on the right in the accent
# colour, Jarvis's replies on the left in a dark bubble. The corner nearest
# the sender is squared off, like a speech bubble.
_BUBBLE_STYLES = {
    "user": f"""
        QLabel {{
            background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {COLORS['accent_primary']}, stop:1 #5b21b6);
            color: #ffffff;
            border-radius: 20px;
            border-bottom-right-radius: 6px;
            padding: 11px 16px;
            font-size: 14px;
        }}
    """,
    "assistant": f"""
        QLabel {{
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1a1824, stop:1 #13121a);
            color: {COLORS['text_primary']};
            border: 1px solid rgba(139, 92, 246, 0.28);
            border-radius: 20px;
            border-bottom-left-radius: 6px;
            padding: 11px 16px;
            font-size: 14px;
        }}
    """,
}

_TIMESTAMP_STYLE = f"""
    QLabel {{
        color: {COLORS['text_muted']};
        font-size: 11px;
    }}
"""

_MESSAGE_TEXT_STYLES = {
    "system": f"color: {COLORS['text_muted']}; font-size: 12px;",
}

_DAEMON_STATUS_MESSAGES = {
    "starting": "Iniciando o Jarvis…",
    "stopping": "Desligando o Jarvis…",
    "stopped": "Clique em Start Listening no menu do Jarvis para usar o chat.",
    "crashed": "O Jarvis parou de repente. Clique em Start Listening para reconectar.",
}

_DAEMON_STATUS_PLACEHOLDERS = {
    "starting": "O Jarvis está iniciando…",
    "stopping": "O Jarvis está desligando…",
    "stopped": "Clique em Start Listening no menu para usar o chat",
    "crashed": "Clique em Start Listening no menu para reconectar",
    "running": "Mande uma mensagem pro Jarvis…",
}

_HEADER_STATUS_TEXTS = {
    "running": "Online",
    "starting": "Iniciando…",
    "stopping": "Desligando…",
    "stopped": "Offline",
    "crashed": "Offline",
}

# Quick actions under the transcript: (label, text sent or prefilled, send now)
_QUICK_ACTIONS = (
    ("⏸ Pausar", "pausa a música", True),
    ("⏭ Próxima", "próxima música", True),
    ("♫ Tocar", "toca ", False),
    ("☀ Clima", "como tá o clima hoje?", True),
    ("⏰ Lembretes", "quais são meus lembretes?", True),
)

_EMPTY_SUGGESTIONS = (
    "toca Matuê Máquina do Tempo",
    "como tá o clima hoje?",
    "me lembra de beber água daqui a 30 minutos",
)


class ChatWindow(QMainWindow):
    """Text chat window. Sends via ``jarvis.daemon.submit_text_query``.

    In subprocess mode the desktop app sets ``submit_fn`` to a callable that
    writes a ``__CHAT_QUERY__:`` line to the daemon's stdin, ``cancel_fn`` to
    the cancel line writer, and ``control_fn`` to a callable that writes the
    rewind line. In bundled mode the window calls the daemon directly.

    There is a single conversation, displayed like an SMS thread: no session
    list, no new-session button. The transcript maps 1:1 to the daemon's
    shared dialogue memory, so the voice path sees the same turns. Every
    sent message carries a subtle rewind button that truncates the
    conversation to before that message and regenerates a fresh reply.
    """

    def __init__(
        self,
        submit_fn=None,
        daemon_available: bool = True,
        cancel_fn=None,
        control_fn: Optional[Callable[[str, Optional[dict]], None]] = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle("DXS Jarvis: Chat")
        self.setObjectName('chatWindow')
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        # A portrait, phone-like window reads as a message thread. The tray
        # re-shows the same instance, so the size persists for the session.
        self.setMinimumSize(380, 560)
        available = self.screen().availableGeometry()
        self.resize(min(480, available.width()), min(800, available.height()))
        self.setStyleSheet(JARVIS_THEME_STYLESHEET + CHAT_THEME_STYLESHEET)
        self._submit_fn = submit_fn
        # Subprocess mode routes cancellation to the daemon the same way it
        # routes a submission. Without it, Stop sets a flag in this
        # process while the query runs in the other one.
        self._cancel_fn = cancel_fn
        # Subprocess mode routes rewind to the daemon's stdin. Bundled mode
        # calls the daemon module directly and leaves this None.
        self._control_fn = control_fn
        # Set by Stop, cleared by the next send. The engine keeps running
        # after a cancel and its reply still arrives, so the window has to
        # decline the answer to an exchange the user walked away from.
        self._query_cancelled = False
        self._daemon_available = daemon_available
        self._daemon_status = "running" if daemon_available else "stopped"

        # The single conversation's transcript. In-memory only; nothing is
        # written to disk, and a fresh app run starts blank (the daemon's
        # dialogue memory owns the durable record).
        self._messages: list[dict] = []

        # Signal bridge: daemon worker -> Qt main thread.
        self.signals = ChatSignals()
        self.signals.started.connect(self._on_start)
        self.signals.completed.connect(self._on_complete)
        self.signals.busy.connect(self._on_busy)

        # --- Layout -----------------------------------------------------
        central = PhoneShell()
        central.setObjectName('phoneShell')
        self.setCentralWidget(central)
        shell_layout = QVBoxLayout(central)
        shell_layout.setContentsMargins(10, 10, 10, 10)
        surface = QWidget()
        surface.setObjectName('chatSurface')
        shell_layout.addWidget(surface)
        root = QVBoxLayout(surface)
        root.setContentsMargins(18, 10, 18, 10)
        root.setSpacing(12)

        self.title_bar = ChatTitleBar()
        title_layout = QHBoxLayout(self.title_bar)
        title_layout.setContentsMargins(0, 0, 0, 0)
        self.minimise_button = QPushButton('−')
        self.close_button = QPushButton('×')
        for button, name, callback in (
            (self.minimise_button, 'Minimizar', self.showMinimized),
            (self.close_button, 'Fechar', self.close),
        ):
            button.setObjectName('chatWindowControl')
            button.setFixedSize(36, 36)
            button.setAccessibleName(name)
            button.setToolTip(name)
            button.clicked.connect(callback)
        title_layout.addWidget(self.minimise_button)
        title_layout.addStretch()
        self.island = DynamicIsland()
        title_layout.addWidget(self.island)
        title_layout.addStretch()
        title_layout.addWidget(self.close_button)
        root.addWidget(self.title_bar)
        self._close_shortcut = QShortcut(QKeySequence.StandardKey.Close, self)
        self._close_shortcut.activated.connect(self.close)

        # Contact header, like the top of an SMS thread.
        header = QHBoxLayout()
        header.setSpacing(12)
        self.avatar = JarvisOrb(56)
        header.addWidget(self.avatar)
        name_col = QVBoxLayout()
        name_col.setSpacing(2)
        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_label = QLabel("Jarvis")
        name_label.setObjectName('chatName')
        name_row.addWidget(name_label)
        badge = QLabel("DXS")
        badge.setObjectName('chatBadge')
        name_row.addWidget(badge, alignment=Qt.AlignmentFlag.AlignVCenter)
        name_row.addStretch(1)
        name_col.addLayout(name_row)
        status_row = QHBoxLayout()
        status_row.setSpacing(6)
        self._presence_dot = QLabel()
        self._presence_dot.setFixedSize(8, 8)
        status_row.addWidget(self._presence_dot, alignment=Qt.AlignmentFlag.AlignVCenter)
        self._header_status = QLabel("")
        self._header_status.setStyleSheet(_HEADER_STATUS_STYLE)
        status_row.addWidget(self._header_status)
        status_row.addStretch(1)
        name_col.addLayout(status_row)
        header.addLayout(name_col, stretch=1)
        root.addLayout(header)

        # Spotify card while a song plays
        self.now_playing = NowPlayingCard()
        root.addWidget(self.now_playing)
        self._music_poll = QTimer(self)
        self._music_poll.setInterval(2000)
        self._music_poll.timeout.connect(self._poll_music)
        self._music_worker = None

        self.empty_state = QWidget()
        empty_layout = QVBoxLayout(self.empty_state)
        empty_layout.setContentsMargins(8, 0, 8, 0)
        empty_layout.setSpacing(12)
        empty_layout.addStretch()
        empty_layout.addWidget(JarvisOrb(128), alignment=Qt.AlignmentFlag.AlignCenter)
        for text, name in (
            ('E aí! Manda aí.', 'chatEmptyTitle'),
            ('Peça uma música, um lembrete ou faça qualquer pergunta.\n'
             'O que você digita aqui continua por voz.', 'chatEmptyDetail'),
        ):
            label = QLabel(text)
            label.setObjectName(name)
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_layout.addWidget(label)
        empty_layout.addSpacing(6)
        for suggestion in _EMPTY_SUGGESTIONS:
            chip = QPushButton(f"“{suggestion}”")
            chip.setObjectName('chatSuggestion')
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _c=False, text=suggestion: self._send_text(text))
            empty_layout.addWidget(chip, alignment=Qt.AlignmentFlag.AlignCenter)
        empty_layout.addStretch()
        root.addWidget(self.empty_state, stretch=1)

        # Transcript: a scroll area whose container holds one row widget per
        # message, so sent messages can carry a rewind button. Rebuilt
        # atomically on rewind (see _render_transcript).
        self.transcript_widget = QScrollArea()
        self.transcript_widget.setWidgetResizable(True)
        self.transcript_widget.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.transcript_widget.setStyleSheet(_TRANSCRIPT_AREA_STYLE)
        self.transcript_widget.verticalScrollBar().rangeChanged.connect(
            self._finish_scroll_to_bottom
        )
        self._render_transcript([])
        root.addWidget(self.transcript_widget, stretch=1)
        self.transcript_widget.hide()

        # Status indicator (display-only label)
        self._status_label = QLabel("")
        self._status_label.setStyleSheet(_STATUS_STYLE)
        self._status_label.setWordWrap(True)
        self._status_label.setVisible(False)
        root.addWidget(self._status_label)

        # Quick actions
        chips = QHBoxLayout()
        chips.setSpacing(6)
        self.quick_buttons = []
        for label, text, send_now in _QUICK_ACTIONS:
            chip = QPushButton(label)
            chip.setObjectName('chatChip')
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(
                lambda _c=False, t=text, now=send_now: self._send_text(t) if now else self._prefill(t)
            )
            self.quick_buttons.append(chip)
            chips.addWidget(chip, stretch=1)
        root.addLayout(chips)

        # Input row: input box + send + stop
        composer = QWidget()
        composer.setObjectName('chatComposer')
        row = QHBoxLayout(composer)
        row.setContentsMargins(12, 10, 10, 10)
        row.setSpacing(8)

        self.input_widget = QPlainTextEdit()
        self.input_widget.setPlaceholderText(_DAEMON_STATUS_PLACEHOLDERS["running"])
        self.input_widget.setFixedHeight(58)
        self.input_widget.setAccessibleName('Mensagem pro Jarvis')
        self.input_widget.setToolTip('Enter envia. Shift+Enter quebra a linha.')
        self.input_widget.setStyleSheet(_INPUT_STYLE)
        self.input_widget.keyPressEvent = self._input_key_press  # type: ignore[method-assign]
        row.addWidget(self.input_widget, stretch=1)

        self.send_button = QPushButton("➤")
        self.send_button.setFixedSize(38, 38)
        self.send_button.setAccessibleName('Enviar')
        self.send_button.setToolTip('Enviar (Enter)')
        self.send_button.setStyleSheet(_SEND_BTN_STYLE)
        self.send_button.clicked.connect(self._send)
        row.addWidget(self.send_button)

        self.stop_button = QPushButton("■")
        self.stop_button.setFixedSize(38, 38)
        self.stop_button.setAccessibleName('Parar resposta')
        self.stop_button.setToolTip('Parar resposta')
        self.stop_button.setStyleSheet(_STOP_BTN_STYLE)
        self.stop_button.clicked.connect(self._stop)
        self.stop_button.setVisible(False)
        row.addWidget(self.stop_button)

        root.addWidget(composer)
        hint = QLabel('ENTER ENVIA, SHIFT + ENTER QUEBRA A LINHA')
        hint.setObjectName('chatEyebrow')
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setWordWrap(True)
        root.addWidget(hint)
        footer = QHBoxLayout()
        footer.addSpacing(16)
        footer.addStretch()
        indicator = QLabel()
        indicator.setObjectName('chatHomeIndicator')
        indicator.setFixedSize(88, 4)
        footer.addWidget(indicator)
        footer.addStretch()
        grip = ChatSizeGrip(self)
        grip.setFixedSize(16, 16)
        grip.setToolTip('Redimensionar')
        footer.addWidget(grip)
        root.addLayout(footer)

        self._query_in_flight = False
        # Whether the transcript has been seeded from the daemon's hot window.
        # Seeded once on first show so re-opening never duplicates turns.
        self._hot_window_seeded = False
        self.set_daemon_available(daemon_available)
        self.input_widget.setFocus()

    # --- Sending --------------------------------------------------------

    def _send(self) -> None:
        text = self.input_widget.toPlainText().strip()
        if not text:
            return
        if not self._daemon_available:
            self._append_system("Clique em Start Listening no menu do Jarvis para usar o chat.")
            return

        # Echo the user message into the transcript immediately.
        self._append_user(text)
        self.input_widget.setPlainText("")

        self._query_cancelled = False
        self._set_thinking(True)

        if self._submit_fn is not None:
            # Subprocess mode: the desktop app routes the query to the daemon's
            # stdin and feeds __CHAT__: events back via the signals.
            self._submit_fn(text)
        else:
            # Bundled mode: call the daemon directly with our signal emitters.
            from jarvis import daemon

            daemon.submit_text_query(
                text,
                on_start=self.signals.started.emit,
                on_complete=self.signals.completed.emit,
                on_busy=self.signals.busy.emit,
            )

    def _send_text(self, text: str) -> None:
        """Send a quick action or suggestion as if it had been typed."""
        if self._query_in_flight:
            return
        self.input_widget.setPlainText(text)
        self._send()

    def _prefill(self, text: str) -> None:
        self.input_widget.setPlainText(text)
        cursor = self.input_widget.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.input_widget.setTextCursor(cursor)
        self.input_widget.setFocus()

    def _poll_music(self) -> None:
        if self._music_worker is not None and self._music_worker.isRunning():
            return
        from desktop_app.notch import _PcPollWorker
        self._music_worker = _PcPollWorker()
        self._music_worker.done.connect(self._on_music_polled)
        self._music_worker.start()

    def _on_music_polled(self, track, _fullscreen: bool) -> None:
        """A method, so Qt drops the connection when the window is destroyed."""
        self.now_playing.set_track(track)

    def _stop(self) -> None:
        """Abandon the in-flight query. Never request_stop, which would
        tear down the whole voice assistant."""
        # Refuse the reply locally first: cancellation cannot unwind a
        # request already inside the engine, so the answer arrives either
        # way and this is what keeps it out of the transcript.
        self._query_cancelled = True

        if self._cancel_fn is not None:
            # Subprocess mode: the query lives in the daemon process.
            self._cancel_fn()
        else:
            from jarvis import daemon

            daemon.cancel_active_chat_query()

        # Reset the thinking indicator immediately so the user sees
        # feedback without waiting for the engine to finish.
        self._set_thinking(False)

    def _rewind_to_user(self, user_index: int, text: str) -> None:
        """Roll the conversation back to before ``user_index``-th user
        message and regenerate a fresh reply to it.

        The transcript is truncated to keep the message itself; the daemon
        memory is rewound past it and the same text is re-submitted, so the
        old reply (and everything after it) is replaced. Rewinding is
        disabled while a query is in flight.
        """
        if self._query_in_flight or not self._daemon_available:
            return
        messages = self._messages
        keep_until = None
        for i, m in enumerate(messages):
            if m.get("kind") == "user" and m.get("user_index") == user_index:
                keep_until = i + 1
                break
        if keep_until is None:
            return
        # Ask the daemon first. Bundled mode: a refusal (query in flight)
        # leaves both transcript and memory untouched. Subprocess mode is
        # fire-and-forget; the daemon enforces its own lock guard.
        if self._control_fn is not None:
            self._control_fn("rewind", {"user_index": user_index})
        else:
            from jarvis import daemon
            if not daemon.rewind_chat_to_user(user_index):
                debug_log(
                    f"chat rewind rejected for user message {user_index}", "chat"
                )
                return
        self._messages = messages[:keep_until]
        self._render_transcript(self._messages)

        # Regenerate: re-submit the same message for a fresh reply. The
        # message is already displayed, so no new echo is added.
        self._query_cancelled = False
        self._set_thinking(True)
        if self._submit_fn is not None:
            self._submit_fn(text)
        else:
            from jarvis import daemon

            daemon.submit_text_query(
                text,
                on_start=self.signals.started.emit,
                on_complete=self.signals.completed.emit,
                on_busy=self.signals.busy.emit,
            )

    def set_daemon_available(self, available: bool) -> None:
        """Enable or disable chat submission based on daemon availability."""
        self.set_daemon_status("running" if available else "stopped")

    def set_daemon_status(self, status: str) -> None:
        """Reflect daemon lifecycle state in chat controls and status text."""
        if status != "running" and status not in _DAEMON_STATUS_MESSAGES:
            debug_log(f"unknown chat daemon status ignored: {status}", "chat")
            status = "stopped"

        self._daemon_status = status
        self._daemon_available = status == "running"
        if not self._daemon_available:
            self._query_in_flight = False
            self.stop_button.setVisible(False)
        self.input_widget.setEnabled(self._daemon_available)
        self.input_widget.setPlaceholderText(
            _DAEMON_STATUS_PLACEHOLDERS.get(
                status,
                _DAEMON_STATUS_PLACEHOLDERS["stopped"],
            )
        )
        self._refresh_status_label()
        self._refresh_send_button()
        self._refresh_header_status()

    # --- Daemon callback slots (run on the main thread via signals) -----

    def _on_start(self, _query: str) -> None:
        # The user message is already echoed in _send. We keep the thinking
        # indicator on; nothing extra to render for the start event in the MVP.
        self._set_thinking(True)

    def _on_complete(self, reply: Optional[str]) -> None:
        self._set_thinking(False)
        if self._query_cancelled:
            debug_log("chat reply dropped: the query was cancelled", "chat")
            self._query_cancelled = False
            return
        if reply:
            self._append_assistant(reply)

    def _on_busy(self) -> None:
        self._set_thinking(False)
        self._append_system("O Jarvis ainda está respondendo outra pergunta. Espere um pouquinho.")

    # --- Subprocess IPC entry point --------------------------------------

    def process_ipc_line(self, line: str) -> bool:
        """Parse a ``__CHAT__:`` event line and emit the matching signal.

        Mirrors ``DiaryUpdateDialog.process_log_line``: the caller (the log
        reader thread) forwards the raw line, and this method owns the JSON
        parse + signal emit. Returns True if the line was a chat event (even
        if malformed), False otherwise. Must be called on the Qt main thread
        (the caller marshals via a main-thread-owned signal).
        """
        from jarvis.daemon import CHAT_IPC_PREFIX
        if not line.startswith(CHAT_IPC_PREFIX):
            return False
        import json as _json
        try:
            payload = _json.loads(line[len(CHAT_IPC_PREFIX):])
        except Exception:
            debug_log(f"malformed {CHAT_IPC_PREFIX} line ignored", "chat")
            return True
        kind = payload.get("type")
        data = payload.get("data")
        if kind == "start":
            self.signals.started.emit(str(data) if data is not None else "")
        elif kind == "complete":
            self.signals.completed.emit(data)
        elif kind == "busy":
            self.signals.busy.emit()
        return True

    # --- Rendering helpers ----------------------------------------------

    def _append_user(self, text: str) -> None:
        user_index = 1 + sum(
            1 for m in self._messages if m.get("kind") == "user"
        )
        self._append_message("user", text, user_index=user_index)

    def _append_assistant(self, text: str) -> None:
        self._append_message("assistant", text)

    def _append_system(self, text: str) -> None:
        self._append_message("system", text)

    def _append_message(self, kind: str, text: str, user_index: Optional[int] = None) -> None:
        """Add one message row to the transcript."""
        self.empty_state.hide()
        self.transcript_widget.show()
        self._messages.append(
            {
                "kind": kind,
                "text": text,
                "user_index": user_index,
                "time": datetime.now().strftime("%H:%M"),
            }
        )
        # Append a single row (before the trailing stretch) instead of
        # rebuilding the whole transcript, so long sessions stay O(n).
        row = self._make_message_row(self._messages[-1])
        self._transcript_layout.insertWidget(
            self._transcript_layout.count() - 1, row
        )
        self._scroll_to_bottom()

    def _render_transcript(self, messages: list) -> None:
        """Rebuild the transcript rows atomically from ``messages``.

        Rebuilding (instead of incrementally appending) keeps rewind
        truncation trivially correct: the rendered rows always mirror the
        message list.
        """
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(16)
        self.empty_state.setVisible(not messages)
        self.transcript_widget.setVisible(bool(messages))
        for m in messages:
            layout.addWidget(self._make_message_row(m))
        layout.addStretch(1)
        old = self.transcript_widget.takeWidget()
        self.transcript_widget.setWidget(container)
        self._transcript_container = container
        self._transcript_layout = layout
        if old is not None:
            old.hide()
            old.deleteLater()
        self._scroll_to_bottom()

    def _make_message_row(self, m: dict) -> QWidget:
        kind = m.get("kind", "system")
        text = m.get("text", "")
        row_widget = QWidget()
        row = QHBoxLayout(row_widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        if kind in ("user", "assistant"):
            # Bubble with a timestamp underneath, aligned to the sender's edge.
            bubble = QLabel(text)
            bubble.setObjectName("bubble")
            bubble.setTextFormat(Qt.TextFormat.PlainText)
            bubble.setWordWrap(True)
            bubble.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            bubble.setStyleSheet(_BUBBLE_STYLES[kind])
            bubble.setMaximumWidth(self._bubble_width())
            column = QVBoxLayout()
            column.setSpacing(2)
            column.addWidget(bubble)
            time_label = QLabel(m.get("time") or "")
            time_label.setStyleSheet(_TIMESTAMP_STYLE)
            column.addWidget(
                time_label,
                alignment=Qt.AlignmentFlag.AlignRight,
            )
            if kind == "user":
                # SMS puts the sender's messages on the right; the rewind
                # affordance sits quietly to the left of the bubble.
                rewind_btn = QPushButton("⟲")
                rewind_btn.setObjectName(f"rewind_{m.get('user_index')}")
                rewind_btn.setToolTip("Voltar a esta mensagem e responder de novo")
                rewind_btn.setStyleSheet(_REWIND_BTN_STYLE)
                rewind_btn.setFixedSize(26, 26)
                rewind_btn.setEnabled(
                    self._daemon_available and not self._query_in_flight
                )
                user_index = m.get("user_index")
                if user_index is not None:
                    rewind_btn.clicked.connect(
                        lambda _checked=False, idx=user_index, txt=text:
                        self._rewind_to_user(idx, txt)
                    )
                row.addStretch(1)
                row.addWidget(
                    rewind_btn, alignment=Qt.AlignmentFlag.AlignVCenter
                )
                row.addLayout(column)
            else:
                row.addLayout(column)
                row.addStretch(1)
        else:
            label = QLabel(f"  {text}")
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            label.setObjectName("chatSystemNotice")
            label.setStyleSheet(_MESSAGE_TEXT_STYLES["system"])
            row.addStretch(1)
            row.addWidget(label)
            row.addStretch(1)
        return row_widget

    def resizeEvent(self, event) -> None:
        # Keep bubbles at a phone-like share of the window width, so the
        # thread reads as SMS whether the window is narrow or maximised.
        super().resizeEvent(event)
        if not hasattr(self, "transcript_widget"):
            return
        max_w = self._bubble_width()
        for label in self.transcript_widget.findChildren(QLabel):
            if label.objectName() == "bubble":
                label.setMaximumWidth(max_w)

    def _bubble_width(self) -> int:
        return max(120, int((self.width() - 64) * 0.82))

    def _scroll_to_bottom(self) -> None:
        """Keep the latest message visible after Qt settles the new row."""
        bar = self.transcript_widget.verticalScrollBar()
        bar.setValue(bar.maximum())
        # Inserting a message schedules a layout pass. At this point the
        # scrollbar maximum can still describe the transcript before the new
        # row, so repeat the scroll once Qt has recalculated its contents.
        QTimer.singleShot(0, self._finish_scroll_to_bottom)

    def _finish_scroll_to_bottom(self) -> None:
        bar = self.transcript_widget.verticalScrollBar()
        bar.setValue(bar.maximum())

    def transcript_text(self) -> str:
        """Plain-text rendering of the transcript (testing + copy).

        The bubbles carry no role prefixes in the UI — position and colour
        convey the sender — so the text dump is just the message bodies.
        """
        return "\n".join(m["text"] for m in self._messages)

    def _set_thinking(self, thinking: bool) -> None:
        self._query_in_flight = thinking and self._daemon_available
        self.stop_button.setVisible(self._query_in_flight)
        self.send_button.setVisible(not self._query_in_flight)
        self.island.set_busy(self._query_in_flight)
        self.avatar.set_busy(self._query_in_flight)
        self._show_typing(self._query_in_flight)
        self._refresh_status_label()
        self._refresh_send_button()
        self._refresh_rewind_buttons()
        self._refresh_header_status()

    def _show_typing(self, show: bool) -> None:
        """Typing dots as the last row of the transcript while a reply runs."""
        row = getattr(self, "_typing_row", None)
        if row is not None:
            self._transcript_layout.removeWidget(row)
            row.hide()
            row.deleteLater()
            self._typing_row = None
        if not show:
            return
        self.empty_state.hide()
        self.transcript_widget.show()
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(TypingBubble())
        layout.addStretch(1)
        self._typing_row = row
        self._transcript_layout.insertWidget(self._transcript_layout.count() - 1, row)
        self._scroll_to_bottom()

    def _refresh_rewind_buttons(self) -> None:
        """Disable rewind while a query is in flight or the daemon is down."""
        enabled = self._daemon_available and not self._query_in_flight
        for btn in self.transcript_widget.findChildren(QPushButton):
            if btn.objectName().startswith("rewind_"):
                btn.setEnabled(enabled)

    def _refresh_send_button(self) -> None:
        self.send_button.setEnabled(self._daemon_available and not self._query_in_flight)

    def _refresh_status_label(self) -> None:
        if self._query_in_flight:
            # The typing bubble in the transcript shows progress.
            self._status_label.setText("")
            self._status_label.setVisible(False)
            return

        if self._daemon_status == "running":
            self._status_label.setText("")
            self._status_label.setVisible(False)
            return

        message = _DAEMON_STATUS_MESSAGES.get(
            self._daemon_status,
            _DAEMON_STATUS_MESSAGES["stopped"],
        )
        self._status_label.setText(f"  {message}")
        self._status_label.setVisible(True)

    def _refresh_header_status(self) -> None:
        """Contact-style presence line, like the header of an SMS thread."""
        online = self._daemon_status == "running"
        colour = COLORS['success_light'] if online else COLORS['text_muted']
        if self._query_in_flight:
            colour = COLORS['accent_secondary']
            self._header_status.setText("Digitando…")
        else:
            self._header_status.setText(
                _HEADER_STATUS_TEXTS.get(self._daemon_status, "Offline")
            )
        self._presence_dot.setStyleSheet(
            f"background: {colour}; border-radius: 4px;"
        )

    # --- Input key handling ---------------------------------------------

    def _input_key_press(self, event) -> None:
        from PyQt6.QtGui import QKeyEvent
        from PyQt6.QtCore import Qt as _Qt

        if (
            isinstance(event, QKeyEvent)
            and event.key() in (_Qt.Key.Key_Return, _Qt.Key.Key_Enter)
            and not (event.modifiers() & _Qt.KeyboardModifier.ShiftModifier)
        ):
            # Enter (or numpad Enter) sends; Shift+Enter inserts a newline.
            self._send()
            return
        # Default handling for all other keys.
        QPlainTextEdit.keyPressEvent(self.input_widget, event)

    # --- Lifecycle ------------------------------------------------------

    def showEvent(self, event: QShowEvent) -> None:
        # On first show we seed the transcript from the daemon's hot window,
        # so a user who has been talking by voice sees their recent turns
        # instead of a blank panel. Seeding runs only once per instance:
        # re-showing (from the tray or after a hide) must never duplicate
        # turns. Fails silently when the daemon accessor is unavailable
        # (e.g. subprocess mode) — the window just opens blank.
        self._music_poll.start()
        QTimer.singleShot(300, self._poll_music)
        if not self._hot_window_seeded:
            self._hot_window_seeded = True
            try:
                for msg in get_hot_window_messages():
                    role = msg.get("role")
                    content = msg.get("content")
                    if role == "user" and content:
                        self._append_user(content)
                    elif role == "assistant" and content:
                        self._append_assistant(content)
            except Exception as exc:
                debug_log(f"hot window replay failed: {exc}", "chat")
        super().showEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        # Hide instead of destroying; the tray re-shows the same instance.
        # We intentionally do NOT call request_stop here — closing the chat
        # window does not stop the daemon or end the conversation. The explicit
        # hide() guarantees the window disappears regardless of how the close
        # is triggered (title bar button, ESC, tray toggle) and keeps the
        # instance alive so a reply that lands while hidden still lands here.
        self._music_poll.stop()
        self.hide()
        event.accept()
