"""The top bar, the dock, the quick panel, the big lyrics, games and the FPS test."""

from __future__ import annotations

import hashlib
import threading
import time
from datetime import date, datetime
from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt  # noqa: E402
from PyQt6.QtGui import QMouseEvent  # noqa: E402

from desktop_app import desk as desk_module  # noqa: E402
from desktop_app import fps_check as check_module  # noqa: E402
from desktop_app.big_lyrics import BigLyrics, rows_of, sung_at  # noqa: E402
from desktop_app.desk_bar import BarFacts, BarPiece, day_text  # noqa: E402
from desktop_app.desk_dash import QuickPanel, month_weeks  # noqa: E402
from desktop_app.desk_dock import DeskDock, dock_items, next_window  # noqa: E402
from desktop_app.desk_glass import Dress  # noqa: E402
from desktop_app.island_helper import IslandHelper  # noqa: E402
from desktop_app.notch import Cover, MusicInfo, NotchWindow  # noqa: E402
from jarvis.listening import listener as listener_module  # noqa: E402
from jarvis.listening import model_download  # noqa: E402
from jarvis.reply.quick_tools import parse_tool, run_tool  # noqa: E402
from jarvis.utils import fps_test  # noqa: E402
from jarvis.utils.desk_pc import AppSound, DeskPc, Glance, OpenWindow, parse_shortcut  # noqa: E402
from jarvis.utils.game_watch import LET_GO_SECONDS, GameWatch, is_game  # noqa: E402
from jarvis.utils.lyrics import Line  # noqa: E402
from jarvis.utils.windows_pc import PcBackend  # noqa: E402
from tests.test_island_world import settings  # noqa: E402

pytestmark = pytest.mark.unit
CHROME = OpenWindow(1, "Vídeos", "C:/Apps/chrome.exe")
CHAT = OpenWindow(2, "Amigos", "C:/Apps/app-1.0/Discord.exe")
GAME = "D:\\Jogos\\GTA6.exe"


class Windows(DeskPc):
    """A Windows that remembers what was asked of it."""

    def __init__(self):
        self.done, self.now, self.auto_hide, self.stopped = [], Glance((CHROME, CHAT)), False, 0
        self.tell = None

    def glance(self):
        return self.now

    def focus(self, window):
        self.done.append(("focus", window.handle))

    def minimise(self, window):
        self.done.append(("minimise", window.handle))

    def close(self, window):
        self.done.append(("close", window.handle))

    def launch(self, path):
        self.done.append(("launch", path))
        return path != "C:/some.lnk"

    def pinned(self):
        return ["C:/pins/Google Chrome.lnk", "C:/pins/Steam.lnk"]

    def target(self, path):
        return {"C:/pins/Google Chrome.lnk": "C:/Apps/chrome.exe"}.get(path, path)

    def mixer(self):
        return [AppSound("discord", "C:/Apps/Discord.exe", 50, False)]

    def set_app_volume(self, name, level):
        self.done.append(("volume", name, level))

    def set_master(self, level):
        self.done.append(("master", round(level, 2)))

    def reserve_top(self, handle, left, top, right, height):
        self.done.append(("reserve", height))

    def free_top(self, handle):
        self.done.append(("free",))

    def taskbar_hides(self):
        return self.auto_hide

    def hide_taskbar(self, hide):
        self.auto_hide = hide

    def on_shortcut(self, shortcut, tell):
        self.tell = tell if shortcut else None

        def stop():
            self.stopped += 1

        return stop


def wait(qapp, until, seconds=4.0):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.005)
    assert until()


def click(widget, at, button=Qt.MouseButton.LeftButton):
    event = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(at), widget.mapToGlobal(QPointF(at)), button, button, Qt.KeyboardModifier.NoModifier)
    widget.mousePressEvent(event)


@pytest.fixture
def helper(qapp, tmp_path, monkeypatch):
    window = NotchWindow()
    monkeypatch.setattr(window, "activateWindow", lambda: None)
    window._weather = {"temp": 27.4, "scene": "clear", "is_day": True}
    held = settings()
    made = IslandHelper(lambda: window, lambda: held, PcBackend())
    made.desk.pc, made.desk._base = Windows(), tmp_path
    made.said = []
    monkeypatch.setattr(made, "_say", made.said.append)
    monkeypatch.setattr(desk_module, "save_choice", lambda values: vars(held).update(values))
    yield made
    made.finish()
    window.stop_listening_to_music()
    window.close()


