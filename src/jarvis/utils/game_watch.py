"""Is a game holding the PC? (DXS edition)

A program that covers the whole screen counts as a game unless it is known not
to be one. From then on it holds the PC until it closes, so a quick trip to
another window changes nothing.
"""

from __future__ import annotations

import time
from typing import Callable, Optional, Tuple

from .windows_pc import normalise_name

NOT_GAMES = frozenset((
    "chrome", "msedge", "firefox", "opera", "brave", "vivaldi", "zen", "arc",                 # browsers, for videos
    "vlc", "mpc-hc64", "mpc-hc", "mpc-be64", "mpv", "potplayermini64", "wmplayer", "video.ui", "microsoft.media.player", "netflix", "primevideo",
    "stremio", "kodi", "plex", "spotify", "discord", "obs64", "powerpnt", "winword", "excel", "acrobat", "photos", "msrdc", "mstsc", "teamviewer", "anydesk",
    "wallpaper32", "wallpaper64", "wallpaperservice32", "webwallpaper32",                        # Wallpaper Engine
    "explorer", "applicationframehost", "lockapp", "searchhost", "startmenuexperiencehost", "shellexperiencehost", "scrnsave",
    "python", "pythonw", "code", "devenv", "blender", "photoshop", "afterfx", "adobe premiere pro", "resolve", "capcut",
))
LET_GO_SECONDS = 900.0        # a program still open but out of the way this long is not being played


def is_game(program: str) -> bool:
    """``program``: path of what covers the screen."""
    name = normalise_name(program.replace("\\", "/").rsplit("/", 1)[-1])
    name = name[:-4] if name.endswith(".exe") else name
    return bool(name) and name not in NOT_GAMES


def _alive(pid: int) -> bool:
    import psutil

    return psutil.pid_exists(pid)


class GameWatch:
    def __init__(self, pc, alive: Callable[[int], bool] = _alive, now: Callable[[], float] = time.monotonic):
        self._pc, self._alive, self._now = pc, alive, now
        self._game: Optional[Tuple[int, str]] = None
        self._seen = 0.0

    @property
    def game(self) -> str:
        """Path of the game holding the PC, "" when there is none."""
        return self._game[1] if self._game else ""

    def look(self) -> bool:
        """True while a game holds the PC."""
        pid, program = self._pc.foreground_process() if self._pc.foreground_is_fullscreen() else (0, "")
        if pid and (not program or is_game(program)):  # what hides its name is a protected game
            self._game, self._seen = (pid, program), self._now()
        elif self._game and (not self._alive(self._game[0]) or self._now() - self._seen > LET_GO_SECONDS):
            self._game = None
        return self._game is not None
