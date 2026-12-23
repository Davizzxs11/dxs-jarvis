"""The animations: what sets them off, what they never do, and that they always end."""

from __future__ import annotations

import wave
from datetime import datetime
from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QMouseEvent, QPainter  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402

from desktop_app import dxs_sounds, island_effects, island_pet, island_tools  # noqa: E402
from desktop_app.dxs_panel import hour_light  # noqa: E402
from desktop_app.dxs_ui import Depth, Lean  # noqa: E402
from desktop_app.island_helper import IslandHelper  # noqa: E402
from desktop_app.island_pet import OUTFITS, PetLife, dressed, mood  # noqa: E402
from desktop_app.island_themes import LOOKS  # noqa: E402
from desktop_app.notch import MusicInfo, NotchWindow, Tip, _VolumeWorker  # noqa: E402
from desktop_app.pet_wardrobe import Wardrobe  # noqa: E402
from desktop_app.screen_shows import ENTRANCES, Countdown  # noqa: E402
from jarvis.activity import JarvisState, get_jarvis_state  # noqa: E402
from jarvis.reply.quick_tools import parse_tool, run_tool  # noqa: E402
from jarvis.utils import windows_pc  # noqa: E402
from jarvis.utils.life_log import CLOTHES_WON, STAGES, TROPHIES, LifeLog  # noqa: E402
from jarvis.utils.scenes import SCENES  # noqa: E402
from jarvis.utils.windows_pc import PcBackend  # noqa: E402

pytestmark = pytest.mark.unit
NOON = datetime(2026, 3, 11, 12)      # a Wednesday


@pytest.fixture
def island(qapp, monkeypatch):
    get_jarvis_state().set_state(JarvisState.IDLE)
    window = NotchWindow()
    monkeypatch.setattr(window, "activateWindow", lambda: None)
    window.set_theme("padrao")
    yield window
    window.stop_listening_to_music()
    window.close()


@pytest.fixture
def helper(island, tmp_path):
    made = IslandHelper(lambda: island, lambda: None, PcBackend())
    made.tools._base, made.tools.shows_on = tmp_path, False
    yield made
    made.finish()