@pytest.fixture
def desk(helper, qapp):
    helper.configure(settings(dxs_bar=True, dxs_dock=True, dxs_panel_shortcut="ctrl+alt+d"))
    wait(qapp, lambda: helper.desk.dock.items)
    return helper.desk


# ── what the dock holds ─────────────────────────────────────────────────
def test_open_programs_join_the_icon_that_was_kept_for_them():
    pins = ["C:/p/Google Chrome.lnk", "C:/p/Discord.lnk", "C:/p/Explorador de Arquivos.lnk"]
    where = {"C:/p/Google Chrome.lnk": "C:/Apps/chrome.exe", "C:/p/Discord.lnk": "C:/Apps/Update.exe"}
    folder = OpenWindow(5, "Downloads", "C:/Windows/explorer.exe")
    items = dock_items(pins, [CHROME, CHAT, folder, OpenWindow(6, "cena", "C:/x/blender.exe")], lambda path: where.get(path, path))
    assert [(item.name, len(item.windows), item.pinned) for item in items] == [
        ("Google Chrome", 1, True), ("Discord", 1, True), ("Explorador de Arquivos", 1, True), ("Blender", 1, False)]


def test_store_apps_are_told_apart_by_their_title():
    host = "C:/Windows/System32/ApplicationFrameHost.exe"
    items = dock_items([], [OpenWindow(1, "Calculadora", host), OpenWindow(2, "Fotos", host)])
    assert [item.name for item in items] == ["Calculadora", "Fotos"]


def test_a_click_goes_round_the_windows_and_puts_the_only_one_away():
    one = dock_items([], [OpenWindow(1, "a", "C:/x.exe", True), OpenWindow(2, "b", "C:/x.exe")])[0]
    assert next_window(one).handle == 2
    assert next_window(dock_items([], [OpenWindow(1, "a", "C:/x.exe", True)])[0]) is None
    assert next_window(dock_items([], [OpenWindow(1, "a", "C:/x.exe")])[0]).handle == 1


def test_the_dock_acts_on_the_icon_under_the_mouse(qapp):
    dock = DeskDock(Dress())
    dock.place(QRectF(0, 0, 1920, 1040))
    dock.set_items(dock_items(["C:/p/Steam.lnk"], [CHROME, OpenWindow(9, "Jogo", "C:/y.exe", True)]))
    did = []
    for signal, name in ((dock.launch, "open"), (dock.focus, "focus"), (dock.minimise, "away"), (dock.pins_changed, "pins")):
        signal.connect(lambda what, name=name: did.append((name, getattr(what, "handle", what))))
    _tray, icons = dock.rects()
    for icon in icons:
        click(dock, icon.center())
    dock.toggle_pin(dock.items[1])
    dock.toggle_pin(dock.items[0])
    assert did == [("open", "C:/p/Steam.lnk"), ("focus", 1), ("away", 9), ("pins", ["C:/p/Steam.lnk", "C:/Apps/chrome.exe"]), ("pins", [])]
    dock.sleep()


def test_the_dock_stops_drawing_when_nobody_touches_it(qapp):
    dock = DeskDock(Dress())
    dock.place(QRectF(0, 0, 1920, 1040))
    dock.set_items(dock_items([], [CHROME]))
    dock.wake_up()
    dock.step_aside(True)
    assert dock._frames.isActive()
    wait(qapp, lambda: not dock._frames.isActive())
    assert dock._up.value == 0
    dock._call()  # the mouse rested on the edge
    wait(qapp, lambda: dock._up.value > 0.9)
    wait(qapp, lambda: not dock._frames.isActive() and dock._up.value == 0)  # and nobody came
    dock.sleep()


# ── the desk ────────────────────────────────────────────────────────────
def test_the_bar_says_what_is_open_and_reserves_its_strip(desk, qapp):
    desk.pc.now = Glance((OpenWindow(1, "Guia", "C:/Apps/chrome.exe", True),), battery=(80, True))
    desk._look()
    wait(qapp, lambda: desk.bar[0].facts.title == "Guia")
    right = desk.bar[1]
    assert right.facts.temp == 27 and right.facts.battery == (80, True) and right.facts.clock
    assert [done[0] for done in desk.pc.done].count("reserve") == 1


