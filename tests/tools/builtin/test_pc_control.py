"""DXS PC tools: behaviour against a fake PC backend (no real audio or apps)."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from jarvis.utils.windows_pc import PcBackend, PcControlError, VolumeResult, set_pc_backend

pytestmark = pytest.mark.unit


class FakePc(PcBackend):
    supported = True

    def __init__(self, *, playing=None, open_ok=True, volume_error=None):
        self.keys = []
        self.opened = []
        self.volume_calls = []
        self._playing = playing
        self._open_ok = open_ok
        self._volume_error = volume_error

    def media_key(self, action):
        self.keys.append(action)

    def set_volume(self, app, level, change, mute):
        self.volume_calls.append((app, level, change, mute))
        if self._volume_error:
            raise PcControlError(self._volume_error)
        return VolumeResult("master" if not app else f"{app}.exe", level or 50, bool(mute))

    def now_playing(self):
        return self._playing

    def open_uri(self, uri):
        self.opened.append(uri)
        return self._open_ok if not callable(self._open_ok) else self._open_ok(uri)


@pytest.fixture
def pc():
    fake = FakePc()
    set_pc_backend(fake)
    yield fake
    set_pc_backend(None)


def _ctx(tmp_path, **cfg):
    cfg.setdefault("db_path", str(tmp_path / "jarvis.db"))
    cfg.setdefault("whatsapp_contacts", {})
    printed = []
    ctx = SimpleNamespace(cfg=SimpleNamespace(**cfg), user_print=printed.append, language="pt")
    return ctx


# ── mediaControl ────────────────────────────────────────────────────────

def test_media_actions_press_the_matching_media_key(pc, tmp_path):
    from jarvis.tools.builtin.pc_control import MediaControlTool

    tool = MediaControlTool()
    for action in ("play_pause", "next", "previous"):
        assert tool.run({"action": action}, _ctx(tmp_path)).success
    assert pc.keys == ["play_pause", "next", "previous"]


def test_old_search_action_also_tries_to_play(pc, tmp_path):
    from jarvis.tools.builtin.pc_control import MediaControlTool

    result = MediaControlTool().run({"action": "search_spotify", "query": "Matuê 333"},
                                    _ctx(tmp_path, spotify_client_id=""))

    assert result.success and "Conectar Spotify" in result.reply_text
    assert pc.opened[0].startswith("spotify:search:")


def test_play_is_the_only_way_to_start_a_song(tmp_path):
    from jarvis.tools.builtin.pc_control import MediaControlTool

    actions = MediaControlTool().inputSchema["properties"]["action"]["enum"]
    assert "play" in actions and "search_spotify" not in actions


def test_now_playing_reports_the_spotify_track(tmp_path):
    from jarvis.tools.builtin.pc_control import MediaControlTool

    set_pc_backend(FakePc(playing="Artista - Música"))
    try:
        result = MediaControlTool().run({"action": "now_playing"}, _ctx(tmp_path))
    finally:
        set_pc_backend(None)
    assert "Artista - Música" in result.reply_text


def test_media_control_off_windows_explains_itself(tmp_path):
    from jarvis.tools.builtin.pc_control import MediaControlTool

    set_pc_backend(PcBackend())
    try:
        result = MediaControlTool().run({"action": "next"}, _ctx(tmp_path))
    finally:
        set_pc_backend(None)
    assert not result.success and "Windows" in result.reply_text


# ── setVolume ───────────────────────────────────────────────────────────

def test_volume_for_one_app(pc, tmp_path):
    from jarvis.tools.builtin.pc_control import VolumeTool

    result = VolumeTool().run({"app": "Chrome", "level": 40}, _ctx(tmp_path))

    assert result.success
    assert pc.volume_calls == [("Chrome", 40, None, None)]
    assert "40%" in result.reply_text


def test_volume_needs_some_instruction(pc, tmp_path):
    from jarvis.tools.builtin.pc_control import VolumeTool

    assert not VolumeTool().run({"app": "chrome"}, _ctx(tmp_path)).success
    assert pc.volume_calls == []


def test_volume_errors_are_reported(tmp_path):
    from jarvis.tools.builtin.pc_control import VolumeTool

    set_pc_backend(FakePc(volume_error="Não achei som"))
    try:
        result = VolumeTool().run({"app": "discord", "mute": True}, _ctx(tmp_path))
    finally:
        set_pc_backend(None)
    assert not result.success and "Não achei som" in result.reply_text


# ── sendWhatsApp ────────────────────────────────────────────────────────

def _query(uri):
    return parse_qs(urlsplit(uri).query)


def test_whatsapp_uses_saved_contact_number(pc, tmp_path):
    from jarvis.tools.builtin.pc_control import WhatsAppTool

    ctx = _ctx(tmp_path, whatsapp_contacts={"Mãe": "5511999990000"})
    result = WhatsAppTool().run({"contact": "mae", "message": "chego às 8h"}, ctx)

    assert result.success
    q = _query(pc.opened[0])
    assert q["phone"] == ["5511999990000"]
    assert q["text"] == ["chego às 8h"]


def test_whatsapp_unknown_contact_opens_without_number(pc, tmp_path):
    from jarvis.tools.builtin.pc_control import WhatsAppTool

    result = WhatsAppTool().run({"contact": "Fulano", "message": "oi"}, _ctx(tmp_path))

    assert result.success
    assert "phone" not in _query(pc.opened[0])
    assert "Fulano" in result.reply_text


def test_whatsapp_falls_back_to_web_when_app_missing(tmp_path):
    from jarvis.tools.builtin.pc_control import WhatsAppTool

    fake = FakePc(open_ok=lambda uri: uri.startswith("https://"))
    set_pc_backend(fake)
    try:
        result = WhatsAppTool().run({"contact": "11 98888-7777", "message": "oi"}, _ctx(tmp_path))
    finally:
        set_pc_backend(None)
    assert result.success
    assert fake.opened[-1].startswith("https://web.whatsapp.com/send")
    assert _query(fake.opened[-1])["phone"] == ["11988887777"]


# ── reminder ────────────────────────────────────────────────────────────

def test_reminder_create_list_and_cancel(pc, tmp_path):
    from jarvis.tools.builtin.pc_control import ReminderTool

    tool = ReminderTool()
    ctx = _ctx(tmp_path)
    assert tool.run({"action": "create", "text": "reunião", "minutes_from_now": 30}, ctx).success
    listed = tool.run({"action": "list"}, ctx)
    assert "reunião" in listed.reply_text
    assert tool.run({"action": "cancel", "text": "reuni"}, ctx).success
    assert "No pending" in tool.run({"action": "list"}, ctx).reply_text


def test_reminder_without_time_is_rejected(pc, tmp_path):
    from jarvis.tools.builtin.pc_control import ReminderTool

    assert not ReminderTool().run({"action": "create", "text": "x"}, _ctx(tmp_path)).success


def test_tools_are_registered():
    from jarvis.tools.registry import BUILTIN_TOOLS

    for name in ("mediaControl", "setVolume", "sendWhatsApp", "reminder"):
        assert name in BUILTIN_TOOLS
