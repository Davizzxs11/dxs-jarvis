"""Opening YouTube channels, videos and sites (DXS quick commands + tool)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from jarvis.utils.windows_pc import PcBackend

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("text,expected", [
    ("abra o canal cap joga no yotube do meu chrome", ("youtube_channel", "cap joga", "chrome")),
    ("Jarvis, abre o canal do Cap Joga no YouTube", ("youtube_channel", "cap joga", None)),
    ("entra no canal do casimiro", ("youtube_channel", "casimiro", None)),
    ("toca o clipe de é sal no youtube", ("youtube_video", "e sal", None)),
    ("toca matue maquina do tempo no youtube", ("youtube_video", "matue maquina do tempo", None)),
    ("pesquisa receita de bolo no youtube", ("youtube_search", "receita de bolo", None)),
    ("pesquisa preço da rtx 5060 no google", ("web_search", "preco da rtx 5060", None)),
    ("abre o youtube", ("site", "youtube", None)),
    ("abre o instagram no edge", ("site", "instagram", "edge")),
    ("abre github.com", ("site", "github.com", None)),
    ("abre o relatório da empresa", None),
    ("toca matue maquina do tempo", None),
])
def test_parse_web(text, expected):
    from jarvis.reply.quick_commands import parse_web

    assert parse_web(text) == expected


def test_channel_opens_the_channel_page_found_on_youtube():
    from jarvis.utils.web_open import open_target

    opened = []
    ok, msg = open_target("youtube_channel", "cap joga", "chrome",
                          lambda url, browser: opened.append((url, browser)) or True,
                          find_channel=lambda q: "https://www.youtube.com/@CapJoga")
    assert ok and opened == [("https://www.youtube.com/@CapJoga", "chrome")]
    assert "@CapJoga" in msg and "Chrome" in msg


def test_channel_falls_back_to_channel_search():
    from jarvis.utils.web_open import open_target

    opened = []
    ok, msg = open_target("youtube_channel", "cap joga", None,
                          lambda url, browser: opened.append(url) or True,
                          find_channel=lambda q: None)
    assert ok and "search_query=cap+joga" in opened[0] and "sp=" in opened[0]


def test_unknown_site_becomes_a_google_search():
    from jarvis.utils.web_open import open_target

    opened = []
    open_target("site", "loja do joão", None, lambda url, b: opened.append(url) or True)
    assert opened[0].startswith("https://www.google.com/search?q=")


def test_youtube_html_parsing():
    from jarvis.utils.youtube import channel_url_from_html, video_url_from_html

    html = ('{"channelRenderer":{"channelId":"UC1","title":{},"navigationEndpoint":'
            '{"browseEndpoint":{"canonicalBaseUrl":"/@CapJoga"}}}'
            '{"videoRenderer":{"videoId":"dQw4w9WgXcQ","x":1}}')
    assert channel_url_from_html(html) == "https://www.youtube.com/@CapJoga"
    assert video_url_from_html(html) == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert channel_url_from_html("nada") is None


def test_quick_command_opens_in_chrome(monkeypatch):
    from jarvis.reply.quick_commands import try_quick_command
    from jarvis.utils import youtube

    class Fake(PcBackend):
        def __init__(self):
            self.urls = []

        def open_url(self, url, browser=None):
            self.urls.append((url, browser))
            return True

    monkeypatch.setattr(youtube, "find_channel", lambda q, http=None: "https://www.youtube.com/@CapJoga")
    import jarvis.utils.web_open as web_open
    monkeypatch.setattr(web_open.youtube, "find_channel", lambda q, http=None: "https://www.youtube.com/@CapJoga")
    pc = Fake()
    reply = try_quick_command("abra o canal cap joga no yotube do meu chrome", SimpleNamespace(),
                              backend=pc, client_factory=lambda: None)
    assert pc.urls and pc.urls[0][1] == "chrome"
    assert "Chrome" in reply


def test_open_web_tool_registered():
    from jarvis.tools.registry import BUILTIN_TOOLS

    assert "openWeb" in BUILTIN_TOOLS


def test_apps_open_as_apps_unless_a_browser_is_named():
    from jarvis.utils.web_open import open_target

    opened = []
    ok, msg = open_target("site", "discord", None, lambda url, b: opened.append(url) or True)
    assert opened == ["discord://"] and "Discord" in msg
    opened.clear()
    open_target("site", "discord", "chrome", lambda url, b: opened.append(url) or True)
    assert opened == ["https://discord.com/app"]


@pytest.mark.parametrize("text,expected", [
    ("feche a aba do youtube", ("tab", "youtube", None)),
    ("fecha a aba do youtube no chrome", ("tab", "youtube", "chrome")),
    ("fecha essa aba", ("tab", "", None)),
    ("fecha o youtube", ("tab", "youtube", None)),
    ("fecha o instagram", ("tab", "instagram", None)),
    ("fecha o discord", ("app", "discord", None)),
    ("fecha o chrome", ("app", "chrome", None)),
    ("fecha a conta do bar", None),
])
def test_parse_close(text, expected):
    from jarvis.reply.quick_commands import parse_close

    assert parse_close(text) == expected


def test_cycle_finds_the_tab_and_closes_it():
    from jarvis.utils.windows_pc import cycle_and_close

    tabs = ["Gmail - Google Chrome", "Receita de bolo - YouTube - Google Chrome", "GitHub - Google Chrome"]
    state = {"i": 0, "closed": None}

    def title():
        return tabs[state["i"]]

    def next_tab():
        state["i"] = (state["i"] + 1) % len(tabs)

    def close():
        state["closed"] = tabs[state["i"]]

    assert cycle_and_close(title, next_tab, close, "youtube") == tabs[1]
    assert state["closed"] == tabs[1]


def test_cycle_stops_after_one_full_round():
    from jarvis.utils.windows_pc import cycle_and_close

    tabs = ["A - Google Chrome", "B - Google Chrome"]
    state = {"i": 0, "steps": 0}

    def next_tab():
        state["i"] = (state["i"] + 1) % 2
        state["steps"] += 1

    closed = []
    assert cycle_and_close(lambda: tabs[state["i"]], next_tab, lambda: closed.append(1), "youtube") is None
    assert closed == [] and state["steps"] == 2


def test_close_quick_command_reports_the_tab():
    from jarvis.reply.quick_commands import try_quick_command

    class Fake(PcBackend):
        def close_tab(self, query, browser=None):
            return "Receita de bolo - YouTube - Google Chrome"

    reply = try_quick_command("feche a aba do youtube", SimpleNamespace(), backend=Fake(),
                              client_factory=lambda: None)
    assert reply.startswith("Fechei a aba") and "Receita de bolo - YouTube" in reply


def test_browser_titles_are_recognised():
    from jarvis.utils.windows_pc import browser_of_title

    assert browser_of_title("Vídeo - YouTube - Google Chrome") == "chrome"
    assert browser_of_title("Página - Microsoft\u200b Edge") == "edge"
    assert browser_of_title("Spotify Premium") is None


def test_listen_now_opens_a_longer_follow_up_window(monkeypatch):
    from jarvis import daemon

    scheduled = []

    class Manager:
        hot_window_seconds = 3.0

        def schedule_hot_window_activation(self, debug):
            scheduled.append(self.hot_window_seconds)

    class Voice:
        _should_stop = False
        state_manager = Manager()
        cfg = SimpleNamespace(voice_debug=False)

        def is_alive(self):
            return True

    monkeypatch.setattr(daemon, "_global_voice_listener", Voice())
    monkeypatch.setattr(daemon, "_global_stop_requested", False)
    assert daemon.handle_dxs_listen_stdin_line(daemon.DXS_LISTEN_IPC_PREFIX)
    assert scheduled == [daemon.DXS_LISTEN_SECONDS]
    assert not daemon.handle_dxs_listen_stdin_line("__OTHER__")


def test_voice_replies_are_announced_for_the_island(capsys):
    from jarvis.dxs import DXS_SAY_PREFIX, announce_reply

    announce_reply("toca matue", "Tocando.")
    line = capsys.readouterr().out.strip()
    assert line.startswith(DXS_SAY_PREFIX) and "Tocando." in line
