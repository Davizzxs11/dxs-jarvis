"""Spotify Web API for the DXS edition: search and start playback.

Uses the user's own Spotify developer app (Client ID only, Authorization Code
with PKCE, redirect ``http://127.0.0.1:8765/callback``). Playback control
needs a Premium account. Tokens live next to the Jarvis database in
``spotify_token.json``; refresh tokens expire after six months, so an
``invalid_grant`` discards the token and asks the user to connect again.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional
from urllib.parse import urlencode

import requests

from ..debug import debug_log

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
REDIRECT_PORT = 8765
REDIRECT_URI = f"http://127.0.0.1:{REDIRECT_PORT}/callback"
SCOPES = ("user-modify-playback-state user-read-playback-state user-read-currently-playing "
          "user-library-read playlist-read-private playlist-read-collaborative")
# Without these the token cannot see the user's own library: reconnect needed.
LIBRARY_SCOPES = ("user-library-read", "playlist-read-private")
DASHBOARD_URL = "https://developer.spotify.com/dashboard"

KINDS = ("track", "playlist", "album", "artist")
LIKED_URI = "liked:"  # marker for the user's Liked Songs (played as a track list)
_OWN_PLAYLIST_MIN_SCORE = 80


class SpotifyError(RuntimeError):
    """User-facing failure (message in Portuguese)."""


class SpotifyAuthError(SpotifyError):
    """The user must connect (or reconnect) Spotify."""


@dataclass
class SearchHit:
    kind: str
    uri: str
    name: str
    subtitle: str = ""

    @property
    def label(self) -> str:
        return f"{self.name} - {self.subtitle}" if self.subtitle else self.name


def token_path(cfg=None) -> Path:
    db_path = getattr(cfg, "db_path", None) if cfg is not None else None
    if not db_path:
        from ..config import load_settings
        db_path = load_settings().db_path
    return Path(os.path.expanduser(str(db_path))).parent / "spotify_token.json"


# ── PKCE ────────────────────────────────────────────────────────────────

def make_verifier() -> str:
    return secrets.token_urlsafe(64)[:96]


def challenge_for(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def build_auth_url(client_id: str, verifier: str, state: str) -> str:
    return AUTH_URL + "?" + urlencode({
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "code_challenge_method": "S256",
        "code_challenge": challenge_for(verifier),
        "scope": SCOPES,
        "state": state,
    })


# ── client ──────────────────────────────────────────────────────────────

class SpotifyClient:
    def __init__(self, client_id: str, path: Path, http=requests,
                 clock: Callable[[], float] = time.time):
        self.client_id = (client_id or "").strip()
        self.path = Path(path)
        self.http = http
        self.clock = clock

    # tokens
    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        try:
            tmp.chmod(0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)

    def disconnect(self) -> None:
        try:
            self.path.unlink()
        except OSError:
            pass

    def is_connected(self) -> bool:
        return bool(self.client_id and self._load().get("refresh_token"))

    def _store_token_response(self, payload: dict, previous_refresh: str = "",
                              previous_scope: str = "") -> None:
        self._save({
            "access_token": payload["access_token"],
            "refresh_token": payload.get("refresh_token") or previous_refresh,
            "expires_at": self.clock() + float(payload.get("expires_in", 3600)) - 60,
            "scope": payload.get("scope") or previous_scope,
        })

    def has_library_access(self) -> bool:
        """False for connections made before the library permissions existed."""
        granted = set(str(self._load().get("scope", "")).split())
        return all(scope in granted for scope in LIBRARY_SCOPES)

    def exchange_code(self, code: str, verifier: str) -> None:
        resp = self.http.post(TOKEN_URL, data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": self.client_id,
            "code_verifier": verifier,
        }, timeout=15)
        if resp.status_code != 200:
            raise SpotifyAuthError(f"O Spotify recusou a conexão ({_reason(resp)}).")
        payload = resp.json()
        self._store_token_response(payload, previous_scope=payload.get("scope") or SCOPES)

    def _access_token(self) -> str:
        if not self.client_id:
            raise SpotifyAuthError("Falta o Client ID do Spotify (Settings > DXS).")
        data = self._load()
        if not data.get("refresh_token"):
            raise SpotifyAuthError("O Spotify ainda não está conectado.")
        if data.get("access_token") and float(data.get("expires_at", 0)) > self.clock():
            return data["access_token"]
        resp = self.http.post(TOKEN_URL, data={
            "grant_type": "refresh_token",
            "refresh_token": data["refresh_token"],
            "client_id": self.client_id,
        }, timeout=15)
        if resp.status_code != 200:
            if _error_code(resp) == "invalid_grant":
                self.disconnect()
                raise SpotifyAuthError("A conexão com o Spotify expirou. Conecte de novo.")
            raise SpotifyError(f"O Spotify não renovou o acesso ({_reason(resp)}).")
        self._store_token_response(resp.json(), data["refresh_token"], data.get("scope", ""))
        return self._load()["access_token"]

    def _call(self, method: str, path: str, **kwargs):
        headers = {"Authorization": f"Bearer {self._access_token()}"}
        resp = self.http.request(method, API + path, headers=headers, timeout=15, **kwargs)
        if resp.status_code == 401:
            raise SpotifyAuthError("O Spotify recusou o acesso. Conecte de novo.")
        return resp

    # search & play
    def search(self, query: str, kind: str = "track") -> Optional[SearchHit]:
        """Best match for ``query`` among Spotify's top results.

        Spotify's first result is often a remix, cover or another song by the
        same artist, so the top ten are ranked against what the user said.
        """
        kind = kind if kind in KINDS else "track"
        resp = self._call("GET", "/search", params={"q": query, "type": kind, "limit": 10})
        if resp.status_code != 200:
            raise SpotifyError(f"A busca no Spotify falhou ({_reason(resp)}).")
        items = (resp.json().get(f"{kind}s") or {}).get("items") or []
        hits = [_hit(kind, i) for i in items if isinstance(i, dict) and i.get("uri")]
        best = best_hit(query, hits)
        if kind == "track" and (best is None or unexplained(query, best)):  # a word was ignored: maybe the artist
            for artist, title in artist_splits(query):
                resp = self._call("GET", "/search", params={"q": f"track:{title} artist:{artist}", "type": "track", "limit": 5})
                if resp.status_code != 200:
                    break
                found = (resp.json().get("tracks") or {}).get("items") or []
                hits += [_hit("track", i) for i in found if isinstance(i, dict) and i.get("uri")]
                best = best_hit(query, hits)
                if best is not None and not unexplained(query, best):
                    break
        return best

    # the user's own library
    def _require_library(self) -> None:
        if not self.has_library_access():
            raise SpotifyAuthError(
                "Preciso de permissão pra ver suas playlists e curtidas. Conecte o Spotify de novo."
            )

    def _library_get(self, path: str, params: dict):
        self._require_library()
        resp = self._call("GET", path, params=params)
        if resp.status_code == 403:
            raise SpotifyAuthError(
                "Preciso de permissão pra ver suas playlists e curtidas. Conecte o Spotify de novo."
            )
        if resp.status_code != 200:
            raise SpotifyError(f"O Spotify não mostrou sua biblioteca ({_reason(resp)}).")
        return resp.json()

    def liked_track_uris(self, limit: int = 50) -> List[str]:
        data = self._library_get("/me/tracks", {"limit": min(50, limit)})
        uris = []
        for entry in data.get("items") or []:
            track = entry.get("track") if isinstance(entry, dict) else None
            if isinstance(track, dict) and track.get("uri"):
                uris.append(track["uri"])
        return uris

    def my_playlists(self, max_items: int = 200) -> List[SearchHit]:
        hits: List[SearchHit] = []
        offset = 0
        while offset < max_items:
            data = self._library_get("/me/playlists", {"limit": 50, "offset": offset})
            items = [i for i in data.get("items") or [] if isinstance(i, dict) and i.get("uri")]
            hits.extend(_hit("playlist", i) for i in items)
            if len(items) < 50 or not data.get("next"):
                break
            offset += 50
        return hits

    def find_my_playlist(self, query: str) -> Optional[SearchHit]:
        """The user's own playlist that matches ``query``, if one is close enough."""
        best, best_score = None, 0.0
        for hit in self.my_playlists():
            score = score_hit(query, SearchHit("playlist", hit.uri, hit.name))
            if score > best_score:
                best, best_score = hit, score
        return best if best_score >= _OWN_PLAYLIST_MIN_SCORE else None

    def currently_playing(self) -> Optional[dict]:
        """What plays now: title, artist, art_url, progress_ms, duration_ms, is_playing."""
        resp = self._call("GET", "/me/player/currently-playing")
        if resp.status_code == 204 or resp.status_code != 200:
            return None
        data = resp.json() or {}
        item = data.get("item") or {}
        if not isinstance(item, dict) or not item.get("name"):
            return None
        images = (item.get("album") or {}).get("images") or []
        images = [i for i in images if isinstance(i, dict) and i.get("url")]
        art = None
        if images:
            fitting = [i for i in images if (i.get("width") or 0) >= 64]
            art = (min(fitting, key=lambda i: i.get("width") or 0) if fitting else images[-1])["url"]
        return {
            "title": item.get("name", ""),
            "artist": ", ".join(a.get("name", "") for a in item.get("artists") or [] if isinstance(a, dict)),
            "art_url": art,
            "progress_ms": int(data.get("progress_ms") or 0),
            "duration_ms": int(item.get("duration_ms") or 0),
            "is_playing": bool(data.get("is_playing")),
        }

    def devices(self) -> List[dict]:
        resp = self._call("GET", "/me/player/devices")
        if resp.status_code != 200:
            return []
        return [d for d in resp.json().get("devices") or [] if isinstance(d, dict)]

    def pick_device(self, devices: List[dict]) -> Optional[str]:
        usable = [d for d in devices if d.get("id") and not d.get("is_restricted")]
        for d in usable:
            if d.get("is_active"):
                return d["id"]
        for d in usable:
            if str(d.get("type", "")).lower() == "computer":
                return d["id"]
        return usable[0]["id"] if usable else None

    def play(self, hit: SearchHit, device_id: Optional[str]) -> None:
        if hit.uri == LIKED_URI:
            uris = self.liked_track_uris()
            if not uris:
                raise SpotifyError("Você ainda não tem músicas curtidas no Spotify.")
            body = {"uris": uris}
        elif hit.kind == "track":
            body = {"uris": [hit.uri]}
        else:
            body = {"context_uri": hit.uri}
        params = {"device_id": device_id} if device_id else None
        resp = self._call("PUT", "/me/player/play", params=params, json=body)
        if resp.status_code in (200, 202, 204):
            return
        reason = _error_reason(resp)
        if reason == "PREMIUM_REQUIRED":
            raise SpotifyError("O Spotify só deixa dar play por programa em conta Premium.")
        if resp.status_code == 404 or reason == "NO_ACTIVE_DEVICE":
            raise SpotifyError("NO_DEVICE")
        raise SpotifyError(f"O Spotify não deu play ({_reason(resp)}).")

    def by_link(self, uri: str) -> SearchHit:
        """What a ``spotify:kind:id`` address points to. Its name is a courtesy: some lists do not tell it."""
        _, kind, code = uri.split(":")
        resp = self._call("GET", f"/{kind}s/{code}")
        if resp.status_code == 200 and isinstance(resp.json(), dict) and resp.json().get("name"):
            return _hit(kind, {**resp.json(), "uri": uri})
        return SearchHit(kind, uri, {"track": "a música", "album": "o álbum", "playlist": "a playlist", "artist": "o artista"}[kind] + " do link", "")

    def resolve(self, query: str, kind: str) -> SearchHit:
        if kind == "link":
            return self.by_link(query)
        if kind == "liked":
            self._require_library()
            return SearchHit("liked", LIKED_URI, "suas Músicas Curtidas", "")
        if kind in ("my_playlist", "playlist"):
            try:
                own = self.find_my_playlist(query)
            except SpotifyAuthError:
                if kind == "my_playlist":
                    raise
                own = None
            if own is not None:
                return own
            if kind == "my_playlist":
                raise SpotifyError(f"Não achei uma playlist sua parecida com '{query}'.")
        hit = self.search(query, "playlist" if kind == "my_playlist" else kind)
        if hit is None:
            raise SpotifyError(f"Não achei '{query}' no Spotify.")
        return hit

    def _player_command(self, method: str, path: str) -> None:
        resp = self._call(method, path)
        if resp.status_code in (200, 202, 204):
            return
        reason = _error_reason(resp)
        if reason == "PREMIUM_REQUIRED":
            raise SpotifyError("O Spotify só deixa controlar por programa em conta Premium.")
        if resp.status_code == 404 or reason == "NO_ACTIVE_DEVICE":
            raise SpotifyError("NO_DEVICE")
        raise SpotifyError(f"O Spotify não obedeceu ({_reason(resp)}).")

    def pause(self) -> None:
        self._player_command("PUT", "/me/player/pause")

    def resume(self) -> None:
        self._player_command("PUT", "/me/player/play")

    def play_query(self, query: str, kind: str = "track",
                   open_app: Optional[Callable[[], bool]] = None,
                   sleep: Callable[[float], None] = time.sleep,
                   wait_seconds: float = 12.0) -> SearchHit:
        """Search and start playing; opens the Spotify app when no device is on.

        ``liked`` plays the user's Liked Songs; ``my_playlist`` only looks in
        the user's own playlists; ``playlist`` prefers them over public ones.
        """
        hit = self.resolve(query, kind)
        device = self.pick_device(self.devices())
        if device is None and open_app is not None:
            open_app()
            waited = 0.0
            while device is None and waited < wait_seconds:
                sleep(1.5)
                waited += 1.5
                device = self.pick_device(self.devices())
        if device is None:
            raise SpotifyError("Abra o Spotify no PC (ou no celular) e peça de novo.")
        try:
            self.play(hit, device)
        except SpotifyError as exc:
            if str(exc) != "NO_DEVICE":
                raise
            raise SpotifyError("O Spotify não achou onde tocar. Abra o app e peça de novo.") from exc
        debug_log(f"spotify playing {hit.kind}", "tools")
        return hit


