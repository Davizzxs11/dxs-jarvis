"""'Bom dia, Jarvis': feeds, the spoken script, the daemon voice bridge and the overlay flow."""

import json
import random
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from jarvis.utils.briefing import (
    build_briefing, collect_briefing_data, easter, estimate_seconds, fetch_money, fetch_news, next_special_day,
    parse_feed, parse_forecast, parse_games, resolve_place,
)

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
                          "summary": "Resumo", "published": "", "source": "Blog"}]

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


    def test_old_news_is_left_out_and_extra_headlines_come_without_photo(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        items = "".join(
            f"<item><title>Notícia {i}</title><link>https://s.com/{i}</link><pubDate>{when}</pubDate>"
            f"<imagem-destaque>https://i.com/{i}.jpg</imagem-destaque></item>"
            for i, when in enumerate(("Tue, 22 Dec 2026 09:00:00 -0300", "Mon, 01 Jun 2026 09:00:00 -0300",
                                      "Mon, 21 Dec 2026 20:00:00 +0000")))
        feed = f"<rss><channel><title>Site</title>{items}</channel></rss>".encode()

        class Response:
            def __init__(self, body):
                self.body = body

            def raise_for_status(self):
                pass

            def iter_content(self, size):
                yield self.body

        news = fetch_news(["https://s.com/feed"], limit=1, more=5, now=now,
                          get=lambda url, **k: Response(feed if "feed" in url else b"IMG"))
        assert [n["title"] for n in news] == ["Notícia 0", "Notícia 2"]
        assert news[0]["image_bytes"] == b"IMG" and "image_bytes" not in news[1]


class Json:
    """A response that only knows its JSON body."""

    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


class TestSources:
    def test_forecast_starts_now_and_names_the_days(self):
        body = {
            "current": {"temperature_2m": 25.4, "weather_code": 61, "is_day": 1, "apparent_temperature": 28},
            "hourly": {"time": [f"2026-12-22T{h:02d}:00" for h in range(24)],
                       "temperature_2m": list(range(24)), "precipitation_probability": [0] * 24},
            "daily": {"time": ["2026-12-22", "2026-12-23"], "weather_code": [61, 0], "temperature_2m_max": [31, 33],
                      "temperature_2m_min": [19, 20], "precipitation_probability_max": [70, None],
                      "sunset": ["2026-12-22T19:01", "2026-12-23T19:01"]},
        }
        forecast = parse_forecast(body, "Ourinhos", datetime(2026, 12, 22, 14, 40))
        assert forecast["hours"][0]["hour"] == 14 and len(forecast["hours"]) == 10
        assert [d["name"] for d in forecast["days"]] == ["hoje", "quarta"]
        assert forecast["scene"] == "rain" and forecast["days"][1]["rain"] == 0
        assert forecast["sunset"] == "19:01"

    def test_configured_city_prefers_brazil_and_the_state(self):
        results = [{"name": "Santa Cruz", "country_code": "BO", "latitude": 1, "longitude": 1},
                   {"name": "Santa Cruz", "country_code": "BR", "admin1": "Rio Grande do Norte", "latitude": 2, "longitude": 2},
                   {"name": "Santa Cruz", "country_code": "BR", "admin1": "São Paulo", "latitude": 3, "longitude": 3}]
        get = lambda url, **k: Json({"results": [dict(r) for r in results]})
        assert resolve_place(SimpleNamespace(dxs_city="Santa Cruz"), get)["latitude"] == 2
        assert resolve_place(SimpleNamespace(dxs_city="Santa Cruz, São Paulo"), get)["latitude"] == 3

    def test_unknown_city_without_location_gives_nothing(self):
        cfg = SimpleNamespace(dxs_city="Xyzópolis", location_enabled=False)
        assert resolve_place(cfg, lambda url, **k: Json({})) is None

    def test_money_compares_the_last_two_closings(self):
        rates = {"2026-12-18": {"BRL": 5.0}, "2026-12-21": {"BRL": 5.1}, "2026-12-17": {"BRL": 4.9}}
        money = fetch_money(lambda url, **k: Json({"rates": rates}), date(2026, 12, 22))
        assert money["dollar"]["value"] == 5.1 and money["dollar"]["change"] == 2.0
        assert money["dollar"]["history"] == [4.9, 5.0, 5.1]
        assert fetch_money(lambda url, **k: Json({"rates": {}})) is None

    @staticmethod
    def match(home, away, slug, when="2026-12-22T20:00Z", state="pre"):
        side = lambda name, where: {"homeAway": where, "score": "1", "team": {"displayName": name}}
        return {"date": when, "season": {"slug": slug}, "competitions": [
            {"competitors": [side(home, "home"), side(away, "away")], "status": {"type": {"state": state}}}]}

    def test_games_put_the_users_team_first_and_drop_the_rest(self):
        now = datetime(2026, 12, 22, 9, 0, tzinfo=timezone(timedelta(hours=-3)))
        body = {"events": [
            self.match("Lazio", "Inter", "2026-italian-supercoppa"),
            self.match("Time A", "Time B", "2026-some-small-league"),
            self.match("São Paulo", "Santos", "2026-friendly"),
            self.match("Bahia", "Vitória", "2026-brazilian-serie-a", when="2026-12-24T20:00Z"),
            {"date": "broken"},
        ]}
        games = parse_games(body, "sao paulo", now)
        assert [(g["home"], g["mine"]) for g in games] == [("São Paulo", True), ("Lazio", False)]
        assert games[1]["league"] == "Supercopa da Itália"

    def test_a_failing_source_does_not_stop_the_others(self, monkeypatch, tmp_path):
        from jarvis.utils import briefing, dxs_stores

        def boom(*a, **k):
            raise ConnectionError

        for name in ("fetch_weather", "fetch_money", "fetch_games"):
            monkeypatch.setattr(briefing, name, boom)
        monkeypatch.setattr(briefing, "fetch_news", lambda *a, **k: [{"title": "x"}])
        monkeypatch.setattr(dxs_stores, "pc_stats", lambda with_gpu=True: {"cpu": 1, "ram": 2})
        done = {}
        cfg = SimpleNamespace(db_path=str(tmp_path / "jarvis.db"), dxs_news_feeds=[], dxs_team="")
        data = collect_briefing_data(cfg, progress=lambda name, ok: done.update({name: ok}))
        assert data["news"] == [{"title": "x"}] and data["weather"] is None
        assert done["news"] and not done["money"] and len(done) == 7


class TestCalendar:
    def test_moving_dates(self):
        assert easter(2026) == date(2026, 4, 5) and easter(2027) == date(2027, 3, 28)
        assert next_special_day(date(2026, 12, 22)) == ("Natal", "o", 3)
        assert next_special_day(date(2026, 5, 9))[::2] == ("Dia das Mães", 1)
        assert next_special_day(date(2026, 12, 30))[0] == "Ano Novo"
        assert next_special_day(date(2026, 7, 1)) is None


class TestScript:
    NOW = datetime(2026, 12, 22, 7, 30)

    def data(self, **extra):
        days = [{"name": n, "max": m, "min": m - 10, "rain": r, "scene": "clear"}
                for n, m, r in (("hoje", 31, 70), ("quarta", 33, 10), ("quinta", 30, 80), ("sexta", 27, 10))]
        base = {
            "weather": {"city": "Ourinhos", "temp": 25.4, "feels": 29, "code": 1, "desc": "poucas nuvens", "max": 31,
                        "min": 19, "rain": 70, "hours": [{"hour": 7, "temp": 25, "rain": 0}, {"hour": 13, "temp": 30, "rain": 60}],
                        "days": days},
            "reminders": [{"text": "Tomar água", "due": self.NOW + timedelta(hours=1)},
                          {"text": "Amanhã", "due": self.NOW + timedelta(days=1)}],
            "tasks": ["Revisar o relatório"],
            "money": {"dollar": {"value": 5.678, "change": 0.42, "date": "2026-12-21", "history": [5, 6]},
                      "euro": {"value": 6.6, "change": 0, "date": "2026-12-21", "history": []}},
            "news": [{"title": f"Manchete {i}", "source": "g1", "url": "https://x"} for i in range(5)],
            "games": [{"home": "Santos", "away": "Bahia", "time": "20:00", "state": "pre", "league": "Brasileirão",
                       "mine": True, "home_score": "", "away_score": ""}],
            "pc": {"cpu": 12, "ram": 48, "gpu": {"temp": 41}, "top": [("chrome.exe", 1)]},
        }
        base.update(extra)
        return base

    def script(self, data, now=None, seed=1):
        return {s.kind: s for s in build_briefing(data, "Davi", now or self.NOW, random.Random(seed))}

    def test_full_day_in_order(self):
        segments = build_briefing(self.data(), "Davi", self.NOW, random.Random(1))
        assert [s.kind for s in segments] == ["greet", "weather", "week", "agenda", "money", "news", "news", "news",
                                              "headlines", "games", "pc", "music", "close"]
        by = self.script(self.data())
        assert by["greet"].text.startswith("Bom dia, Davi!") and "Faltam só 3 dias pro Natal" in by["greet"].text
        assert "25° agora, com poucas nuvens" in by["weather"].text and "13h" in by["weather"].text
        assert "quarta, com 33°" in by["week"].text and "quinta" in by["week"].text
        assert "tomar água às 08:30" in by["agenda"].text and "revisar o relatório" in by["agenda"].text
        assert "R$ 5,68, subiu 0,4%" in by["money"].text
        assert "seu time" in by["games"].text and "Santos e Bahia às 20:00, pelo Brasileirão" in by["games"].text
        assert "41°" in by["pc"].text
        assert len(by["headlines"].card["items"]) == 2

    def test_never_uses_dots_or_dashes_as_separators(self):
        news = [{"title": "Um \u2014 dois \u00b7 três", "source": "g1", "url": "https://x"}]
        for seed in range(12):
            text = " ".join(s.text for s in build_briefing(self.data(news=news), "Davi", self.NOW, random.Random(seed)))
            assert not set(text) & set("\u2014\u2013\u00b7\u2022")

    def test_empty_day_still_makes_sense(self):
        segments = build_briefing({}, "", self.NOW, random.Random(1))
        assert [s.kind for s in segments] == ["greet", "agenda", "music", "close"]
        assert segments[1].card["free"] is True
        assert segments[0].text.startswith("Bom dia!")

    def test_playing_song_is_mentioned(self):
        music = self.script(self.data(music={"title": "Into It", "artist": "Chase Atlantic", "playing": True}))["music"]
        assert music.text == "E já tem trilha sonora: Into It, de Chase Atlantic."

    def test_heavy_pc_names_the_culprit(self):
        text = self.script(self.data(pc={"cpu": 20, "ram": 93, "top": [("chrome.exe", 9)]}))["pc"].text
        assert "pesado" in text and "chrome" in text

    def test_cards_can_be_sent_to_the_page(self):
        for segment in build_briefing(self.data(), "Davi", self.NOW, random.Random(1)):
            json.dumps(segment.card)

    def test_estimate_grows_with_text(self):
        assert estimate_seconds("a" * 140) > estimate_seconds("oi")


class TestDaemonVoiceBridge:
    @staticmethod
    def reports(capsys):
        import jarvis.daemon as daemon

        return [json.loads(line[len(daemon.DXS_SPOKE_PREFIX):]) for line in capsys.readouterr().out.splitlines()
                if line.startswith(daemon.DXS_SPOKE_PREFIX)]

    def test_speak_reports_start_with_loudness_and_the_end(self, monkeypatch, capsys):
        import jarvis.daemon as daemon

        class FakeTts:
            enabled = True
            last_levels = [0.1, 1.0]

            def speak(self, text, duration_callback=None, terminal_callback=None):
                duration_callback(1.5)
                terminal_callback("completed")

        monkeypatch.setattr(daemon, "_global_tts_engine", FakeTts())
        assert daemon.handle_dxs_speak_stdin_line('__DXS_SPEAK__:{"id": "a1", "text": "Bom dia"}')
        assert self.reports(capsys) == [
            {"id": "a1", "outcome": "started", "seconds": 1.5, "levels": [0.1, 1.0]},
            {"id": "a1", "outcome": "completed"}]

    def test_prepare_and_voice_reach_the_engine(self, monkeypatch):
        import jarvis.daemon as daemon

        calls = []
        monkeypatch.setattr(daemon, "_global_tts_engine", SimpleNamespace(
            prepare=calls.append, set_voice=lambda path, pace: calls.append((path, pace))))
        assert daemon.handle_dxs_speak_stdin_line('__DXS_PREPARE__:{"text": "Oi"}')
        assert daemon.handle_dxs_speak_stdin_line('__DXS_VOICE__:{"model_path": null, "length_scale": 1.02}')
        assert daemon.handle_dxs_speak_stdin_line("__DXS_VOICE__:broken")
        assert calls == ["Oi", (None, 1.02)]

    def test_no_voice_reports_unavailable(self, monkeypatch, capsys):
        import jarvis.daemon as daemon

        monkeypatch.setattr(daemon, "_global_tts_engine", None)
        assert daemon.handle_dxs_speak_stdin_line('__DXS_SPEAK__:{"id": "b2", "text": "Oi"}')
        assert self.reports(capsys) == [{"id": "b2", "outcome": "unavailable"}]
        assert daemon.handle_dxs_speak_stdin_line("__DXS_HUSH__")
        assert not daemon.handle_dxs_speak_stdin_line("__CHAT__:x")


class TestPiperSentences:
    @pytest.fixture
    def voice(self):
        import numpy as np

        from jarvis.output.tts import PiperTTS

        engine = PiperTTS(sentence_silence=0.5)
        heard = []

        class Voice:
            config = SimpleNamespace(espeak_voice="pt-br", sample_rate=100)

            def synthesize(self, text, config):
                heard.append((text, config.length_scale))
                for _ in range(2):
                    yield SimpleNamespace(audio_int16_array=np.full(100, 1000, dtype=np.int16))

        engine._voice, engine._sample_rate, engine._initialized = Voice(), 100, True
        engine.heard = heard
        return engine

    @pytest.fixture(autouse=True)
    def piper_config(self, monkeypatch):
        import sys
        from types import ModuleType

        module = ModuleType("piper.config")
        module.SynthesisConfig = lambda **kwargs: SimpleNamespace(**kwargs)
        monkeypatch.setitem(sys.modules, "piper.config", module)

    def test_numbers_are_spelled_and_sentences_breathe(self, voice):
        audio = voice._synthesise("Você tem 2 tarefas.")
        assert voice.heard[0][0] == "Você tem duas tarefas."
        assert len(audio) == 100 + 50 + 100 and not audio[100:150].any()

    def test_prepared_line_is_not_rendered_twice(self, voice):
        voice.prepare("Oi.")
        deadline = datetime.now() + timedelta(seconds=5)
        while "Oi." not in voice._prepared and datetime.now() < deadline:
            pass
        assert "Oi." in voice._prepared
        voice.set_voice(None, 1.02)
        assert not voice._prepared and voice.length_scale == 1.02 and voice._voice is not None
        voice.set_voice("/tmp/other.onnx", 0.9)
        assert voice._voice is None and not voice._initialized

    def test_loudness_is_relative_to_the_loudest_moment(self, voice):
        import numpy as np

        quiet, loud = np.full(100, 100, dtype=np.int16), np.full(100, 1000, dtype=np.int16)
        levels = voice._measure_levels(np.concatenate([quiet, loud]))
        assert len(levels) == 50 and levels[0] == 0.1 and levels[-1] == 1.0


class TestOverlayFlow:
    @pytest.fixture
    def overlay(self, qapp):
        from PyQt6.QtCore import pyqtSignal
        from PyQt6.QtWidgets import QWidget

        from desktop_app.briefing_overlay import BriefingHooks, BriefingOverlay

        class Stage(QWidget):
            message = pyqtSignal(dict)
            crashed = pyqtSignal()

            def __init__(self):
                super().__init__()
                self.sent = []

            def send(self, name, payload=None):
                json.dumps(payload or {})
                self.sent.append((name, payload or {}))

            def names(self):
                return [name for name, _ in self.sent]

        spoken, calls = [], []
        hooks = BriefingHooks(speak=lambda sid, text: spoken.append((sid, text)) or True,
                              prepare=lambda text: calls.append(("prepare", text)),
                              hush=lambda: calls.append(("hush",)), listen=lambda: calls.append(("listen",)),
                              media=lambda action: calls.append(("media", action)),
                              submit=lambda text: calls.append(("submit", text)), user_name=lambda: "Davi")
        widget = BriefingOverlay(hooks, stage=Stage())
        widget.stage, widget.spoken, widget.calls = widget._stage, spoken, calls
        yield widget
        widget.shutdown()
        widget.hide()

    def begin(self, overlay, data=None):
        overlay.phase = "loading"
        overlay.build(data or {})
        overlay._opened_at = -100.0
        overlay._tick()

    def test_opening_waits_for_the_title_before_the_first_card(self, overlay):
        overlay.start()
        assert overlay.segments and overlay.phase == "loading"
        overlay._tick()
        assert "segment" not in overlay.stage.names()
        overlay._opened_at -= 10
        overlay._tick()
        assert overlay.phase == "playing"
        assert overlay.stage.names()[-2:] == ["start", "segment"]

    def test_each_spoken_line_brings_the_next_card(self, overlay):
        self.begin(overlay, {"weather": {"city": "X", "temp": 20, "code": 0}})
        first_id = overlay.spoken[-1][0]
        overlay.on_spoken("someone-else", "completed")
        assert overlay._advance_at == 0.0
        overlay.on_spoken(first_id, "started", 2.0, [0.5])
        assert overlay.stage.sent[-1] == ("voice", {"seconds": 2.0, "levels": [0.5], "delay": 0.15})
        overlay.on_spoken(first_id, "completed")
        overlay._advance_at = 1.0  # due
        overlay._tick()
        assert overlay.stage.sent[-1][1]["kind"] == "weather"

    def test_the_next_line_is_prepared_while_this_one_plays(self, overlay):
        self.begin(overlay)
        assert ("prepare", overlay.segments[0].text) in overlay.calls
        assert ("prepare", overlay.segments[1].text) in overlay.calls

    def test_without_a_voice_it_runs_on_estimated_time(self, overlay):
        self.begin(overlay)
        overlay.on_spoken(overlay.spoken[-1][0], "unavailable")
        assert overlay._speech_id is None
        assert overlay._deadline == pytest.approx(overlay._segment_at + overlay._estimate + 0.8, abs=0.1)

    def test_the_end_shows_everything_and_the_microphone_listens(self, overlay):
        self.begin(overlay)
        for _ in range(len(overlay.segments) + 1):
            overlay.skip()
        assert overlay.phase == "done" and overlay.stage.names()[-1] == "finish"
        overlay.stage.message.emit({"action": "mic"})
        overlay.stage.message.emit({"action": "play_liked"})
        assert ("listen",) in overlay.calls and ("submit", "toca minhas músicas curtidas") in overlay.calls

    def test_mute_stops_speaking(self, overlay):
        self.begin(overlay)
        before = len(overlay.spoken)
        overlay.toggle_mute()
        overlay.skip()
        assert len(overlay.spoken) == before

    def test_only_web_links_open(self, overlay, monkeypatch):
        from desktop_app import briefing_overlay

        opened = []
        monkeypatch.setattr(briefing_overlay.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
        overlay.stage.message.emit({"action": "open", "url": "file:///C:/Windows/system32/calc.exe"})
        overlay.stage.message.emit({"action": "open", "url": "https://g1.globo.com/x"})
        assert opened == ["https://g1.globo.com/x"]

    def test_replies_show_as_the_caption_once_the_briefing_ends(self, overlay):
        self.begin(overlay)
        assert not overlay.show_reply("cedo demais")
        overlay._finish()
        assert overlay.show_reply("Tocando suas músicas curtidas.")
        assert overlay.stage.sent[-1] == ("reply", {"text": "Tocando suas músicas curtidas."})

    def test_pictures_become_data_uris(self, qapp):
        from PyQt6.QtCore import QBuffer, QIODevice
        from PyQt6.QtGui import QImage

        from desktop_app.briefing_overlay import embed_images

        image, buffer = QImage(2000, 100, QImage.Format.Format_RGB32), QBuffer()
        image.fill(0)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        data = embed_images({"news": [{"image_bytes": bytes(buffer.data())}, {"image_bytes": b"not a picture"}, {}]})
        assert data["news"][0]["image"].startswith("data:image/jpeg;base64,")
        assert [n["image"] for n in data["news"][1:]] == ["", ""]
