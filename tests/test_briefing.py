"""'Bom dia, Jarvis': feeds, the spoken script, the daemon voice bridge and the overlay flow."""

import json
import random
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from jarvis.utils.briefing import build_briefing, estimate_seconds, fetch_news, parse_feed

RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
<channel><title>Tecmundo</title>
<item><title>Placa nova &amp; rápida</title><link>https://site.com/a</link>
  <description><![CDATA[<img src="https://img.com/a.jpg"/> Texto <b>da</b> matéria]]></description></item>
<item><title>Segunda</title><link>https://site.com/b</link>
  <media:content url="https://img.com/b.jpg" medium="image"/></item>
<item><title>Sem link</title></item>
<item><title>Link perigoso</title><link>javascript:alert(1)</link></item>
</channel></rss>"""

ATOM = """<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Blog</title>
<entry><title>Atom 1</title><link rel="alternate" href="https://blog.com/1"/>
<summary>Resumo</summary></entry></feed>"""


class TestFeeds:
    def test_rss_items_with_images_and_clean_titles(self):
        items = parse_feed(RSS, source="Tecmundo")
        assert [i["title"] for i in items] == ["Placa nova & rápida", "Segunda"]
        assert items[0]["image"] == "https://img.com/a.jpg"
        assert items[0]["summary"] == "Texto da matéria"
        assert items[1]["image"] == "https://img.com/b.jpg"

    def test_atom_entries(self):
        items = parse_feed(ATOM)
        assert items == [{"title": "Atom 1", "url": "https://blog.com/1", "image": "",
                          "summary": "Resumo", "source": "Blog"}]

    def test_broken_xml_gives_nothing(self):
        assert parse_feed("<rss><channel>") == []

    def test_fetch_alternates_sources_and_downloads_images(self):
        class Response:
            def __init__(self, body):
                self.body = body

            def raise_for_status(self):
                pass

            def iter_content(self, size):
                yield self.body

        bodies = {"https://a.com/feed": RSS.encode(), "https://g1.globo.com/rss": ATOM.encode()}

        def get(url, **kwargs):
            return Response(bodies.get(url, b"JPEGDATA"))

        news = fetch_news(["https://a.com/feed", "https://g1.globo.com/rss", "ftp://nope"], limit=3, get=get)
        assert [n["title"] for n in news] == ["Placa nova & rápida", "Atom 1", "Segunda"]
        assert news[1]["source"] == "g1"
        assert news[0]["image_bytes"] == b"JPEGDATA"

    def test_shopping_posts_are_left_out(self):
        feed = RSS.replace("Segunda", "iPhones em promoção na Amazon")

        class Response:
            def raise_for_status(self):
                pass

            def iter_content(self, size):
                yield feed.encode()

        news = fetch_news(["https://a.com/feed"], get=lambda url, **k: Response(), with_images=False)
        assert [n["title"] for n in news] == ["Placa nova & rápida"]

    def test_a_failing_feed_is_skipped(self):
        def get(url, **kwargs):
            raise ConnectionError("offline")

        assert fetch_news(["https://a.com/feed"], get=get) == []


class TestScript:
    NOW = datetime(2026, 12, 22, 7, 30)

    def data(self, **extra):
        base = {
            "weather": {"city": "Ourinhos", "temp": 25.4, "code": 1, "max": 31, "min": 19, "rain": 60},
            "reminders": [{"text": "Tomar água", "due": self.NOW + timedelta(hours=1)},
                          {"text": "Amanhã", "due": self.NOW + timedelta(days=1)}],
            "tasks": ["Revisar o relatório"],
            "news": [{"title": "Manchete um", "source": "g1", "url": "https://x"}],
            "pc": {"cpu": 12, "ram": 48, "gpu": {"temp": 41}},
        }
        base.update(extra)
        return base

    def test_full_day_in_order(self):
        segments = build_briefing(self.data(), "Davi", self.NOW, random.Random(1))
        assert [s.kind for s in segments] == ["greet", "weather", "agenda", "news", "pc", "music", "close"]
        assert segments[0].text.startswith("Bom dia, Davi! Hoje é terça-feira, 22 de dezembro.")
        assert "25 graus" in segments[1].text and "60% de chance de chuva" in segments[1].text
        assert "1 lembrete pra hoje: Tomar água às 08:30" in segments[2].text
        assert "a primeira é revisar o relatório" in segments[2].text
        assert "no g1: Manchete um." in segments[3].text
        assert "41 graus" in segments[4].text

    def test_empty_day_still_makes_sense(self):
        segments = build_briefing({}, "", self.NOW, random.Random(1))
        kinds = [s.kind for s in segments]
        assert kinds == ["greet", "agenda", "music", "close"]
        assert segments[1].card["free"] is True
        assert segments[0].text.startswith("Bom dia!")

    def test_playing_song_is_mentioned(self):
        segments = build_briefing(self.data(music={"title": "Into It", "artist": "Chase Atlantic", "playing": True}),
                                  "Davi", self.NOW)
        music = next(s for s in segments if s.kind == "music")
        assert music.text == "Está tocando: Into It, de Chase Atlantic."

    def test_estimate_grows_with_text(self):
        assert estimate_seconds("a" * 140) > estimate_seconds("oi")


class TestDaemonVoiceBridge:
    def test_speak_reports_the_outcome(self, monkeypatch, capsys):
        import jarvis.daemon as daemon

        class FakeTts:
            enabled = True

            def speak(self, text, terminal_callback=None):
                terminal_callback("completed")

        monkeypatch.setattr(daemon, "_global_tts_engine", FakeTts())
        assert daemon.handle_dxs_speak_stdin_line('__DXS_SPEAK__:{"id": "a1", "text": "Bom dia"}')
        lines = [l for l in capsys.readouterr().out.splitlines() if l.startswith(daemon.DXS_SPOKE_PREFIX)]
        assert len(lines) == 1
        out = lines[0]
        assert json.loads(out[len(daemon.DXS_SPOKE_PREFIX):]) == {"id": "a1", "outcome": "completed"}

    def test_no_voice_reports_unavailable(self, monkeypatch, capsys):
        import jarvis.daemon as daemon

        monkeypatch.setattr(daemon, "_global_tts_engine", None)
        assert daemon.handle_dxs_speak_stdin_line('__DXS_SPEAK__:{"id": "b2", "text": "Oi"}')
        assert '"outcome": "unavailable"' in capsys.readouterr().out
        assert daemon.handle_dxs_speak_stdin_line("__DXS_HUSH__")
        assert not daemon.handle_dxs_speak_stdin_line("__CHAT__:x")


class TestOverlayFlow:
    @pytest.fixture
    def overlay(self, qapp):
        from desktop_app.briefing_overlay import BriefingHooks, BriefingOverlay

        spoken = []
        hooks = BriefingHooks(speak=lambda sid, text: spoken.append((sid, text)) or True,
                              user_name=lambda: "Davi")
        widget = BriefingOverlay(hooks)
        widget.resize(1280, 720)
        widget.spoken = spoken
        yield widget
        widget.shutdown()
        widget.hide()

    def test_each_spoken_line_brings_the_next_card(self, overlay):
        overlay.build({"weather": {"city": "X", "temp": 20, "code": 0}})
        assert overlay.phase == "playing"
        assert len(overlay.cards) == 1 and overlay.cards[0].kind == "greet"
        first_id = overlay.spoken[-1][0]
        overlay.on_spoken("someone-else", "completed")
        assert overlay._advance_at == 0.0
        overlay.on_spoken(first_id, "completed")
        overlay._advance_at = 1.0  # due
        overlay._tick()
        assert [c.kind for c in overlay.cards] == ["greet", "weather"]

    def test_without_a_voice_it_runs_on_estimated_time(self, overlay):
        overlay.build({})
        sid = overlay.spoken[-1][0]
        overlay.on_spoken(sid, "unavailable")
        assert overlay._speech_id is None
        assert overlay._seg_deadline == pytest.approx(overlay._seg_started + overlay._seg_estimate)

    def test_the_end_lists_every_card_and_listens(self, overlay):
        overlay.build({})
        for _ in range(len(overlay.segments) + 1):
            overlay.skip()
        assert overlay.phase == "done"
        assert overlay._status() == "OUVINDO"
        assert {c.kind for c in overlay.cards} == {"greet", "agenda", "music"}

    def test_mute_stops_speaking(self, overlay):
        overlay.build({})
        before = len(overlay.spoken)
        overlay.toggle_mute()
        overlay.skip()
        assert len(overlay.spoken) == before

    def test_replies_show_over_the_cards_once_the_briefing_ends(self, overlay):
        overlay.show()
        overlay.build({})
        assert not overlay.show_reply("cedo demais")
        overlay._finish()
        assert overlay.show_reply("Tocando suas músicas curtidas.")
        assert overlay.caption == "Tocando suas músicas curtidas."
