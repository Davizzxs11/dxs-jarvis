"""Scenes, island themes and ways of speaking of the DXS edition.

A scene ("modo jogo") is a handful of actions on this PC that one sentence
sets off. Themes and personalities are plain choices kept in the config; the
desktop draws the themes and ``system_prompt`` words the personalities.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Optional, Tuple

# key -> name shown. "auto" is the plain island, dressed up on festive days.
THEMES = {"auto": "Automático", "padrao": "Padrão", "neon": "Neon", "gelo": "Gelo", "lava": "Lava", "clima": "Clima", "natal": "Natal",
          "halloween": "Halloween", "carnaval": "Carnaval", "copa": "Copa"}
PERSONALITIES = {"mordomo": "Mordomo", "zoeiro": "Zoeiro", "serio": "Sério"}

FOCUS_MINUTES = 50


def theme_for(chosen: str, now: datetime) -> str:
    """The theme to draw for a configured choice."""
    if chosen in THEMES and chosen != "auto":
        return chosen
    if now.month == 12 and now.day <= 26:
        return "natal"
    if now.month == 10 and now.day >= 25:
        return "halloween"
    from .briefing import easter

    return "carnaval" if 46 <= (easter(now.year) - now.date()).days <= 51 else "padrao"


@dataclass(frozen=True)
class Scene:
    title: str
    theme: str                              # "" gives back the configured one
    quiet: bool                             # no notices on Jarvis's own initiative
    opens: Tuple[str, ...] = ()
    closes: Tuple[str, ...] = ()
    volume: Optional[int] = None            # of the music
    pause: bool = False
    minutes: int = 0                        # a reminder when they are over
    farewell: str = ""


SCENES = {
    "jogo": Scene("Modo jogo ligado.", "neon", True, opens=("discord", "steam"), volume=35, farewell="Não vou te atrapalhar, bom jogo!"),
    "foco": Scene("Modo foco ligado.", "gelo", True, closes=("discord",), volume=25, minutes=FOCUS_MINUTES),
    "dormir": Scene("Boa noite.", "gelo", True, pause=True, farewell="Descansa bem."),
    "normal": Scene("Tudo de volta ao normal.", "", False),
}


def run_scene(name: str, pc, tell: Callable[..., None], add_reminder: Callable[[str, datetime], object],
              now: Optional[datetime] = None) -> str:
    """Do what the scene does on this PC and say only what really happened."""
    from ..debug import debug_log
    from .web_open import APP_URIS

    scene = SCENES[name]
    debug_log(f"scene: {name}", "dxs")

    def attempt(what: str, action: Callable[[], object]) -> bool:
        try:
            return bool(action())
        except Exception as exc:  # the program is not open, or not installed
            debug_log(f"scene {name}: {what} skipped ({type(exc).__name__})", "dxs")
            return False

    def names(apps) -> str:
        return " e ".join(APP_URIS[app][2] for app in apps)

    said = [scene.title]
    closed = [app for app in scene.closes if attempt(f"close {app}", lambda app=app: pc.close_app(app))]
    opened = [app for app in scene.opens if attempt(f"open {app}", lambda app=app: pc.open_uri(APP_URIS[app][0]))]
    if closed:
        said.append(f"Fechei {names(closed)}.")
    if opened:
        said.append(f"Abri {names(opened)}.")
    if scene.volume is not None and attempt("volume", lambda: pc.set_volume("spotify", scene.volume, None, None)):
        said.append(f"Música em {scene.volume}%.")
    if scene.pause and attempt("playing", pc.now_playing) and attempt("pause", lambda: pc.media_key("play_pause") is None):
        said.append("Pausei a música.")
    if scene.minutes:
        when = (now or datetime.now()) + timedelta(minutes=scene.minutes)
        if attempt("reminder", lambda: add_reminder("Acabou o foco, levanta um pouco", when)):
            said.append(f"Te chamo daqui a {scene.minutes} minutos.")
    if name == "foco":
        from ..dxs import count

        count("focos")
    tell("scene", name=name)
    return " ".join(said + [scene.farewell]).strip()
