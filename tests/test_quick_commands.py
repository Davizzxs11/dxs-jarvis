"""DXS quick music commands: parsed and run without the LLM."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from jarvis.utils.spotify_api import SearchHit
from jarvis.utils.windows_pc import PcBackend

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("text,expected", [
    ("pausar musica", ("pause", "", "")),
    ("Jarvis, pausa a música por favor", ("pause", "", "")),
    ("para o som", ("pause", "", "")),
    ("próxima", ("next", "", "")),
    ("pula essa música", ("next", "", "")),
    ("pula a música", ("next", "", "")),
    ("música anterior", ("previous", "", "")),
    ("continua a música", ("resume", "", "")),
    ("toca uma música", ("resume", "", "")),
    ("tocar matue maquina do tempo", ("play", "matue maquina do tempo", "track")),
    ("Ei Jarvis, toca Matuê É Sal no Spotify", ("play", "Matuê É Sal", "track")),
    ("coloca a playlist de treino", ("play", "treino", "playlist")),
    ("bota o álbum Máquina do Tempo", ("play", "Máquina do Tempo", "album")),
    ("toca Máquina do Tempo do Matuê por favor", ("play", "Máquina do Tempo do Matuê", "track")),
    ("que música é essa?", ("now_playing", "", "")),
    ("qual é a capital da França", None),
    ("para de falar de futebol e me explica física quântica", None),
])
def test_parse(text, expected):
    from jarvis.reply.quick_commands import parse_command

    assert parse_command(text) == expected


class FakePc(PcBackend):
    def __init__(self):
        self.keys, self.opened = [], []

    def media_key(self, action):
        self.keys.append(action)

    def open_uri(self, uri):
        self.opened.append(uri)
        return True


class FakeClient:
    def __init__(self, connected=True):
        self.connected = connected
        self.calls = []

    def is_connected(self):
        return self.connected

    def pause(self):
        self.calls.append("pause")

    def resume(self):
        self.calls.append("resume")

    def play_query(self, query, kind, open_app=None):
        self.calls.append(("play", query, kind))
        return SearchHit("track", "spotify:track:1", "Máquina do Tempo", "Matuê")


def _run(text, client):
    from jarvis.reply.quick_commands import try_quick_command

    pc = FakePc()
    reply = try_quick_command(text, SimpleNamespace(), backend=pc, client_factory=lambda: client)
    return reply, pc


def test_pause_uses_spotify_when_connected():
    client = FakeClient()
    reply, pc = _run("pausar musica", client)
    assert reply == "Pausado." and client.calls == ["pause"] and pc.keys == []


def test_pause_uses_media_key_without_spotify():
    reply, pc = _run("pausar musica", FakeClient(connected=False))
    assert reply == "Pausado." and pc.keys == ["play_pause"]


def test_play_starts_the_song_in_portuguese():
    client = FakeClient()
    reply, _ = _run("tocar matue maquina do tempo", client)
    assert client.calls == [("play", "matue maquina do tempo", "track")]
    assert reply.startswith("Tocando Máquina do Tempo")


def test_play_without_connection_opens_search_and_explains():
    reply, pc = _run("toca matue", FakeClient(connected=False))
    assert pc.opened[0].startswith("spotify:search:")
    assert "Conectar Spotify" in reply


def test_other_questions_go_to_the_llm():
    reply, pc = _run("como tá o clima", FakeClient())
    assert reply is None and pc.keys == []


def test_engine_answers_music_commands_without_the_llm(monkeypatch):
    from jarvis.reply import engine, quick_commands

    monkeypatch.setattr(quick_commands, "try_quick_command", lambda text, cfg: "Pausado.")

    def no_llm(*a, **k):
        raise AssertionError("LLM must not be called")

    monkeypatch.setattr(engine, "chat_with_messages", no_llm)
    memory = SimpleNamespace(messages=[], add_message=lambda role, text: memory.messages.append((role, text)))
    reply = engine.run_reply_engine(None, SimpleNamespace(), None, "pausar musica", memory, quiet=True)

    assert reply == "Pausado."
    assert memory.messages == [("user", "pausar musica"), ("assistant", "Pausado.")]


@pytest.mark.parametrize("text,expected", [
    ("toque minha playlist de musicas curtidas", ("play", "", "liked")),
    ("toca minhas curtidas", ("play", "", "liked")),
    ("coloca as músicas curtidas", ("play", "", "liked")),
    ("toca minhas músicas curtidas no spotify", ("play", "", "liked")),
    ("toca minha playlist de treino", ("play", "treino", "my_playlist")),
    ("bota minha playlist Rolê", ("play", "Rolê", "my_playlist")),
    ("toca a playlist de treino", ("play", "treino", "playlist")),
])
def test_parse_library_requests(text, expected):
    from jarvis.reply.quick_commands import parse_command

    assert parse_command(text) == expected


def test_an_abbreviation_with_dots_is_not_a_site():
    from jarvis.reply.quick_commands import parse_web

    assert parse_web("abra uma O.S para o equipamento 6000") is None
    assert parse_web("abre exemplo.com.br/pagina") == ("site", "exemplo.com.br/pagina", None)


def test_a_playlist_link_plays_directly():
    client = FakeClient()
    link = "https://open.spotify.com/playlist/7110oQdXKCBofaBanEYo1Z?si=abc"
    _run(f"toca essa playlist {link}", client)
    _run(link, client)
    assert client.calls == [("play", "spotify:playlist:7110oQdXKCBofaBanEYo1Z", "link")] * 2
