"""YouTube lookups for the DXS edition, without an API key.

YouTube's own search page embeds its results as JSON. The first channel
handle or video id is enough to open the right page directly; when nothing
can be read the caller opens the search page instead.
"""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import quote_plus

import requests

from ..debug import debug_log

SEARCH_URL = "https://www.youtube.com/results?search_query={q}"
CHANNEL_FILTER = "&sp=EgIQAg%253D%253D"
_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"),
    "Accept-Language": "pt-BR,pt;q=0.9",
    "Cookie": "CONSENT=YES+1",
}
_CHANNEL_RE = re.compile(r'"channelRenderer":\{"channelId":"[^"]+".*?"canonicalBaseUrl":"(/@[^"]+)"', re.S)
_HANDLE_RE = re.compile(r'"canonicalBaseUrl":"(/@[^"]+)"')
_VIDEO_RE = re.compile(r'"videoRenderer":\{"videoId":"([\w-]{11})"')


def search_url(query: str, channels: bool = False) -> str:
    return SEARCH_URL.format(q=quote_plus(query)) + (CHANNEL_FILTER if channels else "")


def _fetch(url: str, http=requests, timeout: float = 8.0) -> str:
    try:
        resp = http.get(url, headers=_HEADERS, timeout=timeout)
        if resp.status_code == 200:
            return resp.text
        debug_log(f"youtube search HTTP {resp.status_code}", "tools")
    except Exception as exc:
        debug_log(f"youtube search failed ({type(exc).__name__})", "tools")
    return ""


def channel_url_from_html(html: str) -> Optional[str]:
    match = _CHANNEL_RE.search(html) or _HANDLE_RE.search(html)
    return f"https://www.youtube.com{match.group(1)}" if match else None


def video_url_from_html(html: str) -> Optional[str]:
    match = _VIDEO_RE.search(html)
    return f"https://www.youtube.com/watch?v={match.group(1)}" if match else None


def find_channel(query: str, http=requests) -> Optional[str]:
    return channel_url_from_html(_fetch(search_url(query, channels=True), http))


def find_video(query: str, http=requests) -> Optional[str]:
    return video_url_from_html(_fetch(search_url(query), http))
