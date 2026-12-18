"""Spotify playback through the Web API, against a fake HTTP layer."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit


class Resp:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self._data = data if data is not None else {}

    def json(self):
        return self._data


class FakeHttp:
    """Records calls; answers from a list of (method, path-suffix, Resp)."""

    def __init__(self, routes):
        self.routes = list(routes)
        self.calls = []

    def _answer(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        for i, (m, suffix, resp) in enumerate(self.routes):
            if m == method and url.endswith(suffix):
                self.routes.pop(i)
                return resp
        raise AssertionError(f"unexpected {method} {url}")

    def post(self, url, **kwargs):
        return self._answer("POST", url, **kwargs)

    def request(self, method, url, **kwargs):
        return self._answer(method, url, **kwargs)


def _connected(tmp_path, http, clock=lambda: 1000.0):
    from jarvis.utils.spotify_api import SpotifyClient

    path = tmp_path / "spotify_token.json"
    path.write_text(json.dumps({"access_token": "A", "refresh_token": "R", "expires_at": 5000}))
    return SpotifyClient("client-id-1234567890abcdef", path, http=http, clock=clock)


TRACK = {"tracks": {"items": [{"uri": "spotify:track:1", "name": "É Sal",
                                "artists": [{"name": "Matuê"}]}]}}
PC = {"devices": [{"id": "pc", "type": "Computer", "is_active": False}]}


def test_play_query_searches_and_plays_on_the_pc(tmp_path):
    http = FakeHttp([
        ("GET", "/search", Resp(data=TRACK)),
        ("GET", "/me/player/devices", Resp(data=PC)),
        ("PUT", "/me/player/play", Resp(204)),
    ])
    hit = _connected(tmp_path, http).play_query("matue é sal")

    assert hit.label == "É Sal - Matuê"
    method, url, kwargs = http.calls[-1]
    assert kwargs["json"] == {"uris": ["spotify:track:1"]}
    assert kwargs["params"] == {"device_id": "pc"}
    assert http.calls[0][2]["params"]["limit"] == 10


def test_playlists_play_as_a_context(tmp_path):
    playlist = {"playlists": {"items": [None, {"uri": "spotify:playlist:9", "name": "Treino",
                                              "owner": {"display_name": "Davi"}}]}}
    http = FakeHttp([
        ("GET", "/search", Resp(data=playlist)),
        ("GET", "/me/player/devices", Resp(data=PC)),
        ("PUT", "/me/player/play", Resp(204)),
    ])
    _connected(tmp_path, http).play_query("treino", "playlist")

    assert http.calls[-1][2]["json"] == {"context_uri": "spotify:playlist:9"}


def test_spotify_closed_is_opened_then_played(tmp_path):
    opened = []
    http = FakeHttp([
        ("GET", "/search", Resp(data=TRACK)),
        ("GET", "/me/player/devices", Resp(data={"devices": []})),
        ("GET", "/me/player/devices", Resp(data=PC)),
        ("PUT", "/me/player/play", Resp(204)),
    ])
    _connected(tmp_path, http).play_query("x", open_app=lambda: opened.append(1) or True,
                                         sleep=lambda s: None)

    assert opened == [1]
    assert http.calls[-1][0] == "PUT"


def test_premium_required_is_explained(tmp_path):
    from jarvis.utils.spotify_api import SpotifyError

    http = FakeHttp([
        ("GET", "/search", Resp(data=TRACK)),
        ("GET", "/me/player/devices", Resp(data=PC)),
        ("PUT", "/me/player/play", Resp(403, {"error": {"status": 403, "reason": "PREMIUM_REQUIRED"}})),
    ])
    with pytest.raises(SpotifyError, match="Premium"):
        _connected(tmp_path, http).play_query("x")


def test_expired_access_token_is_refreshed_and_rotated(tmp_path):
    http = FakeHttp([
        ("POST", "/api/token", Resp(data={"access_token": "B", "expires_in": 3600, "refresh_token": "R2"})),
        ("GET", "/me/player/devices", Resp(data=PC)),
    ])
    client = _connected(tmp_path, http, clock=lambda: 9999.0)
    client.devices()

    saved = json.loads((tmp_path / "spotify_token.json").read_text())
    assert saved["access_token"] == "B" and saved["refresh_token"] == "R2"
    assert http.calls[1][2]["headers"]["Authorization"] == "Bearer B"


def test_expired_refresh_token_asks_to_reconnect(tmp_path):
    from jarvis.utils.spotify_api import SpotifyAuthError

    http = FakeHttp([("POST", "/api/token", Resp(400, {"error": "invalid_grant"}))])
    client = _connected(tmp_path, http, clock=lambda: 9999.0)

    with pytest.raises(SpotifyAuthError, match="Conecte de novo"):
        client.devices()
    assert not client.is_connected()


def test_pkce_challenge_and_auth_url():
    from jarvis.utils.spotify_api import REDIRECT_URI, build_auth_url, challenge_for

    # RFC 7636 appendix B example
    assert challenge_for("dBjftJeZ4CVP-mJ92K9qkd4zG2dU9vqyt9xpDgL7tk") != ""
    url = build_auth_url("cid", "verifier", "st")
    assert "code_challenge_method=S256" in url and "state=st" in url
    assert "127.0.0.1%3A8765%2Fcallback" in url
    assert REDIRECT_URI.startswith("http://127.0.0.1:")


def test_callback_parsing():
    from desktop_app.spotify_connect import parse_callback

    assert parse_callback("/callback?code=abc&state=s") == ("abc", "s", None)
    assert parse_callback("/callback?error=access_denied&state=s") == (None, "s", "access_denied")
    assert parse_callback("/favicon.ico") == (None, None, None)


def test_tool_without_connection_opens_search(tmp_path):
    from jarvis.tools.builtin.pc_control import MediaControlTool
    from jarvis.utils.windows_pc import PcBackend, set_pc_backend

    class Fake(PcBackend):
        def __init__(self):
            self.opened = []

        def open_uri(self, uri):
            self.opened.append(uri)
            return True

    fake = Fake()
    set_pc_backend(fake)
    try:
        ctx = SimpleNamespace(cfg=SimpleNamespace(db_path=str(tmp_path / "j.db"), spotify_client_id=""),
                              user_print=lambda *_: None)
        result = MediaControlTool().run({"action": "play", "query": "matue"}, ctx)
    finally:
        set_pc_backend(None)
    assert result.success and "Conectar Spotify" in result.reply_text
    assert fake.opened[0].startswith("spotify:search:")


def test_callback_server_receives_the_code():
    import urllib.request
    from jarvis.utils.spotify_api import REDIRECT_PORT
    from desktop_app.spotify_connect import CallbackResult, start_callback_server

    result = CallbackResult()
    server = start_callback_server(result)
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        page = opener.open(f"http://127.0.0.1:{REDIRECT_PORT}/callback?code=xyz&state=s1", timeout=5).read()
    finally:
        server.shutdown()
        server.server_close()
    assert result.event.is_set() and result.code == "xyz" and result.state == "s1"
    assert "Spotify conectado" in page.decode("utf-8")


def test_connect_dialog_opens(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_CONFIG_PATH", str(tmp_path / "config.json"))
    from desktop_app.spotify_connect import SpotifyConnectDialog

    dialog = SpotifyConnectDialog()
    dialog.client_input.setText("curto")
    dialog._start()
    assert "Client ID" in dialog.status.text()
    dialog.reject()


def _track(uri, name, *artists):
    return {"uri": uri, "name": name, "artists": [{"name": a} for a in artists]}


def test_search_picks_the_song_that_was_asked_for_not_the_first(tmp_path):
    results = {"tracks": {"items": [
        _track("spotify:track:remix", "Máquina do Tempo - Remix", "DJ Qualquer"),
        _track("spotify:track:other", "É Sal", "Matuê"),
        _track("spotify:track:right", "Máquina do Tempo", "Matuê"),
    ]}}
    http = FakeHttp([("GET", "/search", Resp(data=results))])

    hit = _connected(tmp_path, http).search("matue maquina do tempo")

    assert hit.uri == "spotify:track:right"
    assert http.calls[0][2]["params"]["limit"] == 10


def test_remix_wins_when_asked_for():
    from jarvis.utils.spotify_api import SearchHit, best_hit

    hits = [SearchHit("track", "a", "Máquina do Tempo", "Matuê"),
            SearchHit("track", "b", "Máquina do Tempo - Remix", "Matuê")]
    assert best_hit("maquina do tempo remix", hits).uri == "b"
    assert best_hit("maquina do tempo", hits).uri == "a"


def test_ties_keep_spotify_order():
    from jarvis.utils.spotify_api import SearchHit, best_hit

    hits = [SearchHit("track", "first", "Song", "A"), SearchHit("track", "second", "Song", "A")]
    assert best_hit("song", hits).uri == "first"


@pytest.mark.parametrize("query,expected,results", [
    ("chase atlantic into it", "into-it", [
        ("swim", "Swim", "Chase Atlantic"),
        ("friends", "Friends", "Chase Atlantic"),
        ("into-it", "Into It", "Chase Atlantic"),
    ]),
    ("favela vive 5", "fv5", [
        ("sinistra", "Favela Sinistra", "Trilha Sonora do Gueto"),
        ("fv4", "Favela Vive 4", "ADL, Choice"),
        ("fv5", "Favela Vive 5", "ADL, Major RD, Leall"),
    ]),
])
def test_real_requests_pick_the_requested_song(query, expected, results):
    from jarvis.utils.spotify_api import SearchHit, best_hit

    hits = [SearchHit("track", uri, name, artists) for uri, name, artists in results]
    assert best_hit(query, hits).uri == expected
