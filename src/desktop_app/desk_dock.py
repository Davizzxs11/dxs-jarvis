"""The dock at the bottom: programs kept there and the ones open (DXS edition).

It moves only under the mouse. When a window needs the space it slides away,
and a thin strip at the edge brings it back.
"""

from __future__ import annotations

import time as _time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import QMenu, QWidget

from jarvis.utils.desk_pc import OpenWindow, program_key
from jarvis.utils.windows_pc import normalise_name
from desktop_app.desk_glass import INK, Dress, floating, glass, paint_program, shadow, still
from desktop_app.dxs_ui import CENTRE, Spring, start_painting, style_menu, write
from desktop_app.island_art import Weight, alpha, sans, text_width

ICON, GAP, PAD, GROW = 44.0, 12.0, 12.0, 0.42     # GROW: how much the icon under the mouse gains
REACH = 96.0                                      # how far from the mouse the icons still grow
AIR, LABEL = 30, 40                               # room for the shadow at the sides, for the name above
TRAY = ICON + PAD * 2
BELOW = 10                                        # from the glass to the edge of the desk
MOST = 18
EXPLORER = ("file explorer", "explorador de arquivos")


@dataclass(frozen=True)
class DockItem:
    key: str
    name: str
    path: str                                 # what opens it
    icon: str                                 # the file whose icon it wears
    pinned: bool = False
    windows: Tuple[OpenWindow, ...] = ()


def window_key(window: OpenWindow) -> str:
    """Store apps all share one host program, so their title tells them apart."""
    key = program_key(window.program)
    return normalise_name(window.title) if not key or key == "applicationframehost" else key


def dock_items(pins: Sequence[str], windows: Sequence[OpenWindow], target: Callable[[str], str] = lambda path: path) -> List[DockItem]:
    """What was kept first, then the other open programs, each with its windows."""
    items: List[DockItem] = []
    names: List[set] = []
    for path in pins:
        program, stem = target(path), Path(path.replace("\\", "/")).stem
        keys = {program_key(program), normalise_name(stem)}
        if stem.lower() in EXPLORER:
            keys.add("explorer")
        items.append(DockItem(normalise_name(stem), stem, path, program, True))
        names.append(keys)
    for window in windows:
        key = window_key(window)
        for i, keys in enumerate(names):
            if key in keys:
                items[i] = replace(items[i], windows=items[i].windows + (window,))
                break
        else:
            program = window.program.replace("\\", "/")
            name = window.title if program_key(program) in ("", "applicationframehost") else Path(program).stem
            items.append(DockItem(key, name[:1].upper() + name[1:], window.program, window.program, False, (window,)))
            names.append({key})
    return items[:MOST]


def next_window(item: DockItem) -> Optional[OpenWindow]:
    """The window a click brings: the next one of the program, or None when the only one is already in front."""
    if len(item.windows) == 1 and item.windows[0].front:
        return None
    front = next((i for i, window in enumerate(item.windows) if window.front), None)
    return item.windows[0] if front is None else item.windows[-1]


class DockEdge(QWidget):
    """The strip that brings the dock back. The mouse has to rest on it, passing by does nothing."""

    reached = pyqtSignal()

    def __init__(self):
        super().__init__()
        floating(self)
        self._rest = QTimer(self)
        self._rest.setSingleShot(True)
        self._rest.setInterval(140)
        self._rest.timeout.connect(self.reached)

    def enterEvent(self, event) -> None:
        self._rest.start()

    def leaveEvent(self, event) -> None:
        self._rest.stop()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 1))
        p.end()


