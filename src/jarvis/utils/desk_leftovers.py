"""Give back what version 1.19.0 borrowed from Windows and may not have returned (DXS edition).

That version kept a strip free at the top of the screen and could make the
taskbar hide itself. Both end with it, unless it was closed by force.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional, Tuple

from ..debug import debug_log

STRIP = 54                              # height of the strip, before the scale of the screen
Area = Tuple[int, int, int, int]


def area_without_strip(screen: Area, free: Area, scale: float) -> Optional[Area]:
    """The free area with the strip given back, None when what is missing at the top is not that strip."""
    if free[1] - screen[1] != round(STRIP * scale):
        return None
    return free[0], screen[1], free[2], free[3]


def taskbar_before(note: Path) -> Optional[bool]:
    """Whether the taskbar used to hide itself, None when nothing was changed."""
    try:
        return bool(json.loads(note.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return False


def give_back(folder: Path) -> None:
    """Called once when the app starts."""
    if sys.platform != "win32":
        return
    try:
        _give_back(folder)
    except Exception as exc:
        debug_log(f"leftovers not checked ({type(exc).__name__})", "desktop")


def _give_back(folder: Path) -> None:  # pragma: no cover - Windows only
    import ctypes
    from ctypes import wintypes

    class AppBarData(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uCallbackMessage", wintypes.UINT), ("uEdge", wintypes.UINT),
                    ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]

    user32 = ctypes.windll.user32
    note = Path(folder) / "barra-do-windows.json"
    before = taskbar_before(note)
    if before is not None:
        user32.FindWindowW.restype = wintypes.HWND
        data = AppBarData(ctypes.sizeof(AppBarData), user32.FindWindowW("Shell_TrayWnd", None))
        data.lParam = 1 if before else 0
        ctypes.windll.shell32.SHAppBarMessage(10, ctypes.byref(data))
        note.unlink(missing_ok=True)
    free = wintypes.RECT()
    user32.SystemParametersInfoW(0x30, 0, ctypes.byref(free), 0)
    screen = (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
    area = area_without_strip(screen, (free.left, free.top, free.right, free.bottom), user32.GetDpiForSystem() / 96)
    if area is not None:
        user32.SystemParametersInfoW(0x2F, 0, ctypes.byref(wintypes.RECT(*area)), 2)