def _hit(kind: str, item: dict) -> SearchHit:
    subtitle = ""
    if kind in ("track", "album"):
        subtitle = ", ".join(a.get("name", "") for a in item.get("artists") or [] if isinstance(a, dict))
    elif kind == "playlist":
        subtitle = (item.get("owner") or {}).get("display_name", "")
    return SearchHit(kind, item["uri"], item.get("name", ""), subtitle)


_VERSION_WORDS = ("remix", "cover", "karaoke", "instrumental", "ao vivo", "live",
                  "sped up", "slowed", "acustico", "acoustic", "versao", "version", "8d")


def _plain(text: str) -> str:
    import re
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text)).strip()


def score_hit(query: str, hit: SearchHit) -> float:
    """How well a result matches what the user asked for (0-100+)."""
    from rapidfuzz import fuzz

    q = _plain(query)
    name, subtitle = _plain(hit.name), _plain(hit.subtitle)
    both = f"{name} {subtitle}".strip()
    score = max(fuzz.token_set_ratio(q, both), fuzz.token_set_ratio(q, name))
    words = set(q.split())
    if name and set(name.split()) <= words:
        score += 15  # every word of the title was said
    artists = [_plain(a) for a in (hit.subtitle or "").split(",") if a.strip()]
    if any(set(artist.split()) <= words for artist in artists if artist):
        score += 5   # an artist was named
    asked = [word for word in _VERSION_WORDS if word in q]
    if asked:
        if any(word in name for word in asked):
            score += 20  # the version the user asked for
    elif any(word in name for word in _VERSION_WORDS):
        score -= 25  # remixes and covers only when asked for
    if hit.kind == "track":
        score -= 14 * min(2, len(unexplained(query, hit)))
    return score


