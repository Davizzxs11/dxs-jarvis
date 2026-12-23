"""What Jarvis says on his own initiative (DXS edition).

``Watch.check`` is called about once a minute with fresh numbers and returns
the few things worth saying: the PC running hot or out of memory, rain when it
is time to leave work. Each kind has its own pause, so nothing is repeated
until it would be news again. ``Watch.new_downloads`` is cheap and called more
often.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HOT_GPU, FULL_RAM, FULL_DISK, RAIN = 83, 93, 96, 50
STEADY = 3                       # checks in a row before a number counts
LEAVE_WARNING = timedelta(minutes=60)
_UNFINISHED = (".crdownload", ".tmp", ".part", ".partial", ".opdownload", ".ini")


@dataclass(frozen=True)
class Notice:
    kind: str                    # hot, memory, disk, rain, download
    title: str
    text: str
    path: str = ""


def parse_leave_time(text: str) -> Optional[Tuple[int, int]]:
    """"17:15", "17h15" or "17h"."""
    found = re.fullmatch(r"\s*(\d{1,2})\s*(?:[:hH]\s*(\d{2})?)?\s*", text or "")
    if not found or int(found.group(1)) > 23 or int(found.group(2) or 0) > 59:
        return None
    return int(found.group(1)), int(found.group(2) or 0)


class Watch:
    def __init__(self, downloads: Optional[Path] = None, leave_time: str = ""):
        self.downloads = Path(downloads) if downloads else None
        self.leave_time = leave_time
        self._said: Dict[str, datetime] = {}
        self._above: Dict[str, int] = {}
        self._files: Optional[Dict[str, tuple]] = None   # name -> (size, already told)

    def check(self, now: datetime, stats: Dict[str, Any], weather: Optional[Dict[str, Any]]) -> List[Notice]:
        gpu = stats.get("gpu") or {}
        found = [
            self._steady("hot", float(gpu.get("temp") or 0) >= HOT_GPU, now, timedelta(hours=1),
                         lambda: Notice("hot", "Tá esquentando", f"A placa de vídeo está em {round(gpu['temp'])}°. Vale ver se o ar está passando.")),
            self._steady("memory", float(stats.get("ram") or 0) >= FULL_RAM, now, timedelta(hours=2), lambda: self._memory(stats)),
            self._steady("disk", float(stats.get("disk") or 0) >= FULL_DISK, now, timedelta(hours=24),
                         lambda: Notice("disk", "Disco quase cheio", f"Já foi {round(stats['disk'])}% do espaço. Em Meu PC dá pra limpar os temporários.")),
            self._rain(now, weather),
        ]
        return [notice for notice in found if notice is not None]

    def _steady(self, kind: str, high: bool, now: datetime, pause: timedelta, make) -> Optional[Notice]:
        self._above[kind] = self._above.get(kind, 0) + 1 if high else 0
        if self._above[kind] < STEADY or (kind in self._said and now - self._said[kind] < pause):
            return None
        self._said[kind] = now
        return make()

    @staticmethod
    def _memory(stats: Dict[str, Any]) -> Notice:
        top = stats.get("top") or []
        who = f" Quem mais usa é o {Path(str(top[0][0])).stem.title()}." if top else ""
        return Notice("memory", "Memória no limite", f"Está em {round(stats['ram'])}%.{who}")

    def _rain(self, now: datetime, weather: Optional[Dict[str, Any]]) -> Optional[Notice]:
        leave = parse_leave_time(self.leave_time)
        if leave is None or not weather or now.weekday() > 4:
            return None
        moment = now.replace(hour=leave[0], minute=leave[1], second=0, microsecond=0)
        told = self._said.get("rain")
        if not moment - LEAVE_WARNING <= now < moment or (told and told.date() == now.date()):
            return None
        hours = {int(h["hour"]): float(h.get("rain") or 0) for h in weather.get("hours") or []}
        chance = max(hours.get(leave[0], 0), hours.get((leave[0] + 1) % 24, 0) if leave[1] >= 30 else 0)
        if chance < RAIN:
            return None
        self._said["rain"] = now
        return Notice("rain", "Leva o guarda-chuva", f"{round(chance)}% de chance de chuva às {leave[0]}:{leave[1]:02d}, na hora de você sair.")

    def new_downloads(self) -> List[Notice]:
        """Files that arrived since the last call. One counts once its size stays the same between two checks."""
        if self.downloads is None:
            return []
        seen: Dict[str, tuple] = {}
        ready: List[Notice] = []
        try:
            for file in self.downloads.iterdir():
                if file.name.lower().endswith(_UNFINISHED) or file.name.startswith((".", "~$")) or not file.is_file():
                    continue
                size = file.stat().st_size
                before = self._files.get(file.name) if self._files is not None else (size, True)
                told = bool(before and before[1])
                if not told and before and size and before[0] == size:
                    ready.append(Notice("download", "Download pronto", file.name, str(file)))
                    told = True
                seen[file.name] = (size, told)
        except OSError:
            return []
        self._files = seen
        if len(ready) > 1:
            return [Notice("download", f"{len(ready)} downloads prontos", ", ".join(n.text for n in ready[:3]), str(self.downloads))]
        return ready
