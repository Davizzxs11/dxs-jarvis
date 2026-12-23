"""The chat of the user's live, floating on the screen (DXS edition).

Shows the chat page each site offers for this purpose, in a small glass window
that stays on top. The pages run in their own browser profile inside the data
folder, so a sign-in made there by the user is kept for the next live.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from PyQt6.QtCore import QObject, QPoint, QPointF, QRectF, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QGuiApplication
from PyQt6.QtWidgets import QHBoxLayout, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from jarvis.utils import youtube
from desktop_app import island_art as art
from desktop_app.dxs_ui import IconButton, Living, panel_stylesheet, start_painting, write
from desktop_app.island_art import Weight, alpha, sans

SIZE = (360, 520)
NAMES = {"kick": "Kick", "twitch": "Twitch", "youtube": "YouTube"}


def youtube_live_id(channel: str, fetch: Callable[[str], str] = youtube._fetch) -> Optional[str]:
    """The id of the live a channel is running now."""
    html = fetch(f"https://www.youtube.com/@{channel}/live")
    found = re.search(r'<link rel="canonical" href="https://www\.youtube\.com/watch\?v=([\w-]{11})"', html)
    return found.group(1) if found and '"isLive":true' in html.replace(" ", "") else None


def chat_pages(kick: str, twitch: str, youtube_id: str) -> List[Tuple[str, str]]:
    """(site, address of its chat page) for the channels there are."""
    pages = []
    if re.fullmatch(r"\w{2,40}", kick or ""):
        pages.append(("kick", f"https://kick.com/popout/{kick.lower()}/chat"))
    if re.fullmatch(r"\w{2,40}", twitch or ""):
        pages.append(("twitch", f"https://www.twitch.tv/popout/{twitch.lower()}/chat?darkpopout"))
    if re.fullmatch(r"[\w-]{11}", youtube_id or ""):
        pages.append(("youtube", f"https://www.youtube.com/live_chat?is_popout=1&dark_theme=1&v={youtube_id}"))
    return pages


def web_view(address: str, folder: Path, owner: QObject) -> QWidget:  # pragma: no cover - needs a browser engine
    """A page of the chat. Links to other places open in the user's own browser.

    The sites share one profile, held by ``owner`` so that it outlives the pages.
    """
    from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
    from PyQt6.QtWebEngineWidgets import QWebEngineView

    class ChatPage(QWebEnginePage):
        def createWindow(self, _kind):
            outside = QWebEnginePage(self.profile(), self)
            outside.urlChanged.connect(lambda url: (QDesktopServices.openUrl(url), outside.deleteLater()) if url.scheme() == "https" else None)
            return outside

    view = QWebEngineView()
    profile = owner.findChild(QWebEngineProfile)
    if profile is None:
        profile = QWebEngineProfile("dxs-chat", owner)
        profile.setPersistentStoragePath(str(folder / "chat"))
    page = ChatPage(profile, view)
    page.setBackgroundColor(QColor("#0f0b1a"))
    view.setPage(page)
    view.setZoomFactor(0.95)
    view.load(QUrl(address))
    return view


class LiveChat(Living):
    closed = pyqtSignal()

    def __init__(self, pages: List[Tuple[str, str]], folder: Path, accent: str = "#8b5cf6", view: Callable[[str, Path, QObject], QWidget] = web_view):
        super().__init__(None)
        self.accent = QColor(accent)
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setStyleSheet(panel_stylesheet(accent))
        self.setWindowOpacity(0.94)
        self.resize(*SIZE)
        self._held: Optional[QPoint] = None
        column = QVBoxLayout(self)
        column.setContentsMargins(14, 12, 14, 16)
        column.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addSpacing(76)
        self.stack = QStackedWidget()
        self.buttons: Dict[str, QPushButton] = {}
        for site, address in pages:
            self.stack.addWidget(view(address, folder, self))
            button = QPushButton(NAMES[site])
            button.setProperty("chip", True)
            button.setCheckable(True)
            button.clicked.connect(lambda _c=False, s=site: self.show_site(s))
            self.buttons[site] = button
            if len(pages) > 1:
                top.addWidget(button)
        top.addStretch(1)
        shut = IconButton("close", "Fechar o chat", 30, accent)
        shut.clicked.connect(self.close)
        top.addWidget(shut)
        column.addLayout(top)
        column.addWidget(self.stack, 1)
        if pages:
            self.show_site(pages[0][0])

    def show_site(self, site: str) -> None:
        self.stack.setCurrentIndex(list(self.buttons).index(site))
        for name, button in self.buttons.items():
            button.setChecked(name == site)

    def place(self) -> None:
        """At the right side of the main screen, below the top."""
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            free = screen.availableGeometry()
            self.move(free.right() - self.width() - 18, free.top() + 70)

    def closeEvent(self, event) -> None:
        self.closed.emit()
        self.stack.deleteLater()  # the pages go before the profile they use
        super().closeEvent(event)

    # it is moved by its own glass
    def mousePressEvent(self, event) -> None:
        self._held = event.position().toPoint()

    def mouseMoveEvent(self, event) -> None:
        if self._held is not None:
            self.move(self.pos() + event.position().toPoint() - self._held)

    def mouseReleaseEvent(self, event) -> None:
        self._held = None

    def paintEvent(self, event) -> None:
        p, t = start_painting(self), self.t()
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        shape = art.squircle(box, 26)
        p.fillPath(shape, QColor(13, 9, 23, 246))
        p.save()
        p.setClipPath(shape)
        art.aurora(p, box, art.companions(self.accent), t * 0.6, 0.18)
        p.restore()
        art.glass_edge(p, shape, box)
        art.glow(p, QPointF(28, 27), 12, QColor("#ff2d46"), 0.45 + 0.3 * math.sin(t * 3))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ff2d46"))
        p.drawEllipse(QPointF(28, 27), 4.2, 4.2)
        write(p, QRectF(40, 14, 60, 26), "Chat", sans(16, Weight.Bold), alpha("#f5f3ff", 0.95))
        p.end()

