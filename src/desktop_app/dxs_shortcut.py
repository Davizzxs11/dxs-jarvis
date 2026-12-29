"""The shortcuts of DXS Jarvis open him directly, without a console window.

Older installs point them at ``ABRIR_DXS_JARVIS.bat``, which shows one.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable, Optional

from jarvis.debug import debug_log

PLACES = ("Desktop", "Startup", "Programs")
OLD = "abrir_dxs_jarvis.bat"


def _windows_shell() -> Any:  # pragma: no cover - Windows only
    import comtypes
    from comtypes.client import CreateObject

    comtypes.CoInitialize()
    return CreateObject("WScript.Shell", dynamic=True)


def _opens_console(shortcut: Path) -> bool:
    """A shortcut keeps its target as text, in one or two bytes a letter."""
    data = shortcut.read_bytes().lower()
    return OLD.encode() in data or OLD.encode("utf-16-le") in data


def open_without_console(root: Path, shell: Optional[Callable[[], Any]] = None) -> int:
    """Correct the shortcuts that go through the console. Returns how many."""
    python = root / ".venv" / "Scripts" / "pythonw.exe"
    if shell is None and sys.platform != "win32" or not python.is_file():
        return 0
    changed = 0
    try:
        windows = (shell or _windows_shell)()
        for place in PLACES:
            path = Path(windows.SpecialFolders(place)) / "DXS Jarvis.lnk"
            if not path.is_file() or not _opens_console(path):
                continue
            link = windows.CreateShortcut(str(path))
            link.TargetPath = str(python)
            link.Arguments = f'"{root / "scripts" / "dxs_launch.pyw"}"'
            link.WorkingDirectory = str(root)
            link.WindowStyle = 1
            link.Save()
            changed += 1
    except Exception as exc:
        debug_log(f"shortcut not corrected ({type(exc).__name__})", "desktop")
    return changed
