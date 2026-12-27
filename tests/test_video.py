"""The video being watched: read from Windows, shown and followed by the island, commanded by voice and by the player."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from jarvis.reply.quick_commands import try_quick_command
from jarvis.reply.quick_life import parse_life
from jarvis.utils.media_sessions import Video, VideoReader, pick
from jarvis.utils.windows_pc import PcBackend, set_pc_backend

pytestmark = pytest.mark.unit
PLAYING, PAUSED = 4, 5
START = datetime(1601, 1, 1, tzinfo=timezone.utc)


# ── a pretend Windows ───────────────────────────────────────────────────
class Session:
    def __init__(self, app="Chrome", title="Título", artist="Canal", status=PLAYING, position=60, length=600, ago=0.0, seek=True, picture=None):
        self.source_app_user_model_id, self.title, self.artist, self.status = app, title, artist, status
        self.position, self.length, self.ago, self.seek, self.picture, self.did = position, length, ago, seek, picture, []

    def get_playback_info(self):
        return SimpleNamespace(playback_status=self.status, controls=SimpleNamespace(is_playback_position_enabled=self.seek))

    def get_timeline_properties(self):
        stamp = datetime.now(timezone.utc) - timedelta(seconds=self.ago) if self.ago is not None else START
        return SimpleNamespace(start_time=timedelta(0), end_time=timedelta(seconds=self.length), position=timedelta(seconds=self.position), last_updated_time=stamp)

    async def try_get_media_properties_async(self):
        return SimpleNamespace(title=self.title, artist=self.artist, album_artist="", thumbnail=self.picture)

    def __getattr__(self, name):
        if not name.startswith("try_"):
            raise AttributeError(name)

        async def call(*args):
            self.did.append((name, *args))
            return name not in ("try_rewind_async", "try_fast_forward_async") or self.seek is not None

        return call


def reader(*sessions, current=0):
    class Manager:
        @staticmethod
        async def request_async():
            return SimpleNamespace(get_current_session=lambda: sessions[current] if sessions else None, get_sessions=lambda: list(sessions))

    return VideoReader(Manager, SimpleNamespace(Buffer=lambda size: bytearray(size), InputStreamOptions=SimpleNamespace(READ_AHEAD=2)))


def test_the_position_goes_on_between_two_reports():
    video = reader(Session(position=60, ago=5)).now()
    assert (video.title, video.channel, video.program, video.duration_ms) == ("Título", "Canal", "chrome", 600_000)
    assert video.position_ms == pytest.approx(65_000, abs=500)
    assert reader(Session(position=60, ago=5, status=PAUSED)).now().position_ms == 60_000
    assert reader(Session(position=60, ago=None)).now().position_ms == 60_000


def test_a_live_stream_has_no_end():
    video = reader(Session(length=10 ** 9)).now()
    assert video.playing and video.duration_ms == 0


def test_spotify_and_closed_players_are_not_videos():
    assert reader(Session(app="Spotify.exe"), Session(status=0), Session(title="")).now() is None
    assert reader().now() is None


def test_what_plays_comes_before_what_is_paused():
    playing, paused = Video("a", "", "Chrome", 0, 1, True), Video("b", "", "MSEdge", 0, 1, False, True)
    assert pick([paused, playing]) is playing and pick([]) is None
    assert paused.program == "msedge" and Video("c", "", r"C:\x\mpc-hc64.exe", 0, 0, True).program == "mpc-hc64"


def test_the_picture_belongs_to_the_video_asked_for():
    class Stream:
        size = 4

        async def read_async(self, buffer, size, _options):
            buffer[:] = b"jpeg"

    async def open_read():
        return Stream()

    read = reader(Session(picture=SimpleNamespace(open_read_async=open_read)))
    video = read.now()
    assert read.picture(video) == b"jpeg"
    assert read.picture(Video("outro", "", "Chrome", 0, 1, True)) is None


def test_a_jump_lands_inside_the_video_or_uses_the_other_way():
    session = Session(position=5, status=PAUSED)
    assert reader(session).command("jump", -10)
    assert session.did == [("try_change_playback_position_async", 0)]
    other = Session(seek=False)
    assert reader(other).command("jump", 10) and other.did == [("try_fast_forward_async",)]
    assert not reader(Session(seek=None)).command("jump", 10)
    assert not reader().command("pause")


# ── by voice ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text,expected", [
    ("pausa o vídeo", ("video", ("pause", 0))), ("continua o vídeo", ("video", ("play", 0))),
    ("volta 10 segundos", ("video", ("jump", -10))), ("Jarvis, avança 1 minuto", ("video", ("jump", 60))), ("pula trinta segundos do vídeo", ("video", ("jump", 30))),
    ("que vídeo é esse?", ("video", ("what", 0))),
    ("volta a música", None), ("pula a música", None), ("volta 10 casas", None), ("toca o vídeo do casimiro no youtube", None),
])
def test_video_requests_are_told_apart(text, expected):
    assert parse_life(text) == expected


class Pc(PcBackend):
    def __init__(self, read=None, song=None):
        self.read, self.song, self.keys = read, song, []

    def video(self):
        return self.read

    def now_playing(self):
        return self.song

    def media_key(self, action):
        self.keys.append(action)


def say(text, pc):
    return try_quick_command(text, SimpleNamespace(), backend=pc, client_factory=lambda: SimpleNamespace(is_connected=lambda: False))


def test_answers_tell_what_really_happened():
    session = Session()
    assert say("volta 10 segundos", Pc(reader(session))) == "Voltei 10 segundos."
    assert say("que vídeo é esse", Pc(reader(session))) == "É “Título”, do canal Canal."
    assert "não deixa" in say("avança 10 segundos", Pc(reader(Session(seek=None))))
    assert "Não achei" in say("pausa o vídeo", Pc(reader()))
    assert "Não consigo" in say("pausa o vídeo", Pc())


def test_a_plain_pause_means_what_is_playing():
    session = Session()
    pc = Pc(reader(session))
    assert say("pausa", pc) == "Pausei o vídeo." and pc.keys == []
    music = Pc(reader(session), song="A - B")
    assert say("pausa", music) == "Pausado." and music.keys == ["play_pause"]


# ── in the island ───────────────────────────────────────────────────────
pytest.importorskip("PyQt6")

from PyQt6.QtCore import QBuffer, QIODevice, QPoint  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QPixmap, QRegion  # noqa: E402
from PyQt6.QtWidgets import QWidget  # noqa: E402

from desktop_app import notch as notch_module  # noqa: E402
from desktop_app.notch import MusicInfo, NotchWindow  # noqa: E402
from jarvis.activity import JarvisState, get_jarvis_state  # noqa: E402

VIDEO = Video("Um vídeo", "Um canal", "Chrome", 60_000, 600_000, True, True)


@pytest.fixture
def island(qapp, monkeypatch):
    get_jarvis_state().set_state(JarvisState.IDLE)
    window = NotchWindow()
    window.video_on = True
    window.sent = []
    monkeypatch.setattr(window, "_start_video", window.sent.append)
    yield window
    window.stop_listening_to_music()
    window.close()


def picture(qapp, colour):
    image = QPixmap(320, 180)
    image.fill(QColor(colour))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def song(playing=True):
    return MusicInfo("Uma música", "Alguém", 0, 200_000, playing, None, time.monotonic())


def test_the_video_comes_before_the_music_and_gives_its_place_back(island):
    island._api_music = song()
    island._on_video(VIDEO, None)
    assert island._music_info().title == "Um vídeo"
    island._on_video(None, None)
    assert island._music_info().title == "Uma música"


def test_a_paused_video_stays_in_the_player_until_there_is_music(island):
    island._on_video(VIDEO, None)
    paused = Video(**{**VIDEO.__dict__, "playing": False})
    island._on_video(paused, None)
    assert island._music_info() is None and island._player_info().title == "Um vídeo"
    island._api_music = song()
    island._on_video(paused, None)
    assert island._player_info().title == "Uma música"
    island._api_music = song(playing=False)
    island._on_video(paused, None)
    assert island._player_info().title == "Uma música"


def test_the_light_takes_the_colours_of_the_video(qapp, island):
    before = [c.name() for c in island._palette()]
    island._on_video(VIDEO, picture(qapp, "#1fbf4a"))
    assert [c.name() for c in island._palette()] != before
    assert island._cover().picture.width() == island._cover().picture.height()
    island._on_video(Video(**{**VIDEO.__dict__, "title": "Outro"}), None)
    assert island._cover().picture is None


def test_the_buttons_of_the_player_command_the_video(island):
    island._on_video(VIDEO, None)
    island.press_media("next")
    assert island.sent == [("jump", 10)] and island._video.position_ms(time.monotonic()) == pytest.approx(70_000, abs=500)
    island.press_media("play_pause")
    assert island.sent[-1] == ("toggle", 0) and not island._video.playing


def test_the_island_is_faint_over_a_video_and_not_over_a_game(island, monkeypatch):
    chrome, game = r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"D:\steamapps\common\ETS2\eurotrucks2.exe"
    island.show()
    island.video_in_fullscreen = True
    island._on_video(VIDEO, None)
    island._on_pc_polled(None, True, chrome)
    assert island.isVisible() and island._over_video
    island._on_pc_polled(None, True, game)
    assert island.isVisible() and not island._over_video
    island._on_pc_polled(None, False, "")
    assert island.isVisible() and not island._over_video
    island.video_in_fullscreen = False
    island._on_pc_polled(None, True, chrome)
    assert not island.isVisible()


def test_the_beat_follows_the_program_that_plays(qapp, island):
    heard = []

    class Loud(PcBackend):
        def sound_meter(self, app):
            heard.append(app)
            return lambda: 0.5

    def until(done):
        end = time.monotonic() + 4
        while not done() and time.monotonic() < end:
            island.advance(0.016)
            qapp.processEvents()
            time.sleep(0.005)
        assert done()

    set_pc_backend(Loud())
    try:
        island.show()
        island.beat_on = True
        island._api_music = song()
        until(lambda: heard == ["spotify"])
        island._on_video(VIDEO, None)
        until(lambda: heard == ["spotify", "chrome"])
    finally:
        island.stop_listening_to_music()
        set_pc_backend(None)


def test_the_player_paints_a_video(qapp, island):
    island._on_video(VIDEO, picture(qapp, "#d93a9b"))
    for opened in (False, True):
        island._hovered = opened
        island.snap()
        canvas = QImage(island.size(), QImage.Format.Format_ARGB32_Premultiplied)
        island.render(canvas, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)
    assert {"previous", "play_pause", "next"} <= set(island._hot)


def test_a_worker_reads_commands_and_survives_a_broken_player(qapp):
    results = []

    class Broken:
        def now(self):
            raise OSError

    for pc, command, expected in ((Pc(reader(Session())), None, "Título"), (Pc(), None, None), (Pc(Broken()), None, None)):
        set_pc_backend(pc)
        try:
            worker = notch_module._VideoWorker(command)
            worker.done.connect(lambda video, _picture: results.append(video.title if video else None))
            worker.run()
        finally:
            set_pc_backend(None)
        assert results.pop() == expected
