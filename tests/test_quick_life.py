"""Everyday requests of the DXS edition: understood and done without the LLM."""

from __future__ import annotations

import os
from datetime import datetime, timedelta

import pytest

from jarvis.reply.quick_life import parse_life, run_life
from jarvis.utils.find_files import FileQuery, find_files
from jarvis.utils.scenes import theme_for
from jarvis.utils.windows_pc import PcBackend, PcControlError, spot_rect

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("text,expected", [
    ("Jarvis, modo jogo", ("scene", "jogo")),
    ("ativa o modo foco", ("scene", "foco")),
    ("vou dormir", ("scene", "dormir")),
    ("bora jogar", ("scene", "jogo")),
    ("sai do modo jogo", ("scene", "normal")),
    ("volta ao normal", ("scene", "normal")),
    ("tema neon", ("theme", "neon")),
    ("coloca a ilha no tema de natal", ("theme", "natal")),
    ("deixa a ilha de gelo", ("theme", "gelo")),
    ("modo zoeiro", ("personality", "zoeiro")),
    ("fica mais sério", ("personality", "serio")),
    ("Chrome na esquerda e Spotify na direita", ("windows", [("chrome", "left"), ("spotify", "right")])),
    ("coloca o discord na direita", ("windows", [("discord", "right")])),
    ("joga o Excel pro lado esquerdo", None),
    ("joga o Excel pra esquerda", ("windows", [("excel", "left")])),
    ("maximiza o chrome", ("windows", [("chrome", "full")])),
    ("minimiza tudo", ("windows", [("", "desktop")])),
    ("cadê aquela planilha que mexi ontem?", ("files", FileQuery("planilha", (), "ontem", False))),
    ("abre a planilha de cadastros", ("files", FileQuery("planilha", ("cadastros",), "", True))),
    ("acha o pdf do contrato", ("files", FileQuery("pdf", ("contrato",), "", False))),
    # someone else's requests
    ("abre o video do casimiro", None),
    ("procura video de colhedora no youtube", None),
    ("toca neon do john mayer", None),
    ("que horas são", None),
    ("o que é bom comer aqui em Ourinhos", None),
    ("como foi o jogo do Corinthians", None),
    ("explica a teoria da relatividade", None),
    ("abre o youtube", None),
])
def test_requests_are_told_apart(text, expected):
    assert parse_life(text) == expected


@pytest.mark.parametrize("text", ["o que é esse erro aqui?", "olha a minha tela", "que erro é esse", "me explica essa mensagem",
                                  "o que significa isso aqui", "como eu resolvo esse erro", "o que tá escrito na tela?"])
def test_asking_about_the_screen(text):
    assert parse_life(text) == ("look", text)


class Pc(PcBackend):
    def __init__(self, open_apps=()):
        self.did, self.open_apps = [], open_apps

    def place_window(self, app, spot):
        self.did.append((app, spot))
        return app in self.open_apps

    def open_uri(self, uri):
        self.did.append(("open", uri))
        return True

    def close_app(self, name):
        raise PcControlError("not there")


def run(request, pc=None, monkeypatch=None):
    told, saved = [], {}
    reply = run_life(request, None, pc or Pc(), lambda action, **data: told.append((action, data)), saved.update)
    return reply, told, saved


def test_a_scene_goes_on_when_one_program_is_missing(monkeypatch, tmp_path):
    from jarvis.utils import reminders

    monkeypatch.setattr(reminders, "reminders_path", lambda cfg=None: tmp_path / "r.json")
    reply, told, _ = run(("scene", "foco"))
    assert "foco" in reply.lower() and "Discord" not in reply and told == [("scene", {"name": "foco"})]
    assert len(reminders.ReminderStore(tmp_path / "r.json").pending()) == 1


def test_choices_are_kept():
    _, told, saved = run(("theme", "lava"))
    assert saved == {"dxs_island_theme": "lava"} and told == [("theme", {"name": "lava"})]
    assert run(("personality", "zoeiro"))[2] == {"dxs_personality": "zoeiro"}


def test_windows_say_what_is_not_open():
    plan = [("chrome", "left"), ("spotify", "right")]
    assert run(("windows", plan), Pc(("chrome", "spotify")))[0] == "Chrome na esquerda e Spotify na direita."
    assert "não está aberto" in run(("windows", plan), Pc(("chrome",)))[0]
    assert "Não achei" in run(("windows", plan))[0]


def test_halves_fill_the_screen_without_overlap():
    area = (0, 0, 1920, 1040)
    left, right = spot_rect("left", area), spot_rect("right", area)
    assert left[2] == right[0] and left[0] == 0 and right[2] == 1920


@pytest.fixture
def folder(tmp_path):
    now = datetime(2026, 3, 10, 15, 0)

    def add(name, hours_ago, where="Documents"):
        path = tmp_path / where / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
        stamp = (now - timedelta(hours=hours_ago)).timestamp()
        os.utime(path, (stamp, stamp))

    add("Cadastros.xlsx", 26)
    add("Compras.xlsx", 2)
    add("~$Compras.xlsx", 1)
    add("Contrato.pdf", 300)
    add("lixo.xlsx", 26, "Documents/node_modules")
    add("Rede.xlsm.lnk", 25, "Recent")
    return tmp_path, now


def test_files_by_kind_day_and_word(folder):
    base, now = folder
    find = lambda query: [f.name for f in find_files(query, [base / "Documents"], base / "Recent", now)]  # noqa: E731
    assert find(FileQuery("planilha", (), "ontem")) == ["Rede.xlsm", "Cadastros.xlsx"]
    assert find(FileQuery("planilha")) == ["Compras.xlsx", "Rede.xlsm", "Cadastros.xlsx"]
    assert find(FileQuery("pdf", ("contrato",))) == ["Contrato.pdf"]
    assert find(FileQuery("arquivo", ("nada",))) == []


def test_the_automatic_theme_dresses_up_for_christmas():
    assert theme_for("auto", datetime(2026, 12, 23)) == "natal"
    assert theme_for("auto", datetime(2027, 3, 1)) == "padrao"
    assert theme_for("lava", datetime(2026, 12, 23)) == "lava"


def test_a_command_reaches_the_island_through_the_conversation(monkeypatch, tmp_path, capsys):
    import json

    from jarvis import dxs
    from jarvis.reply.quick_commands import try_quick_command

    monkeypatch.setattr(dxs, "get_config_path", lambda: tmp_path / "config.json")
    assert "neon" in try_quick_command("Jarvis, tema neon", None, backend=Pc())
    line = next(text for text in capsys.readouterr().out.splitlines() if text.startswith(dxs.DXS_ISLAND_PREFIX))
    assert json.loads(line[len(dxs.DXS_ISLAND_PREFIX):]) == {"action": "theme", "name": "neon"}
    assert json.loads((tmp_path / "config.json").read_text())["dxs_island_theme"] == "neon"


def test_lines_for_the_island_never_reach_the_activity_log():
    from desktop_app.app import _should_emit_as_log
    from jarvis.dxs import DXS_ISLAND_PREFIX

    assert not _should_emit_as_log(DXS_ISLAND_PREFIX + "{}")
