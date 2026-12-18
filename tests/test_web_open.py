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
