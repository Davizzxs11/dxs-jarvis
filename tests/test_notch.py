"""DXS notch: helpers, reminder alerts and expansion (offscreen Qt)."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture
def qapp():
    from PyQt6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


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


def test_alert_expands_the_notch_and_media_buttons_hide(qapp, tmp_path):
    from desktop_app.notch import NotchWindow, ReminderWatcher, notch_size

    watcher = ReminderWatcher(path_provider=lambda: tmp_path / "r.json")
    notch = NotchWindow(reminder_watcher=watcher)
    notch._apply_progress(1.0)
    notch.show_alert("reunião")
    notch.grab()  # paints

    assert notch._alert_active()
    assert notch.size().width() == notch_size(1.0)[0]
    assert notch._button_rects == {}


def test_expanded_notch_offers_media_buttons(qapp, tmp_path):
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
        notch._apply_progress(1.0)
        notch.grab()
        assert set(notch._button_rects) == {"previous", "play_pause", "next"}
        notch._press_media("next")
    finally:
        set_pc_backend(None)
    assert fake.keys == ["next"]