class DeskDock(QWidget):
    launch = pyqtSignal(str)
    focus = pyqtSignal(object)
    minimise = pyqtSignal(object)
    close_windows = pyqtSignal(object)
    pins_changed = pyqtSignal(list)

    def __init__(self, dress: Dress):
        super().__init__()
        self.dress = dress
        self.items: List[DockItem] = []
        self._mouse: Optional[float] = None
        self._near = Spring(0.0, 300, 28)                    # 1 with the mouse over the dock
        self._up = Spring(1.0, 260, 28)                      # 1 in place, 0 under the edge
        self._hops: dict = {}                                # key: when it was opened
        self._glass: Optional[QPixmap] = None
        self._glass_width = 0
        self._area = QRectF(0, 0, 1920, 1040)
        self.away, self._called = False, False               # a window needs the space, the mouse asked for it
        self._last = _time.monotonic()
        floating(self)
        self.setMouseTracking(True)
        self.edge = DockEdge()
        self.edge.reached.connect(self._call)
        self._frames = QTimer(self)
        self._frames.setInterval(16)
        self._frames.timeout.connect(self._on_frame)
        self._leave = QTimer(self)
        self._leave.setSingleShot(True)
        self._leave.setInterval(420)
        self._leave.timeout.connect(self._let_go)

    # ── contents ─────────────────────────────────────────────────────
    def set_items(self, items: List[DockItem]) -> None:
        if items == self.items:
            return
        opened = {item.key for item in items if item.windows} & {item.key for item in self.items if not item.windows}
        self.items = items
        for key in opened:
            self._hops.pop(key, None)                        # it is open, no need to keep hopping
        self._fit()
        self.update()

    def set_dress(self, dress: Dress) -> None:
        if dress != self.dress:
            self.dress, self._glass = dress, None
            self.update()

    def place(self, area: QRectF) -> None:
        """``area``: the screen without the Windows taskbar."""
        self._area = area
        self._fit()

    def _rest_width(self) -> float:
        count = len(self.items)
        return PAD * 2 + count * ICON + max(0, count - 1) * GAP + (GAP if self._split() else 0)

    def _split(self) -> int:
        """Where the open programs begin after the kept ones, 0 when there is nothing to separate."""
        kept = sum(item.pinned for item in self.items)
        return kept if 0 < kept < len(self.items) else 0

    def _fit(self) -> None:
        wide = int(self._rest_width() + ICON * GROW * 3 + AIR * 2)
        tall = int(LABEL + ICON * GROW + TRAY + BELOW)         # it ends where the desk does: the taskbar keeps its clicks
        x, bottom = self._area.center().x() - wide / 2, self._area.bottom()
        self.setGeometry(round(x), round(bottom - tall), wide, tall)
        self.edge.setGeometry(round(self._area.center().x() - self._rest_width() / 2), round(bottom - 3), max(1, round(self._rest_width())), 3)

    def resting_place(self) -> QRectF:
        """Where the glass is on the screen when the dock is out."""
        wide, area = self._rest_width(), self._area
        return QRectF(area.center().x() - wide / 2, area.bottom() - TRAY - BELOW, wide, TRAY)

    # ── where each icon is ───────────────────────────────────────────
    def _sizes(self) -> List[float]:
        near, at = self._near.value, self._mouse
        if at is None or near < 0.004:
            return [ICON] * len(self.items)
        x, sizes = self.width() / 2 - self._rest_width() / 2 + PAD, []
        for i in range(len(self.items)):
            x += GAP if i and i == self._split() else 0
            k = max(0.0, 1 - abs(at - (x + ICON / 2)) / REACH)
            sizes.append(ICON * (1 + GROW * near * k * k * (3 - 2 * k)))
            x += ICON + GAP
        return sizes

    def rects(self) -> Tuple[QRectF, List[QRectF]]:
        """The glass and the icons on it."""
        sizes = self._sizes()
        wide = PAD * 2 + sum(sizes) + max(0, len(sizes) - 1) * GAP + (GAP if self._split() else 0)
        base = self.height() - BELOW + (1 - self._up.value) * (TRAY + BELOW + AIR)
        tray = QRectF(self.width() / 2 - wide / 2, base - TRAY, wide, TRAY)
        x, icons, now = tray.left() + PAD, [], _time.monotonic()
        for i, (item, size) in enumerate(zip(self.items, sizes)):
            x += GAP if i and i == self._split() else 0
            hop, since = 0.0, now - self._hops.get(item.key, -99)
            if since < 2.4:                                   # opening: three hops that lose strength
                k = since % 0.8 / 0.8
                hop = 4 * k * (1 - k) * 20 * (1 - since / 3.2)
            icons.append(QRectF(x, base - PAD - size - hop, size, size))
            x += size + GAP
        return tray, icons

    def _index_at(self, pos: QPointF) -> Optional[int]:
        tray, icons = self.rects()
        if not tray.adjusted(0, -ICON * GROW, 0, BELOW + 2).contains(pos):
            return None
        return next((i for i, r in enumerate(icons) if r.left() - GAP / 2 <= pos.x() <= r.right() + GAP / 2), None)

    # ── coming and going ─────────────────────────────────────────────
    def step_aside(self, away: bool) -> None:
        """Leave the space to the window in front, or take it back."""
        if away != self.away:
            self.away = away
            self._aim()

    def _call(self) -> None:
        self._called = True
        self._aim()
        self.raise_()
        self._leave.start(900)

    def _let_go(self) -> None:
        self._called = False
        self._aim()

    def _aim(self) -> None:
        self._up.target = 0.0 if self.away and not self._called else 1.0
        if self._up.target and self.edge.isVisible():
            self.show()
        self._wake()

    def sleep(self) -> None:
        """Gone at once, nothing left running: a game or a film took the screen."""
        self._frames.stop()
        self._leave.stop()
        self.edge.hide()
        self.hide()

    def wake_up(self) -> None:
        if not self.edge.isVisible():
            self.edge.show()
            self._aim()

    def _wake(self) -> None:
        if not self._frames.isActive():
            self._last = _time.monotonic()
            self._frames.start()

    def _on_frame(self) -> None:
        now = _time.monotonic()
        dt, self._last = min(0.05, now - self._last), now
        self._near.step(dt)
        self._up.step(dt)
        self._hops = {key: at for key, at in self._hops.items() if now - at < 2.4}
        if self._near.settled() and self._up.settled() and not self._hops:
            self._near.snap()
            self._up.snap()
            if self._near.value == 0:
                self._mouse = None
            self._frames.stop()
            if self._up.value == 0:
                self.hide()
        self.update()

    # ── mouse ────────────────────────────────────────────────────────
    def mouseMoveEvent(self, event) -> None:
        inside = self._index_at(event.position()) is not None or self._near.target > 0 and self.rects()[0].contains(event.position())
        self._near.target = 1.0 if inside else 0.0
        if inside:
            self._mouse = event.position().x()
        self._leave.stop()
        self.setCursor(Qt.CursorShape.PointingHandCursor if inside else Qt.CursorShape.ArrowCursor)
        self._wake()

    def leaveEvent(self, event) -> None:
        self._near.target = 0.0
        self._leave.start(420)
        self._wake()

    def mousePressEvent(self, event) -> None:
        index = self._index_at(event.position())
        if index is None:
            return
        item = self.items[index]
        if event.button() == Qt.MouseButton.MiddleButton:
            self._open(item)
        elif event.button() == Qt.MouseButton.LeftButton:
            if not item.windows:
                self._open(item)
            elif next_window(item) is None:
                self.minimise.emit(item.windows[0])
            else:
                self.focus.emit(next_window(item))

    def _open(self, item: DockItem) -> None:
        if item.path:
            self._hops[item.key] = _time.monotonic()
            self._wake()
            self.launch.emit(item.path)

    def pins(self) -> List[str]:
        return [item.path for item in self.items if item.pinned]

    def toggle_pin(self, item: DockItem) -> None:
        self.pins_changed.emit([path for path in self.pins() if path != item.path] if item.pinned else self.pins() + [item.path])

    def contextMenuEvent(self, event) -> None:
        index = self._index_at(QPointF(event.pos()))
        if index is None:
            return
        item, menu = self.items[index], QMenu(self)
        style_menu(menu, self.dress.accent.name())
        for window in item.windows[:8]:
            menu.addAction(window.title[:46], lambda window=window: self.focus.emit(window))
        if item.windows:
            menu.addSeparator()
        if item.path:
            menu.addAction("Abrir outra janela" if item.windows else "Abrir", lambda: self._open(item))
            menu.addAction("Tirar do dock" if item.pinned else "Manter no dock", lambda: self.toggle_pin(item))
        if item.windows:
            menu.addAction("Fechar", lambda: self.close_windows.emit(item.windows))
        menu.aboutToHide.connect(lambda: self._leave.start(420))
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(event.globalPos() - QPoint(0, menu.sizeHint().height()))
        menu.activateWindow()                                 # so that a click anywhere else closes it

    # ── painting ─────────────────────────────────────────────────────
    def _tray_picture(self, wide: int) -> QPixmap:
        if self._glass is None or self._glass_width != wide:
            size = (wide + AIR * 2, int(TRAY) + AIR * 2)
            body = QRectF(AIR, AIR, wide, TRAY)

            def draw(p: QPainter) -> None:
                shadow(p, size, body, 24, self.dress)
                glass(p, body, 24, self.dress, 0.3, 0.9)

            self._glass, self._glass_width = still(size, self.devicePixelRatioF(), draw), wide
        return self._glass

    def paintEvent(self, event) -> None:
        if not self.items:
            return
        p = start_painting(self)
        tray, icons = self.rects()
        rest = self._tray_picture(round(self._rest_width()))
        ratio, height = self.devicePixelRatioF(), TRAY + AIR * 2
        if abs(tray.width() - self._glass_width) < 1:
            p.drawPixmap(QPointF(tray.left() - AIR, tray.top() - AIR), rest)
        else:  # the ends stay as they are, only the middle stretches
            left, right, end = round(tray.left() - AIR), round(tray.right() + AIR), AIR + 30
            middle = self._glass_width - 60
            for x, width, from_x, from_width in ((left, end, 0, end), (left + end, right - left - 2 * end, end, middle), (right - end, end, end + middle, end)):
                p.drawPixmap(QRectF(x, round(tray.top()) - AIR, width, height), rest, QRectF(from_x * ratio, 0, from_width * ratio, height * ratio))
        split = self._split()
        if split:
            x = (icons[split - 1].right() + icons[split].left()) / 2
            p.fillRect(QRectF(x - 0.5, tray.top() + 14, 1, TRAY - 28), alpha("#ffffff", 0.16))
        for item, rect in zip(self.items, icons):
            paint_program(p, rect, item.icon, item.name, self.dress)
            if item.windows:
                front = any(window.front for window in item.windows)
                wide = 14.0 if front else 4.0
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(self.dress.colours[0].lighter(140) if front else alpha("#ffffff", 0.6))
                p.drawRoundedRect(QRectF(rect.center().x() - wide / 2, tray.bottom() - 7.5, wide, 3.6), 1.8, 1.8)
        self._paint_name(p, icons)
        p.end()

    def _paint_name(self, p: QPainter, icons: List[QRectF]) -> None:
        near = self._near.value
        if self._mouse is None or near < 0.05:
            return
        index = min(range(len(icons)), key=lambda i: abs(icons[i].center().x() - self._mouse))
        font = sans(13.5, Weight.DemiBold)
        wide = min(260.0, text_width(self.items[index].name, font)) + 26
        x = max(4.0, min(self.width() - wide - 4, icons[index].center().x() - wide / 2))
        box = QRectF(x, icons[index].top() - 36 + (1 - near) * 8, wide, 28)
        p.setOpacity(min(1.0, near))
        glass(p, box, 14, self.dress, 0.12, 0.97)
        write(p, box, self.items[index].name, font, INK, CENTRE)
        p.setOpacity(1.0)
