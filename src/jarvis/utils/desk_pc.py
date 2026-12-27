"""What the top bar, the dock and the quick panel need from Windows (DXS edition).

``DeskPc`` does nothing and is what tests and other systems get;
``WindowsDeskPc`` is the real one. Nothing here hooks the keyboard or the
mouse, and nothing here touches a game: the shortcut is registered with
Windows, which only wakes its thread when the keys are pressed.
"""

from __future__ import annotations

import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from ..debug import debug_log
from .windows_pc import get_pc_backend, normalise_name

MODIFIERS = {"alt": 0x1, "ctrl": 0x2, "shift": 0x4, "win": 0x8}
NO_REPEAT = 0x4000


@dataclass(frozen=True)
class OpenWindow:
    handle: int
    title: str
    program: str                 # full path of the executable, "" when Windows does not tell
    front: bool = False
    minimised: bool = False


@dataclass(frozen=True)
class Glance:
    """The desk at one moment. Two equal glances need no repaint."""

    windows: Tuple[OpenWindow, ...] = ()
    places: Tuple[Tuple[int, int, int, int], ...] = ()        # of the ones not minimised, in real pixels
    online: bool = True
    battery: Optional[Tuple[int, bool]] = None                # percentage, plugged in


@dataclass(frozen=True)
class AppSound:
    name: str
    program: str
    level: int
    muted: bool


def program_key(path: str) -> str:
    """One name for a program, whatever the folder it runs from: ``discord``."""
    return normalise_name(Path(path.replace("\\", "/")).stem)


def parse_shortcut(text: str) -> Optional[Tuple[int, int]]:
    """(modifiers, key) of a shortcut such as ``ctrl+alt+d``. It needs a modifier and one letter or digit."""
    parts = [part.strip().lower() for part in (text or "").split("+")]
    if len(parts) < 2 or any(part not in MODIFIERS for part in parts[:-1]) or len(parts[-1]) != 1 or not parts[-1].isalnum() or not parts[-1].isascii():
        return None
    return sum(MODIFIERS[part] for part in set(parts[:-1])), ord(parts[-1].upper())


class DeskPc:
    def glance(self) -> Glance:
        return Glance()

    def focus(self, window: OpenWindow) -> None:
        """Bring it to the front, out of the taskbar if it was there."""

    def minimise(self, window: OpenWindow) -> None: ...

    def close(self, window: OpenWindow) -> None:
        """Ask it to close, as its X does: it may still ask to save."""

    def launch(self, path: str) -> bool:
        return False

    def pinned(self) -> List[str]:
        """What the user keeps on the Windows taskbar, in the order of its folder."""
        return []

    def target(self, path: str) -> str:
        """The program behind a shortcut, or the path itself."""
        return path

    def mixer(self) -> List[AppSound]:
        """Programs making sound, loudest name first by alphabet."""
        return []

    def set_app_volume(self, name: str, level: int) -> None: ...

    def set_master(self, level: float) -> None: ...

    def open_system(self, what: str) -> None:
        """``network``, ``notices`` or ``sound``: the panels of Windows itself."""

    def reserve_top(self, handle: int, left: int, top: int, right: int, height: int) -> None:
        """Keep a strip free so that maximised windows open under the bar."""

    def free_top(self, handle: int) -> None: ...

    def taskbar_hides(self) -> bool:
        return False

    def hide_taskbar(self, hide: bool) -> None:
        """Windows' own option: the taskbar slides away and comes back when the mouse touches the edge."""

    def on_shortcut(self, shortcut: str, tell: Callable[[], None]) -> Callable[[], None]:
        """Call ``tell`` when the keys are pressed. Returns what stops it."""
        return lambda: None