def test_a_full_screen_program_puts_everything_away_and_stops_every_clock(desk, qapp):
    desk.open_panel()
    desk.on_front(True)
    shown = [desk.dock, desk.dock.edge, desk.panel, *desk.bar]
    assert not any(widget.isVisible() for widget in shown)
    assert not any(timer.isActive() for timer in (desk._look_timer, desk._minute, desk.dock._frames, desk.dock._leave, desk.panel._frames))
    desk.open_panel()
    desk.open_lyrics()
    assert not desk.panel.isVisible() and desk.stage is None and len(desk.helper.said) == 2
    desk.on_front(False)
    assert desk.dock.isVisible() and desk.bar[0].isVisible() and desk._look_timer.isActive()


def test_the_dock_leaves_room_for_a_window_that_needs_it(desk):
    place = desk.dock.resting_place()
    over = (int(place.left()), int(place.top()) - 300, int(place.right()), int(place.bottom()))
    desk._seen(Glance((CHROME,), (over,)))
    assert desk.dock.away
    desk._seen(Glance((CHROME,), ((over[0], over[1] - 400, over[2], over[1] - 100),)))
    assert not desk.dock.away


def test_icons_keep_their_place_when_another_window_comes_to_the_front(desk):
    blender = OpenWindow(6, "cena", "C:/x/blender.exe")
    for windows in ((CHAT, blender), (blender, CHAT), (blender, CHROME, CHAT)):
        desk._seen(Glance(windows))
        assert [item.key for item in desk.dock.items] == ["google chrome", "steam", "discord", "blender"]


def test_the_meters_do_not_depend_on_the_sound(desk, qapp, monkeypatch):
    def broken():
        raise OSError("no sound card")

    monkeypatch.setattr(desk.pc, "mixer", broken)
    desk.open_panel()
    wait(qapp, lambda: desk.panel.stats)
    assert desk.panel.sounds == []
    desk.panel.close_panel()


def test_windows_gets_back_what_was_lent(helper, tmp_path):
    desk, pc = helper.desk, helper.desk.pc
    helper.configure(settings(dxs_bar=True, dxs_hide_taskbar=True, dxs_panel_shortcut="ctrl+alt+d"))
    assert pc.auto_hide and pc.tell is not None
    desk.finish()
    assert not pc.auto_hide and ("free",) in pc.done and pc.stopped == 1
    assert not list(tmp_path.glob("barra*"))


def test_a_taskbar_left_hidden_by_a_crash_comes_back(helper, tmp_path):
    helper.desk.pc.auto_hide = True
    (tmp_path / "barra-do-windows.json").write_text("false", encoding="utf-8")
    helper.configure(settings())
    assert not helper.desk.pc.auto_hide


def test_a_taskbar_that_already_hid_stays_as_it_was(helper):
    helper.desk.pc.auto_hide = True
    helper.configure(settings(dxs_hide_taskbar=True))
    helper.configure(settings())
    assert helper.desk.pc.auto_hide


def test_pins_come_from_windows_until_the_user_changes_them(desk, qapp):
    assert [item.name for item in desk.dock.items if item.pinned] == ["Google Chrome", "Steam"]
    desk._keep_pins(["C:/pins/Steam.lnk"])
    assert [item.name for item in desk.dock.items if item.pinned] == ["Steam"]
    assert desk.helper.settings().dxs_dock_pins == ["C:/pins/Steam.lnk"]


def test_a_program_that_does_not_open_is_told(desk, qapp):
    desk._launch("C:/some.lnk")
    wait(qapp, lambda: desk.helper.said)


def test_switching_the_parts_off_removes_them(desk):
    desk.helper.configure(settings())
    assert desk.bar == [] and desk.dock is None and not desk._look_timer.isActive() and ("free",) in desk.pc.done


def test_only_the_newest_volume_waits(desk, qapp):
    gate, calls = threading.Event(), []
    desk._set_volume("a", lambda: (gate.wait(3), calls.append(1)))
    for level in range(5):
        desk._set_volume("a", lambda level=level: calls.append(level * 10))
    gate.set()
    wait(qapp, lambda: len(calls) == 2)
    assert calls == [1, 40]


