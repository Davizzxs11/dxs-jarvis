"""DXS edition: everyday requests answered on the PC, without the LLM.

Scenes ("modo jogo"), island themes, ways of speaking, windows side by side,
finding a file and looking at the screen. Parsed here in Brazilian Portuguese
like the music commands of ``quick_commands``. Anything not clearly one of
these returns None and goes on to the normal reply.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Callable, List, Optional, Tuple

from ..debug import debug_log
from ..utils.find_files import FileQuery, find_files, recent_folder
from ..utils.scenes import PERSONALITIES, THEMES, run_scene
from .quick_commands import strip_addressing

# ── scenes ──────────────────────────────────────────────────────────────
_TURN_ON = r"(?:(?:ativa|ative|liga|ligue|entra|entre|coloca|coloque|bota|bote|poe|ponha|inicia|comeca)\s+)?(?:(?:em|no|o)\s+)?"
_SCENES = (
    ("normal", re.compile(r"(?:sai|saia|sair|desliga|desligue|desativa|desative|tira|tire|encerra)\s+(?:do\s+|o\s+|desse\s+)?modo(?:\s+\w+)?"
                          rf"|{_TURN_ON}modo\s+normal|volta(?:\s+tudo)?\s+(?:ao|pro)\s+(?:modo\s+)?normal")),
    ("jogo", re.compile(rf"{_TURN_ON}modo\s+(?:jogo|jogos|gamer|game)|(?:vou|bora|vamos)\s+jogar(?:\s+agora)?")),
    ("foco", re.compile(rf"{_TURN_ON}modo\s+(?:foco|concentracao|estudo|estudar)|(?:preciso|quero|vou)\s+(?:me\s+)?(?:focar|concentrar)|hora de focar")),
    ("dormir", re.compile(rf"{_TURN_ON}modo\s+(?:dormir|sono|noite)|(?:eu\s+)?(?:ja\s+)?(?:vou|to indo|estou indo)\s+(?:dormir|deitar|nessa dormir)")),
)

# ── theme and manner ────────────────────────────────────────────────────
_THEME_NAMES = {"neon": "neon", "gelo": "gelo", "lava": "lava", "fogo": "lava", "natal": "natal", "natalino": "natal",
                "halloween": "halloween", "bruxas": "halloween", "carnaval": "carnaval", "copa": "copa", "brasil": "copa", "clima": "clima", "tempo": "clima",
                "padrao": "padrao", "normal": "padrao", "automatico": "auto"}
_THEME = re.compile(rf"(?:.*\s)?(?:tema|ilha)\b.*?\b({'|'.join(_THEME_NAMES)})")
_THEME_START = re.compile(r"(?:muda|mude|mudar|troca|troque|trocar|coloca|coloque|bota|bote|poe|ponha|deixa|deixe|quero|usa|use|ativa|liga)\b|tema\b|ilha\b")
_MANNERS = {"mordomo": "mordomo", "educado": "mordomo", "zoeiro": "zoeiro", "zoeira": "zoeiro", "brincalhao": "zoeiro",
            "engracado": "zoeiro", "serio": "serio", "profissional": "serio", "direto": "serio"}
_MANNER = re.compile(rf"(?:{_TURN_ON}modo|(?:fica|fique|seja|vira|vire|fala|fale)(?:\s+(?:mais|bem|de modo|no modo|um pouco mais))*|"
                     rf"(?:(?:muda|troca|coloca|bota)\s+(?:a\s+)?)?personalidade(?:\s+(?:pra|para|de))?)\s+({'|'.join(_MANNERS)})")

# ── windows ─────────────────────────────────────────────────────────────
_SPOTS = {"esquerda": "left", "direita": "right", "cima": "top", "topo": "top", "baixo": "bottom", "embaixo": "bottom", "meio": "centre",
          "centro": "centre"}
_PLACE = re.compile(r"(?:(?:coloca|coloque|bota|bote|poe|ponha|joga|jogue|deixa|deixe|move|mova|manda|mande|abre|abra)\s+)?(?:o\s+|a\s+)?(?P<app>\S+(?:\s+\S+){0,2}?)\s+"
                    r"(?:(?:do|no|pro|para o|de)\s+(?:lado|canto)\s+(?:d[aeo]\s+|em\s+)?|(?:na|pra|para a|para|em|no|a|pro|de)\s+)?"
                    rf"(?P<spot>{'|'.join(_SPOTS)})")
_SIZE = re.compile(r"(?P<verb>maximiza|maximize|maximizar|minimiza|minimize|minimizar)\s+(?:o\s+|a\s+)?(?P<app>.+)")
_DESKTOP = re.compile(r"(?:minimiza|minimize|esconde|abaixa)\s+(?:tudo|todas as janelas|todas)|(?:mostra|mostre)\s+a?\s*area de trabalho")

# ── files ───────────────────────────────────────────────────────────────
_KIND_WORDS = {"planilha": "planilha", "planilhas": "planilha", "excel": "planilha", "documento": "documento", "documentos": "documento",
               "word": "documento", "pdf": "pdf", "pdfs": "pdf", "apresentacao": "apresentacao", "slides": "apresentacao", "slide": "apresentacao",
               "imagem": "imagem", "imagens": "imagem", "foto": "imagem", "fotos": "imagem", "print": "imagem", "video": "video", "videos": "video",
               "zip": "zip", "arquivo": "arquivo", "arquivos": "arquivo"}
_FIND = re.compile(r"(?P<verb>cade|onde (?:ta|esta|foi parar|ficou|eu salvei|salvei)|acha|ache|achar|encontra|encontre|procura|procure|procurar|busca|busque|"
                   r"mostra|mostre|abre|abra|abrir)\s+(?:pra mim\s+)?(?:a |o |as |os |aquela |aquele |aquelas |aqueles |minha |meu |uma |um |ultima |ultimo )*"
                   rf"(?P<kind>{'|'.join(_KIND_WORDS)})\b(?P<rest>.*)")
_ELSEWHERE = re.compile(r"\b(?:youtube|google|spotify|internet|site|netflix|instagram|canal)\b")
_WHEN = (("ontem", re.compile(r"\b(?:de |do dia de )?ontem\b")), ("hoje", re.compile(r"\b(?:de |mais cedo )?hoje\b")),
         ("semana", re.compile(r"\b(?:d?n?essa semana|da semana|semana passada|esses dias|ultimos dias)\b")),
         ("mes", re.compile(r"\b(?:d?n?esse mes|do mes|mes passado)\b")))
_FILE_NOISE = set("que eu a o as os de do da dos das no na nos nas em um uma com pra para por mexi mexendo abri salvei fiz baixei usei editei criei tava estava "
                  "chamada chamado sobre nome tem mais recente ultima ultimo meu minha e aquele aquela tirei ai la aqui ver".split())

# ── the video being watched ─────────────────────────────────────────────
_VIDEO_WORD = r"(?:o\s+|esse\s+|este\s+|a\s+|essa\s+)?(?:video|live|filme|serie|episodio)"
_VIDEO_PAUSE = re.compile(rf"(?:pausa|pause|pausar|para|pare|parar)\s+{_VIDEO_WORD}")
_VIDEO_PLAY = re.compile(rf"(?:continua|continue|despausa|despause|volta|solta|toca|da play n[oa]?|play n[oa]?)\s+{_VIDEO_WORD}")
_VIDEO_WHAT = re.compile(r"(?:que|qual)\s+(?:o\s+nome\s+d[eo]\s+|e\s+)?(?:o\s+|esse\s+)?video\s*(?:e\s+esse|esse|ta tocando|que ta tocando|eu to vendo|que eu to vendo)?|que video to vendo")
_NUMBERS = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "cinco": 5, "dez": 10, "quinze": 15, "vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50}
_JUMP = re.compile(rf"(?P<verb>volta|volte|voltar|retrocede|avanca|avance|avancar|adianta|adiante|pula|pule|pular)\s+(?:{_VIDEO_WORD}\s+)?(?:em\s+|mais\s+|uns\s+)?"
                   rf"(?P<amount>\d{{1,3}}|{'|'.join(_NUMBERS)})\s*(?P<unit>s|seg|segs|segundos?|min|mins|minutos?)(?:\s+(?:do|no|n?esse)?\s*(?:video|live|filme))?")

# ── the screen ──────────────────────────────────────────────────────────
_LOOK = re.compile(
    r"\b(?:olha|olhe|ve|veja|le|leia|analisa|analise|explica|explique|enxerga|traduz|traduza|resume|resuma)\b.*\b(?:tela|esse erro|essa mensagem|essa janela|esse aviso)\b"
    r"|\bo que (?:que )?(?:e|significa|quer dizer|diz|ta escrito|esta escrito|tem|aparece|ta aparecendo)\b.*"
    r"\b(?:(?:n?a|minha|nessa|essa) tela|isso aqui|esse erro|essa mensagem|esse aviso|essa janela)\b"
    r"|\b(?:que|qual) erro (?:e|foi) (?:esse|este)\b"
    r"|\b(?:como|consegue)\b.*\b(?:resolv|arrum|corrig|consert)\w*\b.*\b(?:esse erro|isso aqui|esse aviso)\b")

Request = Tuple[str, object]


def _scene(t: str) -> Optional[Request]:
    return next((("scene", name) for name, pattern in _SCENES if pattern.fullmatch(t)), None)


def _theme(t: str) -> Optional[Request]:
    found = _THEME.fullmatch(t) if _THEME_START.match(t) else None
    return ("theme", _THEME_NAMES[found.group(1)]) if found else None


def _manner(t: str) -> Optional[Request]:
    found = _MANNER.fullmatch(t)
    return ("personality", _MANNERS[found.group(1)]) if found else None


def _known_app(name: str) -> bool:
    from ..utils.windows_pc import APP_ALIASES, BROWSER_ALIASES

    return name in APP_ALIASES or name in BROWSER_ALIASES


def _windows(t: str) -> Optional[Request]:
    if _DESKTOP.fullmatch(t):
        return ("windows", [("", "desktop")])
    size = _SIZE.fullmatch(t)
    if size:
        return ("windows", [(size.group("app"), "full" if size.group("verb").startswith("max") else "hidden")])
    plan: List[Tuple[str, str]] = []
    for part in re.split(r"\s+e\s+(?:o\s+|a\s+)?|(?<=esquerda)\s+|(?<=direita)\s+", t):
        found = _PLACE.fullmatch(part)
        if not found:
            return None
        plan.append((found.group("app"), _SPOTS[found.group("spot")]))
    return ("windows", plan) if any(_known_app(app) for app, _spot in plan) else None


def _files(t: str) -> Optional[Request]:
    found = _FIND.fullmatch(t)
    if not found or _ELSEWHERE.search(t):
        return None
    rest, when = found.group("rest"), ""
    for name, pattern in _WHEN:
        if pattern.search(rest):
            rest, when = pattern.sub(" ", rest), name
            break
    opening = found.group("verb").startswith("abr")
    words = tuple(w for w in rest.split() if w not in _FILE_NOISE)
    if found.group("kind") in ("video", "videos") and opening and not when:
        return None  # "abre o vídeo do fulano" is YouTube
    if len(words) > 5 or (not words and not when and "ultim" not in t and "recente" not in t):
        return None
    return ("files", FileQuery(_KIND_WORDS[found.group("kind")], words, when, opening))


def _video(t: str) -> Optional[Request]:
    if _VIDEO_PAUSE.fullmatch(t):
        return ("video", ("pause", 0))
    if _VIDEO_PLAY.fullmatch(t):
        return ("video", ("play", 0))
    if _VIDEO_WHAT.fullmatch(t):
        return ("video", ("what", 0))
    found = _JUMP.fullmatch(t)
    if not found:
        return None
    amount = found.group("amount")
    seconds = (_NUMBERS[amount] if amount in _NUMBERS else int(amount)) * (60 if found.group("unit").startswith("m") else 1)
    return ("video", ("jump", -seconds if found.group("verb").startswith(("volt", "retro")) else seconds))


def parse_life(text: str) -> Optional[Request]:
    """``(what, detail)`` for one of the everyday requests, else None."""
    t = strip_addressing(text)
    if not t or len(t) > 140:
        return None
    for read in (_theme, _manner, _scene, _video, _windows, _files):
        request = read(t)
        if request is not None:
            return request
    return ("look", text.strip()) if _LOOK.search(t) else None


# ── running them ────────────────────────────────────────────────────────
def run_video(action: str, seconds: int, pc) -> str:
    from ..utils.media_sessions import jump_text

    reader = pc.video()
    if reader is None:
        return "Não consigo ver o player desse PC."
    try:
        now = reader.now()
        if now is None:
            return "Não achei nenhum vídeo aberto."
        if action == "what":
            return f"É “{now.title}”" + (f", do canal {now.channel}." if now.channel else ".")
        done = reader.command(action, seconds)
    except Exception as exc:
        debug_log(f"video command failed ({type(exc).__name__})", "reply")
        return "O navegador não respondeu agora."
    if not done:
        return "Esse site não deixa pular por aqui." if action == "jump" else "Esse site não aceitou o comando."
    return {"pause": "Pausei o vídeo.", "play": "Soltei o vídeo."}.get(action) or jump_text(seconds)


def _place_windows(plan, pc) -> str:
    from ..utils.windows_pc import PcControlError

    names = {"left": "na esquerda", "right": "na direita", "top": "em cima", "bottom": "embaixo", "centre": "no meio", "full": "em tela cheia",
             "hidden": "minimizado"}
    if plan == [("", "desktop")]:
        pc.show_desktop()
        return "Pronto, área de trabalho limpa."
    done, missing = [], []
    for app, spot in plan:
        try:
            (done if pc.place_window(app, spot) else missing).append(f"{app.title()} {names[spot]}")
        except PcControlError as exc:
            return str(exc)
    if not done:
        return f"Não achei o {plan[0][0].title()} aberto."
    said = " e ".join(done)
    return f"{said}." if not missing else f"{said}. O outro não está aberto."


def _find(query: FileQuery, pc, tell) -> str:
    found = find_files(query, recent=recent_folder())
    if not found:
        return "Não achei nenhum arquivo assim. Tenta me falar uma palavra do nome."
    if query.open_it and len(found) == 1:
        return "Abri pra você." if pc.open_uri(found[0].path) else "Achei, mas o Windows não conseguiu abrir."
    tell("files", files=[{"name": f.name, "path": f.path, "touched": f.touched} for f in found])
    return "Achei um, clica nele na ilha." if len(found) == 1 else f"Achei {len(found)}, escolhe na ilha."


def run_life(request: Request, cfg, pc, tell: Callable[..., None], save: Callable[[dict], object]) -> str:
    """Do it and say what was done. ``tell`` reaches the island, ``save`` the config file."""
    what, detail = request
    debug_log(f"everyday request: {what}", "reply")
    if what == "scene":
        from ..utils.reminders import ReminderStore, reminders_path

        return run_scene(detail, pc, tell, lambda text, due: ReminderStore(reminders_path(cfg)).add(text, due), datetime.now())
    if what == "theme":
        save({"dxs_island_theme": detail})
        tell("theme", name=detail)
        return f"Ilha no tema {THEMES[detail].lower()}." if detail != "auto" else "A ilha escolhe o tema sozinha."
    if what == "personality":
        save({"dxs_personality": detail})
        return {"mordomo": "Como preferir. O mordomo está de volta.", "zoeiro": "Fechou, chefe. Agora aguenta.",
                "serio": "Certo. Respostas diretas a partir de agora."}[detail]
    if what == "windows":
        return _place_windows(detail, pc)
    if what == "video":
        return run_video(*detail, pc)
    if what == "files":
        return _find(detail, pc, tell)
    tell("look", question=detail)
    return "Deixa eu ver. Confirma na ilha o que eu posso olhar."
