"""More about the video being watched: the song in its title, its page and its captions (DXS edition).

Windows tells a title and a channel, never the address. The page is found by a
search for both and only counts when its length matches the one playing.
"""

from __future__ import annotations

import re
from typing import Any, Callable, List, Optional, Tuple

from ..debug import debug_log
from . import youtube
from .windows_pc import normalise_name

_NOISE = re.compile(r"\s*[\(\[][^)\]]*(?:official|oficial|clipe|video|v[ií]deo|audio|[aá]udio|lyric|letra|visuali[sz]er|legendado|hd|4k|remaster|prod)[^)\]]*[\)\]]", re.I)
_TAIL = re.compile(r"\s*(?:\||//|#).*$|\s+-\s+(?:official|oficial|clipe|videoclipe|lyric|letra|[aá]udio).*$", re.I)
_CHANNEL_END = re.compile(r"\s*(?:-\s*topic|vevo|oficial|official)\s*$", re.I)
CAPTION_CHARS = 24_000
LANGUAGES = ("pt-BR", "pt", "pt-PT", "en", "es")


def song_of(title: str, channel: str) -> Optional[Tuple[str, str]]:
    """``(artist, song)`` when a video looks like a music clip, else None."""
    clean = _TAIL.sub("", _NOISE.sub("", title or "")).strip(" -\"“”")
    parts = re.split(r"\s+[-\u2013\u2014]\s+", clean, maxsplit=1)
    if len(parts) == 2 and all(1 <= len(p) <= 70 for p in parts):
        return parts[0].strip(), parts[1].strip(" \"“”")
    if re.search(r"(?:-\s*topic|vevo)\s*$", channel or "", re.I) and clean:
        return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", _CHANNEL_END.sub("", channel)).strip(), clean
    return None


def _seconds(text: str) -> int:
    total = 0
    for part in text.split(":"):
        total = total * 60 + int(part)
    return total


def find_page(title: str, channel: str, duration_ms: int, fetch: Callable[[str], str] = youtube._fetch) -> Optional[str]:
    """The id of the YouTube video that is playing, or None when no result is surely the same."""
    html = fetch(youtube.search_url(f"{title} {channel}".strip()))
    wanted = normalise_name(title)
    for found in re.finditer(r'"videoRenderer":\{"videoId":"([\w-]{11})"(.{0,6000}?)"lengthText":.{0,300}?"simpleText":"([\d:]+)"', html, re.S):
        code, middle, length = found.groups()
        name = re.search(r'"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', middle)
        same_length = duration_ms and abs(_seconds(length) - duration_ms / 1000) <= 2
        same_name = name and normalise_name(name.group(1).replace('\\"', '"').replace("\\u0026", "&")) == wanted
        if same_length and (same_name or not name):
            return code
        if same_name and not duration_ms:
            return code
    return None


def captions(video_id: str, api: Any = None) -> str:
    """The captions as plain text, "" when the video has none or YouTube does not give them."""
    try:
        if api is None:
            from youtube_transcript_api import YouTubeTranscriptApi

            api = YouTubeTranscriptApi()
        tracks = api.list(video_id)
        try:
            track = tracks.find_transcript(LANGUAGES)
        except Exception:
            track = next(iter(tracks))
        words = " ".join(" ".join(piece.text.split()) for piece in track.fetch())
    except Exception as exc:
        debug_log(f"captions unavailable ({type(exc).__name__})", "dxs")
        return ""
    return words


def shorten(text: str, limit: int = CAPTION_CHARS) -> str:
    """Even slices of a long text, so the end of the video counts as much as its beginning."""
    if len(text) <= limit:
        return text
    pieces, size = 12, limit // 12
    step = (len(text) - size) / (pieces - 1)
    cuts: List[str] = [text[int(i * step):int(i * step) + size] for i in range(pieces)]
    return " ... ".join(cuts)


def clock(ms: int) -> str:
    seconds = max(0, ms) // 1000
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"
