"""The user's own routines (DXS edition): one phrase that sets off several requests.

"Quando eu falar cheguei, abre o Spotify, abre o Discord e toca minhas curtidas"
is split into steps, and each step must be a request the PC answers by itself.
They are kept in ``rotinas.json`` and never sent anywhere.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from . import dxs_stores

MOST_STEPS = 8
_TEACH = re.compile(r"^\s*(?:(?:ei|oi|ok)?\s*jarvis\s*,?\s*)?(?:sempre que|quando|toda vez que)\s+eu\s+(?:te\s+)?(?:falar|disser|digitar|escrever)\s+"
                    r"[\"“']?(?P<phrase>.+?)[\"”']?\s*(?:,|:|\bvoc[eê]\b|\bfaz\b)\s*(?:voc[eê]\s+|faz\s+)?(?P<steps>.+)$", re.IGNORECASE | re.DOTALL)
_CUT = re.compile(r"\s*(?:,|;|\be\s+depois\b|\bdepois\b|\be\s+(?=(?:abr|toc|fech|bot|coloc|colo|p[oõ]e|deix|mud|ativ|lig|aument|abaix|baix|paus|minimiz|maximiz|jog|tema|modo)))\s*",
                  re.IGNORECASE)


@dataclass
class Routine:
    phrase: str
    steps: List[str]


def parse_teaching(text: str) -> Optional[Tuple[str, List[str]]]:
    """``(phrase, steps)`` when the user is teaching a routine."""
    found = _TEACH.match(text or "")
    if not found:
        return None
    steps = [re.sub(r"^e\s+", "", step.strip(" .")) for step in _CUT.split(found.group("steps")) if step and step.strip(" .")]
    return found.group("phrase").strip(" ,.\"“”'"), steps[:MOST_STEPS]


class RoutineStore(dxs_stores._JsonList):
    def __init__(self, path: Optional[Path] = None):
        super().__init__(Path(path) if path else dxs_stores.data_dir() / "rotinas.json")

    def all(self) -> List[Routine]:
        with self._lock:
            return [Routine(str(r["phrase"]), [str(s) for s in r["steps"]]) for r in self._read_raw()
                    if isinstance(r, dict) and r.get("phrase") and isinstance(r.get("steps"), list)]

    def _save(self, items: List[Routine]) -> None:
        with self._lock:
            self._write_raw([asdict(r) for r in items])

    def teach(self, phrase: str, steps: List[str], same: Callable[[str], str]) -> None:
        self._save([r for r in self.all() if same(r.phrase) != same(phrase)] + [Routine(phrase, steps)])

    def forget(self, phrase: str, same: Callable[[str], str]) -> bool:
        kept = [r for r in self.all() if same(r.phrase) != same(phrase)]
        gone = len(kept) < len(self.all())
        if gone:
            self._save(kept)
        return gone

    def find(self, text: str, same: Callable[[str], str]) -> Optional[Routine]:
        said = same(text)
        return next((r for r in self.all() if said and same(r.phrase) == said), None)
