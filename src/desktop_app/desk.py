"""The desk around the island: top bar, dock, quick panel and big lyrics (DXS edition).

``Desk`` decides what is on the screen and reads Windows for it, always in a
worker. A program that covers the screen puts everything away at once, and
then nothing here runs until it is gone.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

from PyQt6.QtCore import QObject, QRectF, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication

from jarvis.debug import debug_log
from jarvis.dxs import save_choice
from jarvis.utils import dxs_stores
from jarvis.utils.desk_pc import DeskPc, Glance, get_desk_pc
from desktop_app.big_lyrics import BigLyrics
from desktop_app.desk_bar import STRIP, BarFacts, BarPiece, day_text
from desktop_app.desk_dash import QuickPanel
from desktop_app.desk_dock import DeskDock, dock_items
from desktop_app.desk_glass import Dress

LOOK_MS = 2000
AFTER_CLICK_MS = 350                # Windows needs a moment to change windows
VOLUME_STEP = 0.02
COVERED = "Tem um programa em tela cheia agora. Sai dele e me pede de novo."


class Desk(QObject):
    _shortcut_pressed = pyqtSignal()        # comes from the thread that waits for the keys

    def __init__(self, helper, pc: Optional[DeskPc] = None, data_dir: Optional[Path] = None):
        super().__init__(helper)
        self.helper, self.pc, self._base = helper, pc or get_desk_pc(), data_dir
        self.bar: List[BarPiece] = []
        self.dock: Optional[DeskDock] = None
        self.panel: Optional[QuickPanel] = None
        self.stage: Optional[BigLyrics] = None
        self.covered = False                 # a program has the whole screen
        self.glance = Glance()
        self._pins: List[str] = []
        self._order: List[str] = []          # open programs as they appeared, so that no icon changes place
        self._windows_pins: Optional[List[str]] = None
        self._targets: Dict[str, str] = {}
        self._looking = self._reading = False
        self._waiting: Dict[str, Callable[[], None]] = {}     # the last volume asked of each program
        self._setting = False
        self._reserved = 0                   # the window that holds the strip at the top
        self._shortcut, self._drop_shortcut = "", lambda: None
        self._look_timer = self._timer(LOOK_MS, self._look)
        self._soon = self._timer(AFTER_CLICK_MS, self._look, once=True)
        self._minute = self._timer(1000, self._show_facts, once=True)
        self._shortcut_pressed.connect(lambda: self.helper._safely(self.toggle_panel))

    def _timer(self, ms: int, slot: Callable[[], None], once: bool = False) -> QTimer:
        timer = QTimer(self)
        timer.setInterval(ms)
        timer.setSingleShot(once)
        timer.timeout.connect(lambda: self.helper._safely(slot))
        return timer

    @property
    def notch(self):
        return self.helper.notch()

    @property
    def base(self) -> Path:
        return Path(self._base) if self._base else dxs_stores.data_dir()

    # ── life ─────────────────────────────────────────────────────────
    def attach(self) -> None:
        """Listen to the island. Called once there is one."""
        self.notch.front_seen.connect(lambda program, full: self.helper._safely(self.on_front, full))
        self.notch.volume_seen.connect(lambda level, muted: self.helper._safely(self._show_facts))
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            screen.availableGeometryChanged.connect(lambda area: self.helper._safely(self._place))
            screen.geometryChanged.connect(lambda area: self.helper._safely(self._place))

    def configure(self, cfg) -> None:
        dress = Dress(self.notch.theme, self.notch.accent.name()) if self.notch is not None else Dress()
        if cfg.dxs_bar and not self.bar:
            self.bar = [BarPiece(side, dress) for side in ("left", "right")]
            for piece in self.bar:
                piece.pressed.connect(lambda part: self.helper._safely(self.press, part))
                piece.wheeled.connect(lambda part, steps: self.helper._safely(self._wheel, part, steps))
        elif not cfg.dxs_bar and self.bar:
            self._free_strip()
            for piece in self.bar:
                piece.close()
                piece.deleteLater()
            self.bar = []
        if cfg.dxs_dock and self.dock is None:
            self.dock = DeskDock(dress)
            for signal, act in ((self.dock.focus, self.pc.focus), (self.dock.minimise, self.pc.minimise)):
                signal.connect(lambda window, act=act: self.helper._safely(self._on_window, act, window))
            self.dock.launch.connect(lambda path: self.helper._safely(self._launch, path))
            self.dock.close_windows.connect(lambda windows: self.helper._safely(self._close, windows))
            self.dock.pins_changed.connect(lambda pins: self.helper._safely(self._keep_pins, pins))
        elif not cfg.dxs_dock and self.dock is not None:
            self.dock.sleep()
            self.dock.edge.deleteLater()
            self.dock.deleteLater()
            self.dock = None
        self._pins = list(cfg.dxs_dock_pins)
        self._hide_taskbar(bool(cfg.dxs_hide_taskbar))
        self._listen_keys(cfg.dxs_panel_shortcut)
        self._dress()
        self._place()
        self._wake() if not self.covered else self._sleep()

    def finish(self) -> None:
        """Before the app ends: Windows gets back everything that was lent."""
        for timer in (self._look_timer, self._soon, self._minute):
            timer.stop()
        self._drop_shortcut()
        self._free_strip()
        self._hide_taskbar(False)
        if self.stage is not None:
            self.stage.close()

    def handles(self, action: str) -> Optional[Callable[[dict], None]]:
        return {"dash": lambda r: self.open_panel(), "big_lyrics": lambda r: self.open_lyrics()}.get(action)

    # ── on and off the screen ────────────────────────────────────────
    def on_front(self, covered: bool) -> None:
        if self.stage is not None and self.notch.game_in_front:
            self.stage.close()
        if covered == self.covered:
            return
        self.covered = covered
        self._sleep() if covered else self._wake()

    def _sleep(self) -> None:
        self._look_timer.stop()
        self._minute.stop()
        for piece in self.bar:
            piece.hide()
        if self.dock is not None:
            self.dock.sleep()
        if self.panel is not None:
            self.panel.close_panel()

    def _wake(self) -> None:
        if not self.bar and self.dock is None:
            self._look_timer.stop()
            self._minute.stop()
            return
        for piece in self.bar:
            piece.show()
        if self.bar and not self._reserved:
            self._reserve_strip()
        if self.dock is not None:
            self.dock.wake_up()
        self._look_timer.start()
        self._look()
        self._show_facts()

    def _place(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        whole, free = QRectF(screen.geometry()), QRectF(screen.availableGeometry())
        for piece in self.bar:
            piece.place(whole)
        if self.dock is not None:
            self.dock.place(free)

    def _dress(self) -> None:
        if self.notch is None:
            return
        dress = Dress(self.notch.theme, self.notch.accent.name())
        for widget in (*self.bar, self.dock, self.panel):
            if widget is not None:
                widget.set_dress(dress)

    # ── what Windows lends ───────────────────────────────────────────
    def _reserve_strip(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        area, ratio = screen.geometry(), screen.devicePixelRatio()
        self._reserved = int(self.bar[0].winId() or 0)
        if self._reserved:
            self.pc.reserve_top(self._reserved, area.x(), area.y(), area.x() + round(area.width() * ratio), round(STRIP * ratio))

    def _free_strip(self) -> None:
        if self._reserved:
            self.pc.free_top(self._reserved)
            self._reserved = 0

    def _hide_taskbar(self, hide: bool) -> None:
        """How the taskbar was is written down, so that it comes back even after a crash."""
        note = self.base / "barra-do-windows.json"
        if hide and not note.exists():
            note.parent.mkdir(parents=True, exist_ok=True)
            note.write_text(json.dumps(self.pc.taskbar_hides()), encoding="utf-8")
            self.pc.hide_taskbar(True)
        elif hide:
            self.pc.hide_taskbar(True)
        elif note.exists():
            try:
                before = bool(json.loads(note.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                before = False
            self.pc.hide_taskbar(before)
            note.unlink(missing_ok=True)

    def _listen_keys(self, shortcut: str) -> None:
        if shortcut != self._shortcut:
            self._drop_shortcut()
            self._shortcut, self._drop_shortcut = shortcut, self.pc.on_shortcut(shortcut, self._shortcut_pressed.emit)

    # ── looking at the windows ───────────────────────────────────────
    def _look(self) -> None:
        if self._looking or self.covered:
            return
        self._looking = True
        read_pins = self._windows_pins is None and self.dock is not None

        def work():
            pins = self.pc.pinned() if read_pins else None
            targets = {path: self.pc.target(path) for path in (pins or []) + self._pins if path not in self._targets}
            return self.pc.glance(), pins, targets

        def done(found) -> None:
            self._looking = False
            if found is None:
                return
            glance, pins, targets = found
            self._targets.update(targets)
            if pins is not None:
                self._windows_pins = pins
            self._seen(glance, bool(targets) or pins is not None)

        self.helper._run(work, done)

    def _seen(self, glance: Glance, pins_changed: bool = False) -> None:
        if self.covered:
            return
        self._dress()
        if glance == self.glance and not pins_changed:
            return
        self.glance = glance
        if self.dock is not None:
            self._fill_dock()
            self.dock.step_aside(self._covers_dock(glance))
        for widget in (*self.bar, self.dock):
            if widget is not None:
                widget.raise_()              # a new window may have come over them
        self._show_facts()

    def _fill_dock(self) -> None:
        pins = self._pins or self._windows_pins or []
        items = dock_items(pins, self.glance.windows, lambda path: self._targets.get(path, path))
        opened = [item.key for item in items if not item.pinned]
        self._order = [key for key in self._order if key in opened] + [key for key in opened if key not in self._order]
        self.dock.set_items(sorted(items, key=lambda item: -1 if item.pinned else self._order.index(item.key)))

    def _covers_dock(self, glance: Glance) -> bool:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return False
        area, ratio, dock = screen.geometry(), screen.devicePixelRatio(), self.dock.resting_place()
        return any(QRectF(area.x() + (left - area.x()) / ratio, area.y() + (top - area.y()) / ratio, (right - left) / ratio, (bottom - top) / ratio).intersects(dock)
                   for left, top, right, bottom in glance.places)

    def _show_facts(self) -> None:
        if not self.bar or self.notch is None or self.covered:
            return
        now, weather = datetime.now(), self.notch.weather_snapshot() or {}
        level, muted = self.notch.volume_snapshot()
        front = next((window for window in self.glance.windows if window.front), None)
        temp = weather.get("temp")
        facts = BarFacts(now.strftime("%H:%M"), day_text(now), front.program if front else "", front.title if front else "",
                         None if temp is None else round(temp), weather.get("scene", "clear"), bool(weather.get("is_day", True)),
                         None if level is None else round(level * 100), muted, self.glance.online, self.glance.battery,
                         self.notch.song_on_stage()[0] is not None)
        self._dress()
        for piece in self.bar:
            piece.set_facts(facts)
        self._minute.start(60_050 - (now.second * 1000 + now.microsecond // 1000))

    # ── clicks ───────────────────────────────────────────────────────
    def press(self, part: str) -> None:
        if part == "jarvis":
            self.helper.open_page("home")
        elif part == "lyrics":
            self.open_lyrics()
        elif part in ("clock", "weather", "volume"):
            self.toggle_panel()
        elif part in ("network", "notices"):
            self.helper._run(lambda: self.pc.open_system(part), lambda _: None)

    def _wheel(self, part: str, steps: int) -> None:
        level, _muted = self.notch.volume_snapshot()
        if part == "volume" and level is not None:
            self._set_volume("", lambda: self.pc.set_master(max(0.0, min(1.0, level + steps * VOLUME_STEP))))

    def _on_window(self, act: Callable, window) -> None:
        self.helper._run(lambda: act(window), lambda _: self._soon.start())

    def _launch(self, path: str) -> None:
        self.helper._run(lambda: self.pc.launch(path), lambda opened: None if opened else self.helper._say("O Windows não conseguiu abrir esse programa."))

    def _close(self, windows) -> None:
        self.helper._run(lambda: [self.pc.close(window) for window in windows], lambda _: self._soon.start())

    def _keep_pins(self, pins: List[str]) -> None:
        self._pins = pins
        save_choice({"dxs_dock_pins": pins})
        self._fill_dock()

    # ── the quick panel ──────────────────────────────────────────────
    def toggle_panel(self) -> None:
        if self.panel is not None and self.panel.isVisible():
            self.panel.close_panel()
        else:
            self.open_panel()

    def open_panel(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if self.covered:
            self.helper._say(COVERED)
        if self.covered or screen is None or self.notch is None:
            return
        if self.panel is None:
            self.panel = QuickPanel(Dress(self.notch.theme, self.notch.accent.name()), self.notch.music_snapshot)
            self.panel.media.connect(lambda action: self.helper._safely(self.notch.press_media, action))
            self.panel.lyrics.connect(lambda: self.helper._safely(self.open_lyrics))
            self.panel.needs_readings.connect(lambda: self.helper._safely(self._read_for_panel))
            self.panel.app_volume.connect(lambda name, level: self._set_volume(name, lambda: self.pc.set_app_volume(name, level)))
            self.panel.master_volume.connect(lambda level: self._set_volume("", lambda: self.pc.set_master(level)))
        self._dress()
        self.panel.weather = self.notch.weather_snapshot()
        level, muted = self.notch.volume_snapshot()
        self.panel.master = (round((level or 0) * 100), muted)
        self.panel.busy_days = self._busy_days()
        self.panel.open_at(QRectF(screen.geometry()), STRIP)

    def _busy_days(self) -> list:
        from jarvis.utils.reminders import ReminderStore, reminders_path

        try:
            return [reminder.due_dt.date() for reminder in ReminderStore(reminders_path()).pending()]
        except Exception as exc:
            debug_log(f"reminders not read ({type(exc).__name__})", "desktop")
            return []

    def _read_for_panel(self) -> None:
        if self._reading:
            return
        self._reading = True

        def done(found) -> None:
            self._reading = False
            if found is None or self.panel is None or not self.panel.isVisible() or self.panel.dragging:
                return
            stats, sounds = found
            level, muted = self.notch.volume_snapshot()
            master = self.panel.master if level is None else (round(level * 100), muted)
            changed = sounds != self.panel.sounds or master != self.panel.master
            self.panel.stats, self.panel.sounds, self.panel.master = stats, sounds, master
            if changed:
                self.panel.refresh()

        self.helper._run(lambda: (dxs_stores.pc_meters(), self._mixer()), done)

    def _mixer(self) -> list:
        try:
            return self.pc.mixer()
        except Exception as exc:  # no sound card, or it was unplugged
            debug_log(f"program volumes not read ({type(exc).__name__})", "desktop")
            return []

    def _set_volume(self, name: str, work: Callable[[], None]) -> None:
        """One change at a time; while it is being made only the newest one waits."""
        self._waiting[name] = work
        self._next_volume()

    def _next_volume(self) -> None:
        if self._setting or not self._waiting:
            return
        self._setting = True
        work = self._waiting.pop(next(iter(self._waiting)))

        def done(_result) -> None:
            self._setting = False
            self._next_volume()

        self.helper._run(work, done)

    # ── the big lyrics ───────────────────────────────────────────────
    def open_lyrics(self) -> None:
        if self.stage is not None or self.notch is None:
            return
        if self.covered:
            self.helper._say(COVERED)
            return
        notch = self.notch
        notch.on_stage = True
        self.stage = BigLyrics(notch.song_on_stage, notch.song_lines, lambda: notch._beat)
        self.stage.media.connect(lambda action: self.helper._safely(notch.press_media, action))
        self.stage.closed.connect(self._stage_closed)
        self.stage.open()

    def _stage_closed(self) -> None:
        if self.notch is not None:
            self.notch.on_stage = False
        if self.stage is not None:
            self.stage.deleteLater()
        self.stage = None
