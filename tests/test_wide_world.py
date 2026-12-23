"""What Jarvis hears from outside the PC: Steam, matches, OBS, live events, captions, FPS and the phone."""

from __future__ import annotations

import json
import struct
from datetime import datetime

import pytest

from jarvis.utils import game_fps, video_extras
from jarvis.utils.live_score import MatchWatch, line
from jarvis.utils.obs_client import NOT_OPEN, TURN_ON, Obs, ObsError, answer_challenge, obs_settings
from jarvis.utils.phone_bot import MOST_TRIES, ONLY_ON_PC, PhoneBot
from jarvis.utils.steam_watch import SteamList, money, search
from jarvis.utils.stream_events import ActivityListener, clean_token, read_event

pytestmark = pytest.mark.unit


class Reply:
    def __init__(self, body, status=200):
        self._body, self.status_code = body, status

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


# ── the video ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("title,channel,expected", [
    ("Cantor Fulano - Nome da Faixa (Clipe Oficial)", "Canal", ("Cantor Fulano", "Nome da Faixa")),
    ("Banda - Outra Faixa [Official Video] | Selo", "x", ("Banda", "Outra Faixa")),
    ("Faixa Solta", "Cantora Beltrana - Topic", ("Cantora Beltrana", "Faixa Solta")),
    ("Faixa Solta (Lyric Video)", "BandaLegalVEVO", ("Banda Legal", "Faixa Solta")),
    ("Como trocar o óleo do caminhão", "Oficina", None),
])
def test_a_clip_tells_its_song(title, channel, expected):
    assert video_extras.song_of(title, channel) == expected


def result(code, title, length):
    return (f'"videoRenderer":{{"videoId":"{code}","title":{{"runs":[{{"text":"{title}"}}]}},"x":1,'
            f'"lengthText":{{"accessibility":{{}},"simpleText":"{length}"}}}}')


def test_the_page_of_the_video_must_match_name_and_length():
    html = result("AAAAAAAAAAA", "Outro título", "10:00") + result("BBBBBBBBBBB", "Meu Vídeo", "9:10") + result("CCCCCCCCCCC", "Meu Vídeo", "10:01")
    assert video_extras.find_page("Meu vídeo", "Canal", 600_000, lambda url: html) == "CCCCCCCCCCC"
    assert video_extras.find_page("Meu vídeo", "Canal", 1_000_000, lambda url: html) is None


def test_long_captions_keep_the_end():
    text = shorten = video_extras.shorten("inicio " + "x" * 90_000 + " fim")
    assert len(text) <= video_extras.CAPTION_CHARS + 100 and shorten.startswith("inicio") and shorten.endswith("fim")
    assert [video_extras.clock(ms) for ms in (5_000, 754_000, 3_725_000)] == ["0:05", "12:34", "1:02:05"]


# ── Steam ───────────────────────────────────────────────────────────────
def store(price, discount):
    def get(url, params, timeout):
        if "storesearch" in url:
            return Reply({"items": [{"id": 1, "name": "Outro Jogo 2"}, {"id": 7, "name": "Jogo Bom"}]})
        return Reply({"7": {"data": {"name": "Jogo Bom", "price_overview": {"final": price, "discount_percent": discount}}}})
    return get


def test_a_watched_game_is_news_once_when_it_gets_cheaper(tmp_path):
    games = SteamList(tmp_path / "steam.json")
    offer = search("jogo bom", store(10_000, 0))
    assert (offer.id, money(offer.price)) == (7, "R$ 100,00")
    games.add(offer)
    assert games.check(store(10_000, 0)) == []
    assert [(o.name, o.discount) for o in games.check(store(2_500, 75))] == [("Jogo Bom", 75)]
    assert games.check(store(2_500, 75)) == [] and games.check(store(10_000, 0)) == []
    assert len(games.check(store(5_000, 50))) == 1
    assert games.remove("jogo") == "Jogo Bom" and games.all() == []


def test_steam_out_of_reach_changes_nothing(tmp_path):
    games = SteamList(tmp_path / "steam.json")
    games.add(search("jogo bom", store(10_000, 0)))
    assert games.check(lambda *a, **k: Reply({}, 500)) == [] and games.all()[0].price == 10_000


# ── the match ───────────────────────────────────────────────────────────
def game(state="in", home=0, away=0):
    return {"home": "Meu Time", "away": "Rival", "home_score": str(home), "away_score": str(away), "state": state, "time": "16:00", "mine": True}


def test_each_goal_is_told_once_and_the_past_is_not_news():
    watch = MatchWatch("meu time")
    kinds = lambda *games: [n.kind for n in watch.news(list(games))]  # noqa: E731
    assert kinds(game(home=1)) == []
    assert kinds(game(home=2)) == ["goal"] and kinds(game(home=2)) == []
    assert kinds(game(home=2, away=1)) == ["against"]
    assert kinds(game("post", 2, 1)) == ["end"]
    assert line(game(home=2, away=1)) == "Meu Time 2 x 1 Rival"


