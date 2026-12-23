"""The small tools of the island: what weighs on the PC, tidying up, notes, Wi-Fi, colours, text from the
screen, video ideas, trophies and the look back.

``IslandTools`` works over the sheet of an ``IslandHelper``. Reading and
measuring happen off the GUI thread, and whatever closes a program or moves a
file waits for a click on a sheet that says what will happen.
"""

from __future__ import annotations

import os
import tempfile
from datetime import date
from pathlib import Path
from typing import Any, Callable, List, Optional

from PyQt6.QtCore import QObject, Qt, QTimer
from PyQt6.QtGui import QGuiApplication, QPixmap
from PyQt6.QtWidgets import QHBoxLayout, QScrollArea, QWidget

from jarvis.debug import debug_log
from jarvis.dxs import save_choice
from jarvis.utils import dxs_stores
from jarvis.utils.dxs_stores import NoteStore, format_bytes, time_ago
from jarvis.utils.find_files import user_folders
from jarvis.utils.island_ai import create_for_video
from jarvis.utils.life_log import TROPHIES, LifeLog, game_of
from jarvis.utils.ocr import read_text
from jarvis.utils.pc_doctor import Mess, Weight, heaviest, look_for_mess
from jarvis.utils.wifi import wifi_password
from desktop_app import island_art as art
from desktop_app import island_pet as pet
from desktop_app.dxs_opening import DxsOpening
from desktop_app.dxs_sounds import sounds
from desktop_app.island_effects import GoalStage
from desktop_app.island_effects import trophy as trophy_badge
from desktop_app.island_shows import LookBack, TrophyShelf, period_of, slides_for
from desktop_app.island_themes import CONFETTI
from desktop_app.notch import Tip, elide
from desktop_app.order_sheet import WIDTH
from desktop_app.pet_wardrobe import Wardrobe, evolution
from desktop_app.screen_picker import ScreenPicker
from desktop_app.screen_shows import ENTRANCES, Countdown, ScreenShow

FAST = ("#ff7b5c", "#d92d2d")
CLEAN = ("#2dd4a0", "#0f9b8e")
NOTE = ("#ffb224", "#ff7a3d")
NET = ("#4aa8ff", "#3565f0")
STAGE = ("#ff5c8a", "#d93a9b")
GOLD = ("#ffd166", "#ffb224")
SHOWN = 5                    # lines of a list


