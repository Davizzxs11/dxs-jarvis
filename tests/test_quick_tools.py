"""Routines, sums, notes, trophies and playtime: understood and kept on this PC."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from jarvis.reply import quick_tools
from jarvis.reply.quick_commands import try_quick_command
from jarvis.reply.quick_tools import parse_tool, run_tool, stays_here
from jarvis.utils import dxs_stores
from jarvis.utils.life_log import TROPHIES, LifeLog, game_of, spoken_minutes
from jarvis.utils.routines import RoutineStore, parse_teaching
from jarvis.utils.sums import answer_sum
from jarvis.utils.wifi import wifi_password
from jarvis.utils.windows_pc import PcBackend

pytestmark = pytest.mark.unit
RATES = lambda: {"dollar": {"value": 5.0}, "euro": {"value": 6.0}}  # noqa: E731


@pytest.mark.parametrize("text,answer", [
    ("quanto é 15% de 380", "15% de 380 é 57."),
    ("Jarvis, quanto é 1.250,50 mais 20", "Dá 1.270,5."),
    ("12 vezes 7", "Dá 84."),
    ("300 com 10% de desconto", "300 com 10% de desconto fica 270."),
    ("quanto é 5/0", "Não dá pra dividir por zero."),
    ("30 celsius em fahrenheit", "30 celsius dá 86 fahrenheit."),
    ("50 dólares em reais", "50 dólares dá 250 reais, na última cotação de referência."),
    ("quanto tá o dólar", "1 dólar dá 5 reais, na última cotação de referência."),
    ("23/12", None), ("23/12/2026", None), ("100", None), ("quanto é a passagem pra SP", None),
    ("quanto é 9 elevado a 999999", None),
])
def test_sums(text, answer):
    assert answer_sum(text, RATES) == answer


@pytest.mark.parametrize("text,what", [
    ("quando eu falar cheguei, abre o Spotify e toca minhas curtidas", "teach"),
    ("minhas rotinas", "routines"), ("esquece a rotina cheguei", "forget"),
    ("anota aí: comprar cabo HDMI", "note"), ("anota essa ideia de vídeo: testar o plugin", "note"),
    ("minhas anotações", "notes"), ("o que eu anotei sobre o lyric video?", "notes"), ("minhas ideias", "notes"),
    ("qual a senha do Wi-Fi?", "wifi"), ("qual meu ip", "ip"), ("por que o pc tá lento?", "slow"), ("o que tá puxando tanto", "slow"),
    ("faz uma faxina", "broom"), ("pega cor", "colour"), ("copia o texto da tela", "ocr"),
    ("quanto joguei essa semana?", "played"), ("minha retrospectiva", "recap"), ("minhas conquistas", "trophies"),
    ("me dá 5 ideias de vídeo", "ideas"), ("faz título, descrição e tags pro vídeo sobre ETS2", "titles"), ("esconde o bichinho", "pet"),
    # someone else's
    ("me lembra de anotar o recado", None), ("toca anotações de um coração", None), ("qual a capital da França", None),
    ("quando eu nasci?", None), ("quando eu falar com o João me avisa", None), ("que horas são", None), ("abre o youtube", None),
])
def test_requests_are_told_apart(text, what):
    request = parse_tool(text)
    assert (request[0] if request else None) == what


def test_the_users_own_spelling_is_kept():
    assert parse_tool("anota aí: Ligar pro José às 15h")[1] == ("Ligar pro José às 15h", "nota")
    assert parse_tool("me dá ideias de vídeo sobre Edição no Blender")[1] == "Edição no Blender"


class Pc(PcBackend):
    def __init__(self):
        self.did = []

    def open_uri(self, uri):
        self.did.append(uri)
        return True

    def open_url(self, url, browser=None):
        return self.open_uri(url)


def say(text, pc=None):
    return try_quick_command(text, SimpleNamespace(), backend=pc or Pc(), client_factory=lambda: SimpleNamespace(is_connected=lambda: False))


def test_a_taught_routine_runs_every_step():
    pc = Pc()
    assert "Aprendi" in say("Quando eu falar cheguei, abre o Spotify, abre o Discord")
    assert say("Jarvis, cheguei!", pc) == "Prontinho, tudo feito."
    assert pc.did == ["spotify:", "discord://"]
    assert "Esqueci" in say("esquece a rotina cheguei")
    assert parse_tool("cheguei") is None


def test_a_routine_only_takes_what_the_pc_does_by_itself():
    assert "Não entendi o passo" in say("quando eu falar oi chefe, me conta uma história")
    assert "Não entendi o passo" in say("quando eu falar abre tudo, abre uma O.S. pro 100")
    assert RoutineStore().all() == []


def test_a_routine_never_starts_itself():
    RoutineStore().teach("cheguei", ["cheguei"], quick_tools.strip_addressing)
    assert say("cheguei") == "Fiz, menos “cheguei”."


def test_notes_are_found_again():
    told = []
    run = lambda text: run_tool(parse_tool(text), lambda action, **data: told.append((action, data)), dict, lambda step: "")  # noqa: E731
    assert run("anota aí: fonte do lyric video é a Saira") == "Anotado."
    assert run("anota essa ideia: gravar no caminhão") == "Ideia guardada."
    assert "Achei 1" in run("o que eu anotei sobre lyric video?")
    store = dxs_stores.NoteStore()
    assert [n.id for n in store.find("saira")] == told[0][1]["ids"]
    assert [n.kind for n in store.all("ideia")] == ["ideia"]
    assert "Não achei" in run("o que eu anotei sobre foguete")


def test_private_things_stay_out_of_the_conversation():
    memory = SimpleNamespace(messages=[], add_message=lambda role, text: memory.messages.append(text))
    from jarvis.reply import engine

    for text in ("anota aí: segredo do cofre", "qual a senha do wifi"):
        engine.run_reply_engine(None, SimpleNamespace(), None, text, memory, quiet=True)
    assert memory.messages == [] and stays_here("minhas anotações") and not stays_here("12 vezes 7")


def test_the_wifi_password_is_read_from_windows_in_both_languages():
    def netsh(*args):
        if args == ("show", "interfaces"):
            return "    Nome                   : Wi-Fi\n    Perfil                 : Casa 5G \n"
        assert "name=Casa 5G" in args
        return "    Conteúdo da Chave      : abc 123\n"

    assert wifi_password(netsh) == ("Casa 5G", "abc 123")
    assert wifi_password(lambda *a: "Profile : X\nKey Content : y" if a[1] != "x" else "") == ("X", "y")
    assert wifi_password(lambda *a: "") == ("", "")


# ── the life log ────────────────────────────────────────────────────────
DAY = date(2026, 3, 9)


def test_trophies_are_won_once(tmp_path):
    log = LifeLog(tmp_path / "vida.json")
    first = next(t for t in TROPHIES if t.count == "musicas")
    assert [t.key for t in log.add("musicas", name="Matuê", today=DAY)] == [first.key]
    assert log.add("musicas", today=DAY) == []
    won = {t.key for t, day, _ in log.trophies(DAY) if day}
    assert won == {first.key}


def test_days_in_a_row_break(tmp_path):
    log = LifeLog(tmp_path / "vida.json")
    keys = []
    for offset in (0, 1, 3, 4, 5, 6, 7, 8, 9):
        keys += [t.key for t in log.add("pedidos", today=DAY + timedelta(days=offset))]
    assert "semana" in keys and LifeLog(tmp_path / "vida.json").trophies(DAY + timedelta(days=1))[0]


def test_a_period_is_summed(tmp_path):
    log = LifeLog(tmp_path / "vida.json")
    for offset, game in ((0, "A"), (1, "B"), (1, "B"), (40, "A")):
        log.add("jogo", 30, game, today=DAY + timedelta(days=offset))
    data = log.between(DAY, DAY + timedelta(days=6))
    assert data["jogo"] == 90 and data["jogo_por"].most_common(1) == [("B", 60)] and data["days"] == 2


@pytest.mark.parametrize("path,game", [
    (r"D:\SteamLibrary\steamapps\common\Euro Truck Simulator 2\bin\win_x64\eurotrucks2.exe", "Euro Truck Simulator 2"),
    (r"C:\Program Files\Epic Games\GTAV\GTA5.exe", "GTAV"),
    (r"C:\Program Files\Epic Games\Launcher\EpicGamesLauncher.exe", None),
    (r"C:\Program Files\Google\Chrome\Application\chrome.exe", None),
])
def test_games_are_known_by_where_they_live(path, game):
    assert game_of(path) == game


def test_minutes_are_spoken():
    assert [spoken_minutes(m) for m in (1, 45, 60, 135)] == ["1 minuto", "45 minutos", "1 hora", "2 horas e 15"]


def test_teaching_cuts_before_verbs_only():
    assert parse_teaching("quando eu falar festa, toca funk e sertanejo e abre o youtube")[1] == ["toca funk e sertanejo", "abre o youtube"]
