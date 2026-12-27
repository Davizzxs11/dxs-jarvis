"""Is what covers the screen a game, and which one? (DXS edition)

Everything is, unless it is known not to be one.
"""

from __future__ import annotations

from .windows_pc import normalise_name

NOT_GAMES = frozenset((
    "chrome", "msedge", "firefox", "opera", "brave", "vivaldi", "zen", "arc",                 # browsers, for videos
    "vlc", "mpc-hc64", "mpc-hc", "mpc-be64", "mpv", "potplayermini64", "wmplayer", "video.ui", "microsoft.media.player", "netflix", "primevideo",
    "stremio", "kodi", "plex", "spotify", "discord", "obs64", "powerpnt", "winword", "excel", "acrobat", "photos", "msrdc", "mstsc", "teamviewer", "anydesk",
    "wallpaper32", "wallpaper64", "wallpaperservice32", "webwallpaper32",                        # Wallpaper Engine
    "explorer", "applicationframehost", "lockapp", "searchhost", "startmenuexperiencehost", "shellexperiencehost", "scrnsave",
    "python", "pythonw", "code", "devenv", "blender", "photoshop", "afterfx", "adobe premiere pro", "resolve", "capcut",
))


def game_name(program: str) -> str:
    """The name a game is remembered by, from the path of what covers the screen; "" when it is not a game."""
    name = normalise_name(program.replace("\\", "/").rsplit("/", 1)[-1])
    name = name[:-4] if name.endswith(".exe") else name
    return "" if name in NOT_GAMES else name
