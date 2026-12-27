"""The FPS test as the user sees it: one sheet, one click, and the answer when he is back (DXS edition).

The measuring is in ``jarvis.utils.fps_test``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Callable, Optional

from PyQt6.QtCore import QObject, QTimer

from jarvis.debug import debug_log
from jarvis.utils import dxs_stores
from jarvis.utils.fps_test import fetch_tool, start_marker, start_tool, take_result
from jarvis.utils.voice_timings import LOGS

FAST = ("#7a5cff", "#4aa8ff")
STEPS = tuple((f"{i}. {text}", "", FAST[i > 2]) for i, text in enumerate((
    "Deixa o jogo aberto, parado numa cena", "Clica em Começar e aceita o pedido do Windows",
    "Volta pro jogo em até 40 segundos", "Não mexe até ouvir três bipes"), 1))
SHOW_AFTER_MS = 6000


class FpsCheck(QObject):
    def __init__(self, helper, quit_app: Callable[[], None] = lambda: None, folder: Optional[Path] = None):
        super().__init__(helper)
        self.helper, self.quit_app, self._folder = helper, quit_app, folder
        self._wait = QTimer(self)                      # for the moment to close Jarvis
        self._wait.setInterval(500)
        self._wait.timeout.connect(lambda: helper._safely(self._look_for_end))
        self._news = QTimer(self)                      # the result, once the island is there
        self._news.setSingleShot(True)
        self._news.setInterval(SHOW_AFTER_MS)
        self._news.timeout.connect(lambda: helper._safely(self.show_result))

    @property
    def folder(self) -> Path:
        return self._folder or dxs_stores.data_dir() / "teste-fps"

    def handles(self, action: str) -> Optional[Callable[[dict], None]]:
        return (lambda request: self.offer()) if action == "fps_test" else None

    def begin(self) -> None:
        self._news.start()

    def finish(self) -> None:
        self._wait.stop()
        self._news.stop()

    def offer(self) -> None:
        self.helper.tools._page("Quanto eu peso no seu jogo?", "Meço o FPS comigo aberto e fechado", icon="pc", tones=FAST, lines=STEPS,
                                note="Dura uns 3 minutos. Eu me fecho no meio e volto quando você sair do jogo. Quem mede é o PresentMon, da Intel.",
                                confirm="Começar", yes=lambda _fields: self.start(), close="Agora não")

    def start(self) -> None:
        folder = self.folder

        def work() -> str:
            folder.mkdir(parents=True, exist_ok=True)
            for name in ("fechar", "quadros.csv", "resultado.json"):
                (folder / name).unlink(missing_ok=True)
            try:
                tool = fetch_tool(folder)
            except Exception as exc:
                debug_log(f"PresentMon not fetched ({type(exc).__name__})", "desktop")
                return "Não consegui baixar o medidor. Vê se a internet tá boa e tenta de novo."
            if sys.platform != "win32" or not start_tool(tool, folder / "quadros.csv"):
                return "O Windows não liberou o medidor, então não dá pra medir."
            start_marker(os.getpid(), folder)
            return ""

        def done(problem: Optional[str]) -> None:
            if problem is None or problem:
                self.helper._say(problem or "Não deu certo agora. Tenta de novo.")
                return
            self._wait.start()
            self.helper._say("Volta pro jogo e fica parado. Um bipe é o começo, dois é quando eu fecho e três é o fim.")

        self.helper.close()
        self.helper._run(work, done)

    def _look_for_end(self) -> None:
        if (self.folder / "fechar").exists():
            self._wait.stop()
            self.quit_app()

    def show_result(self) -> None:
        found, notch = take_result(self.folder, LOGS / "fps.txt" if LOGS.is_dir() else None), self.helper.notch()
        if found and notch is not None:
            self.helper.log("Teste de FPS", f"{found[0]}. {found[1]}")
            notch.show_reply("Teste de FPS", f"{found[0]}. {found[1]}")
