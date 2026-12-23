"""What the user did with the PC, day by day, for trophies and the monthly look back.

Counts only: songs asked for, requests, tasks done, minutes played by game.
Kept in ``vida.json`` in the data folder and never sent anywhere.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from filelock import FileLock

from . import dxs_stores

KEEP_DAYS = 800


@dataclass(frozen=True)
class Trophy:
    key: str
    title: str
    text: str
    count: str       # what is counted, over all days; "dias" is days in a row
    goal: int


TROPHIES = (
    Trophy("primeira", "Primeira música", "Pediu a primeira música", "musicas", 1),
    Trophy("dj", "DJ da casa", "100 músicas pedidas", "musicas", 100),
    Trophy("dj2", "Dono da pista", "500 músicas pedidas", "musicas", 500),
    Trophy("papo", "Bom de papo", "100 pedidos feitos", "pedidos", 100),
    Trophy("papo2", "Parceiro de verdade", "1.000 pedidos feitos", "pedidos", 1000),
    Trophy("semana", "Todo santo dia", "7 dias seguidos juntos", "dias", 7),
    Trophy("mes", "Inseparáveis", "30 dias seguidos juntos", "dias", 30),
    Trophy("rotina", "Professor", "Ensinou a primeira rotina", "rotinas", 1),
    Trophy("anota", "Cabeça cheia", "25 anotações guardadas", "anotacoes", 25),
    Trophy("tarefa", "Feito é melhor", "50 tarefas concluídas", "tarefas", 50),
    Trophy("jogo", "Só mais uma", "10 horas de jogo", "jogo", 600),
    Trophy("jogo2", "Lenda", "100 horas de jogo", "jogo", 6000),
    Trophy("foco", "Cabeça no lugar", "10 vezes no modo foco", "focos", 10),
)

# What a trophy adds to Pingo's wardrobe.
CLOTHES_WON = {"cartola": "dj", "coroa": "semana", "capa": "papo", "chama": "jogo", "aureola": "mes"}

# Pingo grows with what is done together: points needed for each stage, and its name.
STAGES = ((0, "Gotinha"), (60, "Pingo"), (250, "Pingão"), (800, "Super Pingo"), (2500, "Pingo Lendário"))
_POINTS = {"pedidos": 1, "musicas": 1, "anotacoes": 1, "tarefas": 3, "rotinas": 5, "focos": 3}
_POINTS_A_DAY, _MINUTES_A_POINT = 10, 30


@dataclass(frozen=True)
class Growth:
    stage: int       # from 1
    name: str
    points: int
    goal: int        # points of the next stage, 0 at the last one


# Folders where launchers install games.
_GAME_FOLDERS = re.compile(r"\\(?:steamapps\\common|epic games|riot games|xboxgames|gog galaxy\\games|gog games|ubisoft game launcher\\games|ea games|"
                           r"origin games|battle\.net|rockstar games|roblox\\versions|\.minecraft)\\(?P<rest>.+)", re.IGNORECASE)
_LAUNCHERS = ("launcher", "epicgameslauncher", "crashhandler", "crashreport", "unitycrash", "easyanticheat", "steamwebhelper", "riotclient")


def game_of(path: str) -> Optional[str]:
    """The name of the game a program belongs to, None for anything else."""
    found = _GAME_FOLDERS.search((path or "").replace("/", "\\"))
    if not found:
        return None
    parts = found.group("rest").split("\\")
    if any(word in parts[-1].lower() for word in _LAUNCHERS):
        return None
    where = found.group(0).lower()
    if "roblox" in where:
        return "Roblox"
    if ".minecraft" in where:
        return "Minecraft"
    return parts[0] if len(parts) > 1 else Path(parts[0]).stem


def spoken_minutes(minutes: int) -> str:
    hours, rest = divmod(int(minutes), 60)
    if not hours:
        return f"{rest} minuto{'s' if rest != 1 else ''}"
    return f"{hours} hora{'s' if hours != 1 else ''}" + (f" e {rest}" if rest else "")


class LifeLog:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else dxs_stores.data_dir() / "vida.json"
        self._lock = FileLock(str(self.path) + ".lock", timeout=5)

    def _read(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data = data if isinstance(data, dict) else {}
        return {"days": data.get("days") or {}, "trophies": data.get("trophies") or {}}

    def _write(self, data: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
        os.replace(tmp, self.path)

    def add(self, what: str, amount: int = 1, name: str = "", today: Optional[date] = None) -> List[Trophy]:
        """Count something and return the trophies it earned. ``name`` splits it (an artist, a game)."""
        today = today or date.today()
        with self._lock:
            data = self._read()
            day = data["days"].setdefault(today.isoformat(), {})
            day[what] = int(day.get(what) or 0) + amount
            if name:
                names = day.setdefault(f"{what}_por", {})
                names[name] = int(names.get(name) or 0) + amount
            for old in sorted(data["days"])[:-KEEP_DAYS]:
                del data["days"][old]
            totals = self._totals(data["days"], today)
            won = [t for t in TROPHIES if t.key not in data["trophies"] and totals.get(t.count, 0) >= t.goal]
            for trophy in won:
                data["trophies"][trophy.key] = today.isoformat()
            self._write(data)
        return won

    @staticmethod
    def _totals(days: Dict[str, dict], today: date) -> Counter:
        totals: Counter = Counter()
        for day in days.values():
            totals.update({key: value for key, value in day.items() if isinstance(value, int)})
        streak = 0
        while (today - timedelta(days=streak)).isoformat() in days:
            streak += 1
        totals["dias"] = streak
        return totals

    def trophies(self, today: Optional[date] = None) -> List[Tuple[Trophy, str, float]]:
        """Every trophy with the day it was won ("" if not yet) and how far along it is, 0 to 1."""
        data = self._read()
        totals = self._totals(data["days"], today or date.today())
        return [(t, data["trophies"].get(t.key, ""), 1.0 if t.key in data["trophies"] else min(1.0, totals.get(t.count, 0) / t.goal)) for t in TROPHIES]

    def growth(self) -> Growth:
        """How grown Pingo is."""
        days = self._read()["days"]
        totals = self._totals(days, date.today())
        points = sum(totals.get(what, 0) * worth for what, worth in _POINTS.items()) + len(days) * _POINTS_A_DAY + totals.get("jogo", 0) // _MINUTES_A_POINT
        stage = sum(points >= needed for needed, _ in STAGES)
        return Growth(stage, STAGES[stage - 1][1], points, STAGES[stage][0] if stage < len(STAGES) else 0)

    def between(self, first: date, last: date) -> Dict[str, Any]:
        """The sums of a period: plain counts, plus a Counter under every "..._por"."""
        out: Dict[str, Any] = {"days": 0}
        for stamp, day in self._read()["days"].items():
            if not first.isoformat() <= stamp <= last.isoformat():
                continue
            out["days"] += 1
            for key, value in day.items():
                if isinstance(value, dict):
                    out.setdefault(key, Counter()).update(value)
                else:
                    out[key] = out.get(key, 0) + value
        return out
