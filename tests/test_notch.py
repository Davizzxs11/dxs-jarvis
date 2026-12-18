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


def test_size_grows_with_progress():
    from desktop_app.notch import notch_size

    small, big = notch_size(0.0), notch_size(1.0)
    assert small[0] < big[0] and small[1] < big[1]
    assert notch_size(2.0) == big and notch_size(-1) == small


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


def test_alert_opens_the_island_without_media_buttons(qapp, tmp_path):
    from desktop_app.notch import PANEL_W, NotchWindow, ReminderWatcher

    watcher = ReminderWatcher(path_provider=lambda: tmp_path / "r.json")
    notch = NotchWindow(reminder_watcher=watcher)
    notch.show_alert("reunião")
    notch.snap()
    notch.grab()

    assert notch._alert_active()
    assert notch.shape_size()[0] == PANEL_W
    assert notch._button_rects == {}


def test_hover_opens_panel_with_media_buttons(qapp):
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
        assert set(notch._button_rects) == {"previous", "play_pause", "next"}
        assert set(notch._composer_buttons) == {"mic", "send"}
        notch._press_media("next")
    finally:
        set_pc_backend(None)
    assert fake.keys == ["next"]


def test_music_widens_the_collapsed_bar_only():
    from desktop_app.notch import notch_size

    assert notch_size(0.0, music=1.0)[0] > notch_size(0.0)[0]
    assert notch_size(1.0, music=1.0) == notch_size(1.0)


def test_equaliser_moves_and_stays_in_range():
    from desktop_app.notch import equaliser_levels

    a, b = equaliser_levels(1.0), equaliser_levels(1.3)
    assert a != b
    assert all(0.15 <= v <= 1.0 for v in a + b)


def test_centre_alternates_between_clock_and_song():
    from desktop_app.notch import centre_phase

    assert centre_phase(1.0) == 0.0
    assert centre_phase(8.0) == 1.0
    assert 0.0 < centre_phase(5.75) < 1.0


def test_playing_song_widens_the_island(qapp):
    from desktop_app.notch import NotchWindow

    notch = NotchWindow()
    notch.snap()
    quiet = notch.shape_size()[0]
    notch._on_pc_polled("Matuê - Máquina do Tempo", False)
    notch.snap()
    notch.grab()
    assert notch.shape_size()[0] > quiet
    notch._on_pc_polled(None, False)
    notch.snap()
    assert notch.shape_size()[0] == quiet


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


def test_typing_reveals_text_over_time():
    from desktop_app.notch import reading_seconds, typed_text

    assert typed_text("olá mundo", 0.0) == ""
    assert typed_text("olá mundo", 10.0) == "olá mundo"
    assert 5.0 <= reading_seconds("oi") <= reading_seconds("palavra " * 40) <= 14.0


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


def test_cover_colour_tints_the_glow(qapp):
    from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
    from PyQt6.QtGui import QColor, QImage
    from desktop_app.notch import MusicInfo, NotchWindow

    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(QColor("#e11d48"))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")

    notch = NotchWindow()
    notch.set_music(MusicInfo("Into It", "Chase Atlantic", 1000, 200000, True, "http://art/1"), bytes(data))
    notch.snap()
    glow = notch._glow_colour()
    assert glow.hue() in range(330, 360) or glow.hue() < 10


def test_song_title_drops_the_artist():
    from desktop_app.notch import song_title

    assert song_title("Matuê - Máquina do Tempo") == "Máquina do Tempo"
    assert song_title("Sem separador") == "Sem separador"