def test_the_start_is_told_and_the_wait_follows_the_clock():
    watch = MatchWatch("rival")
    watch.news([game("pre")])
    assert [n.kind for n in watch.news([game("in", 0, 1)])] == ["goal", "start"]
    now = datetime(2026, 3, 8, 15, 30)
    assert watch.pause([game("in")], now) < 60 and watch.pause([game("pre")], now) == 29 * 60 and watch.pause([], now) == 3600


# ── OBS ─────────────────────────────────────────────────────────────────
class PretendObs:
    """The other end of the socket."""

    def __init__(self, answers, password="segredo"):
        self.answers, self.password, self.sent, self.queue = answers, password, [], []
        self.queue.append({"op": 0, "d": {"rpcVersion": 1, "authentication": {"salt": "s", "challenge": "c"}}})

    def __call__(self, url, timeout):
        assert url.startswith("ws://127.0.0.1:")
        return self

    def recv(self):
        if not self.queue:
            raise OSError
        return json.dumps(self.queue.pop(0))

    def send(self, text):
        message = json.loads(text)
        if message["op"] == 1:
            if message["d"]["authentication"] == answer_challenge(self.password, "s", "c"):
                self.queue.append({"op": 2, "d": {}})
            return
        request = message["d"]
        self.sent.append((request["requestType"], request["requestData"]))
        answer = self.answers.get(request["requestType"], {})
        ok = not isinstance(answer, int)
        self.queue.append({"op": 5, "d": {}})  # an event in between
        self.queue.append({"op": 7, "d": {"requestId": request["requestId"], "requestStatus": {"result": ok, "code": 100 if ok else answer},
                                         "responseData": answer if ok else None}})

    def close(self):
        pass


SETTINGS = {"server_enabled": True, "server_port": 4455, "server_password": "segredo"}
SCENES = {"GetSceneList": {"scenes": [{"sceneName": "Jogo"}, {"sceneName": "Já volto"}, {"sceneName": "Tela inicial"}]}}


def test_scenes_change_by_the_way_they_sound():
    there = PretendObs(SCENES)
    with Obs(there, SETTINGS) as obs:
        assert obs.go_to("ja volto") == "Já volto"
        with pytest.raises(ObsError, match="Tela inicial, Já volto, Jogo"):
            obs.go_to("cozinha")
    assert there.sent[1] == ("SetCurrentProgramScene", {"sceneName": "Já volto"})


@pytest.mark.parametrize("settings,connect,message", [
    ({}, None, TURN_ON), (SETTINGS, lambda *a, **k: (_ for _ in ()).throw(ConnectionRefusedError()), NOT_OPEN),
    ({**SETTINGS, "server_password": "errada"}, PretendObs({}), NOT_OPEN),
])
def test_what_is_missing_in_obs_is_said(settings, connect, message):
    with pytest.raises(ObsError) as said:
        with Obs(connect, settings):
            pass
    assert str(said.value) == message


def test_a_clip_needs_the_buffer_running():
    path = {"GetLastReplayBufferReplay": {"savedReplayPath": "C:/x.mkv"}}
    with Obs(PretendObs({"GetReplayBufferStatus": {"outputActive": True}, **path}), SETTINGS) as obs:
        assert obs.clip(lambda s: None) == "C:/x.mkv"
    there = PretendObs({"GetReplayBufferStatus": {"outputActive": False}})
    with Obs(there, SETTINGS) as obs, pytest.raises(ObsError, match="Liguei"):
        obs.clip()
    assert ("StartReplayBuffer", {}) in there.sent
    with Obs(PretendObs({"GetReplayBufferStatus": 604}), SETTINGS) as obs, pytest.raises(ObsError, match="Buffer de Replay"):
        obs.clip()


def test_the_obs_password_comes_from_its_own_file(tmp_path):
    folder = tmp_path / "obs-studio" / "plugin_config" / "obs-websocket"
    folder.mkdir(parents=True)
    (folder / "config.json").write_text(json.dumps(SETTINGS), encoding="utf-8")
    assert obs_settings({"APPDATA": str(tmp_path)}) == SETTINGS and obs_settings({"APPDATA": str(folder)}) == {}


# ── live events ─────────────────────────────────────────────────────────
def activity(kind="follow", **data):
    return {"type": "message", "topic": "channel.activities", "data": {"type": kind, "provider": "kick", "data": {"username": "fulano", **data}}}


def test_activities_become_words():
    assert read_event(activity()).text == "fulano te seguiu na Kick"
    assert read_event(activity("tip", amount=12.5, currency="BRL", displayName="Fu Lano")).text == "Fu Lano mandou BRL 12,5"
    assert read_event(activity("merch")) is None and read_event({"type": "response"}) is None and read_event(None) is None