def test_the_shortcut_opens_and_closes_the_panel(desk, qapp):
    threading.Thread(target=desk.pc.tell).start()
    wait(qapp, lambda: desk.panel is not None and desk.panel.isVisible())
    wait(qapp, lambda: desk.panel.sounds and desk.panel.stats)
    desk.pc.tell()
    wait(qapp, lambda: not desk.panel.isVisible())
    assert not desk.panel._frames.isActive()


# ── its pieces ──────────────────────────────────────────────────────────
def test_each_side_of_the_bar_only_redraws_for_its_own_news(qapp):
    facts = BarFacts("10:00", "dom, 27 dez", "C:/a.exe", "Janela", 20, volume=30)
    left, right = BarPiece("left", Dress()), BarPiece("right", Dress())
    assert left.set_facts(facts) and right.set_facts(facts)
    louder = BarFacts("10:00", "dom, 27 dez", "C:/a.exe", "Janela", 20, volume=31)
    assert right.set_facts(louder) and not left.set_facts(louder)


def test_a_click_on_the_bar_tells_the_part(qapp):
    piece, pressed = BarPiece("right", Dress()), []
    piece.set_facts(BarFacts("10:00", "dom, 27 dez", temp=20, volume=30))
    piece.pressed.connect(pressed.append)
    for part in ("weather", "volume", "clock"):
        click(piece, piece.parts[part].center())
    click(piece, QPointF(1, 1))
    assert pressed == ["weather", "volume", "clock"]


def test_the_day_is_written_short():
    assert day_text(datetime(2026, 12, 27)) == "dom, 27 dez"


def test_the_calendar_starts_on_monday_and_turns_the_year(qapp):
    assert month_weeks(2026, 12)[0] == [0, 1, 2, 3, 4, 5, 6]
    panel = QuickPanel(Dress())
    panel.shown = date(2026, 12, 1)
    panel.turn_month(1)
    assert panel.shown == date(2027, 1, 1)
    panel.turn_month(-1)
    assert panel.shown == date(2026, 12, 1)


def test_the_hand_on_a_volume_moves_it(qapp):
    info = MusicInfo("Música", "Alguém", 1000, 60000, True, None, time.monotonic())
    panel = QuickPanel(Dress(), lambda: (info, None, None))
    panel.sounds, panel.master = [AppSound("discord", "", 50, True)], (20, False)
    apps, masters, media = [], [], []
    panel.app_volume.connect(lambda name, level: apps.append((name, level)))
    panel.master_volume.connect(masters.append)
    panel.media.connect(media.append)
    panel.open_at(QRectF(0, 0, 1920, 1080), 54)
    panel.grab()
    corner = QPointF(34, 34)
    track = panel._hot["volume:discord"].adjusted(8, 0, -8, 0)
    click(panel, track.center() + corner)
    assert apps == [("discord", 50)] or panel.sounds[0].level == 50
    click(panel, QPointF(track.right(), track.center().y()) + corner)
    assert apps[-1] == ("discord", 100) and not panel.sounds[0].muted and panel.dragging
    panel._held = ""
    whole = panel._hot["volume:"].adjusted(8, 0, -8, 0)
    click(panel, QPointF(whole.left(), whole.center().y()) + corner)
    panel._held = ""
    click(panel, panel._hot["next"].center() + corner)
    assert masters == [0.0] and media == ["next"]
    panel.close_panel()


@pytest.mark.parametrize("text, keys", [("ctrl+alt+d", (0x3, 0x44)), ("Ctrl + Shift + 5", (0x6, 0x35)), ("d", None), ("ctrl+", None), ("", None), ("ctrl+f13", None), ("ctrl+ç", None)])
def test_shortcuts(text, keys):
    assert parse_shortcut(text) == keys


# ── the big lyrics ──────────────────────────────────────────────────────
def test_a_line_is_split_in_even_rows_and_no_word_is_lost():
    for text in ("volta", "eu corro", "uma linha bem mais comprida que precisa de tres fileiras na tela toda para caber", "a b c d e f g"):
        words = text.split()
        rows = rows_of(words, 2.4)
        assert [word for row in rows for word in row] == words and all(rows) and len(rows) <= 4
    starts = sung_at("uma palavra depois".split())
    assert starts == sorted(starts) and starts[0] == 0 and starts[-1] < 0.82