@pytest.fixture
def painter(qapp):
    image = QImage(700, 500, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    p = QPainter(image)
    p.image = image
    yield p
    p.end()


def run(island, seconds, step=0.02):
    for _ in range(int(seconds / step)):
        island.advance(step)


# ── theme, cover and volume ─────────────────────────────────────────────
def test_a_new_theme_takes_over_and_settles(island, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr("desktop_app.notch._time.monotonic", lambda: clock[0])
    island.advance(0.02)
    assert island._dressing() == 1.0
    island.set_theme("lava")
    clock[0] += 0.02
    island.advance(0.02)
    assert island._dressing() < 0.1 and island._moving()
    clock[0] += island_effects.THEME_SECONDS + 0.1
    assert island._dressing() == 1.0


@pytest.mark.parametrize("theme", sorted(LOOKS))
def test_every_theme_starts_with_nothing_and_ends_with_all(qapp, theme):
    area = QRectF(10, 10, 300, 40)
    begun, ended = island_effects.front(theme, area, 0.0), island_effects.front(theme, area, 1.0)
    inside = [QPointF(x, y) for x in (15, 100, 160, 250, 305) for y in (15, 30, 45)]
    assert sum(begun.contains(point) for point in inside) <= 1 and all(ended.contains(point) for point in inside)


def test_the_cover_turns_over_when_the_song_changes(island):
    image = QImage(40, 40, QImage.Format.Format_RGB32)
    image.fill(QColor("#cc3355"))
    from PyQt6.QtCore import QBuffer, QIODevice

    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    island.set_music(MusicInfo("Uma", "A", 0, 1000, True, "http://a/1"), bytes(buffer.data()))
    island.advance(0.02)
    first = island._flip
    island.advance(0.02)
    assert island._flip is first                       # once for each cover
    island.set_music(MusicInfo("Outra", "B", 0, 1000, True, "http://a/2"), bytes(buffer.data()))
    island.advance(0.02)
    assert island._flip is not first and island._flip[0].key == "http://a/1"


def test_the_volume_fills_the_island_and_goes_away(island, monkeypatch):
    clock = [50.0]
    monkeypatch.setattr("desktop_app.notch._time.monotonic", lambda: clock[0])
    island.show_volume(0.4, False)
    assert island._mode() == "volume"
    island.show_volume(0.8, False)
    run(island, 0.1)
    assert 0.4 < island._level.value < 0.8             # it rises, it does not jump
    clock[0] += 5
    assert island._mode() == "bar"


def test_the_volume_never_hides_an_answer(island):
    island.show_reply("oi", "Oi.")
    island.show_volume(0.4, False)
    assert island._mode() == "reply"


def test_the_volume_worker_tells_changes_and_fright(qapp, monkeypatch):
    readings = iter([(0.5, False, 0.0)] * 5 + [(0.6, False, 0.0), (0.6, True, 0.9), (0.6, True, 0.9)])
    worker = _VolumeWorker()
    monkeypatch.setattr(worker, "STEP", 0.001)
    monkeypatch.setattr(worker, "HUSH", 0.003)

    def read():
        reading = next(readings, None)
        if reading is None:
            worker.stop()
            return 0.6, True, 0.9
        return reading

    monkeypatch.setattr(windows_pc, "get_pc_backend", lambda: SimpleNamespace(speakers=lambda: read))
    moved, burst = [], []
    worker.moved.connect(lambda level, muted: moved.append((level, muted)), Qt.ConnectionType.DirectConnection)
    worker.burst.connect(lambda: burst.append(True), Qt.ConnectionType.DirectConnection)
    worker.run()
    assert moved == [(0.6, False), (0.6, True)] and burst == [True]


# ── the elastic glass ───────────────────────────────────────────────────
def hand(island, kind, at, held=True):
    button = Qt.MouseButton.LeftButton
    QApplication.sendEvent(island, QMouseEvent(kind, at, at, button, button if held else Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))


def test_the_island_stretches_and_comes_back_without_a_click(island):
    opened = []
    island.open_panel_fn = opened.append
    island.snap()
    start = QPointF(island.width() / 2, 20)
    before = island._rects()[0]
    hand(island, QEvent.Type.MouseButtonPress, start)
    island._hovered = False
    hand(island, QEvent.Type.MouseMove, start + QPointF(0, 400))
    island._leave()
    run(island, 0.5)
    assert before.height() + 20 < island._rects()[0].height() < before.height() + 60
    hand(island, QEvent.Type.MouseButtonRelease, start + QPointF(0, 400), held=False)
    run(island, 3)
    assert abs(island._pull_y.value) < 0.5 and opened == []


# ── the weather on the glass ────────────────────────────────────────────
@pytest.mark.parametrize("clock, where, golden", [("06:00", 0.0, True), ("12:00", 0.5, False), ("18:00", 1.0, True)])
def test_the_sun_is_where_it_should_be(clock, where, golden):
    hour, minute = map(int, clock.split(":"))
    at, gold = island_effects.daylight(NOON.replace(hour=hour, minute=minute), "06:00", "18:00")
    assert abs(at - where) < 0.01 and (gold > 0.9) == golden
    assert island_effects.daylight(NOON, "", "") == (-1.0, 0.0)


@pytest.mark.parametrize("scene", ["clear", "cloudy", "rain", "storm", "snow", "fog"])
def test_every_weather_is_painted(painter, scene):
    island_effects.weather(painter, QRectF(0, 0, 300, 40), {"scene": scene, "sunrise": "06:00", "sunset": "18:00"}, "padrao", NOON, 23.05, 1.0)


# ── what the tips can carry ─────────────────────────────────────────────
def test_the_goal_plays_and_the_score_ends_right(island, painter):
    sounded = []
    island.sound_fn = sounded.append
    stage = island_effects.GoalStage("Um Time De Nome Comprido Demais", "Santos", (1, 0), (2, 0))
    island.show_tip(Tip("match", "GOOOL!", "2 x 0", stage=stage, sound="gol"))
    run(island, 0.5)
    assert island._mode() == "tip" and sounded == ["gol"]
    assert (island._w.target, island._h.target) == island_effects.GOAL_SIZE
    for age in (0.0, 0.4, 0.76, 1.0, 2.4, 2.8, 6.0):
        stage(painter, QRectF(0, 0, *island_effects.GOAL_SIZE), age)
    island.grab()


# ── Pingo ───────────────────────────────────────────────────────────────
def test_left_alone_he_does_things_and_stops_when_called():
    life, seen = PetLife(seed=4), set()
    for _ in range(60 * 90):
        life.step(1.0, True)
        seen.add(life.act)
    assert seen == {"", *PetLife.ACTS}
    life.start("walk")
    life.step(0.1, False)
    assert life.act == ""


def test_his_walk_begins_and_ends_at_home():
    life = PetLife(seed=1)
    life.start("walk")
    life.age = PetLife.ACTS["walk"] / 2
    assert life.away() == 1.0
    life.age = PetLife.ACTS["walk"] * 0.999
    assert life.away() < 0.01


def test_a_fright_comes_before_everything_and_not_twice(island):
    island.pet_on = True
    island._fright = -999.0
    island.startle()
    first = island._fright
    assert island._pet_mood() == "startle"
    run(island, island_pet.STARTLE_SECONDS + 0.2)
    island.startle()
    assert first > 0 > island._fright


def test_he_eats_popcorn_over_a_video_and_dances_to_a_clip(island):
    from jarvis.utils.media_sessions import Video

    island.pet_on = island.video_on = True
    island._on_video(Video("Viagem de caminhão até o porto", "Canal", "Chrome", 0, 60000, True, True), None)
    assert island._pet_mood() == "watch"
    island._on_video(Video("Teto - Fashion (Clipe Oficial)", "Teto", "Chrome", 0, 60000, True, True), None)
    assert island._pet_mood() == "dance"


@pytest.mark.parametrize("asked, expected", [
    ({}, "nada"), ({"gaming": True}, "oculos"), ({"temp": 9}, "gorro"), ({"leaves": "17:15"}, "capacete"), ({"theme": "natal", "temp": 9}, "natal"), ({"now": NOON.replace(hour=2)}, "touca"),
    ({"now": NOON.replace(hour=20), "leaves": "17:15"}, "nada"), ({"now": NOON.replace(day=14), "leaves": "17:15"}, "nada")])
def test_he_dresses_for_the_occasion(asked, expected):
    assert dressed("auto", asked.pop("now", NOON), **asked) == expected


def test_a_chosen_outfit_wins(qapp):
    assert dressed("coroa", NOON, theme="natal", gaming=True) == "coroa" and dressed("inventada", NOON) == "nada"


def test_every_look_of_his_is_painted(painter):
    moods = ["calm", "joy", "listen", "think", "dance", "sleep", "startle", "watch", *PetLife.ACTS]
    for stage in range(1, len(STAGES) + 1):
        for how in moods:
            island_pet.paint(painter, QPointF(100, 100), 2.0, 1.0, [QColor("#8b5cf6")], how, "coroa", 0.5, 0.2, 0.1, stage, 0.5)
    for wear in (*OUTFITS, "touca", "natal", "halloween", "carnaval"):
        island_pet.paint(painter, QPointF(100, 100), 2.0, 1.0, [QColor("#8b5cf6"), QColor("#ff5c8a")], "calm", wear)


def test_mood_knows_the_act():
    asked = dict(music=False, listening=False, thinking=False, joy=0.0, quiet=False, near=False)
    assert mood(NOON, **asked, act="walk") == "walk" and mood(NOON, **{**asked, "music": True}, act="walk") == "dance"


# ── growing and the wardrobe ────────────────────────────────────────────
def test_he_grows_with_what_is_done_together(tmp_path):
    log = LifeLog(tmp_path / "vida.json")
    assert (log.growth().stage, log.growth().name) == (1, STAGES[0][1])
    log.add("pedidos", STAGES[2][0])
    grown = log.growth()
    assert grown.stage == 3 and grown.goal == STAGES[3][0] and grown.points >= STAGES[2][0]
    log.add("pedidos", STAGES[-1][0])
    assert (log.growth().stage, log.growth().goal) == (len(STAGES), 0)


def test_growing_is_news_only_after_the_first_look(island, helper, tmp_path):
    island.pet_on = True
    log = LifeLog(tmp_path / "vida.json")
    log.add("pedidos", STAGES[1][0])
    helper.tools.announce_trophies()
    assert island.pet_stage == 2 and not island._tips
    log.add("pedidos", STAGES[2][0])
    helper.tools._log_stamp = 0.0
    helper.tools.announce_trophies()
    assert island.pet_stage == 3 and "growth" in [tip.kind for tip in island._tips]
    island.grab()


def test_every_outfit_to_win_has_a_real_trophy():
    assert set(CLOTHES_WON) <= set(OUTFITS) and set(CLOTHES_WON.values()) <= {trophy.key for trophy in TROPHIES}


def test_the_wardrobe_dresses_only_with_what_was_won(qapp, tmp_path):
    page, chosen = Wardrobe(LifeLog(tmp_path / "v.json").growth(), "auto", {CLOTHES_WON["coroa"]}, QColor("#8b5cf6"), 420), []
    page.chosen.connect(chosen.append)
    for key in ("coroa", "cartola", "fone"):
        QTest.mouseClick(page, Qt.MouseButton.LeftButton, pos=page.tile(page.keys.index(key)).center().toPoint())
    assert chosen == ["coroa", "fone"]
    page.grab()


def test_clothes_by_voice(tmp_path):
    saved, told = [], []
    ask = lambda text: run_tool(parse_tool(text), lambda what, **d: told.append(what), saved.append, lambda step: None, tmp_path)  # noqa: E731
    assert "ainda não tem" in ask("põe a coroa no Pingo") and saved == []
    ask("bota os óculos no Pingo")
    ask("tira a roupa do Pingo")
    assert saved == [{"dxs_pet_wear": "oculos"}, {"dxs_pet_wear": "nada"}]


@pytest.mark.parametrize("text, expected", [("guarda roupa do Pingo", ("wardrobe", None)), ("mostra as animações", ("tour", None)), ("mostra as frescuras", ("tour", None)),
                                            ("desliga os sons", ("sounds", False)), ("esconde o Pingo", ("pet", False))])
def test_requests_understood(text, expected):
    assert parse_tool(text) == expected


@pytest.mark.parametrize("text", ["coloca a planilha no Excel", "liga o som", "desliga o som da TV", "mostra o Excel"])
def test_other_requests_pass_by(text):
    assert (parse_tool(text) or ("",))[0] not in ("wear", "tour", "sounds", "wardrobe")


# ── the whole screen ────────────────────────────────────────────────────
@pytest.mark.parametrize("scene", sorted(SCENES))
def test_every_scene_has_an_entrance_that_lets_clicks_through(painter, scene):
    show = ENTRANCES[scene](size=(700, 500))
    assert show.windowFlags() & Qt.WindowType.WindowTransparentForInput
    for i in range(12):
        show.paint_at(painter, show.LASTS * i / 11)


def test_no_entrance_over_a_game_nor_when_turned_off(helper, monkeypatch):
    helper.tools.shows_on = True
    monkeypatch.setattr(helper.pc, "foreground_is_fullscreen", lambda: True)
    helper.set_scene("jogo")
    assert helper.tools._show_now is None
    monkeypatch.setattr(helper.pc, "foreground_is_fullscreen", lambda: False)
    helper.tools.shows_on = False
    helper.set_scene("foco")
    assert helper.tools._show_now is None
    helper.tools.shows_on = True
    helper.set_scene("dormir")
    helper.tools._show_now.end()
    assert helper.tools._show_now is None


def test_the_count_goes_to_the_end_once(qapp, monkeypatch):
    clock = [10.0]
    monkeypatch.setattr("desktop_app.screen_shows._time.monotonic", lambda: clock[0])
    count, numbers, ends = Countdown(size=(300, 200)), [], []
    count.counted.connect(numbers.append)
    count.finished.connect(lambda: ends.append("on"))
    count.cancelled.connect(lambda: ends.append("off"))
    count.play()
    for _ in range(45):
        count._tick()
        clock[0] += 0.1
    assert numbers == [3, 2, 1, 0] and ends == ["on"]


def test_the_tour_runs_every_step_and_leaves_the_theme_alone(helper, island):
    island.pet_on, said = True, []
    helper._say = said.append
    island.set_scene_theme("gelo")
    helper.tools.tour()
    for _ in range(40):
        helper.tools._tour_timer.stop()
        helper.tools._next_of_tour()
    assert island._scene_theme == "gelo" and said and not helper.tools._tour


# ── sounds ──────────────────────────────────────────────────────────────
def test_every_sound_is_short_quiet_and_ends_in_silence():
    for name in dxs_sounds.SOUNDS:
        sound = dxs_sounds.samples(name)
        assert len(sound) < 3.6 * dxs_sounds.RATE and abs(sound).max() <= dxs_sounds.LOUDNESS * 32767 and abs(int(sound[-1])) < 5


def test_sounds_respect_the_switch_the_scene_and_the_voice(tmp_path, monkeypatch):
    played = []
    made = dxs_sounds.Sounds(play=played.append, folder=tmp_path / "sons")
    monkeypatch.setattr(dxs_sounds.threading, "Thread", lambda target, args, **_: SimpleNamespace(start=lambda: target(*args)))
    made.play("aviso")
    made.enabled, made.quiet = True, True
    made.play("aviso")
    get_jarvis_state().set_state(JarvisState.SPEAKING)
    made.play("aviso", even_quiet=True)
    assert played == []
    get_jarvis_state().set_state(JarvisState.IDLE)
    made.play("dormir", even_quiet=True)
    with wave.open(str(played[0])) as sound:
        assert sound.getframerate() == dxs_sounds.RATE and sound.getnframes() > 1000


def test_every_sound_asked_for_exists(helper, island):
    assert set(ENTRANCES) <= set(dxs_sounds.SOUNDS)
    assert {"aviso", "gol", "conquista", "evoluiu", "conta", "no_ar", "abre", "fecha", "lembrete"} <= set(dxs_sounds.SOUNDS)


# ── the panel ───────────────────────────────────────────────────────────
def test_a_pane_leans_to_the_mouse_and_rests_flat(qapp, monkeypatch):
    window = QWidget()
    pane = QWidget(window)
    pane.setGeometry(0, 0, 300, 200)
    window.resize(400, 300)
    window.show()
    monkeypatch.setattr(window, "isActiveWindow", lambda: True)
    monkeypatch.setattr(pane, "window", lambda: window)
    depth = Depth(window, lambda: [pane])
    for _ in range(60):
        depth.step(pane.mapToGlobal(QPoint(290, 10)), 0.016)
    lean = pane.graphicsEffect()
    assert isinstance(lean, Lean) and lean.y.value > 1 and lean.x.value > 1
    window.grab()
    for _ in range(300):
        depth.step(QPoint(-500, -500), 0.016)
    assert pane.graphicsEffect() is None
    window.close()


def test_the_light_of_the_panel_follows_the_day():
    looks = {hour: hour_light(NOON.replace(hour=hour)) for hour in range(24)}
    assert looks[2].night and not looks[12].night
    assert looks[7].where < looks[12].where < looks[17].where and looks[12].height < looks[7].height