def test_the_listener_tells_events_and_gives_up_on_a_refused_token():
    class Socket:
        def __init__(self, *messages):
            self.messages, self.sent = list(messages), []

        def send(self, text):
            self.sent.append(json.loads(text))

        def recv(self):
            message = self.messages.pop(0)
            if isinstance(message, Exception):
                raise message
            return json.dumps(message)

        def ping(self):
            self.sent.append("ping")

        def close(self):
            pass

    told, refused, waits = [], [], []
    first = Socket({"type": "response"}, activity(), TimeoutError(), activity("raid", amount=9), OSError())
    second = Socket({"type": "response", "error": "err_unauthorized"})
    sockets = [first, second]
    ActivityListener("t", told.append, refused.append, lambda url, timeout: sockets.pop(0)).run(waits.append)
    assert [e.kind for e in told] == ["follow", "raid"] and refused == ["err_unauthorized"] and len(waits) == 1
    assert first.sent[0]["data"]["topic"] == "channel.activities" and "ping" in first.sent


def test_a_pasted_token_is_cleaned_or_refused():
    token = "a" * 30 + "." + "b" * 40 + "." + "c" * 20
    assert clean_token(f' "{token[:40]}\n{token[40:]}" ') == token and clean_token("oi") == ""


# ── FPS ─────────────────────────────────────────────────────────────────
def memory(*entries, signature=b"SSTR"):
    size = game_fps._ENTRY.size + 16
    data = game_fps._HEAD.pack(signature, 0x20000, size, 64, len(entries)).ljust(64, b"\0")
    for process, path, start, end, frames in entries:
        data += game_fps._ENTRY.pack(process, path, 0, start, end, frames).ljust(size, b"\0")
    return data


def test_the_fps_of_the_game_in_front():
    data = memory((1, b"C:\\x\\chrome.exe", 0, 1000, 60), (2, b"D:\\g\\Jogo.exe", 9000, 10_000, 144))
    read = lambda: data  # noqa: E731
    assert game_fps.fps_of(r"D:\g\jogo.exe", read, lambda: 10_500) == 144
    assert game_fps.fps_of(r"D:\g\jogo.exe", read, lambda: 60_000) is None
    assert game_fps.fps_of(r"D:\g\outro.exe", read, lambda: 10_500) is None
    assert game_fps.fps_of("x", lambda: None, lambda: 0) is None
    assert game_fps.fps_of(r"D:\g\jogo.exe", lambda: struct.pack("<4sIIII", b"DEAD", 0, 0, 0, 0), lambda: 0) is None


# ── the phone ───────────────────────────────────────────────────────────
class Telegram:
    def __init__(self, *texts, chat=5, kind="private"):
        self.updates = [{"update_id": 10 + i, "message": {"chat": {"id": chat, "type": kind}, "text": text}} for i, text in enumerate(texts)]
        self.said = []

    def post(self, url, json, timeout):
        if url.endswith("/sendMessage"):
            self.said.append((json["chat_id"], json["text"]))
            return Reply({"result": {}})
        batch, self.updates = self.updates, []
        return Reply({"result": batch})


def bot(http, chat="", code="123456", answer=lambda text: f"fiz {text}"):
    saved = {}
    made = PhoneBot("1:k", chat, code, answer, saved.update, http)
    made.saved = saved
    return made


def test_a_phone_pairs_with_the_code_and_then_commands():
    http = Telegram("/start", "123456", "pausa")
    made = bot(http)
    made.poll()
    assert made.saved == {"dxs_phone_chat": "5", "dxs_phone_code": ""}
    assert "código" in http.said[0][1] and http.said[-1] == ("5", "fiz pausa")


def test_strangers_and_groups_get_nothing():
    done = []
    http = Telegram("desliga o pc", chat=9)
    bot(http, chat="5", answer=done.append).poll()
    group = Telegram("123456", chat=-3, kind="group")
    other = bot(group)
    other.poll()
    assert done == [] and http.said == [] and group.said == [] and other.chat == ""


def test_the_code_cannot_be_guessed_for_long():
    made = bot(None)
    for _ in range(MOST_TRIES):
        made.receive("5", "000000")
    assert made.receive("5", "123456") is None and made.chat == ""


def test_company_matters_and_passwords_never_go_through_telegram():
    done = []
    made = bot(None, chat="5", answer=done.append)
    for text in ("consulta a O.S. 1234", "qual a senha do wifi"):
        assert made.receive("5", text) == ONLY_ON_PC
    assert done == []


def test_a_broken_request_is_answered():
    def broken(text):
        raise OSError

    assert "Deu ruim" in bot(None, chat="5", answer=broken).receive("5", "pausa")
