"""Open YouTube channels, videos, searches and well-known sites (DXS edition).

Shared by the ``openWeb`` tool and the quick commands. Every action ends in
a page opened in the user's browser (Chrome when asked) and a short
Portuguese description of what was opened.
"""

from __future__ import annotations

import re
from typing import Callable, Optional, Tuple
from urllib.parse import quote_plus

from . import youtube

SITES = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "instagram": "https://www.instagram.com",
    "insta": "https://www.instagram.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "tiktok": "https://www.tiktok.com",
    "twitch": "https://www.twitch.tv",
    "kick": "https://kick.com",
    "netflix": "https://www.netflix.com",
    "github": "https://github.com",
    "whatsapp": "https://web.whatsapp.com",
    "whatsapp web": "https://web.whatsapp.com",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "mercado livre": "https://www.mercadolivre.com.br",
    "shopee": "https://shopee.com.br",
    "amazon": "https://www.amazon.com.br",
    "spotify web": "https://open.spotify.com",
    "steam": "https://store.steampowered.com",
    "discord": "https://discord.com/app",
    "reddit": "https://www.reddit.com",
    "linkedin": "https://www.linkedin.com",
}
# Installed apps opened through their own links (the site is the fallback).
APP_URIS = {
    "spotify": ("spotify:", "https://open.spotify.com", "Spotify"),
    "discord": ("discord://", "https://discord.com/app", "Discord"),
    "steam": ("steam://open/main", "https://store.steampowered.com", "Steam"),
    "whatsapp": ("whatsapp://", "https://web.whatsapp.com", "WhatsApp"),
}
_DOMAIN = re.compile(r"^[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?$")
KINDS = ("youtube_channel", "youtube_video", "youtube_search", "site", "web_search")


def _site_key(name: str) -> str:
    key = (name or "").strip().lower()
    key = re.sub(r"^(?:o|a|os|as) ", "", key)
    return re.sub(r"^site (?:do |da |de )?", "", key)


def site_url(name: str) -> Optional[str]:
    key = _site_key(name)
    if key in APP_URIS:
        return APP_URIS[key][1]
    if key in SITES:
        return SITES[key]
    compact = key.replace(" ponto ", ".").replace(" ", "")
    if _DOMAIN.match(compact):
        return compact if compact.startswith("http") else f"https://{compact}"
    return None


def open_target(kind: str, query: str, browser: Optional[str], open_url: Callable[[str, Optional[str]], bool],
                find_channel: Optional[Callable[[str], Optional[str]]] = None,
                find_video: Optional[Callable[[str], Optional[str]]] = None,
                ) -> Tuple[bool, str]:
    """Open the page; returns (success, Portuguese message)."""
    find_channel = find_channel or youtube.find_channel
    find_video = find_video or youtube.find_video
    query = (query or "").strip()
    where = f" no {browser.title()}" if browser else ""
    if kind == "youtube_channel":
        url = find_channel(query) if query else None
        if url:
            ok = open_url(url, browser)
            handle = url.rsplit("/", 1)[-1]
            return ok, f"Abri o canal {handle} no YouTube{where}."
        ok = open_url(youtube.search_url(query, channels=True), browser)
        return ok, f"Não achei o canal direto, abri a busca por '{query}' no YouTube{where}."
    if kind == "youtube_video":
        url = find_video(query) if query else None
        if url:
            return open_url(url, browser), f"Abri o vídeo de '{query}' no YouTube{where}."
        ok = open_url(youtube.search_url(query), browser)
        return ok, f"Abri a busca por '{query}' no YouTube{where}."
    if kind == "youtube_search":
        return open_url(youtube.search_url(query), browser), f"Pesquisei '{query}' no YouTube{where}."
    if kind == "web_search":
        url = f"https://www.google.com/search?q={quote_plus(query)}"
        return open_url(url, browser), f"Pesquisei '{query}' no Google{where}."
    app = APP_URIS.get(_site_key(query))
    if app is not None and not browser and open_url(app[0], None):
        return True, f"Abri o {app[2]}."
    url = site_url(query) or ("https://www.youtube.com" if not query else None)
    if url is None:
        url = f"https://www.google.com/search?q={quote_plus(query)}"
        return open_url(url, browser), f"Não conheço esse site, pesquisei '{query}' no Google{where}."
    return open_url(url, browser), f"Abri {url.split('//', 1)[-1].rstrip('/')}{where}."