@pytest.mark.parametrize("info, lines", [(None, []), (True, None), (True, []), (True, [Line(5000, "primeira linha"), Line(9000, ""), Line(12000, "Última")])])
def test_every_moment_of_the_stage_can_be_drawn(qapp, info, lines):
    song = MusicInfo("Música", "Alguém", 0, 60000, True, None, time.monotonic()) if info else None
    stage = BigLyrics(lambda: (song, Cover() if song else None), lambda: lines, size=(960, 540))
    for at in (0, 5100, 8900, 9500, 12100, 59000):
        if song:
            song.progress_ms, song.fetched_at = at, time.monotonic()
        assert not stage.grab().isNull()
    stage.close()


def test_the_stage_opens_with_the_song_and_leaves_nothing_running(desk, qapp):
    notch = desk.notch
    notch._api_music = MusicInfo("Música", "Alguém", 1000, 60000, True, None, time.monotonic())
    notch._book._songs[("Música", "Alguém")] = [Line(0, "uma linha")]
    desk.open_lyrics()
    stage = desk.stage
    assert notch.on_stage and stage._clock.isActive() and stage._lines()[0].text == "uma linha"
    notch.game_in_front = True
    desk.on_front(True)
    assert desk.stage is None and not notch.on_stage and not stage._clock.isActive()


# ── games ───────────────────────────────────────────────────────────────
class Front:
    def __init__(self):
        self.full, self.front = False, (0, "")

    def foreground_is_fullscreen(self):
        return self.full

    def foreground_process(self):
        return self.front


@pytest.mark.parametrize("program, game", [(GAME, True), ("C:/x/chrome.exe", False), ("C:/w/wallpaper64.exe", False), ("pythonw.exe", False), ("", False)])
def test_what_counts_as_a_game(program, game):
    assert is_game(program) is game


def test_a_game_holds_the_pc_until_it_closes():
    pc, alive, clock = Front(), {7}, [0.0]
    watch = GameWatch(pc, alive.__contains__, lambda: clock[0])
    assert not watch.look()
    pc.full, pc.front = True, (7, GAME)
    assert watch.look() and watch.game == GAME
    pc.full = False                            # a look at another window
    assert watch.look()
    alive.clear()
    assert not watch.look()
    alive.add(7)
    pc.full = True
    assert watch.look()
    pc.full, clock[0] = False, LET_GO_SECONDS + 1
    assert not watch.look()


def test_the_island_reads_less_while_a_game_is_in_front(helper, monkeypatch):
    notch, polls = helper.notch(), []
    notch.video_on = True
    monkeypatch.setattr(notch, "_start_video", polls.append)
    notch._on_pc_polled(None, True, GAME)
    assert notch.game_in_front
    for _ in range(8):
        notch._poll_video()
    assert len(polls) == 2
    notch.volume_on = True
    notch._follow_volume()
    assert notch._volume_worker is None
    notch._on_pc_polled(None, True, "C:/x/chrome.exe")
    assert not notch.game_in_front


@pytest.fixture
def ear(monkeypatch):
    """A listener reading on the card, with models that only have a name."""
    loaded, freed = [], []

    def load(name, *, device, compute_type, cpu_threads):
        loaded.append((name, device, compute_type, cpu_threads))
        return SimpleNamespace(model=SimpleNamespace(device=device, unload_model=lambda: freed.append(name)), transcribe=lambda *a, **k: ([], None))

    monkeypatch.setattr(listener_module, "_load_faster_whisper_model", load)
    monkeypatch.setattr(listener_module, "_calm_process", lambda calm: loaded.append(("calm", calm)))
    monkeypatch.setattr(model_download, "local_faster_whisper_model", lambda name: True)
    made = object.__new__(listener_module.VoiceListener)
    made.cfg = SimpleNamespace(whisper_compute_type="int8_float16")
    made.transcribe_lock, made._should_stop, made._gaming, made._game_home, made._gpu_retry_at = threading.Lock(), False, False, None, 0.0
    made._whisper_backend, made._whisper_device, made._whisper_model_name = "faster-whisper", "cuda", "medium"
    made.model = load("medium", device="cuda", compute_type="x", cpu_threads=0)
    loaded.clear()
    made.loaded, made.freed = loaded, freed
    return made


