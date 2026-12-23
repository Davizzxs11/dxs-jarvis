"""The video playing in a browser or player, as Windows knows it (DXS edition).

Windows keeps a list of what plays (the one behind the media keys), with the
title, the channel, the position and the picture. This reads that list and
sends play, pause and jumps to one entry of it. Nothing leaves the PC. Spotify
has its own way in ``spotify_api`` and is left out here.
"""

from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, List, Optional, Tuple

from ..debug import debug_log

_TICKS = 10_000                     # Windows counts time in 100 ns; this many are 1 ms
_PLAYING, _PAUSED = 4, 5
LONGEST_MS = 24 * 3600 * 1000       # a live stream gives an endless length
MAX_PICTURE = 4 * 1024 * 1024
# part of the id Windows gives -> executable stem, for the ones that differ
_PROGRAMS = (("chrome", "chrome"), ("msedge", "msedge"), ("microsoftedge", "msedge"), ("opera", "opera"), ("brave", "brave"), ("firefox", "firefox"),
             ("308046b0af4a39cb", "firefox"), ("vlc", "vlc"), ("zunevideo", "microsoft.media.player"), ("zunemusic", "microsoft.media.player"))


@dataclass(frozen=True)
class Video:
    title: str
    channel: str
    app: str                        # the id Windows gives to the program
    position_ms: int
    duration_ms: int                # 0 for a live stream
    playing: bool
    current: bool = False           # the one Windows would obey first

    @property
    def program(self) -> str:
        """Executable stem of the program that plays it."""
        low = self.app.lower()
        known = next((stem for part, stem in _PROGRAMS if part in low), None)
        return known or low.rsplit("\\", 1)[-1].removesuffix(".exe")


def _ms(span: Any) -> int:
    """A Windows time span, as a timedelta or in ticks, to milliseconds."""
    return int(span.total_seconds() * 1000) if hasattr(span, "total_seconds") else int(span or 0) // _TICKS


def _place(line: Any, playing: bool, now: datetime) -> Tuple[int, int]:
    """(position, length): browsers report the position only when something changes, so the time since then is added."""
    length, position = _ms(line.end_time) - _ms(line.start_time), _ms(line.position)
    if not 0 < length <= LONGEST_MS:
        return 0, 0
    stamp = line.last_updated_time
    if playing and isinstance(stamp, datetime) and stamp.year > 2000:
        stamp = stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
        position += max(0, int((now - stamp).total_seconds() * 1000))
    return min(length, max(0, position)), length


async def _sessions(manager: Any) -> Tuple[Any, List[Any]]:
    held = await manager.request_async()
    return held.get_current_session(), [s for s in held.get_sessions() if "spotify" not in s.source_app_user_model_id.lower()]


async def _describe(session: Any, current: Any, now: datetime) -> Optional[Video]:
    status = int(session.get_playback_info().playback_status)
    if status not in (_PLAYING, _PAUSED):
        return None
    words = await session.try_get_media_properties_async()
    if words is None or not (words.title or "").strip():
        return None
    position, length = _place(session.get_timeline_properties(), status == _PLAYING, now)
    app = session.source_app_user_model_id
    return Video(words.title.strip(), (words.artist or words.album_artist or "").strip(), app, position, length, status == _PLAYING,
                 bool(current is not None and current.source_app_user_model_id == app))


def pick(videos: List[Video]) -> Optional[Video]:
    """The one being watched: playing before paused, then the one Windows points to."""
    return max(videos, key=lambda v: (v.playing, v.current), default=None)


class VideoReader:
    """Reads and commands the video. Every call may take a moment, so keep it off the GUI thread."""

    def __init__(self, manager: Any = None, streams: Any = None):
        if manager is None:
            from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as manager
            from winrt.windows.storage import streams
            import winrt.windows.foundation  # noqa: F401 - the calls below return its types
            import winrt.windows.foundation.collections  # noqa: F401
        self._manager, self._streams = manager, streams

    def now(self) -> Optional[Video]:
        async def read() -> Optional[Video]:
            current, sessions = await _sessions(self._manager)
            moment = datetime.now(timezone.utc)
            found = []
            for session in sessions:
                try:
                    found.append(await _describe(session, current, moment))
                except Exception as exc:  # one program answering badly hides no other
                    debug_log(f"media session skipped ({type(exc).__name__})", "pc")
            return pick([video for video in found if video is not None])

        return asyncio.run(asyncio.wait_for(read(), 5))

    def music(self, action: str) -> bool:
        """Play or pause Spotify's own session. True when it took it."""
        async def send() -> bool:
            held = await self._manager.request_async()
            session = next((s for s in held.get_sessions() if "spotify" in s.source_app_user_model_id.lower()), None)
            if session is None:
                return False
            return bool(await (session.try_pause_async() if action == "pause" else session.try_play_async()))

        return asyncio.run(asyncio.wait_for(send(), 5))

    def picture(self, video: Video) -> Optional[bytes]:
        """The picture of the video, when its page gives one."""
        async def read() -> Optional[bytes]:
            for session in (await _sessions(self._manager))[1]:
                if session.source_app_user_model_id != video.app:
                    continue
                words = await session.try_get_media_properties_async()
                if words is None or words.title.strip() != video.title or words.thumbnail is None:
                    continue
                stream = await words.thumbnail.open_read_async()
                size = int(stream.size)
                if not 0 < size <= MAX_PICTURE:
                    return None
                buffer = self._streams.Buffer(size)
                await stream.read_async(buffer, size, self._streams.InputStreamOptions.READ_AHEAD)
                return bytes(buffer)
            return None

        return asyncio.run(asyncio.wait_for(read(), 5))

    def command(self, action: str, seconds: int = 0) -> bool:
        """play, pause, toggle or jump (``seconds``, negative goes back). False when the page does not take it."""
        async def send() -> bool:
            current, sessions = await _sessions(self._manager)
            moment = datetime.now(timezone.utc)
            known = [(s, await _describe(s, current, moment)) for s in sessions]
            chosen = pick([v for _, v in known if v is not None])
            session = next((s for s, v in known if v is not None and v == chosen), None)
            if session is None:
                return False
            if action == "play":
                return bool(await session.try_play_async())
            if action == "pause":
                return bool(await session.try_pause_async())
            if action == "toggle":
                return bool(await session.try_toggle_play_pause_async())
            if chosen.duration_ms and session.get_playback_info().controls.is_playback_position_enabled:
                goal = min(chosen.duration_ms - 500, max(0, chosen.position_ms + seconds * 1000))
                if await session.try_change_playback_position_async(goal * _TICKS):
                    return True
            return bool(await (session.try_rewind_async() if seconds < 0 else session.try_fast_forward_async()))

        return asyncio.run(asyncio.wait_for(send(), 5))


def open_reader() -> Optional[VideoReader]:
    """The reader of this PC, None where Windows or its library is missing."""
    if sys.platform != "win32":
        return None
    try:
        return VideoReader()
    except Exception as exc:
        debug_log(f"video reader unavailable ({type(exc).__name__})", "pc")
        return None


def jump_text(seconds: int) -> str:
    size = abs(seconds)
    amount = f"{size // 60} minuto{'s' if size >= 120 else ''}" if size >= 60 and size % 60 == 0 else f"{size} segundos"
    return f"{'Voltei' if seconds < 0 else 'Avancei'} {amount}."
