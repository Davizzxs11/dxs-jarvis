"""DXS notch: helpers, reminder alerts and expansion (offscreen Qt)."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

pytestmark = pytest.mark.unit


def test_portuguese_date():
    from desktop_app.notch import format_date_pt

    assert format_date_pt(datetime(2026, 12, 18)) == "sexta-feira, 18 de dez."


@pytest.mark.parametrize("code,expected", [(0, "☀"), (2, "⛅"), (61, "🌧"), (95, "⛈"), (None, "")])
def test_weather_symbols(code, expected):
    from desktop_app.notch import weather_symbol

    assert weather_symbol(code) == expected


def test_every_state_has_a_label():
    from jarvis.activity import JarvisState
    from desktop_app.notch import STATE_LABELS

    assert set(STATE_LABELS) == set(JarvisState)


def test_reminder_watcher_emits_due_reminders_once(qapp, tmp_path):
    from jarvis.utils.reminders import ReminderStore
    from desktop_app.notch import ReminderWatcher

    path = tmp_path / "reminders.json"
    ReminderStore(path).add("tomar água", datetime.now() - timedelta(minutes=1))
    watcher = ReminderWatcher(path_provider=lambda: path)
    seen = []
    watcher.due.connect(seen.append)

    watcher.check()
    watcher.check()

    assert seen == ["tomar água"]


def test_mouse_opens_the_player_the_shortcuts_and_the_composer(qapp):
    from jarvis.utils.windows_pc import PcBackend, set_pc_backend
    from desktop_app.notch import NotchWindow

    class Fake(PcBackend):
        def __init__(self):
            self.keys = []

        def media_key(self, action):
            self.keys.append(action)

    fake = Fake()
    set_pc_backend(fake)
    try:
        notch = NotchWindow()
        notch._hovered = True
        notch.snap()
        notch.grab()
        assert {"weather", "clock", "briefing", "tasks", "liked_big", "composer", "mic", "send"} <= set(notch._hot)
        notch._track = "Matuê - Máquina do Tempo"
        notch.snap()
        notch.grab()
        assert {"previous", "play_pause", "next", "cover"} <= set(notch._hot)
        notch._act("next")
    finally:
        set_pc_backend(None)
    assert fake.keys == ["next"]


def test_equaliser_moves_and_stays_in_range():
    from desktop_app.island_art import equaliser_levels

    a, b = equaliser_levels(1.0), equaliser_levels(1.3)
    assert a != b
    assert all(0.15 <= v <= 1.0 for v in a + b)


def test_spring_overshoots_then_settles():
    from desktop_app.notch import Spring

    spring = Spring(0.0)
    spring.target = 100.0
    peak = 0.0
    for _ in range(240):
        spring.step(1 / 60)
        peak = max(peak, spring.value)
    assert peak > 100.0          # a little bounce
    assert spring.settled()


def test_typed_question_goes_to_jarvis_and_waits_for_the_answer(qapp):
    from desktop_app.notch import NotchWindow

    sent = []
    notch = NotchWindow()
    notch.submit_fn = sent.append
    notch.open_composer()
    notch.input.setText("toca matue")
    notch._submit()

    assert sent == ["toca matue"]
    assert notch._mode() == "reply" and notch._pending is not None
    notch.show_reply("toca matue", "Tocando Máquina do Tempo - Matuê.")
    notch.snap()
    notch.grab()
    assert notch._pending is None and notch._reply["text"].startswith("Tocando")


def test_mic_button_asks_to_listen(qapp):
    from desktop_app.notch import NotchWindow

    calls = []
    notch = NotchWindow()
    notch.listen_fn = lambda: calls.append(1)
    notch._listen()
    assert calls == [1]


def test_escape_closes_the_composer(qapp):
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QKeyEvent
    from desktop_app.notch import NotchWindow

    notch = NotchWindow()
    notch.open_composer()
    notch.input.setText("rascunho")
    notch.eventFilter(notch.input, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape,
                                             Qt.KeyboardModifier.NoModifier))
    assert not notch._composing()


def click(notch, name):
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QMouseEvent

    centre = notch._hot[name].center()
    notch.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, centre, centre, Qt.MouseButton.LeftButton,
                                      Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))


@pytest.fixture
def island(qapp):
    from desktop_app.notch import NotchWindow

    notch = NotchWindow()
    notch.asked, notch.pages = [], []
    notch.submit_fn = notch.asked.append
    notch.open_panel_fn = notch.pages.append
    return notch


@pytest.fixture
def cover():
    from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
    from PyQt6.QtGui import QColor, QImage

    image = QImage(80, 80, QImage.Format.Format_RGB32)
    image.fill(QColor("#e11d48"))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data)


def test_reading_time_grows_with_the_answer_within_limits():
    from desktop_app.notch import reading_seconds

    assert 5.0 <= reading_seconds("oi") <= reading_seconds("palavra " * 40) <= 14.0


def test_music_leaves_the_island_as_a_second_drop(island):
    island.snap()
    assert island._rects()[1] is None
    island._on_pc_polled("Matuê - Máquina do Tempo", False)
    island.snap()
    island.grab()
    main, drop = island._rects()
    assert drop is not None and drop.left() > main.right()
    wide = drop.width()                      # a new song says its name
    island._announce_until = 0.0
    island.snap()
    assert island._rects()[1].width() < wide
    middle = (main.left() + drop.right()) / 2
    assert middle == pytest.approx(island.width() / 2, abs=2)
    island._on_pc_polled(None, False)
    island.snap()
    assert island._rects()[1] is None


def test_same_song_is_announced_once(island):
    island._on_pc_polled("A - B", False)
    first = island._announce_until
    assert first > 0
    island._on_pc_polled("A - B", False)
    assert island._announce_until == first


def test_the_neck_exists_only_while_the_drops_part():
    from PyQt6.QtCore import QRectF
    from desktop_app.island_art import liquid_neck
    from desktop_app.notch import DROP_GAP

    left = QRectF(0, 0, 100, 40)
    assert liquid_neck(left, QRectF(103, 0, 70, 40)) is not None
    assert liquid_neck(left, QRectF(100 + DROP_GAP, 0, 70, 40)) is None


def test_cover_colours_light_the_island(island, cover):
    from desktop_app.notch import MusicInfo

    violet = island._palette()[0].hue()
    island.set_music(MusicInfo("Into It", "Chase Atlantic", 1000, 200000, True, "http://art/1"), cover)
    island.snap()
    island.grab()
    assert island._palette()[0].hue() != violet
    assert island._palette()[0].hue() in range(330, 360)
    assert island.music_snapshot()[1] is not None


def test_a_paused_song_stays_in_the_player_but_not_beside_the_clock(island, cover):
    from desktop_app.notch import MusicInfo

    island.set_music(MusicInfo("Into It", "Chase Atlantic", 1000, 200000, False, "http://art/1"), cover)
    island.snap()
    assert island._rects()[1] is None
    island._hovered = True
    island.snap()
    island.grab()
    assert "play_pause" in island._hot


def test_shortcuts_do_what_they_say(island):
    island._hovered = True
    island.snap()
    island.grab()
    click(island, "tasks")
    assert island.pages == ["tasks"] and island._mode() != "panel"
    island._hover_blocked, island._hovered = False, True
    island.snap()
    island.grab()
    click(island, "liked")
    assert island.asked == ["toca minhas músicas curtidas"] and island._mode() == "reply"


def test_reminder_shortcut_leaves_a_sentence_to_finish(island):
    from PyQt6.QtCore import QEvent
    from PyQt6.QtGui import QFocusEvent

    island._act("remind")
    assert island.input.text() == "me lembra de " and island._mode() == "panel"
    island.eventFilter(island.input, QFocusEvent(QEvent.Type.FocusOut))
    assert island.input.text() == "" and not island._composing()


def test_reminder_can_be_done_or_come_back_later(qapp, tmp_path):
    from jarvis.utils.reminders import ReminderStore
    from desktop_app.notch import SNOOZE_MINUTES, NotchWindow, ReminderWatcher

    path = tmp_path / "r.json"
    notch = NotchWindow(reminder_watcher=ReminderWatcher(path_provider=lambda: path))
    notch.show_alert("reunião")
    notch.snap()
    notch.grab()
    assert set(notch._hot) == {"done", "snooze"}
    click(notch, "snooze")
    assert not notch._alert_active()
    again = ReminderStore(path).pending()
    assert [r.text for r in again] == ["reunião"]
    assert 0 < (again[0].due_dt - datetime.now()).total_seconds() <= SNOOZE_MINUTES * 60
    notch.show_alert("outra")
    notch.snap()
    notch.grab()
    click(notch, "done")
    assert not notch._alert_active() and len(ReminderStore(path).pending()) == 1


def test_mouse_opens_after_a_moment_and_leaving_closes(island):
    from PyQt6.QtCore import QPointF

    island.snap()
    main, _ = island._rects()
    island._track_mouse(QPointF(main.center().x(), 1))     # the air above counts
    assert island._near and island._mode() == "bar" and island._intent_timer.isActive()
    island._open_on_hover()
    assert island._mode() == "panel"
    island._track_mouse(QPointF(5, 90))
    assert island._collapse_timer.isActive()
    island._on_leave_settled()
    assert island._mode() == "bar"


def test_clicks_beside_the_island_are_ignored(island):
    from PyQt6.QtCore import QEvent, QPointF, Qt
    from PyQt6.QtGui import QMouseEvent

    island.snap()
    spot = QPointF(6, 60)
    island.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, spot, spot, Qt.MouseButton.LeftButton,
                                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    assert island.pages == []


def test_long_answers_are_cut_with_an_ellipsis(qapp):
    from desktop_app.island_art import lay_out, sans

    lines = lay_out("palavra " * 200, sans(16), 300, 5)
    assert len(lines) == 5 and lines[-1][-1][0].endswith("…")
    assert lay_out("oi, tudo bem?", sans(16), 300, 5) == [lay_out("oi, tudo bem?", sans(16), 300, 5)[0]]


@pytest.mark.parametrize("state", ["LISTENING", "SPEAKING", "THINKING", "DICTATING", "DICTATION_PROCESSING", "ASLEEP"])
@pytest.mark.parametrize("scene", ["clear", "cloudy", "fog", "rain", "storm", "snow"])
def test_every_state_and_sky_paints(island, monkeypatch, state, scene):
    from jarvis.activity import JarvisState

    monkeypatch.setattr(type(island._state_manager), "state", getattr(JarvisState, state), raising=False)
    island._weather = {"temp": 21.4, "min": 15, "max": 27, "city": "Ourinhos", "scene": scene, "is_day": scene != "snow"}
    island.snap()
    island.grab()
    island._hovered = True
    for _ in range(5):
        island.advance(0.05)
        island.grab()
    island.snap()
    assert not island.grab().isNull()


def test_rests_at_a_calm_frame_rate(island):
    island.snap()
    assert not island._moving()
    island._hovered = True
    assert island._moving()


def test_island_fonts_ship_with_the_app(qapp):
    from PyQt6.QtGui import QFontInfo
    from desktop_app.island_art import sans, tight

    assert QFontInfo(sans(15)).family().startswith("DXS")
    assert QFontInfo(tight(40)).family().startswith("DXS")


class Lifts:
    """A PC that writes down what is done to the window of the island."""

    def __init__(self):
        self.lifted, self.through = [], []

    def keep_on_top(self, handle):
        self.lifted.append(handle)

    def pass_clicks(self, handle, on):
        self.through.append(on)


@pytest.fixture
def lifts(monkeypatch):
    from jarvis.utils import windows_pc

    pc = Lifts()
    monkeypatch.setattr(windows_pc, "get_pc_backend", lambda: pc)
    return pc


def test_the_island_takes_its_place_above_the_others_at_every_look(qapp, lifts):
    from desktop_app.notch import NotchWindow

    island = NotchWindow()
    island.show()
    island._on_pc_polled(None, False, "C:/x/chrome.exe")
    assert len(lifts.lifted) == 1 and lifts.through == [False]
    island._on_pc_polled(None, True, "C:/x/vlc.exe")  # a film covers the screen: the island is gone, there is nothing to lift
    assert len(lifts.lifted) == 1 and not island.isVisible()
    island.close()


@pytest.mark.parametrize("program", ["D:\\Jogos\\GTA5.exe", ""])  # one that protects itself gives no name
def test_the_island_stays_above_a_game_and_leaves_the_mouse_to_it(qapp, lifts, program):
    from desktop_app.notch import NotchWindow, Tip

    island = NotchWindow()
    island.show()
    island._hovered = True
    island.show_tip(Tip("dica", "Oi", "tudo bem"))
    island._on_pc_polled(None, True, program)
    assert island.isVisible() and lifts.through == [True] and island._mode() == "bar"
    island.show_reply("Oi", "Resposta")  # an answer still shows
    assert island._mode() == "reply"
    island._reply = None
    island._on_pc_polled(None, False, "C:/x/chrome.exe")
    assert lifts.through[-1] is False and island._mode() == "tip"
    island.close()


def test_the_island_is_gone_in_the_games_the_user_chose(qapp, lifts):
    from desktop_app.notch import NotchWindow

    island = NotchWindow()
    island.gone_in = ["gta5"]
    island.show()
    island._on_pc_polled(None, True, "D:/Jogos/GTA5.exe")
    assert not island.isVisible()
    island._on_pc_polled(None, True, "D:/Jogos/Celeste.exe")
    assert island.isVisible()
    island.over_games = False
    island._on_pc_polled(None, True, "D:/Jogos/Celeste.exe")
    assert not island.isVisible()
    island.close()