def test_the_voice_leaves_the_card_during_a_game_and_returns_after(ear):
    ear._make_room_for_game()
    assert ear.loaded == [("calm", True), ("small", "cpu", "int8", min(4, listener_module._cpu_threads()))]
    assert (ear._whisper_model_name, ear._whisper_device, ear.freed) == ("small", "cpu", ["medium"])
    ear.loaded.clear()
    ear._take_card_back()
    assert ear.loaded == [("calm", False), ("medium", "cuda", "int8_float16", 0)]
    assert (ear._whisper_model_name, ear._whisper_device, ear._gaming) == ("medium", "cuda", False)


def test_nothing_is_downloaded_during_a_game(ear, monkeypatch):
    monkeypatch.setattr(model_download, "local_faster_whisper_model", lambda name: False)
    ear._make_room_for_game()
    assert ear._whisper_device == "cuda" and ear.freed == [] and ear.loaded == [("calm", True)]


def test_a_card_that_does_not_answer_is_tried_again_later(ear, monkeypatch):
    ear._make_room_for_game()

    def fail(*args, **kwargs):
        raise RuntimeError("out of memory")

    monkeypatch.setattr(listener_module, "_load_faster_whisper_model", fail)
    ear._take_card_back()
    assert ear._whisper_device == "cpu" and ear._gpu_retry_at > 0 and ear._whisper_model_name == "medium"


