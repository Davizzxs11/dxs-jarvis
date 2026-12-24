"""How long each step of the hearing takes, for finding out what is slow.

One short file in the ``logs`` folder of the DXS edition, started over with the
app. It holds times only, never what was said.
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Optional

LOGS = Path(__file__).resolve().parents[3] / "logs"
MOST_LINES = 1500


class VoiceTimings:
    def __init__(self, folder: Optional[Path] = None):
        self._path = (folder or LOGS) / "voz-tempos.log"
        self._lines = 0

    def _write(self, line: str) -> None:
        if self._lines >= MOST_LINES or not self._path.parent.is_dir():
            return
        try:
            with open(self._path, "a" if self._lines else "w", encoding="utf-8") as out:
                out.write(f"{datetime.now():%H:%M:%S} {line}\n")
            self._lines += 1
        except OSError:
            self._lines = MOST_LINES  # no place to write: stop trying

    def heard(self, device: Optional[str], model: str, said: float, read: float, words: bool) -> None:
        self._write(f"frase de {said:.1f}s lida em {read:.2f}s ({model}, {device}){'' if words else ', sem palavras'}")

    def sent(self, since: float) -> None:
        self._write(f"pedido enviado {max(0.0, time.time() - since):.2f}s depois do fim da frase")

    def note(self, what: str) -> None:
        self._write(what)
