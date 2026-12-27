"""Which programs are games, and the ones the island leaves alone."""

from types import SimpleNamespace

import pytest

from jarvis import config
from jarvis.reply.quick_tools import parse_tool, run_tool
from jarvis.utils import windows_pc
from jarvis.utils.game_watch import game_name

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("program, name", [
    ("D:\\Jogos\\GTA5.exe", "gta5"), ("C:/x/chrome.exe", ""), ("C:/w/wallpaper64.exe", ""), ("pythonw.exe", ""), ("", ""),
])
def test_what_counts_as_a_game(program, name):
    assert game_name(program) == name


@pytest.mark.parametrize("said, stay", [
    ("Jarvis, some nesse jogo", False), ("se esconde nesse jogo", False), ("esconde a ilha nesse jogo", False), ("fica nesse jogo", True),
    ("fica por cima desse jogo", True), ("aparece nesse jogo", True),
])
def test_asking_it_to_stay_or_go(said, stay):
    assert parse_tool(said) == ("in_game", stay)


def test_leaving_a_game_is_not_about_the_island():
    assert parse_tool("sai desse jogo") is None


def test_the_choice_is_kept_for_that_game_only(monkeypatch, tmp_path):
    held, told = {"dxs_gone_in_games": ["cyberpunk2077"]}, []
    pc = SimpleNamespace(foreground_program=lambda: "D:/Jogos/GTA5.exe", foreground_is_fullscreen=lambda: True)
    monkeypatch.setattr(windows_pc, "get_pc_backend", lambda: pc)
    monkeypatch.setattr(config, "load_settings", lambda: SimpleNamespace(**held))

    def say(stay):
        return run_tool(("in_game", stay), lambda action, **data: told.append(action), held.update, lambda step: None, tmp_path)

    say(False)
    say(False)
    assert held["dxs_gone_in_games"] == ["cyberpunk2077", "gta5"] and told == ["choices", "choices"]
    say(True)
    assert held["dxs_gone_in_games"] == ["cyberpunk2077"] and held["dxs_over_games"]
    pc.foreground_is_fullscreen = lambda: False
    told.clear()
    assert "jogo" in say(False) and told == []