class WindowsDeskPc(DeskPc):  # pragma: no cover - Windows only
    def __init__(self):
        self._programs: Dict[int, str] = {}

    # ── windows ──────────────────────────────────────────────────────
    def _program(self, pid: int) -> str:
        if pid not in self._programs:
            if len(self._programs) > 400:
                self._programs.clear()
            self._programs[pid] = get_pc_backend().program_path(pid)
        return self._programs[pid]

    def glance(self) -> Glance:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.GetWindow.restype = user32.GetForegroundWindow.restype = wintypes.HWND
        backend, front = get_pc_backend(), user32.GetForegroundWindow() or 0
        windows, places = [], []
        for handle, title, pid in backend._program_windows():
            style = user32.GetWindowLongW(wintypes.HWND(handle), -20)
            if (style & 0x80 or user32.GetWindow(wintypes.HWND(handle), 4)) and not style & 0x40000:
                continue  # a palette or a dialogue, not a program of its own
            minimised = bool(user32.IsIconic(wintypes.HWND(handle)))
            windows.append(OpenWindow(int(handle), title, self._program(pid), handle == front, minimised))
            if not minimised:
                places.append(tuple(backend._frame(handle)))
        flags = wintypes.DWORD()
        online = bool(ctypes.windll.wininet.InternetGetConnectedState(ctypes.byref(flags), 0))
        import psutil

        power = psutil.sensors_battery()
        return Glance(tuple(windows), tuple(places), online, (round(power.percent), bool(power.power_plugged)) if power else None)

    def focus(self, window: OpenWindow) -> None:
        get_pc_backend()._focus(window.handle)

    def minimise(self, window: OpenWindow) -> None:
        import ctypes
        from ctypes import wintypes

        ctypes.windll.user32.ShowWindow(wintypes.HWND(window.handle), 6)

    def close(self, window: OpenWindow) -> None:
        import ctypes
        from ctypes import wintypes

        ctypes.windll.user32.PostMessageW(wintypes.HWND(window.handle), 0x0010, 0, 0)

    def launch(self, path: str) -> bool:
        try:
            os.startfile(path)
            return True
        except OSError as exc:
            debug_log(f"program not opened ({type(exc).__name__})", "desktop")
            return False

    def pinned(self) -> List[str]:
        folder = Path(os.environ.get("APPDATA", "")) / "Microsoft/Internet Explorer/Quick Launch/User Pinned/TaskBar"
        try:
            return [str(path) for path in sorted(folder.glob("*.lnk"), key=lambda path: path.stat().st_ctime)]
        except OSError:
            return []

    def target(self, path: str) -> str:
        from PyQt6.QtCore import QFileInfo

        return (QFileInfo(path).symLinkTarget() or path) if path.lower().endswith(".lnk") else path

    # ── sound ────────────────────────────────────────────────────────
    def mixer(self) -> List[AppSound]:
        found: Dict[str, AppSound] = {}
        for session in get_pc_backend()._sound_sessions():
            name = session.Process.name()
            if program_key(name) not in found:
                volume = session.SimpleAudioVolume
                found[program_key(name)] = AppSound(Path(name).stem, self._program(session.ProcessId), round(volume.GetMasterVolume() * 100), bool(volume.GetMute()))
        return sorted(found.values(), key=lambda sound: sound.name.lower())

    def set_app_volume(self, name: str, level: int) -> None:
        for session in get_pc_backend()._sound_sessions():
            if program_key(session.Process.name()) == normalise_name(name):
                session.SimpleAudioVolume.SetMasterVolume(max(0, min(100, level)) / 100, None)
                session.SimpleAudioVolume.SetMute(0, None)

    def set_master(self, level: float) -> None:
        import comtypes
        from pycaw.pycaw import AudioUtilities

        comtypes.CoInitialize()
        volume = AudioUtilities.GetSpeakers().EndpointVolume
        volume.SetMasterVolumeLevelScalar(max(0.0, min(1.0, level)), None)
        volume.SetMute(0, None)

    def open_system(self, what: str) -> None:
        address = {"network": "ms-availablenetworks:", "notices": "ms-actioncenter:", "sound": "ms-settings:sound"}[what]
        self.launch(address)

    # ── the strip at the top and the taskbar ─────────────────────────
    @staticmethod
    def _bar_message(message: int, handle: int = 0, edge: int = 0, area: Tuple[int, int, int, int] = (0, 0, 0, 0), state: int = 0):
        import ctypes
        from ctypes import wintypes

        class AppBarData(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uCallbackMessage", wintypes.UINT), ("uEdge", wintypes.UINT),
                        ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]

        data = AppBarData(ctypes.sizeof(AppBarData), handle, 0x0400 + 77, edge, wintypes.RECT(*area), state)
        send = ctypes.windll.shell32.SHAppBarMessage
        send.restype = ctypes.c_size_t
        return send(message, ctypes.byref(data)), data

    def reserve_top(self, handle: int, left: int, top: int, right: int, height: int) -> None:
        self._bar_message(0, handle)                                              # new
        area = (left, top, right, top + height)
        _, data = self._bar_message(2, handle, 1, area)                           # ask where it fits, at the top
        self._bar_message(3, handle, 1, (left, data.rc.top, right, data.rc.top + height))

    def free_top(self, handle: int) -> None:
        self._bar_message(1, handle)

    def taskbar_hides(self) -> bool:
        return bool(self._bar_message(4)[0] & 1)

    def hide_taskbar(self, hide: bool) -> None:
        import ctypes
        from ctypes import wintypes

        ctypes.windll.user32.FindWindowW.restype = wintypes.HWND
        handle = ctypes.windll.user32.FindWindowW("Shell_TrayWnd", None) or 0
        self._bar_message(10, handle, state=1 if hide else 0)

    def on_shortcut(self, shortcut: str, tell: Callable[[], None]) -> Callable[[], None]:
        keys = parse_shortcut(shortcut)
        if keys is None:
            return lambda: None
        import ctypes
        from ctypes import wintypes

        user32, ready, thread = ctypes.windll.user32, threading.Event(), []

        def listen() -> None:
            thread.append(ctypes.windll.kernel32.GetCurrentThreadId())
            taken = user32.RegisterHotKey(None, 1, keys[0] | NO_REPEAT, keys[1])
            ready.set()
            if not taken:
                debug_log("the shortcut of the quick panel belongs to another program", "desktop")
                return
            message = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:  # sleeps until the keys are pressed
                if message.message == 0x0312:
                    tell()
            user32.UnregisterHotKey(None, 1)

        threading.Thread(target=listen, name="dxs-atalho", daemon=True).start()
        ready.wait(2)
        return lambda: thread and user32.PostThreadMessageW(thread[0], 0x0012, 0, 0)


def get_desk_pc() -> DeskPc:
    return WindowsDeskPc() if sys.platform == "win32" else DeskPc()