def test_the_watch_waits_before_taking_the_card_back(ear, monkeypatch):
    seen, did, clock = iter([False, True, True, False, True, False, False, False, False, False, False]), [], [100.0]
    monkeypatch.setattr(listener_module.time, "monotonic", lambda: clock[0])
    ear._fetch_game_model = lambda: did.append("fetch")
    ear._make_room_for_game = lambda: (did.append("room"), setattr(ear, "_gaming", True))
    ear._take_card_back = lambda: (did.append("back"), setattr(ear, "_gaming", False))

    def look():
        try:
            return next(seen)
        except StopIteration:
            ear._should_stop = True
            return False

    ear._watch_games(SimpleNamespace(look=look), lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    assert did == ["fetch", "room", "back"]


# ── the FPS test ────────────────────────────────────────────────────────
def frames(fps, start, seconds, hitch=0):
    """One frame after another; one in ``hitch`` takes five times longer."""
    at, out, i = start * 1000.0, [], 0
    while at < (start + seconds) * 1000:
        took = 1000 / fps * (5 if hitch and i % hitch == 0 else 1)
        out.append((at, took))
        at += took
        i += 1
    return out


def test_the_cost_is_measured_on_the_game_only():
    drawn = {"GTA6.exe": frames(100, 0, 45) + frames(110, 60, 45), "chrome.exe": frames(180, 0, 110), "dwm.exe": frames(180, 0, 110)}
    found = fps_test.judge(drawn, (0, 45), (60, 105))
    assert found.game == "GTA6" and round(found.with_jarvis.fps) == 100 and round(found.without.fps) == 110
    assert found.certain and round(found.lost) == 10
    assert fps_test.verdict(found)[0] == "Eu tiro 10 FPS do seu jogo"


def test_a_difference_smaller_than_the_game_varies_is_not_blamed_on_jarvis():
    shaky = [frame for i in range(9) for frame in frames(90 + 10 * (i % 3), i * 5, 5)]
    found = fps_test.judge({"g.exe": shaky + frames(102, 60, 45)}, (0, 45), (60, 105))
    assert not found.certain and fps_test.verdict(found)[0] == "Não tô pesando no seu jogo"


def test_the_worst_moments_are_counted_apart():
    stretch = fps_test.measure(frames(100, 0, 45, hitch=100), (0, 45))
    assert stretch.low < 30 and stretch.fps > 90


def test_too_little_to_measure_says_so():
    assert fps_test.judge({"g.exe": frames(60, 0, 10)}, (0, 45), (60, 105)) is None
    assert fps_test.verdict(None)[0] == "Não deu pra medir"


def test_the_notes_of_presentmon_are_read_even_when_cut():
    text = "\ufeffApplication,ProcessID,CPUStartQPCTime,FrameTime\r\ng.exe,1,1000.5,10.2\r\ng.exe,1,NA,NA\r\ng.exe,1,10"
    assert fps_test.read_frames(text) == {"g.exe": [(1000.5, 10.2)]}


def test_only_the_known_tool_is_accepted(tmp_path):
    good, calls = b"tool", []

    def get(url, timeout):
        calls.append(url)
        return SimpleNamespace(content=good, raise_for_status=lambda: None)

    known = hashlib.sha256(good).hexdigest()
    path = fps_test.fetch_tool(tmp_path, get, known)
    assert fps_test.fetch_tool(tmp_path, get, known) == path and len(calls) == 1
    with pytest.raises(ValueError):
        fps_test.fetch_tool(tmp_path / "other", get, "0" * 64)
    assert not (tmp_path / "other").exists()


def test_the_marker_closes_jarvis_measures_and_opens_him_again(tmp_path):
    clock, running, covered, did = [500.0], [True], [3], []

    def rest(seconds):
        clock[0] += seconds
        if (tmp_path / "fechar").exists():
            running[0] = False

    def still_covered():
        covered[0] -= 1
        return covered[0] > 0

    rows = ["Application,CPUStartQPCTime,FrameTime"] + [f"GTA6.exe,{at},{took}" for at, took in frames(100, 500, 200)]
    (tmp_path / "quadros.csv").write_text("\n".join(rows), encoding="utf-8")
    marker = fps_test.Marker(tmp_path, lambda: running[0], lambda times: did.append(times), lambda: did.append("open"), still_covered, lambda: clock[0], rest)
    found = marker.run()
    assert did == [1, 2, 3, "open"] and round(found.without.fps) == 100
    assert not (tmp_path / "fechar").exists() and not (tmp_path / "quadros.csv").exists()
    title, text = fps_test.take_result(tmp_path, tmp_path / "logs" / "fps.txt")
    assert "GTA6" in text and "GTA6" in (tmp_path / "logs" / "fps.txt").read_text(encoding="utf-8")
    assert fps_test.take_result(tmp_path) is None


def test_the_app_closes_itself_when_the_marker_asks(helper, qapp, tmp_path, monkeypatch):
    closed, started = [], []
    check = helper.fps
    check._folder, check.quit_app = tmp_path, lambda: closed.append(True)
    monkeypatch.setattr(check_module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(check_module, "fetch_tool", lambda folder: folder / "tool.exe")
    monkeypatch.setattr(check_module, "start_tool", lambda tool, out: True)
    monkeypatch.setattr(check_module, "start_marker", lambda pid, folder: started.append(folder))
    helper.handle({"action": "fps_test"})
    assert helper._on_confirm is not None
    check.start()
    wait(qapp, lambda: helper.said)
    assert started == [tmp_path] and not closed
    (tmp_path / "fechar").write_text("", encoding="utf-8")
    wait(qapp, lambda: closed)


def test_a_no_to_windows_ends_the_test(helper, qapp, tmp_path, monkeypatch):
    check = helper.fps
    check._folder = tmp_path
    monkeypatch.setattr(check_module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(check_module, "fetch_tool", lambda folder: folder / "tool.exe")
    monkeypatch.setattr(check_module, "start_tool", lambda tool, out: False)
    check.start()
    wait(qapp, lambda: helper.said)
    assert "não liberou" in helper.said[0] and not check._wait.isActive()


# ── by voice ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("said, request_", [
    ("Jarvis, mostra a letra grande", ("big_lyrics", None)), ("letra na tela toda", ("big_lyrics", None)), ("abre o painel rápido", ("dash", None)),
    ("faz o teste de fps", ("fps_test", None)), ("esconde a barra de tarefas", ("desk", ("dxs_hide_taskbar", True))),
    ("mostra a barra do windows", ("desk", ("dxs_hide_taskbar", False))), ("tira o dock", ("desk", ("dxs_dock", False))), ("liga a barra do topo", ("desk", ("dxs_bar", True))),
])
def test_asking_for_it(said, request_):
    assert parse_tool(said) == request_


def test_a_switch_asked_by_voice_is_kept(tmp_path):
    told, saved = [], {}
    answer = run_tool(("desk", ("dxs_dock", False)), lambda action, **data: told.append(action), saved.update, lambda step: None, tmp_path)
    assert saved == {"dxs_dock": False} and told == ["choices"] and answer
