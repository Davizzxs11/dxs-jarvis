"""DXS panel stores: tasks, clipboard history, conversation, time parsing, PC helpers."""

import os
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from jarvis.utils.dxs_stores import (
    ClipboardHistory,
    ConversationLog,
    TaskStore,
    clean_temp,
    format_bytes,
    format_uptime,
    gpu_stats,
    parse_when_text,
    should_skip_clipboard,
    time_ago,
)


class TestTaskStore:
    def test_tasks_round_trip_and_ordering(self, tmp_path):
        store = TaskStore(tmp_path / "tarefas.json")
        first = store.add("  comprar   pão ")
        second = store.add("ligar pro João")
        assert store.add("   ") is None
        assert [t.text for t in store.pending()] == ["comprar pão", "ligar pro João"]

        assert store.toggle(first.id) is True
        everything = store.all()
        assert [t.text for t in everything] == ["ligar pro João", "comprar pão"]
        assert everything[-1].done

        assert store.clear_done() == 1
        assert [t.id for t in store.all()] == [second.id]

    def test_find_ignores_accents_and_case(self, tmp_path):
        store = TaskStore(tmp_path / "t.json")
        task = store.add("Ligar pro João")
        assert store.find("joao") == [task]
        assert store.remove(task.id) is True
        assert store.remove(task.id) is False

    def test_shared_file_between_two_stores(self, tmp_path):
        path = tmp_path / "t.json"
        TaskStore(path).add("da voz")
        assert [t.text for t in TaskStore(path).pending()] == ["da voz"]


class TestClipboardHistory:
    def test_newest_first_without_duplicates(self, tmp_path):
        history = ClipboardHistory(tmp_path / "c.json")
        history.add("a")
        history.add("b")
        history.add("a")
        assert [c.text for c in history.all()] == ["a", "b"]

    def test_pinned_items_survive_limit_and_clear(self, tmp_path):
        history = ClipboardHistory(tmp_path / "c.json", limit=3)
        keep = history.add("importante")
        history.toggle_pin(keep.id)
        for n in range(6):
            history.add(f"item {n}")
        texts = [c.text for c in history.all()]
        assert texts[0] == "importante"
        assert len(texts) == 4
        assert history.clear() == 3
        assert [c.text for c in history.all()] == ["importante"]

    def test_ignores_empty_and_huge_text(self, tmp_path):
        history = ClipboardHistory(tmp_path / "c.json")
        assert history.add("   ") is None
        assert history.add("x" * 50000) is None
        assert history.all() == []

    def test_password_manager_marker_skips_the_copy(self):
        assert should_skip_clipboard(['application/x-qt-windows-mime;value="ExcludeClipboardContentFromMonitorProcessing"'])
        assert should_skip_clipboard(["Clipboard Viewer Ignore"])
        assert not should_skip_clipboard(["text/plain", "text/html"])


class TestConversationLog:
    def test_keeps_the_latest_messages(self, tmp_path):
        log = ConversationLog(tmp_path / "conv.json", limit=3)
        for n in range(5):
            log.add("user" if n % 2 == 0 else "jarvis", f"m{n}")
        log.add("system", "ignored")
        log.add("user", "  ")
        assert [m["text"] for m in log.recent()] == ["m2", "m3", "m4"]
        log.clear()
        assert log.recent() == []


class TestParseWhenText:
    NOW = datetime(2026, 12, 19, 10, 30)

    @pytest.mark.parametrize("text, expected", [
        ("10 min", datetime(2026, 12, 19, 10, 40)),
        ("em 2 horas", datetime(2026, 12, 19, 12, 30)),
        ("daqui a 1h", datetime(2026, 12, 19, 11, 30)),
        ("15:30", datetime(2026, 12, 19, 15, 30)),
        ("9h", datetime(2026, 12, 20, 9, 0)),
        ("amanhã às 8h", datetime(2026, 12, 20, 8, 0)),
        ("hoje 18h30", datetime(2026, 12, 19, 18, 30)),
    ])
    def test_understands_common_phrasings(self, text, expected):
        assert parse_when_text(self.NOW, text) == expected

    @pytest.mark.parametrize("text", ["", "qualquer dia", "25:00"])
    def test_rejects_unclear_times(self, text):
        with pytest.raises(ValueError):
            parse_when_text(self.NOW, text)


class TestPcHelpers:
    def test_gpu_stats_parses_nvidia_smi(self):
        fake = lambda *a, **k: SimpleNamespace(returncode=0, stdout="NVIDIA GeForce RTX 3060, 37, 2048, 12288, 55\n")
        stats = gpu_stats(run=fake)
        assert stats["util"] == 37 and stats["vram_total"] == 12288 and stats["temp"] == 55

    def test_gpu_stats_none_without_nvidia(self):
        def missing(*a, **k):
            raise FileNotFoundError
        assert gpu_stats(run=missing) is None

    def test_formatting(self):
        assert format_bytes(1536) == "2 KB"
        assert format_bytes(3 * 1024 ** 3) == "3.0 GB"
        assert format_uptime(90061) == "1d 1h"
        assert format_uptime(3720) == "1h 02min"
        now = datetime(2026, 12, 19, 10, 0)
        assert time_ago("2026-12-19T09:58:00", now) == "há 2 min"
        assert time_ago("2026-12-18T09:58:00", now) == "ontem"

    def test_clean_temp_removes_only_old_files(self, tmp_path):
        old = tmp_path / "velho.tmp"
        new = tmp_path / "novo.tmp"
        old_dir = tmp_path / "pasta_velha"
        old_dir.mkdir()
        (old_dir / "x.bin").write_bytes(b"1234")
        old.write_bytes(b"abc")
        new.write_bytes(b"abcdef")
        past = time.time() - 3 * 86400
        for path in (old, old_dir / "x.bin", old_dir):
            os.utime(path, (past, past))
        result = clean_temp(24, dirs=[tmp_path])
        assert not old.exists() and not old_dir.exists() and new.exists()
        assert result["removed"] == 2 and result["freed"] == 7
