"""What Jarvis does from the island beyond talking.

``IslandHelper`` looks at the window in front when asked, helps with copied
text, shows the files he found, sets the scenes and says what he noticed on
his own. A picture or a text reaches the hosted model only after a click on
the sheet that shows it, and windows of the company's system never do.
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, List, Optional, Sequence

from PyQt6.QtCore import QBuffer, QIODevice, QObject, QRect, QRectF, Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QGuiApplication, QPixmap
from PyQt6.QtWidgets import QLabel, QScrollArea, QWidget

from jarvis.activity import JarvisState, get_jarvis_state
from jarvis.debug import debug_log
from jarvis.utils.dxs_stores import time_ago
from jarvis.utils.island_ai import help_with_text, is_private_window, look_at, worth_offering
from jarvis.utils.scenes import SCENES
from jarvis.utils.watchful import Notice, Watch
from desktop_app import island_art as art
from desktop_app.dxs_ui import start_painting
from desktop_app.island_art import alpha
from desktop_app.desk import Desk
from desktop_app.dxs_sounds import sounds
from desktop_app.fps_check import FpsCheck
from desktop_app.island_tools import IslandTools
from desktop_app.island_world import IslandWorld
from desktop_app.notch import Tip, elide
from desktop_app.order_sheet import WIDTH, OrderSheet

EYE = ("#7a5cff", "#4aa8ff")
COPY = ("#ffb224", "#ff7a3d")
FILES = ("#4aa8ff", "#3565f0")
NIGHT = ("#4d5bd6", "#2a2f80")
NOTICE_LOOKS = {"hot": ("pc", ("#ff7b5c", "#d92d2d")), "memory": ("pc", ("#ff5c8a", "#d93a9b")), "disk": ("pc", COPY),
                "rain": ("bell", FILES), "download": ("folder", ("#2dd4a0", "#0f9b8e"))}
RUNS_CODE = (".exe", ".msi", ".bat", ".cmd", ".ps1", ".js", ".vbs", ".scr", ".reg", ".jar", ".lnk")
PICTURE_SIDE = 1600             # the longest side sent to the model
LOOK_AWAY_MS = 140              # for the island to be gone from the picture
OFF_SECONDS = 30
DOWNLOAD_MS, STATS_EVERY = 10_000, 6
DOING = {"traduzir": "Traduzindo", "resumir": "Resumindo", "responder": "Escrevendo a resposta"}
DONE = {"traduzir": "Tradução", "resumir": "Resumo", "responder": "Resposta pronta"}


class _Picture(QWidget):
    """The picture that would be sent, whole and rounded."""

    def __init__(self, pixmap: QPixmap):
        super().__init__()
        self._pixmap = pixmap
        self._size = pixmap.size().scaled(WIDTH - 40, 220, Qt.AspectRatioMode.KeepAspectRatio)
        self.setFixedHeight(self._size.height())

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        box = QRectF((self.width() - self._size.width()) / 2, 0, self._size.width(), self._size.height())
        shape = art.squircle(box.adjusted(1, 1, -1, -1), 14)
        p.setClipPath(shape)
        p.drawPixmap(box, self._pixmap, QRectF(self._pixmap.rect()))
        p.setClipping(False)
        p.setPen(alpha("#ffffff", 0.25))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(shape)
        p.end()


class HelperSheet(OrderSheet):
    """The sheet of the island with a picture or a longer text in it."""

    def show_picture(self, pixmap: QPixmap, question: str) -> None:
        column = self._start("Posso olhar isso?", "Só vai pra IA se você clicar", "search", EYE)
        column.addWidget(_Picture(pixmap))
        self._add_fields(column, [("pergunta*", "Sua pergunta", question, "O que você quer saber?")])
        self._add_buttons(column, "Pode olhar")
        self._finish()

    def show_text(self, title: str, subtitle: str, text: str, icon: str, tones: tuple, second: str = "") -> None:
        column = self._start(title, subtitle, icon, tones)
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        label.setStyleSheet("font-size: 15px;")
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(label)
        column.addWidget(area)
        label.ensurePolished()  # inside the sheet it has its real font
        area.setFixedHeight(min(label.heightForWidth(WIDTH - 56) + 8, 250))
        self._add_buttons(column, "Copiar", second, close="Fechar")
        self._finish()


class _Job(QThread):
    done = pyqtSignal(object)

    def __init__(self, work: Callable[[], Any]):
        super().__init__()
        self._work = work

    def run(self) -> None:
        try:
            self.done.emit(self._work())
        except Exception as exc:
            debug_log(f"island job failed ({type(exc).__name__})", "desktop")
            self.done.emit(None)


# ── the picture ─────────────────────────────────────────────────────────
def screen_of(window: tuple, screens: Sequence[tuple]) -> Optional[int]:
    """Index of the screen that holds the middle of the window; both in physical pixels."""
    x, y = (window[0] + window[2]) / 2, (window[1] + window[3]) / 2
    return next((i for i, (left, top, right, bottom) in enumerate(screens) if left <= x < right and top <= y < bottom), None)


def grab_window(front) -> Optional[QPixmap]:
    """The pixels of ``front`` (a ``FrontWindow``) as they are on the screen."""
    screens = QGuiApplication.screens()
    places = []
    for screen in screens:
        geo, ratio = screen.geometry(), screen.devicePixelRatio()
        places.append((geo.x(), geo.y(), geo.x() + round(geo.width() * ratio), geo.y() + round(geo.height() * ratio)))
    box = (front.left, front.top, front.right, front.bottom)
    index = screen_of(box, places)
    if index is None:
        return None
    whole, place = screens[index].grabWindow(0), places[index]
    whole.setDevicePixelRatio(1.0)
    cut = QRect(front.left - place[0], front.top - place[1], front.right - front.left, front.bottom - front.top).intersected(whole.rect())
    return whole.copy(cut) if not cut.isEmpty() else None


def as_jpeg(pixmap: QPixmap) -> bytes:
    if max(pixmap.width(), pixmap.height()) > PICTURE_SIDE:
        pixmap = pixmap.scaled(PICTURE_SIDE, PICTURE_SIDE, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    pixmap.save(buffer, "JPEG", 88)
    return bytes(buffer.data())


# ── the helper ──────────────────────────────────────────────────────────
class IslandHelper(QObject):
    """One per app. ``notch`` returns the island, ``settings`` loads the config."""

    def __init__(self, notch: Callable[[], Any], settings: Callable[[], Any], pc, *, busy: Callable[[], bool] = lambda: False,
                 log: Callable[[str, str], None] = lambda heard, reply: None, open_page: Callable[[str], None] = lambda page: None,
                 grab: Callable[[Any], Optional[QPixmap]] = grab_window, restart: Callable[[], None] = lambda: None,
                 quit_app: Callable[[], None] = lambda: None, parent=None):
        super().__init__(parent)
        self.notch, self.settings, self.pc, self.busy, self.log, self.open_page, self.grab = notch, settings, pc, busy, log, open_page, grab
        self.quiet = False                       # a scene asked for silence
        self.copy_help = self.notices = True
        self.watch: Optional[Watch] = None
        self._sheet: Optional[HelperSheet] = None
        self._jobs: List[_Job] = []
        self._turn = 0                           # answers of a closed sheet are dropped
        self._on_confirm: Optional[Callable[[dict], None]] = None
        self._on_pick: Optional[Callable[[int], None]] = None
        self._on_second: Optional[Callable[[], None]] = None
        self.tools = IslandTools(self)
        self.world = IslandWorld(self, restart)
        self.desk = Desk(self)
        self.fps = FpsCheck(self, quit_app)
        self._attached = False
        self._question, self._last_copy = "", ""
        self._ticks = 0
        self._away = QTimer(self)                # both go away with the helper
        self._away.setSingleShot(True)
        self._away.setInterval(LOOK_AWAY_MS)
        self._away.timeout.connect(self._capture)
        self._watch_timer = QTimer(self)
        self._watch_timer.setInterval(DOWNLOAD_MS)
        self._watch_timer.timeout.connect(self._look_around)

    # ── plumbing ─────────────────────────────────────────────────────
    def configure(self, cfg) -> None:
        """Follow the config: called at the start and whenever a choice changes."""
        self.copy_help, self.notices = bool(cfg.dxs_copy_help), bool(cfg.dxs_notices)
        if self.watch is None:
            self.watch = Watch(Path.home() / "Downloads", cfg.dxs_leave_time)
        self.watch.leave_time = cfg.dxs_leave_time
        notch = self.notch()
        if notch is not None:
            notch.lyrics_on = bool(cfg.dxs_lyrics)
            notch.set_theme(cfg.dxs_island_theme)
            notch.video_on, notch.video_in_fullscreen = bool(cfg.dxs_video), bool(cfg.dxs_video_fullscreen)
            if not self._attached:
                self._attached = True
                self.world.attach()
                self.desk.attach()
                self.fps.begin()
            self.world.configure(cfg)
            notch.pet_on, notch.beat_on = bool(cfg.dxs_pet), bool(cfg.dxs_beat)
            notch.pet_wear, notch.leaves, notch.volume_on = cfg.dxs_pet_wear, cfg.dxs_leave_time, bool(cfg.dxs_volume)
            notch.sound_fn = sounds.play
            self.desk.configure(cfg)
        sounds.enabled, self.tools.shows_on = bool(cfg.dxs_sounds), bool(cfg.dxs_shows)
        if not self._watch_timer.isActive():
            self._watch_timer.start()

    def _run(self, work: Callable[[], Any], then: Callable[[Any], None]) -> None:
        job = _Job(work)
        self._jobs = [old for old in self._jobs if old.isRunning()] + [job]
        job.done.connect(lambda result: self._safely(then, result))
        job.start()

    def finish(self) -> None:
        """Before the app ends: no worker may outlive its owner."""
        self._watch_timer.stop()
        self.world.finish()
        self.desk.finish()
        self.fps.finish()
        for job in self._jobs:
            job.wait(2000)

    def _safely(self, action: Optional[Callable[..., Any]], *args) -> None:
        """Run what a click or a result asks for. A failure is told and never ends the app."""
        if action is None:
            return
        try:
            action(*args)
        except Exception as exc:
            debug_log(f"island action failed ({type(exc).__name__}: {exc})", "desktop")
            try:
                self.close()
                self._say("Deu ruim aqui nessa. Tenta de novo.")
            except RuntimeError:
                pass  # the island itself is gone

    def _open(self) -> Optional[HelperSheet]:
        """The sheet, ready to be filled. None while a work order is being handled."""
        notch = self.notch()
        if notch is None:
            return None
        if self.busy():
            notch.show_reply("", "Termina a O.S. que está aberta na ilha e me pede de novo.")
            return None
        if self._sheet is None:
            self._sheet = HelperSheet(notch.accent.name())
            self._sheet.confirmed.connect(lambda fields: self._safely(self._on_confirm, fields))
            self._sheet.second.connect(lambda: self._safely(self._on_second))
            self._sheet.picked.connect(lambda row: self._safely(self._on_pick, row))
            self._sheet.dismissed.connect(self.close)
        self._turn += 1
        return self._sheet

    def close(self) -> None:
        self._turn += 1
        self._on_confirm = self._on_pick = self._on_second = None
        if self.notch() is not None:
            self.notch().close_sheet()

    def handle(self, request: dict) -> None:
        """A request that came from the conversation (see ``jarvis.dxs.tell_island``)."""
        self._safely(self._handle, request)

    def _handle(self, request: dict) -> None:
        action = request.get("action")
        tool = self.tools.handles(str(action)) or self.world.handles(str(action)) or self.desk.handles(str(action)) or self.fps.handles(str(action))
        if tool is not None:
            tool(request)
        elif action == "choices":
            self.configure(self.settings())
        elif action == "look":
            self.look(str(request.get("question") or ""))
        elif action == "files":
            self.show_files(request.get("files") or [])
        elif action == "scene" and request.get("name") in SCENES:
            self.set_scene(request["name"])
        elif action == "theme" and self.notch() is not None:
            self.notch().set_scene_theme("")
            self.notch().set_theme(str(request.get("name")))

    def _say(self, text: str) -> None:
        if self.notch() is not None:
            self.notch().show_reply("", text)

    # ── the screen ───────────────────────────────────────────────────
    def look(self, question: str) -> None:
        if self.busy() or self.notch() is None:
            self._open()
            return
        self._question = question
        self.notch().setWindowOpacity(0.0)  # out of the picture for a moment
        self._away.start()

    def _capture(self) -> None:
        picture, private = None, False
        try:
            front = self.pc.front_window()
            private = front is not None and is_private_window(front.title)
            if front is not None and not private:
                picture = self.grab(front)
        except Exception as exc:  # an unknown window counts as none
            debug_log(f"screen not captured ({type(exc).__name__})", "desktop")
        finally:
            if self.notch() is not None:
                self.notch().setWindowOpacity(1.0)
        if private:
            self._say("Essa janela é do sistema da empresa, então ela não sai do seu PC. Me pergunta de outra coisa.")
        elif picture is None or picture.isNull():
            self._say("Não achei nenhuma janela aberta pra olhar.")
        else:
            sheet = self._open()
            if sheet is not None:
                self._on_confirm = lambda fields: self._send_picture(as_jpeg(picture), fields.get("pergunta") or self._question)
                sheet.show_picture(picture, self._question)
                self.notch().open_sheet(sheet)

    def _send_picture(self, jpeg: bytes, question: str) -> None:
        question = question or "O que aparece aqui?"
        self._sheet.show_busy("Olhando", "Só um instante")
        self._answer(lambda: look_at(self.settings(), jpeg, question), "Vi aqui", question, "search", EYE)

    def _answer(self, work: Callable[[], str], title: str, subtitle: str, icon: str, tones: tuple) -> None:
        """Run it and show the text with a button to copy it."""
        self._on_confirm = None
        turn = self._turn

        def show(text: Optional[str]) -> None:
            if turn != self._turn:  # closed meanwhile
                return
            text = text or "Não consegui agora. Tenta de novo daqui a pouco."
            self._on_confirm = lambda _fields: self._copy(text)
            self._sheet.show_text(title, elide(subtitle, 52), text, icon, tones)
            if tones is EYE:
                self.log(subtitle, text)

        self._run(work, show)

    def _copy(self, text: str) -> None:
        self._last_copy = text
        QGuiApplication.clipboard().setText(text)
        self.close()
        self._say("Copiado, é só colar.")

    # ── copied text ──────────────────────────────────────────────────
    def copied(self, text: str) -> None:
        """Offer help with a text copied in another program."""
        notch = self.notch()
        text = (text or "").strip()
        if (not self.copy_help or self.quiet or notch is None or text == self._last_copy or not worth_offering(text) or self.busy()
                or get_jarvis_state().state in (JarvisState.DICTATING, JarvisState.DICTATION_PROCESSING)):
            return
        front = self.pc.front_window()
        if front is not None and is_private_window(front.title):
            return
        self._last_copy = text
        notch.show_tip(Tip("copy", "Quer ajuda com esse texto?", f"“{elide(' '.join(text.split()), 96)}”", "copy", COPY,
                           (("responder", "Responder"), ("resumir", "Resumir"), ("traduzir", "Traduzir")), lambda key: self.help(key, text), 9.0))

    def help(self, action: str, text: str) -> None:
        sheet = self._open()
        if sheet is None:
            return
        sheet.show_busy(DOING[action], "Só um instante")
        self.notch().open_sheet(sheet)
        self._answer(lambda: help_with_text(self.settings(), action, text), DONE[action], " ".join(text.split()), "spark", COPY)

    # ── files ────────────────────────────────────────────────────────
    def show_files(self, files: Sequence[dict]) -> None:
        sheet = self._open()
        if sheet is None or not files:
            return

        def pick(row: int) -> None:
            path = files[row]["path"]
            self.close()
            if not self.pc.open_uri(path):
                self._say("O Windows não conseguiu abrir esse arquivo.")

        self._on_pick = pick
        lines = [(elide(f["name"], 44), time_ago(datetime.fromtimestamp(f["touched"]).isoformat()), FILES[0]) for f in files]
        sheet.show_page("Achei aqui", "Clica no que você quer abrir", icon="folder", tones=FILES, lines=lines, clickable=True, close="Fechar")
        self.notch().open_sheet(sheet)

    # ── scenes ───────────────────────────────────────────────────────
    def set_scene(self, name: str) -> None:
        scene, notch = SCENES[name], self.notch()
        self.quiet = sounds.quiet = scene.quiet
        sounds.play(name, even_quiet=True)
        self.tools.entrance(name)
        if notch is None:
            return
        notch.gaming = name == "jogo"
        notch.set_scene_theme(scene.theme)
        notch.pet_quiet = name == "dormir"
        if name == "dormir":
            notch.show_tip(Tip("night", "Quer que eu desligue o PC?", "Salva o que estiver aberto antes.", "power", NIGHT,
                               (("desligar", "Desligar"), ("ligado", "Deixa ligado")), self._night, 20.0))

    def _night(self, key: str) -> None:
        if key == "desligar" and self.pc.power_off(OFF_SECONDS):
            self.notch().show_tip(Tip("night", f"Desligando em {OFF_SECONDS} segundos", "Boa noite. Até amanhã.", "power", NIGHT,
                                      (("cancelar", "Cancelar"),), self._night, float(OFF_SECONDS)))
        elif key == "desligar":
            self._say("Não consegui desligar por aqui.")
        elif key == "cancelar":
            self._say("Cancelei, o PC fica ligado." if self.pc.cancel_power_off() else "Não consegui cancelar. Salva tudo agora.")

    # ── on his own ───────────────────────────────────────────────────
    def _look_around(self) -> None:
        self._safely(self._watch_once)

    def _watch_once(self) -> None:
        if self.watch is None or any(job.isRunning() and job.objectName() == "watch" for job in self._jobs):
            return
        notch, watch = self.notch(), self.watch
        weather = notch.weather_snapshot() if notch is not None else None
        full = self._ticks % STATS_EVERY == 0
        self._ticks += 1

        self.tools.announce_trophies()

        def work() -> List[Notice]:
            if full:
                self.tools.count_play()
            found = watch.new_downloads()
            if full and self.notices:
                from jarvis.utils.dxs_stores import pc_stats

                found += watch.check(datetime.now(), pc_stats(), weather)
            return found

        self._run(work, self.say_notices)
        self._jobs[-1].setObjectName("watch")

    def say_notices(self, notices: Optional[Sequence[Notice]]) -> None:
        notch = self.notch()
        if notch is None or self.quiet or not self.notices:
            return
        for notice in notices or ():
            icon, tones = NOTICE_LOOKS[notice.kind]
            buttons = (("pc", "Ver o PC"), ("ok", "Beleza")) if notice.kind in ("hot", "memory", "disk") else (("ok", "Valeu"),)
            if notice.kind == "download":
                folder = Path(notice.path).is_dir()
                safe = not folder and not notice.path.lower().endswith(RUNS_CODE)
                buttons = ((("abrir", "Abrir"),) if safe else ()) + (("pasta", "Ver na pasta"),)
            notch.show_tip(Tip(notice.kind, notice.title, notice.text, icon, tones, buttons, lambda key, n=notice: self._act_on(key, n)))

    @staticmethod
    def show_in_folder(path: Path) -> None:
        show_in_folder(path)

    def _act_on(self, key: str, notice: Notice) -> None:
        if key == "pc":
            self.open_page("pc")
        elif key == "abrir":
            self.pc.open_uri(notice.path)
        elif key == "pasta":
            show_in_folder(Path(notice.path))


def show_in_folder(path: Path) -> None:
    """Open the folder with the file selected."""
    if sys.platform == "win32" and path.is_file():  # pragma: no cover - Windows only
        import subprocess

        subprocess.Popen(f'explorer /select,"{path}"')
        return
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path if path.is_dir() else path.parent)))
