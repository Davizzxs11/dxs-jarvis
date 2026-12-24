"""The island and what goes on around it: the video, the live, matches, prices, FPS and the phone.

``IslandWorld`` belongs to an ``IslandHelper`` and uses its island, its sheet
and its workers. Going on the air, or leaving it, waits for a click. Each
watcher is off until there is something to watch.
"""

from __future__ import annotations

import json
import queue
import threading
import time as _time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, List, Optional

from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QLineEdit

from jarvis.activity import JarvisState
from jarvis.debug import debug_log
from jarvis.dxs import save_choice
from jarvis.utils import dxs_stores
from jarvis.utils.dxs_stores import NoteStore, time_ago
from jarvis.utils.game_fps import fps_of
from jarvis.utils.island_ai import summarise_video
from jarvis.utils.live_score import MatchWatch, today
from jarvis.utils.obs_client import Obs, ObsError, obs_settings
from jarvis.utils.phone_bot import KEY, new_code
from jarvis.utils.steam_watch import CHECK_HOURS, SteamList, money
from jarvis.utils.stream_events import ActivityListener, LiveEvent, clean_token
from jarvis.utils.video_extras import captions, find_page, shorten
from desktop_app.island_effects import GoalStage
from desktop_app.live_chat import LiveChat, chat_pages, youtube_live_id
from desktop_app.notch import Tip, elide

SCREEN = ("#7a5cff", "#4aa8ff")
NIGHT = ("#4d5bd6", "#2a2f80")
AIR = ("#ff5c6e", "#d91c3c")
GRASS = ("#2fd07a", "#0f9b54")
STEAM = ("#4aa8ff", "#1b4f8f")
PHONE = ("#38bdf8", "#1583e0")
PARTY = ("#ffd21f", "#ff3d9a", "#25d0ff", "#6be36b", "#ffffff")
EAR_PROBLEMS = {"none": ("Não achei microfone", "Conecta um e tenta de novo."),
                "gone": ("Perdi o microfone", "Confere se ele está conectado e escolhido no Windows."),
                "blocked": ("O Windows não me deixou ouvir", "Libera em Privacidade e segurança, Microfone."),
                "silent": ("O microfone está mudo", "Não chega som nenhum. Confere o botão de mudo dele."),
                "speech": ("Não consegui preparar a voz", "O modelo de voz não abriu. Digitando eu continuo funcionando.")}
OFF_SECONDS = 60
STEADY = 2                    # looks in a row before a video counts as started or over
AWAY_LOOKS = 60               # another title for this long (an ad is shorter) means the video is over
NEAR_END_MS = 15_000
QUIETER = 0.35
QUIET_STATES = (JarvisState.SPEAKING, JarvisState.LISTENING, JarvisState.DICTATING)


class SoundKeeper:
    """Lowers music and video while Jarvis speaks. One thread, in order, so the sound always comes back.

    What was lowered is also written down, and given back at the next start if
    the app ended in the middle.
    """

    def __init__(self, pc, note: Path):
        self._pc, self._note, self._orders = pc, note, queue.Queue()
        self._thread = threading.Thread(target=self._run, name="dxs-sound", daemon=True)
        self._thread.start()

    def down(self, programs: List[str]) -> None:
        self._orders.put(programs)

    def up(self) -> None:
        self._orders.put(None)

    def finish(self) -> None:
        self._orders.put(None)
        self._orders.put(False)
        self._thread.join(2)

    def _run(self) -> None:
        lowered: List[list] = []
        try:
            lowered = [entry for entry in json.loads(self._note.read_text(encoding="utf-8")) if len(entry) == 3]
        except (OSError, ValueError, TypeError):
            pass
        order: Any = None
        while order is not False:
            try:
                if order and not lowered:
                    lowered = self._pc.duck(order, QUIETER)
                    if lowered:
                        self._note.write_text(json.dumps(lowered), encoding="utf-8")
                elif order is None and lowered:
                    self._pc.unduck(lowered)
                    lowered = []
                    self._note.unlink(missing_ok=True)
            except Exception as exc:
                debug_log(f"sound not changed ({type(exc).__name__})", "desktop")
            order = self._orders.get()


