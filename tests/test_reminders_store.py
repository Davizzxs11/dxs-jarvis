"""Reminder store and due-time parsing."""

from __future__ import annotations

from datetime import datetime

import pytest

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 18, 14, 0, 30)


def test_minutes_from_now():
    from jarvis.utils.reminders import parse_due

    assert parse_due(NOW, minutes_from_now=15) == datetime(2026, 12, 18, 14, 15)


@pytest.mark.parametrize("text,expected", [
    ("15:30", datetime(2026, 12, 18, 15, 30)),
    ("15h", datetime(2026, 12, 18, 15, 0)),
    ("15h30", datetime(2026, 12, 18, 15, 30)),
    ("9", datetime(2026, 12, 19, 9, 0)),          # passed today -> tomorrow
    ("2026-12-25T08:00", datetime(2026, 12, 25, 8, 0)),
])
def test_clock_times(text, expected):
    from jarvis.utils.reminders import parse_due

    assert parse_due(NOW, at=text) == expected


@pytest.mark.parametrize("kwargs", [{}, {"at": "amanhã"}, {"at": "25:00"}, {"minutes_from_now": 0}])
def test_invalid_times_raise(kwargs):
    from jarvis.utils.reminders import parse_due

    with pytest.raises(ValueError):
        parse_due(NOW, **kwargs)


def test_due_reminders_fire_once(tmp_path):
    from jarvis.utils.reminders import ReminderStore

    store = ReminderStore(tmp_path / "reminders.json")
    store.add("beber água", datetime(2026, 12, 18, 14, 0))
    store.add("mais tarde", datetime(2026, 12, 18, 18, 0))

    fired = store.take_due(NOW)
    assert [r.text for r in fired] == ["beber água"]
    assert store.take_due(NOW) == []
    assert [r.text for r in store.pending()] == ["mais tarde"]


def test_corrupt_file_is_treated_as_empty(tmp_path):
    from jarvis.utils.reminders import ReminderStore

    path = tmp_path / "reminders.json"
    path.write_text("{not json", encoding="utf-8")

    assert ReminderStore(path).pending() == []


def test_spotify_title_parsing():
    from jarvis.utils.windows_pc import spotify_track_from_titles

    assert spotify_track_from_titles(["Spotify Premium"]) is None
    assert spotify_track_from_titles(["", "Spotify", "Artista - Música"]) == "Artista - Música"


def test_app_names_resolve_to_executables():
    from jarvis.utils.windows_pc import resolve_app_stem

    assert resolve_app_stem("Google Chrome") == "chrome"
    assert resolve_app_stem("OBS") == "obs64"
    assert resolve_app_stem("Brave.exe") == "brave"