class IslandTools(QObject):
    """One per ``IslandHelper``; ``helper`` lends the island, the sheet and the workers."""

    def __init__(self, helper, data_dir: Optional[Path] = None):
        super().__init__(helper)
        self.helper = helper
        self._base = data_dir
        self._picker: Optional[ScreenPicker] = None
        self.opening: Optional[DxsOpening] = None
        self._announced: Optional[set] = None      # trophies already told
        self._log_stamp = 0.0
        self._stage = 0                            # how grown Pingo was at the last look
        self.shows_on = True                       # what takes the whole screen, from the config
        self._show_now: Optional[ScreenShow] = None
        self._tour: List[tuple] = []
        self._tour_timer = QTimer(self)
        self._tour_timer.setSingleShot(True)
        self._tour_timer.timeout.connect(lambda: self.helper._safely(self._next_of_tour))

    # ── plumbing ─────────────────────────────────────────────────────
    @property
    def base(self) -> Path:
        return Path(self._base) if self._base else dxs_stores.data_dir()

    def handles(self, action: str) -> Optional[Callable[[dict], None]]:
        return {"slow": lambda r: self.slow(), "broom": lambda r: self.broom(), "colour": lambda r: self.pick("colour"), "ocr": lambda r: self.pick("area"),
                "wifi": lambda r: self.wifi(), "trophies": lambda r: self.trophies(), "recap": lambda r: self.recap(str(r.get("when") or "")),
                "notes": lambda r: self.notes([str(i) for i in r.get("ids") or []]), "create": lambda r: self.create(str(r.get("what")), str(r.get("about") or "")),
                "lines": self.lines, "opening": lambda r: self.play_opening(), "wardrobe": lambda r: self.wardrobe(), "tour": lambda r: self.tour()}.get(action)

    def _busy(self, title: str, text: str, work: Callable[[], Any], then: Callable[[Any], None]) -> None:
        """Show that it is working, run ``work`` aside and go on only if the sheet is still wanted."""
        h = self.helper
        sheet = h._open()
        if sheet is None:
            return
        sheet.show_busy(title, text)
        h.notch().open_sheet(sheet)
        turn = h._turn
        h._run(work, lambda result: then(result) if turn == h._turn else None)

    def _page(self, title: str, text: str, *, yes: Optional[Callable[[dict], None]] = None, other: Optional[Callable[[], None]] = None,
              pick: Optional[Callable[[int], None]] = None, **page) -> None:
        """A page of the sheet: ``yes`` answers its main button, ``other`` the second, ``pick`` a line."""
        h = self.helper
        sheet = h._open()
        if sheet is None:
            return
        h._on_confirm, h._on_second, h._on_pick = yes, other, pick
        sheet.show_page(title, text, clickable=pick is not None, **page)
        h.notch().open_sheet(sheet)

    def _show(self, title: str, text: str, icon: str, tones: tuple, inside: QWidget, height: int = 0, second: str = "",
              on_second: Callable[[], None] = None) -> None:
        """A page with a widget of its own in it."""
        h = self.helper
        sheet = h._open()
        if sheet is None:
            return
        h._on_confirm, h._on_second, h._on_pick = None, on_second, None
        column = sheet._start(title, text, icon, tones)
        if height:
            area = QScrollArea()
            area.setWidgetResizable(False)
            area.setFrameShape(QScrollArea.Shape.NoFrame)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            area.setWidget(inside)
            area.setFixedHeight(height)
            inside = area
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(inside)
        column.addLayout(row)
        sheet._add_buttons(column, second=second, close="Fechar")
        sheet._finish()
        h.notch().open_sheet(sheet)

    def _copy(self, text: str) -> None:
        self.helper._copy(text)

    # ── why is it slow ───────────────────────────────────────────────
    def slow(self) -> None:
        self._busy("Olhando o PC", "Medindo por um segundo", heaviest, self._weights)

    def _weights(self, found: Optional[List[Weight]]) -> None:
        if not found:
            self._page("Não consegui medir", "O Windows não deixou ver os programas", icon="pc", tones=FAST, close="Fechar")
            return
        top = found[0]
        title = f"É o {elide(top.name, 24)}" if top.cpu >= 25 or top.memory > 6 * 1024 ** 3 else "Nada exagerado agora"
        lines = [(elide(w.name, 30), f"{w.cpu:.0f}% e {format_bytes(w.memory)}".replace(".", ","),
                  "#ff7b5c" if w.cpu >= 25 else "#ffb224" if w.cpu >= 8 else "#4be38f") for w in found]
        self._page(title, "Processador e memória de cada programa", icon="pc", tones=FAST, lines=lines, second="Medir de novo", other=self.slow,
                   close="Fechar", note="Clica num programa pra fechar.", pick=lambda row: self._ask_close(found[row]))

    def _ask_close(self, weight: Weight) -> None:
        name = elide(weight.name, 24)
        if not weight.closable:
            self._page(f"{name} fica", "É do Windows ou do próprio Jarvis", icon="pc", tones=FAST, second="Voltar", other=self.slow, close="Fechar")
            return
        self._page(f"Fechar o {name}?", "Salva antes o que estiver aberto nele", icon="pc", tones=FAST, confirm="Fechar o programa",
                   yes=lambda _fields: self._close(weight), second="Voltar", other=self.slow, close="Deixa aberto")

    def _close(self, weight: Weight) -> None:
        self.helper.close()
        try:
            closed = self.helper.pc.close_app(weight.program)
        except Exception as exc:
            debug_log(f"program not closed ({type(exc).__name__})", "desktop")
            closed = 0
        self.helper._say(f"Pedi pro {weight.name} fechar." if closed else f"O {weight.name} não tem janela aberta pra eu fechar.")

    # ── tidying up ───────────────────────────────────────────────────
    def broom(self) -> None:
        downloads = Path.home() / "Downloads"
        self._busy("Fazendo a faxina", "Só olhando, não apago nada sozinho", lambda: look_for_mess(user_folders(), downloads), self._mess)

    def _mess(self, mess: Optional[Mess]) -> None:
        if mess is None or not (mess.copies or mess.biggest):
            self._page("Tá tudo arrumado", "Não achei nada repetido nem grande demais", icon="broom", tones=CLEAN, close="Fechar")
            return
        lines = [(elide(Path(path).name, 38), format_bytes(size).replace(".", ","), CLEAN[0]) for path, size in mess.biggest]
        many = len(mess.copies)
        facts = [("Repetidos em Downloads", f"{many} ({format_bytes(mess.copies_size)})".replace(".", ",") if many else "Nenhum")]
        if mess.forgotten:
            facts.append(("Parado há 6 meses", format_bytes(mess.forgotten).replace(".", ",")))
        self._page("Achei isso aqui", "Os maiores arquivos, clica pra ver na pasta", icon="broom", tones=CLEAN, facts=facts, lines=lines, close="Fechar",
                   confirm=f"Repetidos pra Lixeira ({many})" if many else "", yes=lambda _fields: self._recycle(mess),
                   note="Só as cópias que estão em Downloads. Uma de cada sempre fica." if many else "",
                   pick=lambda row: self.helper.show_in_folder(Path(mess.biggest[row][0])))

    def _recycle(self, mess: Mess) -> None:
        def done(count: Optional[int]) -> None:
            self.helper.close()
            count = count or 0
            self.helper._say(f"{count} arquivo{'s' if count != 1 else ''} na Lixeira. Se se arrepender, é só restaurar." if count
                             else "O Windows não deixou mover. Não mexi em nada.")

        self._busy("Levando pra Lixeira", f"{len(mess.copies)} repetidos", lambda: self.helper.pc.recycle(mess.copies), done)

    # ── colour and text of the screen ────────────────────────────────
    def pick(self, mode: str) -> None:
        if self._picker is not None:
            return
        try:
            self._picker = ScreenPicker(mode)
        except Exception as exc:
            debug_log(f"screen picker failed ({type(exc).__name__})", "desktop")
            self.helper._say("Não consegui abrir a tela pra escolher.")
            return
        self._picker.destroyed.connect(self._picker_gone)
        self._picker.colour_picked.connect(self._colour)
        self._picker.area_picked.connect(self.read)
        self._picker.show()
        self._picker.raise_()
        self._picker.activateWindow()

    def _picker_gone(self) -> None:
        self._picker = None

    def _colour(self, code: str) -> None:
        self.helper._last_copy = code
        QGuiApplication.clipboard().setText(code)
        self.helper.notch().show_tip(Tip("colour", code, "Copiei o código, é só colar.", "check", (code, code), (("ok", "Valeu"),), None, 7.0))

    def read(self, piece: QPixmap) -> None:
        """The text of a marked piece, by the reader of Windows."""
        if piece.height() < 700:  # small letters are read better larger
            piece = piece.scaled(piece.width() * 2, piece.height() * 2, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        handle, path = tempfile.mkstemp(suffix=".png", prefix="dxs_texto_")
        os.close(handle)
        piece.save(path, "PNG")

        def work() -> Optional[str]:
            try:
                return read_text(path)
            finally:
                Path(path).unlink(missing_ok=True)

        self._busy("Lendo o texto", "Aqui mesmo no seu PC", work, self._read)

    def _read(self, text: Optional[str]) -> None:
        h = self.helper
        if not text:
            self._page("Não achei texto aí" if text == "" else "O Windows não conseguiu ler", "Tenta marcar um pedaço mais perto das letras", icon="copy", tones=NOTE,
                       confirm="Marcar de novo", yes=lambda _fields: (h.close(), self.pick("area")), close="Fechar")
            return
        self._text("Texto da tela", "Confere antes de usar, ele pode errar uma letra", text, "copy", NOTE)

    def _text(self, title: str, subtitle: str, text: str, icon: str, tones: tuple) -> None:
        h = self.helper
        sheet = h._open()
        if sheet is None:
            return
        h._on_confirm, h._on_second, h._on_pick = lambda _fields: self._copy(text), None, None
        sheet.show_text(title, subtitle, text, icon, tones)
        h.notch().open_sheet(sheet)

    # ── Wi-Fi ────────────────────────────────────────────────────────
    def wifi(self) -> None:
        self._busy("Vendo a rede", "Só um instante", wifi_password, self._wifi)

    def _wifi(self, found: Optional[tuple]) -> None:
        name, password = found or ("", "")
        if not name:
            self._page("Sem Wi-Fi agora", "Esse PC está no cabo ou desconectado", icon="external", tones=NET, close="Fechar")
        elif not password:
            self._page(name, "Essa rede não tem senha guardada aqui, como as de empresa", icon="external", tones=NET, close="Fechar")
        else:
            self._page(name, "Só aparece aqui, não vai pra conversa nem pra IA", icon="external", tones=NET, facts=[("Senha", password)], confirm="Copiar",
                       yes=lambda _fields: self._copy(password), close="Fechar")

    # ── notes and lists ──────────────────────────────────────────────
    def notes(self, ids: List[str]) -> None:
        store = NoteStore(self.base / "anotacoes.json")
        found = [note for note in store.all() if note.id in ids]
        if not found:
            self.helper.close()
            return
        lines = [(elide(" ".join(n.text.split()), 44), time_ago(n.created), NOTE[0] if n.kind == "nota" else "#ff5c8a") for n in found]
        self._page("Suas anotações", "Clica numa pra ver inteira", icon="list", tones=NOTE, lines=lines, close="Fechar",
                   pick=lambda row: self._note(store, found[row].id, ids))

    def _note(self, store: NoteStore, note_id: str, ids: List[str]) -> None:
        note = next((n for n in store.all() if n.id == note_id), None)
        if note is None:
            return

        def forget() -> None:
            store.remove(note_id)
            self.notes([i for i in ids if i != note_id])

        self._page("Ideia" if note.kind == "ideia" else "Anotação", time_ago(note.created), icon="list", tones=NOTE, note=note.text[:700], confirm="Copiar",
                   yes=lambda _fields: self._copy(note.text), second="Apagar", other=forget, close="Fechar")

    def lines(self, request: dict) -> None:
        items = [(str(a), str(b)) for a, b in request.get("items") or []][:SHOWN]
        self._page(str(request.get("title") or ""), str(request.get("text") or ""), icon="list", tones=STAGE, close="Fechar",
                   facts=[(f"“{elide(a, 40)}”", elide(b, 62)) for a, b in items])

    # ── for the channel ──────────────────────────────────────────────
    def create(self, what: str, about: str) -> None:
        h = self.helper
        title = "Ideias de vídeo" if what == "ideas" else "Título, descrição e tags"

        def show(text: Optional[str]) -> None:
            if not text:
                self._page("Não consegui agora", "Tenta de novo daqui a pouco", icon="spark", tones=STAGE, close="Fechar")
                return
            sheet = h._open()
            h._on_confirm, h._on_pick = lambda _fields: self._copy(text), None
            h._on_second = lambda: self._keep(text)
            sheet.show_text(title, elide(about or "Pro seu canal", 50), text, "spark", STAGE, second="Guardar")
            h.notch().open_sheet(sheet)

        self._busy("Pensando", "Só um instante", lambda: create_for_video(h.settings(), what, about), show)

    def _keep(self, text: str) -> None:
        NoteStore(self.base / "anotacoes.json").add(text, "ideia")
        self.helper.close()
        self.helper._say("Guardei nas suas ideias. É só falar “minhas ideias”.")

    # ── trophies, look back, opening ─────────────────────────────────
    def trophies(self) -> None:
        found = LifeLog(self.base / "vida.json").trophies()
        won = sum(bool(day) for _, day, _ in found)
        self._show("Suas conquistas", f"{won} de {len(found)}", "spark", GOLD, TrophyShelf(found, WIDTH - 58), height=300)

    def recap(self, when: str) -> None:
        first, last, title = period_of(when, date.today())
        data = LifeLog(self.base / "vida.json").between(first, last)
        if not data["days"]:
            self._page("Ainda não tem o que mostrar", "Comecei a contar hoje. Volta daqui a uns dias", icon="spark", tones=STAGE, close="Fechar")
            return
        show = LookBack(slides_for(data, title), self.helper.notch().accent, WIDTH - 40)
        self._show(title, "Clica pra passar", "spark", STAGE, show, second="Ver de novo", on_second=show.restart)

    def announce_trophies(self) -> None:
        """Say the trophies won since the last look. The ones from before the start are not news."""
        path = self.base / "vida.json"
        try:
            stamp = path.stat().st_mtime
        except OSError:
            stamp = 0.0
        if self._announced is not None and stamp == self._log_stamp:
            return
        self._log_stamp = stamp
        won = {trophy.key for trophy, day, _ in LifeLog(path).trophies() if day}
        news = won - self._announced if self._announced is not None else set()
        self._announced = won
        notch = self.helper.notch()
        for trophy in TROPHIES:
            if trophy.key in news and notch is not None and not self.helper.quiet:
                self._cheer_trophy(f"trophy-{trophy.key}", f"Conquista: {trophy.title}", trophy.text)
        growth, before = LifeLog(path).growth(), self._stage
        self._stage = growth.stage
        if notch is not None:
            notch.pet_stage = growth.stage
            if before and growth.stage > before and notch.pet_on:
                self._cheer_growth(growth.stage, growth.name)

    def _cheer_trophy(self, kind: str, title: str, text: str) -> None:
        notch = self.helper.notch()
        notch.cheer()
        notch.show_tip(Tip(kind, title, text, "check", GOLD, (("all", "Ver todas"), ("ok", "Boa!")), lambda key: self.trophies() if key == "all" else None,
                           badge=trophy_badge, sound="conquista"))

    def _cheer_growth(self, stage: int, name: str) -> None:
        notch = self.helper.notch()
        notch.cheer()
        colours = art.companions(notch.accent)
        notch.show_tip(Tip("growth", "O Pingo evoluiu!", f"Agora ele é {name}.", "heart", STAGE, (("see", "Ver ele"), ("ok", "Que fofo")),
                           lambda key: self.wardrobe() if key == "see" else None, party=CONFETTI["carnaval"], badge=evolution(stage, colours), sound="evoluiu"))

    def wardrobe(self) -> None:
        log, notch = LifeLog(self.base / "vida.json"), self.helper.notch()
        won = {trophy.key for trophy, day, _ in log.trophies() if day}
        page = Wardrobe(log.growth(), notch.pet_wear, won, notch.accent, WIDTH - 58)
        page.chosen.connect(self._dress)
        self._show("Guarda-roupa do Pingo", "Clica pra vestir", "heart", STAGE, page, height=310)

    def _dress(self, outfit: str) -> None:
        save_choice({"dxs_pet_wear": outfit})
        self.helper.notch().pet_wear = outfit
        self.helper.notch().cheer()

    # ── the whole screen ─────────────────────────────────────────────
    def _play_show(self, show: ScreenShow) -> None:
        self._show_now = show
        show.finished.connect(self._show_over)
        show.play()

    def _show_over(self) -> None:
        self._show_now = None

    def _may_show(self) -> bool:
        return self.shows_on and self._show_now is None and not self.helper.pc.foreground_is_fullscreen()

    def entrance(self, scene: str) -> None:
        """The scene comes in over the whole screen, never over a game."""
        if self.helper.notch() is not None and self._may_show():
            self._play_show(ENTRANCES[scene](self.helper.notch().accent.name()))

    def count_down(self, then: Callable[[], None], cancelled: Callable[[], None], word: str = "AO VIVO") -> bool:
        """Three, two, one, ``then``. False when the count cannot be shown."""
        if not self._may_show():
            return False
        count = Countdown(self.helper.notch().accent.name(), word=word)
        count.counted.connect(lambda number: (sounds.play("conta" if number else "no_ar", even_quiet=True), then() if not number else None))
        count.cancelled.connect(lambda: (self._show_over(), cancelled()))
        self._play_show(count)
        return True

    # ── a tour of the animations ─────────────────────────────────────
    def tour(self) -> None:
        """Every animation, one after another, with made-up names. Nothing is saved nor sent."""
        notch = self.helper.notch()
        if notch is None or self._tour_timer.isActive():
            return

        def theme(name: str) -> Callable[[], None]:
            return lambda: notch.set_scene_theme(name)

        def act(name: str) -> Callable[[], None]:
            return lambda: notch._life.start(name)

        def fright() -> None:
            notch._fright = pet.STARTLE_SECONDS

        def goal() -> None:
            notch.cheer()
            notch.show_tip(Tip("tour-goal", "", "", tones=GOLD, left=6.5, stage=GoalStage("DXS", "Visitante", (0, 0), (1, 0)), sound="gol"))

        was = notch._scene_theme
        self._tour = [(theme("gelo"), 2.2), (theme("lava"), 2.2), (theme("neon"), 2.2), (theme("carnaval"), 2.4), (theme(was), 1.8),
                      (lambda: notch.show_volume(0.85, False), 0.7), (lambda: notch.show_volume(0.25, False), 0.8), (lambda: notch.show_volume(notch.pc_volume(), False), 2.4)]
        if notch.pet_on:
            self._tour += [(fright, 2.2), (act("walk"), 7.8), (act("juggle"), 5.2), (act("swing"), 6.8)]
        self._tour += [(goal, 7.2), (lambda: self._cheer_trophy("tour-trophy", "Conquista: exemplo", "É assim que ela aparece quando você ganhar uma."), 5.0),
                       (lambda: notch.drop_tip("tour-trophy"), 0.6)]
        if self.shows_on:
            self._tour += [(lambda: (sounds.play("jogo", True), self.entrance("jogo")), 2.6), (lambda: (sounds.play("foco", True), self.entrance("foco")), 2.8),
                           (lambda: (sounds.play("dormir", True), self.entrance("dormir")), 4.6),
                           (lambda: self.count_down(lambda: None, lambda: None, "DXS JARVIS"), 4.4)]
        self._tour.append((lambda: self.helper._say("É isso. A troca de música e o clima você vai vendo no dia a dia."), 0.1))
        self._next_of_tour()

    def _next_of_tour(self) -> None:
        if not self._tour:
            return
        step, seconds = self._tour.pop(0)
        self._tour_timer.start(int(seconds * 1000) if self._tour else 1)
        step()

    def count_play(self, minutes: int = 1) -> None:
        """Called once a minute by the watch: the game in front, if there is one."""
        game = game_of(self.helper.pc.foreground_program())
        if game:
            LifeLog(self.base / "vida.json").add("jogo", minutes, game)

    def play_opening(self) -> None:
        notch = self.helper.notch()
        if self.opening is not None or notch is None:
            return
        self.opening = DxsOpening(notch.accent.name())
        self.opening.finished.connect(self._opened)
        self.opening.play()

    def _opened(self) -> None:
        self.opening = None
        if self.helper.notch() is not None:
            self.helper.notch().cheer()

