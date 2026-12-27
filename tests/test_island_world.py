"""The island and what goes on around it: video, live, matches, prices, FPS and the phone."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QLineEdit, QWidget  # noqa: E402

from desktop_app import island_world as world_module  # noqa: E402
from desktop_app.island_helper import IslandHelper  # noqa: E402
from desktop_app.island_world import AWAY_LOOKS, IslandWorld, SoundKeeper  # noqa: E402
from desktop_app.live_chat import LiveChat, chat_pages, youtube_live_id  # noqa: E402
from desktop_app.notch import MusicInfo, NotchWindow  # noqa: E402
from jarvis.activity import JarvisState, get_jarvis_state  # noqa: E402
from jarvis.reply.quick_world import parse_world, run_world  # noqa: E402
from jarvis.utils.dxs_stores import NoteStore  # noqa: E402
from jarvis.utils.live_score import MatchWatch  # noqa: E402
from jarvis.utils.media_sessions import Video  # noqa: E402
from jarvis.utils.obs_client import ObsError  # noqa: E402
from jarvis.utils.steam_watch import Offer  # noqa: E402
from jarvis.utils.stream_events import LiveEvent  # noqa: E402
from jarvis.utils.windows_pc import PcBackend  # noqa: E402

pytestmark = pytest.mark.unit
KEY = "123456789:" + "a" * 35


class Pc(PcBackend):
    def __init__(self):
        self.power, self.music, self.opened, self.watching = [], [], [], None

    def power_off(self, seconds):
        self.power.append(seconds)
        return True

    def cancel_power_off(self):
        self.power.append("cancel")
        return True

    def open_url(self, url):
        self.opened.append(url)
        return True

    def video(self):
        return SimpleNamespace(music=lambda action: self.music.append(action) or True, now=lambda: self.watching)


def settings(**changes):
    values = dict(dxs_copy_help=False, dxs_notices=False, dxs_leave_time="", dxs_lyrics=False, dxs_island_theme="padrao", dxs_pet=False, dxs_beat=False, dxs_video=True,
                  dxs_video_fullscreen=False, dxs_video_pauses_music=True, dxs_duck=False, dxs_score=False, dxs_team="", dxs_fps=False, dxs_se_token="", dxs_pet_wear="auto", dxs_volume=False, dxs_sounds=False, dxs_bar=False, dxs_dock=False, dxs_dock_pins=[], dxs_hide_taskbar=False, dxs_panel_shortcut="", dxs_shows=False,
                  dxs_kick="", dxs_twitch="", dxs_youtube="", dxs_phone_key="", dxs_phone_chat="", dxs_phone_code="")
    return SimpleNamespace(**{**values, **changes})


@pytest.fixture
def island(qapp, monkeypatch):
    get_jarvis_state().set_state(JarvisState.IDLE)
    window = NotchWindow()
    monkeypatch.setattr(window, "activateWindow", lambda: None)
    yield window
    window.stop_listening_to_music()
    window.close()


@pytest.fixture
def world(island, tmp_path, monkeypatch):
    held = settings()
    monkeypatch.setattr(world_module, "save_choice", lambda values: vars(held).update(values))
    monkeypatch.setattr(world_module, "obs_settings", dict)
    helper = IslandHelper(lambda: island, lambda: None, Pc())
    monkeypatch.setattr(helper, "settings", lambda: held)
    helper.world._base, helper.world.held = tmp_path, held
    helper.said = []
    monkeypatch.setattr(helper, "_say", helper.said.append)
    helper.configure(held)
    yield helper.world
    helper.finish()


def wait(qapp, until, seconds=4.0):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.005)
    assert until()


def video(playing=True, at=10_000, title="Teto - Fashion", length=200_000):
    return Video(title, "Canal", "Chrome", at, length, playing, True)


def looks(world, seen, times=1):
    for _ in range(times):
        world.on_video(seen)


def song(world, playing):
    world.notch._track = "Matuê - 777-666" if playing else None


# ── music and video ─────────────────────────────────────────────────────
def test_the_music_waits_for_the_video(qapp, world):
    pc = world.helper.pc
    song(world, True)
    looks(world, video())
    assert pc.music == []                   # a blink is not a video
    looks(world, video(), 2)                # Spotify takes a moment to show as paused
    wait(qapp, lambda: pc.music == ["pause"])
    song(world, False)
    looks(world, video(), 5)
    looks(world, video(playing=False))
    assert pc.music == ["pause"]
    looks(world, video(playing=False))
    wait(qapp, lambda: pc.music == ["pause", "play"])


def test_music_turned_on_over_a_video_is_left_alone(qapp, world):
    pc = world.helper.pc
    song(world, True)
    looks(world, video(), 2)
    wait(qapp, lambda: pc.music == ["pause"])
    song(world, False)
    looks(world, video())
    song(world, True)
    looks(world, video(), 6)
    looks(world, video(playing=False), 3)
    looks(world, video(), 3)
    qapp.processEvents()
    assert pc.music == ["pause"]


def test_music_the_user_stopped_never_starts_alone(qapp, world):
    looks(world, video(), 4)
    looks(world, None, 4)
    qapp.processEvents()
    assert world.helper.pc.music == []


# ── the end of the video ────────────────────────────────────────────────
def off_after(world, seen):
    world.notch._video = MusicInfo(seen.title, seen.channel, seen.playing, seen.position_ms, seen.duration_ms, program=seen.program)
    world.off_after_video()


def test_the_pc_turns_off_only_when_that_video_ends(world):
    pc = world.helper.pc
    off_after(world, video())
    looks(world, video(playing=False, at=90_000), 100)   # paused in the middle
    looks(world, video(title="Anúncio"), 20)             # an ad
    assert pc.power == []
    looks(world, video(playing=False, at=199_000))
    assert pc.power == [60] and world.notch._tips[0].kind == "night"
    world.notch._tips[0].act("stay")
    assert pc.power == [60, "cancel"]


def test_the_next_video_counts_as_the_end(world):
    off_after(world, video())
    looks(world, video(at=195_000))
    looks(world, video(title="Próximo"), 2)
    assert world.helper.pc.power == [60]


def test_a_video_closed_in_the_middle_waits_longer(world):
    off_after(world, video())
    looks(world, video(at=50_000))
    looks(world, None, AWAY_LOOKS - 1)
    assert world.helper.pc.power == []
    looks(world, None)
    assert world.helper.pc.power == [60]


def test_the_user_can_give_up_turning_off(world):
    off_after(world, video())
    world.notch._tips[0].act("keep")
    looks(world, video(playing=False, at=199_500), 3)
    assert world.helper.pc.power == []


# ── lyrics of a clip ────────────────────────────────────────────────────
def test_a_music_clip_has_its_song_looked_up(island):
    island.lyrics_on = island.video_on = True
    asked = []
    island._lyrics = SimpleNamespace(lines_for=lambda *a: None)
    island._ask_lyrics = lambda: asked.append(island._sung())
    island._on_video(video(title="Teto - Fashion (Clipe Oficial)"), None)
    assert (asked[-1].artist, asked[-1].title) == ("Teto", "Fashion")
    island._on_video(video(title="Viagem de caminhão até o porto"), None)
    assert asked[-1] is None


# ── summary ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("page, words, expected", [("abc", "legenda " * 60, None), (None, "", "Não achei a página"), ("abc", "", "não me deu a legenda")])
def test_a_summary_comes_from_the_captions_or_says_why_not(qapp, world, monkeypatch, page, words, expected):
    monkeypatch.setattr(world_module, "find_page", lambda *a: page)
    monkeypatch.setattr(world_module, "captions", lambda page: words)
    monkeypatch.setattr(world_module, "summarise_video", lambda cfg, title, text: f"Fala de {text[:7]}.")
    shown = []
    monkeypatch.setattr(world.helper.tools, "_text", lambda *a: shown.append(a[2]))
    off_after(world, video())
    world.summary()
    wait(qapp, lambda: shown or world.helper.said)
    if expected is None:
        assert shown == ["Fala de legenda."]
    else:
        assert expected in world.helper.said[0]


# ── moments ─────────────────────────────────────────────────────────────
def test_a_moment_opens_at_its_minute(qapp, world, tmp_path, monkeypatch):
    from jarvis.utils import dxs_stores, youtube

    monkeypatch.setattr(dxs_stores, "data_dir", lambda cfg=None: tmp_path)
    monkeypatch.setattr(youtube, "find_video", lambda words: "https://www.youtube.com/watch?v=abc")
    pc = world.helper.pc
    pc.watching = video(at=754_000, length=1_000_000)
    assert "12:34" in run_world(parse_world("marca esse momento transição boa"), None, pc, lambda *a, **k: None, dict)
    note = NoteStore(tmp_path / "anotacoes.json").all("momento")[0]
    world.moments([note.id])
    world.helper._on_pick(0)
    wait(qapp, lambda: pc.opened)
    assert pc.opened == ["https://www.youtube.com/watch?v=abc&t=754s"]


# ── the sound ───────────────────────────────────────────────────────────
class Mixer:
    def __init__(self):
        self.level, self.refuse = 0.8, False

    def duck(self, programs, factor):
        self.level *= factor
        return [[7, 0.8, self.level]]

    def unduck(self, lowered):
        self.level = lowered[0][1]


def test_the_sound_always_comes_back(tmp_path):
    mixer = Mixer()
    keeper = SoundKeeper(mixer, tmp_path / "som.json")
    for _ in range(3):
        keeper.down(["spotify"])            # once is enough
    keeper.up()
    keeper.down(["spotify"])
    keeper.finish()
    assert mixer.level == 0.8 and not (tmp_path / "som.json").exists()


def test_a_sound_left_low_by_a_crash_comes_back_at_the_start(tmp_path):
    mixer = Mixer()
    mixer.level = 0.28
    (tmp_path / "som.json").write_text("[[7, 0.8, 0.28]]", encoding="utf-8")
    SoundKeeper(mixer, tmp_path / "som.json").finish()
    assert mixer.level == 0.8


# ── matches and prices ──────────────────────────────────────────────────
def game(state="in", home=0, away=0):
    return dict(home="Corinthians", away="Santos", home_score=str(home), away_score=str(away), state=state, time="16:00", mine=True)


def test_a_goal_of_the_team_is_a_party_even_in_silence(qapp, world, monkeypatch):
    results = [[game()], [game(home=1)], [game(home=1, away=1)]]
    monkeypatch.setattr(world_module, "today", lambda team: results.pop(0))
    world.helper.quiet, world._match = True, MatchWatch("Corinthians")
    for left in (2, 1, 0):
        world._look_at_match()
        wait(qapp, lambda: len(results) == left and all(not job.isRunning() for job in world.helper._jobs))
        qapp.processEvents()
    assert [(tip.title, tip.text, bool(tip.party)) for tip in world.notch._tips] == [("GOOOL do Corinthians!", "Corinthians 1 x 0 Santos", True)]


def test_without_a_team_nobody_asks_for_scores(world):
    assert not world._score_timer.isActive()
    world.configure(settings(dxs_score=True, dxs_team="Santos"))
    assert world._score_timer.isActive()
    world.configure(settings(dxs_score=False, dxs_team="Santos"))
    assert not world._score_timer.isActive()


def test_a_cheaper_game_opens_its_page(qapp, world, monkeypatch):
    offer = Offer(10, "Forza Horizon 5", 9_990, 60)
    monkeypatch.setattr(world_module, "SteamList", lambda path: SimpleNamespace(all=lambda: [offer], check=lambda: [offer]))
    world._look_at_prices()
    wait(qapp, lambda: world.notch._tips)
    world.notch._tips[0].act("open")
    assert world.helper.pc.opened == [offer.url]


# ── the live ────────────────────────────────────────────────────────────
class FakeObs:
    asked: list = []
    problem = ""

    def __enter__(self):
        if self.problem:
            raise ObsError(self.problem)
        return self

    def __exit__(self, *_exc):
        pass

    def ask(self, request, **_data):
        self.asked.append(request)
        return {}

    def status(self):
        return {"live": True, "live_ms": 65_000, "recording": False, "skipped": 0.0}


def test_going_on_the_air_needs_the_click(qapp, world, monkeypatch):
    monkeypatch.setattr(world_module, "Obs", FakeObs)
    monkeypatch.setattr(FakeObs, "asked", [])
    world.helper.handle({"action": "live_on"})
    qapp.processEvents()
    assert FakeObs.asked == []
    world.helper._sheet.confirm_button.click()
    wait(qapp, lambda: world.helper.said)
    assert FakeObs.asked == ["GetStreamStatus", "StartStream"] and "ao vivo" in world.helper.said[0]


def test_the_count_before_the_live_can_be_given_up(qapp, world, monkeypatch):
    monkeypatch.setattr(world_module, "Obs", FakeObs)
    monkeypatch.setattr(FakeObs, "asked", [])
    world.helper.tools.shows_on = True
    world.helper.handle({"action": "live_on"})
    world.helper._sheet.confirm_button.click()
    wait(qapp, lambda: world.helper.tools._show_now is not None)
    world.helper.tools._show_now.skip()
    wait(qapp, lambda: world.helper.said)
    assert FakeObs.asked == ["GetStreamStatus"] and world.helper.tools._show_now is None


def test_the_island_shows_the_time_on_the_air(qapp, world, monkeypatch):
    before = world.notch._bar_width()
    monkeypatch.setattr(world_module, "obs_settings", lambda: {"server_enabled": True})
    monkeypatch.setattr(world_module, "Obs", FakeObs)
    world._look_at_obs()
    wait(qapp, lambda: world.notch.live_since is not None)
    assert world.notch._live_text() == "1:05" and world.notch._bar_width() > before


def test_the_chat_uses_the_pages_of_each_site(qapp, world, monkeypatch, tmp_path):
    pages = chat_pages("Fulano", "fulano", "abcdefghijk")
    assert [site for site, _ in pages] == ["kick", "twitch", "youtube"] and all(address.startswith("https://") for _, address in pages)
    assert chat_pages("../x", "a b", "") == []
    opened = []
    chat = LiveChat(pages, tmp_path, view=lambda address, folder, owner: opened.append(address) or QWidget())
    chat.show_site("twitch")
    assert chat.stack.currentIndex() == 1 and chat.buttons["twitch"].isChecked() and len(opened) == 3
    chat.close()


@pytest.mark.parametrize("live, expected", [("true", "abcdefghijk"), ("false", None)])
def test_only_a_running_live_has_a_chat(live, expected):
    html = f'<link rel="canonical" href="https://www.youtube.com/watch?v=abcdefghijk"> {{"isLive": {live}}}'
    assert youtube_live_id("fulano", lambda url: html) == expected


def test_a_follower_is_celebrated_and_a_wrong_token_is_told(world):
    world._tell_event(LiveEvent("follow", "Novo seguidor!", "Ana te seguiu na Kick"))
    world._token_refused("err")
    assert [tip.title for tip in world.notch._tips] == ["Novo seguidor!", "StreamElements recusou"]


def test_the_token_is_hidden_checked_and_kept_here(world, monkeypatch):
    listened = []
    monkeypatch.setattr(world, "_listen_to", listened.append)
    world.alerts()
    field = world.helper._sheet.fields["token"]
    assert field.echoMode() == QLineEdit.EchoMode.Password
    field.setText("qualquer coisa")
    world.helper._sheet.confirm_button.click()
    assert world.held.dxs_se_token == "" and listened == []
    token = "a" * 30 + "." + "b" * 30 + "." + "c" * 30
    field.setText(f' "{token}" ')
    world.helper._sheet.confirm_button.click()
    assert world.held.dxs_se_token == token and listened == [token]


# ── FPS ─────────────────────────────────────────────────────────────────
def test_fps_shows_only_over_a_game_in_full_screen(world, monkeypatch):
    monkeypatch.setattr(world_module, "fps_of", lambda program: 144)
    world.cfg = settings(dxs_fps=True)
    world.on_front("C:/jogos/eurotrucks2.exe", True)
    world._look_at_fps()
    assert world.notch.fps_text == "144 FPS"
    world.notch._on_pc_polled(None, True, "C:/jogos/eurotrucks2.exe")
    assert world.notch._mode() == "fps" and not world.notch._suppressed_by_fullscreen
    world.on_front("C:/Windows/explorer.exe", False)
    assert world.notch.fps_text == ""


# ── the phone ───────────────────────────────────────────────────────────
def test_the_phone_is_paired_with_a_code(qapp, world, monkeypatch):
    import requests

    restarted = []
    world.restart = lambda: restarted.append(True)
    monkeypatch.setattr(requests, "get", lambda url, timeout: SimpleNamespace(status_code=200, json=lambda: {"result": {"username": "meu_bot"}}))
    world.phone()
    world.helper._sheet.fields["key"].setText("isso não é chave")
    world.helper._sheet.confirm_button.click()
    assert world.held.dxs_phone_key == ""
    world.helper._sheet.fields["key"].setText(KEY)
    world.helper._sheet.confirm_button.click()
    wait(qapp, lambda: restarted)
    assert world.held.dxs_phone_key == KEY and len(world.held.dxs_phone_code) == 6 and world.held.dxs_phone_chat == ""


def test_the_phone_talks_only_with_a_key():
    from jarvis.daemon import _start_phone

    assert _start_phone(None, SimpleNamespace(dxs_phone_key="")) is None


# ── what is said ────────────────────────────────────────────────────────
@pytest.mark.parametrize("text, expected", [
    ("desliga o PC quando esse vídeo acabar", ("after_video", None)), ("desliga o pc", ("power", 0)), ("desliga o pc em 30 minutos", ("power", 30)),
    ("cancela o desligamento", ("power", -1)), ("resume esse vídeo pra mim", ("summary", None)), ("me avisa quando o Forza entrar em promoção na Steam", ("watch", "forza")),
    ("quanto tá o GTA V na Steam", ("price", "gta v")), ("placar do Corinthians", ("score", "corinthians")), ("meu canal da Kick é Fulano_1", ("channel", ("kick", "Fulano_1"))),
    ("vai pra tela de já volto", ("obs_scene", "ja volto")), ("clipa isso", ("clip", None)), ("mostra o chat", ("chat_on", None)), ("mostra o fps", ("fps_on", None))])
def test_requests_understood(text, expected):
    assert parse_world(text) == expected


@pytest.mark.parametrize("text", ["me avisa quando der 5 horas", "me avisa quando a pizza chegar", "vai pro youtube", "resume a história do Brasil", "fecha o discord", "volta a música"])
def test_other_requests_pass_by(text):
    assert parse_world(text) is None


def test_turning_off_leaves_time_to_give_up():
    pc, told = Pc(), []
    run_world(("power", 0), None, pc, lambda what, **detail: told.append((what, detail)), dict)
    run_world(("power", -1), None, pc, lambda what, **detail: told.append((what, detail)), dict)
    assert pc.power == [60, "cancel"] and told == [("power", {"seconds": 60}), ("power", {"seconds": -1})]


def test_every_request_for_the_island_has_someone_to_answer(world):
    for text in ("desliga o pc quando esse vídeo acabar", "resume isso", "começa a live", "encerra a live", "mostra o chat", "esconde o chat", "liga o celular", "liga os alertas da live"):
        assert world.handles(parse_world(text)[0]) is not None, text


# ── the hearing ─────────────────────────────────────────────────────────
def test_a_microphone_that_is_off_is_shown_and_can_be_tried_again(world):
    restarted = []
    world.restart = lambda: restarted.append(True)
    world.helper.handle({"action": "ear", "state": "loading"})
    assert world.ear == "loading" and not world.notch._tips
    world.helper.handle({"action": "ear", "state": "off", "why": "blocked"})
    tip = world.notch._tips[0]
    assert world.ear == "off" and "Windows" in tip.title
    tip.act("again")
    assert restarted == [True]
    world.helper.handle({"action": "ear", "state": "ready", "device": "cuda"})
    assert world.ear == "ready" and not world.notch._tips
