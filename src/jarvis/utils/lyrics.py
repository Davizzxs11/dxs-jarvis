"""Synced lyrics of the song playing, from LRCLIB (open database, no key).

Only the title, the artist and the length of the song are sent. Lines are kept
in memory for the songs of this session and never written anywhere.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from ..debug import debug_log

API = "https://lrclib.net/api"
HEADERS = {"User-Agent": "DXS Jarvis (https://github.com/Davizzxs11/dxs-jarvis)"}
_STAMP = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")
_EXTRA = re.compile(r"\s*(?:-\s.*(?:remaster|live|ao vivo|version|vers[aã]o|edit|mix|mono|stereo).*|[(\[](?:feat|ft|with|com|part)\.? .*?[)\]])\s*$", re.I)
KEPT = 40


@dataclass(frozen=True)
class Line:
    start_ms: int
    text: str


def parse_lrc(text: str) -> List[Line]:
    """"[01:02.34] words" lines in order; one line may carry several stamps."""
    lines = []
    for raw in (text or "").splitlines():
        stamps = list(_STAMP.finditer(raw))
        words = " ".join(_STAMP.sub("", raw).split())
        for found in stamps:
            minutes, seconds, fraction = found.groups()
            lines.append(Line((int(minutes) * 60 + int(seconds)) * 1000 + int((fraction or "0").ljust(3, "0")), words))
    return sorted(lines, key=lambda line: line.start_ms)


def line_at(lines: List[Line], position_ms: int) -> Tuple[int, float]:
    """Index of the line being sung (-1 before the first) and how much of it has passed, 0 to 1."""
    index = bisect_right([line.start_ms for line in lines], position_ms) - 1
    if index < 0:
        return -1, 0.0
    start = lines[index].start_ms
    end = lines[index + 1].start_ms if index + 1 < len(lines) else start + 5000
    return index, min(1.0, (position_ms - start) / max(1, min(end - start, 7000)))


def fetch_lines(title: str, artist: str, duration_ms: int, get: Optional[Callable] = None) -> List[Line]:
    """The synced lines, or [] when the song has none. Raises when the service cannot be reached."""
    if get is None:
        import requests

        get = requests.get
    seconds, singer = round(duration_ms / 1000), artist.split(",")[0].strip()
    reply = get(f"{API}/get", params={"track_name": title, "artist_name": artist, "duration": seconds}, headers=HEADERS, timeout=8)
    if reply.status_code == 200:
        lines = parse_lrc(reply.json().get("syncedLyrics") or "")
        if lines:
            return lines
    elif reply.status_code != 404:
        reply.raise_for_status()
    plain = _EXTRA.sub("", title)
    reply = get(f"{API}/search", params={"track_name": plain, "artist_name": singer}, headers=HEADERS, timeout=8)
    reply.raise_for_status()
    near = [item for item in reply.json() or [] if item.get("syncedLyrics") and abs(float(item.get("duration") or 0) - seconds) <= 3]
    near.sort(key=lambda item: abs(float(item["duration"]) - seconds))
    return parse_lrc(near[0]["syncedLyrics"]) if near else []


class LyricBook:
    """Lyrics by song. Asks once for each, a failed connection is asked again later."""

    def __init__(self, get: Optional[Callable] = None):
        self._get = get
        self._songs: Dict[Tuple[str, str], List[Line]] = {}

    def known(self, title: str, artist: str) -> Optional[List[Line]]:
        return self._songs.get((title, artist))

    def fetch(self, title: str, artist: str, duration_ms: int) -> List[Line]:
        try:
            lines = fetch_lines(title, artist, duration_ms, self._get)
        except Exception as exc:
            debug_log(f"lyrics unavailable ({type(exc).__name__})", "dxs")
            return []
        if len(self._songs) >= KEPT:
            self._songs.pop(next(iter(self._songs)))
        self._songs[(title, artist)] = lines
        return lines