class IslandWorld(QObject):
    _event = pyqtSignal(object)        # LiveEvent from the listener's thread
    _event_refused = pyqtSignal(str)

    def __init__(self, helper, restart: Callable[[], None] = lambda: None, data_dir: Optional[Path] = None):
        super().__init__(helper)
        self.helper, self.restart, self._base = helper, restart, data_dir
        self.cfg: Any = None
        self.sound: Optional[SoundKeeper] = None
        # the video
        self._playing_looks = self._still_looks = 0
        self._music_waits = False                # Jarvis paused the music
        self._music_stopped = False              # and it was seen stopped since
        self._left_alone = ""                    # a video over which the user wants music
        self._off_after: Optional[tuple] = None  # (program, title) whose end turns the PC off
        self._near_end, self._away_looks = False, 0
        # watchers
        self._match: Optional[MatchWatch] = None
        self._listener: Optional[ActivityListener] = None
        self._listener_token = ""
        self.chat: Optional[LiveChat] = None
        self.ear = "ready"                       # loading, ready or off, as told by the listener
        self._game = ""
        self._score_timer = self._timer(60_000, self._look_at_match)
        self._steam_timer = self._timer(CHECK_HOURS * 3600 * 1000, self._look_at_prices)
        self._obs_timer = self._timer(10_000, self._look_at_obs)
        self._fps_timer = self._timer(1000, self._look_at_fps)
        self._event.connect(lambda event: self.helper._safely(self._tell_event, event))
        self._event_refused.connect(lambda why: self.helper._safely(self._token_refused, why))

    def _timer(self, ms: int, slot: Callable[[], None]) -> QTimer:
        timer = QTimer(self)
        timer.setInterval(ms)
        timer.timeout.connect(lambda: self.helper._safely(slot))
        return timer

    @property
    def base(self) -> Path:
        return Path(self._base) if self._base else dxs_stores.data_dir()

    @property
    def notch(self):
        return self.helper.notch()

    # ── life ─────────────────────────────────────────────────────────
    def attach(self) -> None:
        """Listen to the island. Called once there is one."""
        self.notch.video_seen.connect(lambda video: self.helper._safely(self.on_video, video))
        self.notch.state_seen.connect(lambda state: self.helper._safely(self.on_state, state))
        self.notch.front_seen.connect(lambda program, full: self.helper._safely(self.on_front, program, full))

    def configure(self, cfg) -> None:
        self.cfg = cfg
        if cfg.dxs_duck and self.sound is None:
            self.sound = SoundKeeper(self.helper.pc, self.base / "som.json")
        if cfg.dxs_score and cfg.dxs_team:
            if self._match is None or self._match.team != cfg.dxs_team:
                self._match = MatchWatch(cfg.dxs_team)
                self._score_timer.start(5000)
        else:
            self._match = None
            self._score_timer.stop()
        if not self._steam_timer.isActive():
            self._steam_timer.start(90_000)  # the first look soon after the start, then every few hours
        self._obs_timer.start()
        self._fps_timer.start() if cfg.dxs_fps else self._fps_timer.stop()
        if not cfg.dxs_fps and self.notch is not None:
            self.notch.fps_text = ""
        if cfg.dxs_se_token != self._listener_token:
            self._listen_to(cfg.dxs_se_token)

    def finish(self) -> None:
        for timer in (self._score_timer, self._steam_timer, self._obs_timer, self._fps_timer):
            timer.stop()
        if self._listener is not None:
            self._listener.stop()
        if self.sound is not None:
            self.sound.finish()

    def handles(self, action: str) -> Optional[Callable[[dict], None]]:
        return {"after_video": lambda r: self.off_after_video(), "power": lambda r: self.power(int(r.get("seconds") or 0)), "summary": lambda r: self.summary(),
                "moments": lambda r: self.moments([str(i) for i in r.get("ids") or []]), "live_on": lambda r: self.air(True), "live_off": lambda r: self.air(False),
                "chat_on": lambda r: self.open_chat(), "chat_off": lambda r: self.close_chat(), "phone": lambda r: self.phone(), "alerts": lambda r: self.alerts(),
                "ear": self.hearing}.get(action)

    # ── the hearing ──────────────────────────────────────────────────
    def hearing(self, told: dict) -> None:
        """The listener tells how it is, so a dead microphone never looks like a listening one."""
        state, was = str(told.get("state") or ""), self.ear
        if state in ("loading", "ready", "off"):
            self.ear = state
        if self.notch is None:
            return
        if state == "ready":
            self.notch.drop_tip("ear")
            if was == "loading" and told.get("device") == "cpu":
                debug_log("speech is read by the CPU", "desktop")
        elif state == "off":
            title, text = EAR_PROBLEMS.get(str(told.get("why")), EAR_PROBLEMS["speech"])
            self.notch.show_tip(Tip("ear", title, text, "mic", AIR, (("again", "Tentar de novo"), ("ok", "Depois")),
                                    lambda key: self.restart() if key == "again" else None, 40.0))
        elif state == "faint":
            self.notch.show_tip(Tip("ear", "Te ouço bem baixinho", "Aumenta o volume de entrada do microfone no Windows.", "mic", NIGHT, (("ok", "Beleza"),), None, 15.0))
        elif state == "light":
            self.notch.show_tip(Tip("ear", "Voz mais leve", "Tava lento pra te entender, troquei por um modelo mais rápido.", "mic", NIGHT, (("ok", "Beleza"),), None, 10.0))

    # ── the video ────────────────────────────────────────────────────
    def on_video(self, video) -> None:
        playing = bool(video is not None and video.playing)
        self._playing_looks = self._playing_looks + 1 if playing else 0
        self._still_looks = 0 if playing else self._still_looks + 1
        self._watch_the_end(video)
        song = self._song_plays()
        self._music_stopped = self._music_waits and (self._music_stopped or not song)
        if self._music_stopped and song:  # the user wants both
            self._music_waits, self._left_alone = False, video.title if video else ""
        elif playing and song and self._playing_looks == STEADY and self.cfg.dxs_video_pauses_music and video.title != self._left_alone:
            self._music("pause")
            self._music_waits = True
        elif self._music_waits and self._still_looks == STEADY:
            self._music_waits = False
            self._music("play")

    def _song_plays(self) -> bool:
        notch = self.notch
        return bool(notch._track) if notch._api_music is None else notch._api_music.playing and bool(notch._track)

    def _music(self, action: str) -> None:
        def work() -> bool:
            reader = self.helper.pc.video()
            return bool(reader and reader.music(action))

        self.helper._run(work, lambda done: debug_log(f"music {action}: {bool(done)}", "desktop"))

    def off_after_video(self) -> None:
        video = self.notch._video
        if video is None:
            self.helper._say("Não achei nenhum vídeo tocando. Dá play e me pede de novo.")
            return
        self._off_after, self._near_end, self._away_looks = (video.program, video.title), False, 0
        self.notch.show_tip(Tip("night", "Desligo quando acabar", elide(video.title, 80), "power", NIGHT, (("ok", "Fechado"), ("keep", "Não desliga")),
                                lambda key: self._keep_on() if key == "keep" else None, 10.0))

    def _keep_on(self) -> None:
        self._off_after = None
        self.helper._say("Beleza, o PC fica ligado.")

    def _watch_the_end(self, video) -> None:
        if self._off_after is None:
            return
        ended = False
        if video is not None and (video.program, video.title) == self._off_after:
            left = video.duration_ms - video.position_ms if video.duration_ms else None
            self._away_looks, self._near_end = 0, left is not None and left < NEAR_END_MS
            ended = left is not None and left < 2500 and not video.playing
        else:
            self._away_looks += 1
        if ended or self._away_looks >= (STEADY if self._near_end else AWAY_LOOKS):
            self._off_after = None
            if self.helper.pc.power_off(OFF_SECONDS):
                self.power(OFF_SECONDS)

    def power(self, seconds: int) -> None:
        """The PC is already told to turn off; this is the way back."""
        self._off_after = None
        if seconds < 0:
            self.notch.drop_tip("night")
            return
        when = f"{seconds // 60} minuto{'s' if seconds >= 120 else ''}" if seconds % 60 == 0 else f"{seconds} segundos"
        self.notch.show_tip(Tip("night", f"Desligando em {when}", "Salva o que estiver aberto.", "power", NIGHT, (("stay", "Cancelar"),), lambda _key: self._stay(), float(min(seconds, 60))))

    def _stay(self) -> None:
        self.helper._say("Cancelei, o PC fica ligado." if self.helper.pc.cancel_power_off() else "Não consegui cancelar. Salva tudo agora.")

    def summary(self) -> None:
        video = self.notch._video
        if video is None:
            self.helper._say("Não achei nenhum vídeo aberto pra resumir.")
            return
        cfg, title, channel, length = self.helper.settings, video.title, video.artist, video.duration_ms

        def work() -> tuple:
            page = find_page(title, channel, length)
            if page is None:
                return "", "Não achei a página desse vídeo no YouTube. Só consigo resumir vídeo público de lá."
            words = captions(page)
            if len(words) < 200:
                return "", "O YouTube não me deu a legenda desse vídeo, então não tenho o que resumir."
            return summarise_video(cfg(), title, shorten(words)), ""

        def show(result) -> None:
            text, why = result or ("", "Não consegui agora. Tenta de novo daqui a pouco.")
            if why:
                self.helper.close()
                self.helper._say(why)
            else:
                self.helper.tools._text("Resumo do vídeo", elide(title, 50), text, "play", SCREEN)

        self.helper.tools._busy("Lendo a legenda", elide(title, 50), work, show)

    def moments(self, ids: List[str]) -> None:
        store = NoteStore(self.base / "anotacoes.json")
        found = [note for note in store.all("momento") if note.id in ids]
        if not found:
            self.helper.close()
            return
        parts = [note.text.split("\n") for note in found]
        lines = [(elide(p[0], 40), (p[2] if len(p) > 2 else "") + (f", {elide(p[3], 18)}" if len(p) > 3 else ""), SCREEN[0]) for p in parts]
        self.helper.tools._page("Seus momentos", "Clica pra abrir no ponto certo", icon="play", tones=SCREEN, lines=lines, close="Fechar",
                                pick=lambda row: self._open_moment(parts[row]), note=f"O último foi {time_ago(found[0].created)}.")

    def _open_moment(self, parts: List[str]) -> None:
        seconds = 0
        for piece in parts[2].removeprefix("em ").split(":"):
            seconds = seconds * 60 + int(piece)

        def work() -> str:
            from jarvis.utils.youtube import find_video, search_url

            page = find_video(f"{parts[0]} {parts[1]}")
            return f"{page}&t={seconds}s" if page else search_url(parts[0])

        self.helper.close()
        self.helper._run(work, lambda url: self.helper.pc.open_url(url) if url else self.helper._say("Não consegui achar esse vídeo agora."))

    # ── the sound ────────────────────────────────────────────────────
    def on_state(self, state) -> None:
        if self.sound is None:
            return
        if self.cfg.dxs_duck and state in QUIET_STATES:
            programs = ["spotify"] + ([self.notch._video.program] if self.notch._video_plays() and self.notch._video.program else [])
            self.sound.down(programs)
        else:
            self.sound.up()

    # ── the match and the prices ─────────────────────────────────────
    def _look_at_match(self) -> None:
        watch = self._match
        if watch is None:
            return
        self._score_timer.start(60_000)

        def tell(games) -> None:
            if watch is not self._match:
                return
            now = datetime.now()
            self._score_timer.start(1000 * (watch.pause(games, now) if games is not None else 300))
            for news in watch.news(games or []):
                good = news.kind == "goal" or news.title == "Vitória!"
                if good:
                    self.notch.cheer()
                if not self.helper.quiet or good:
                    stage = GoalStage(news.home, news.away, news.before, news.score) if news.kind == "goal" else None
                    self.notch.show_tip(Tip("match", news.title, news.text, "check" if good else "clock", GRASS if good else NIGHT, (("ok", "Boa!" if good else "Beleza"),),
                                            None, 12.0, PARTY if good else (), stage=stage, sound="gol" if good else "aviso"))

        self.helper._run(lambda: today(watch.team), tell)

    def _look_at_prices(self) -> None:
        self._steam_timer.start(CHECK_HOURS * 3600 * 1000)
        games = SteamList(self.base / "steam.json")
        if not games.all():
            return

        def tell(offers) -> None:
            for offer in offers or ():
                self.notch.show_tip(Tip(f"steam-{offer.id}", f"{elide(offer.name, 28)} baixou!", f"Agora {money(offer.price)}, {offer.discount}% de desconto.", "bell", STEAM,
                                        (("open", "Ver na Steam"), ("ok", "Depois")), lambda key, o=offer: self.helper.pc.open_url(o.url) if key == "open" else None, 25.0, PARTY))

        self.helper._run(games.check, tell)

    # ── the live ─────────────────────────────────────────────────────
    def _look_at_obs(self) -> None:
        if not obs_settings().get("server_enabled"):
            self.notch.live_since = None
            return

        def ask() -> Optional[dict]:
            try:
                with Obs() as obs:
                    return obs.status()
            except ObsError:
                return None

        def tell(status) -> None:
            live = bool(status and status["live"])
            since = _time.monotonic() - status["live_ms"] / 1000 if live else None
            if live and self.notch.live_since is None:
                self.notch.cheer()
            self.notch.live_since = since

        self.helper._run(ask, tell)

    def air(self, on: bool) -> None:
        """Going on the air is seen by everyone, so it always waits for a click."""
        def tell_obs(request: str) -> str:
            """Ask OBS for it; returns what went wrong."""
            try:
                with Obs() as obs:
                    obs.ask(request)
                return ""
            except ObsError as exc:
                return str(exc)

        def done(problem) -> None:
            self.helper._say(problem or ("Você está ao vivo. Boa live!" if on else "Live encerrada. Mandou bem."))

        def start() -> None:
            self.helper._run(lambda: tell_obs("StartStream"), done)

        def ready(problem) -> None:
            self.helper.close()
            if problem:
                self.helper._say(problem)
            elif not self.helper.tools.count_down(start, lambda: self.helper._say("Cancelei, você não entrou ao vivo.")):
                start()

        def go(_fields: dict) -> None:
            if on:  # OBS answers first, so the count never ends in an error
                self.helper.tools._busy("Falando com o OBS", "Só um instante", lambda: tell_obs("GetStreamStatus"), ready)
            else:
                self.helper.tools._busy("Falando com o OBS", "Só um instante", lambda: tell_obs("StopStream"), lambda problem: (self.helper.close(), done(problem)))

        self.helper.tools._page("Entrar ao vivo?" if on else "Encerrar a live?", "O OBS começa a transmitir agora" if on else "Quem está assistindo vai ver que acabou",
                                icon="mic", tones=AIR, confirm="Entrar ao vivo" if on else "Encerrar", yes=go, close="Ainda não")

    def open_chat(self) -> None:
        if self.chat is not None:
            self.chat.raise_()
            return
        cfg = self.helper.settings()
        if not (cfg.dxs_kick or cfg.dxs_twitch or cfg.dxs_youtube):
            self.helper._say("Me fala seu canal primeiro. Tipo: meu canal da Kick é Fulano.")
            return

        def show(live) -> None:
            pages = chat_pages(cfg.dxs_kick, cfg.dxs_twitch, live or "")
            if not pages:
                self.helper._say("Não achei live sua no YouTube agora." if cfg.dxs_youtube else "Não entendi o nome do canal. Me fala de novo.")
                return
            self.chat = LiveChat(pages, self.base, self.notch.accent.name())
            self.chat.closed.connect(self._chat_closed)
            self.chat.place()
            self.chat.show()

        self.helper._run(lambda: youtube_live_id(cfg.dxs_youtube) if cfg.dxs_youtube else None, show)

    def _chat_closed(self) -> None:
        self.chat = None

    def close_chat(self) -> None:
        if self.chat is not None:
            self.chat.close()

    def _listen_to(self, token: str) -> None:
        if self._listener is not None:
            self._listener.stop()
        self._listener, self._listener_token = None, token
        if clean_token(token):
            self._listener = ActivityListener(token, self._event.emit, self._event_refused.emit)
            threading.Thread(target=self._listener.run, args=(_time.sleep,), name="dxs-live", daemon=True).start()

    def _tell_event(self, event: LiveEvent) -> None:
        self.notch.cheer()
        self.notch.show_tip(Tip(f"live-{event.kind}-{_time.monotonic():.0f}", event.title, event.text, "heart", AIR, (("ok", "Valeu!"),), None, 8.0, PARTY, sound="conquista"))

    def _token_refused(self, _why: str) -> None:
        self.notch.show_tip(Tip("live-token", "StreamElements recusou", "O código venceu ou está errado. Cola um novo.", "key", AIR, (("again", "Colar de novo"),),
                                lambda _key: self.alerts(), 20.0))

    def alerts(self) -> None:
        """Ask for the StreamElements token. It goes to the config of this PC and nowhere else."""
        linked = bool(self.helper.settings().dxs_se_token)

        def keep(fields: dict) -> None:
            token = clean_token(fields.get("token", ""))
            if not token:
                self.helper._sheet.show_error("Isso não parece o JWT Token. Ele é bem comprido e tem dois pontos no meio.")
                return
            save_choice({"dxs_se_token": token})
            self.helper.close()
            self.helper.configure(self.helper.settings())
            self.helper._say("Ligado. O próximo seguidor já aparece na ilha.")

        self.helper.tools._page("Alertas da live", "Seguidor, inscrito e doação na ilha", icon="heart", tones=AIR, fields=[("token*", "JWT Token", "", "Cola aqui")],
                                note="Abre o StreamElements, clica na sua foto, depois no nome do canal, e copia o JWT Token. Ele é secreto: fica só neste PC, não manda pra ninguém.",
                                confirm="Ligar", yes=keep, second="Desligar" if linked else "Abrir o site", other=self._unlink if linked else self._open_se, close="Agora não")
        self._hide_typing("token")

    def _hide_typing(self, name: str) -> None:
        field = self.helper._sheet.fields.get(name) if self.helper._sheet is not None else None
        if field is not None:
            field.setEchoMode(QLineEdit.EchoMode.Password)

    @staticmethod
    def _open_se() -> None:
        QDesktopServices.openUrl(QUrl("https://streamelements.com/dashboard/account/channels"))

    def _unlink(self) -> None:
        save_choice({"dxs_se_token": ""})
        self.helper.close()
        self.helper.configure(self.helper.settings())
        self.helper._say("Desliguei os alertas da live.")

    # ── FPS ──────────────────────────────────────────────────────────
    def on_front(self, program: str, full: bool) -> None:
        self._game = program if full else ""
        if not self._game:
            self.notch.fps_text = ""

    def _look_at_fps(self) -> None:
        if not self._game or not self.cfg.dxs_fps:
            self.notch.fps_text = ""
            return
        fps = fps_of(self._game)
        self.notch.fps_text = f"{fps} FPS" if fps else ""

    # ── the phone ────────────────────────────────────────────────────
    def phone(self) -> None:
        cfg = self.helper.settings()
        paired = bool(cfg.dxs_phone_key and cfg.dxs_phone_chat)
        if paired:
            self.helper.tools._page("Celular ligado", "É só mandar mensagem pro seu bot", icon="chat", tones=PHONE, confirm="Trocar de celular", yes=lambda _f: self._ask_key(),
                                    second="Desligar", other=self._forget_phone, close="Fechar")
        else:
            self._ask_key()

    def _ask_key(self) -> None:
        self.helper.tools._page("Ligar o celular", "Pelo Telegram, de graça", icon="chat", tones=PHONE, fields=[("key*", "Chave do bot", "", "Cola aqui a chave que ele te deu")],
                                note="No Telegram, procura o @BotFather, manda /newbot e escolhe um nome. Ele te dá uma chave. Ela é secreta: fica só neste PC, não manda pra ninguém.",
                                confirm="Ligar", yes=self._check_key, close="Agora não")
        self._hide_typing("key")

    def _check_key(self, fields: dict) -> None:
        key = "".join((fields.get("key") or "").split())
        if not KEY.fullmatch(key):
            self.helper._sheet.show_error("Isso não parece a chave do bot. Ela começa com números, dois pontos e um código comprido.")
            return

        def ask() -> str:
            import requests

            reply = requests.get(f"https://api.telegram.org/bot{key}/getMe", timeout=12)
            return str(reply.json()["result"]["username"]) if reply.status_code == 200 else ""

        def done(name: Optional[str]) -> None:
            if not name:
                self.helper.tools._page("Não deu certo", "O Telegram não aceitou essa chave ou não respondeu", icon="chat", tones=PHONE, confirm="Tentar de novo",
                                        yes=lambda _f: self._ask_key(), close="Fechar")
                return
            code = new_code()
            save_choice({"dxs_phone_key": key, "dxs_phone_chat": "", "dxs_phone_code": code})
            self.restart()
            self.helper.tools._page(f"Manda {code[:3]} {code[3:]}", f"Pro bot @{name}, no Telegram", icon="chat", tones=PHONE, close="Pronto",
                                    note="Abre a conversa com o bot, aperta Começar e manda esse número. Só o primeiro celular que acertar fica ligado. O Jarvis reinicia agora, espera uns segundos.")

        self.helper.tools._busy("Falando com o Telegram", "Só um instante", ask, done)

    def _forget_phone(self) -> None:
        save_choice({"dxs_phone_key": "", "dxs_phone_chat": "", "dxs_phone_code": ""})
        self.helper.close()
        self.restart()
        self.helper._say("Celular desligado.")