_SMALL_WORDS = {"de", "da", "do", "das", "dos", "e", "a", "o", "as", "os", "com", "no", "na", "em", "um", "uma", "the", "of", "feat", "ft", "musica"}


def unexplained(query: str, hit: SearchHit) -> List[str]:
    """Words the user said that are in neither the title nor the artists."""
    from rapidfuzz import fuzz

    there = f"{_plain(hit.name)} {_plain(hit.subtitle)}".split()
    return [word for word in _plain(query).split()
            if len(word) > 1 and word not in _SMALL_WORDS and not any(fuzz.ratio(word, other) >= 78 for other in there)]


def artist_splits(query: str) -> List[tuple]:
    """(artist, title) guesses for "teto tudo azul": the artist first or last, one or two words."""
    words = _plain(query).split()
    splits = [(words[:1], words[1:]), (words[-1:], words[:-1]), (words[:2], words[2:]), (words[-2:], words[:-2])]
    return [(" ".join(a), " ".join(t)) for a, t in splits if a and t][:4]


def best_hit(query: str, hits: List[SearchHit]) -> Optional[SearchHit]:
    """Highest score wins; Spotify's own order breaks ties."""
    if not hits:
        return None
    ranked = sorted(enumerate(hits), key=lambda pair: (-score_hit(query, pair[1]), pair[0]))
    return ranked[0][1]


def _error_code(resp) -> str:
    try:
        data = resp.json()
    except Exception:
        return ""
    err = data.get("error") if isinstance(data, dict) else None
    return err if isinstance(err, str) else ""


def _error_reason(resp) -> str:
    try:
        data = resp.json()
    except Exception:
        return ""
    err = data.get("error") if isinstance(data, dict) else None
    return str(err.get("reason", "")) if isinstance(err, dict) else ""


def _reason(resp) -> str:
    try:
        data = resp.json()
    except Exception:
        return f"erro {resp.status_code}"
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, dict):
        message = err.get("message") or err.get("reason")
    else:
        message = data.get("error_description") or err
    return f"erro {resp.status_code}: {message}" if message else f"erro {resp.status_code}"
