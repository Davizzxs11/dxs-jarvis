"""DXS edition: small tools answered on the PC, without the LLM.

Routines the user teaches, sums and conversions, notes, the Wi-Fi password,
and requests the island carries out (what makes the PC slow, tidying up, the
colour under the mouse, text from the screen, trophies, the look back).
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Callable, Optional, Tuple

from ..debug import debug_log
from ..utils.life_log import CLOTHES_WON, LifeLog, spoken_minutes
from ..utils.routines import RoutineStore, parse_teaching
from ..utils.sums import answer_sum
from .quick_commands import normalise, strip_addressing

Request = Tuple[str, object]

_SHOW = r"(?:me\s+)?(?:mostra|mostre|abre|abra|ve|quais\s+(?:sao\s+)?|cade|lista|liste|ver)?\s*(?:as\s+|os\s+|a\s+|o\s+)?"
_ON = r"(?:mostra|mostre|liga|ligue|volta|poe|coloca|quero)\s+(?:com\s+)?(?:a\s+|o\s+)?"
_OFF = r"(?:esconde|esconda|tira|tire|desliga|desligue|some\s+com)\s+(?:a\s+|o\s+)?"
_NOTE = re.compile(r"^\s*(?:(?:ei|oi|ok)?\s*jarvis\s*,?\s*)?(?:anota|anote|anotar|toma nota|guarda|guarde)\s*(?:a[ií]\s*|pra mim\s*|isso\s*|a[ií]\s*que\s*|que\s*)*"
                   r"(?P<idea>(?:(?:essa|uma|a)\s+)?id[eé]ia\s*(?:de\s+v[ií]deo\s*)?)?[:,]?\s+(?P<text>\S.+)$", re.IGNORECASE | re.DOTALL)
_NOTE_KEEP = re.compile(r"^(?:minha|meu|essa playlist|na |no |o arquivo)", re.IGNORECASE)
_SIMPLE = (
    ("wifi", None, re.compile(r"(?:qual\s+(?:e\s+)?(?:a\s+)?|me\s+(?:passa|fala|mostra)\s+a\s+|mostra\s+a\s+)?senha\s+(?:do|da|desse)\s+(?:wi\s?fi|internet|rede)(?:\s+daqui)?")),
    ("ip", None, re.compile(r"(?:qual\s+(?:e\s+)?(?:o\s+)?)?(?:meu\s+)?ip(?:\s+(?:do|desse|deste)\s+(?:pc|computador))?")),
    ("slow", None, re.compile(r"(?:por\s?que|pq)\s+(?:o\s+|meu\s+)*(?:pc\s+|computador\s+)?(?:ta|esta|tava)\s+(?:tao\s+|muito\s+)?(?:lento|travando|pesado)(?:\s+(?:o\s+|meu\s+)*(?:pc|computador))?"
                              r"|(?:o\s+|meu\s+)*(?:pc|computador)\s+(?:ta|esta)\s+(?:muito\s+)?(?:lento|travando|pesado)|o\s?que\s+(?:ta|esta)\s+(?:pesando|puxando|travando)(?:\s+.{1,30})?")),
    ("broom", None, re.compile(r"(?:faz|faca|fazer)\s+(?:uma\s+)?(?:faxina|limpeza)(?:\s+no\s+(?:pc|computador))?|(?:acha|procura|mostra)\s+(?:os\s+)?arquivos\s+(?:repetidos|duplicados|grandes|maiores)|modo\s+faxina")),
    ("colour", None, re.compile(r"(?:pega|pegar|copia|qual(?:\s+e)?)\s+(?:a\s+|essa\s+|uma\s+)?cor(?:\s+(?:da\s+tela|aqui|disso|e\s+essa))?|(?:abre\s+(?:o\s+)?)?(?:pega\s+cor|conta\s+gotas)|que\s+cor\s+e\s+essa")),
    ("ocr", None, re.compile(r"(?:copia|copiar|pega|pegar|extrai|le)\s+(?:o\s+|esse\s+|um\s+)?texto\s+(?:da|dessa|de\s+uma|nessa|na)\s+(?:tela|imagem|foto)|(?:copia|pega)\s+texto\s+da\s+tela")),
    ("trophies", None, re.compile(_SHOW + r"(?:minhas\s+)?(?:conquistas|trofeus)|" + _SHOW + r"meus\s+trofeus")),
    ("pet", True, re.compile(r"(?:mostra|cade|chama|volta|liga)\s+(?:o\s+)?(?:bichinho|pingo|mascote)")),
    ("pet", False, re.compile(r"(?:esconde|tira|guarda|desliga)\s+(?:o\s+)?(?:bichinho|pingo|mascote)")),
    ("wardrobe", None, re.compile(_SHOW + r"(?:guarda\s+roupa|roupas?|armario|nivel|fase)(?:\s+d[eo]\s+(?:pingo|bichinho))|" + _SHOW + r"guarda\s+roupa")),
    ("wear", "nada", re.compile(r"(?:tira|tire|remove)\s+(?:a\s+roupa|tudo|o\s+chapeu|a\s+fantasia)\s+do\s+(?:pingo|bichinho)")),
    ("tour", None, re.compile(r"(?:me\s+)?(?:mostra|mostre|quero\s+ver|ver|roda|passa)\s+(?:todas\s+)?(?:as\s+|suas\s+)?(?:frescuras?|frescurinhas|animacoes|firulas|novidades)(?:\s+(?:novas|todas))?|(?:modo\s+)?demonstracao")),
    ("sounds", True, re.compile(r"(?:liga|ligue|ativa|volta)\s+(?:os\s+|seus\s+)?sons(?:\s+(?:do\s+jarvis|dxs|da\s+ilha))?")),
    ("sounds", False, re.compile(r"(?:desliga|desligue|desativa|tira|para\s+com)\s+(?:os\s+|seus\s+)?sons(?:\s+(?:do\s+jarvis|dxs|da\s+ilha))?")),
    ("opening", None, re.compile(r"(?:mostra|toca|passa|ver)\s+(?:a\s+)?abertura(?:\s+(?:da\s+)?dxs)?")),
    ("routines", None, re.compile(_SHOW + r"(?:minhas\s+)?rotinas")),
    ("big_lyrics", None, re.compile(_SHOW + r"letra(?:\s+da\s+musica)?\s+(?:grande|gigante|(?:em|na)\s+tela\s+(?:cheia|toda|inteira))")),
    ("dash", None, re.compile(_SHOW + r"(?:painel\s+rapido|central\s+de\s+controle|calendario)")),
    ("fps_test", None, re.compile(r"(?:faz\s+(?:o\s+|um\s+)?|roda\s+(?:o\s+)?|abre\s+(?:o\s+)?)?teste\s+de\s+fps|testa\s+(?:o\s+|meu\s+)?fps|(?:voce\s+)?(?:ta\s+|esta\s+)?(?:pesando|tirando\s+fps)(?:\s+(?:no|do)\s+(?:meu\s+)?jogo)?")),
    ("desk", ("dxs_bar", True), re.compile(_ON + r"barra(?:\s+(?:do\s+topo|de\s+cima|dxs|do\s+jarvis))?")),
    ("desk", ("dxs_bar", False), re.compile(_OFF + r"barra(?:\s+(?:do\s+topo|de\s+cima|dxs|do\s+jarvis))?")),
    ("desk", ("dxs_dock", True), re.compile(_ON + r"doc(?:k|a)?")),
    ("desk", ("dxs_dock", False), re.compile(_OFF + r"doc(?:k|a)?")),
    ("desk", ("dxs_hide_taskbar", False), re.compile(_ON + r"barra\s+(?:de\s+tarefas|do\s+windows)")),
    ("desk", ("dxs_hide_taskbar", True), re.compile(_OFF + r"barra\s+(?:de\s+tarefas|do\s+windows)")),
)
_FORGET = re.compile(r"(?:esquece|esqueca|apaga|apague|remove|exclui|tira)\s+a\s+rotina\s+(?:do\s+|da\s+|de\s+)?(?P<phrase>.+)")
_NOTES = re.compile(_SHOW + r"(?:minhas\s+)?(?P<kind>anotacoes|notas|ideias)(?:\s+(?:de\s+video\s*)?(?:sobre|de|do|da)?\s*(?P<about>.+))?"
                    r"|o\s?que\s+(?:e\s+que\s+)?eu\s+(?:tinha\s+)?(?:anotei|anotado|escrevi)(?:\s+(?:sobre|de|do|da)\s+(?P<other>.+))?")
_PLAYED = re.compile(r"(?:quanto\s+tempo|quanto|quantas\s+horas)\s+(?:e\s+que\s+)?eu\s+(?:ja\s+)?joguei(?:\s+(?P<when>hoje|ontem|(?:n?essa\s+)?semana|(?:n?esse|n?este)\s+mes))?"
                     r"|(?:quanto\s+tempo|quanto|quantas\s+horas)\s+joguei(?:\s+(?P<when2>hoje|ontem|(?:n?essa\s+)?semana|(?:n?esse|n?este)\s+mes))?")
_RECAP = re.compile(r"(?:mostra|quero|faz|ver|me\s+mostra)?\s*(?:a\s+)?(?:minha\s+)?retrospectiva(?:\s+(?:do|desse)\s+(?P<when>mes(?:\s+passado)?|ano))?")
_IDEAS = re.compile(r"(?:me\s+)?(?:da|de|manda|sugere|quero|gera)\s+(?:umas\s+|algumas\s+|\d+\s+)?ideias?\s+(?:de|pra|para)\s+(?:um\s+)?(?:videos?|live|conteudo|canal)(?:\s+(?:pro|para\s+o|do)\s+(?:meu\s+)?canal)?"
                    r"(?:\s+(?:sobre|de|do|da)\s+(?P<about>.+))?")
_TITLES = re.compile(r"(?:me\s+)?(?:faz|faca|cria|gera|escreve|da|manda|quero)\s+(?:o\s+|um\s+|uns\s+)?titulos?(?:\s+(?:e\s+)?(?:a\s+)?descricao)?(?:\s+(?:e\s+)?(?:as\s+)?tags)?"
                     r"\s+(?:pro|para\s+o|pra|para|do|de)\s+(?:um\s+|meu\s+)?video\s+(?:sobre\s+|de\s+|do\s+|da\s+|que\s+)?(?P<about>.+)")
_WEAR = re.compile(r"(?:poe|ponha|bota|bote|coloca|coloque|veste|vista)\s+(?:os?\s+|as?\s+|uma?\s+|roupa\s+(?:de\s+)?)*(?P<what>.+?)\s+(?:no|na\s+cabeca\s+do)\s+(?:pingo|bichinho)")
# as spoken -> key of the wardrobe
_CLOTHES = {"automatica": "auto", "fone": "fone", "oculos": "oculos", "capacete": "capacete", "gorro": "gorro", "touca": "gorro", "cartola": "cartola", "chapeu": "cartola",
            "coroa": "coroa", "capa": "capa", "cabelo de fogo": "chama", "fogo": "chama", "aureola": "aureola"}
# What stays out of the conversation kept for the hosted model.
_LOCAL_ONLY = {"note", "notes", "note_gone", "wifi", "ip", "teach", "routines", "forget"}
_ISLAND = {"slow": "Já vou ver o que está puxando.", "broom": "Deixa eu dar uma olhada nas suas pastas.", "colour": "Clica na cor que você quer.",
           "ocr": "Marca com o mouse o pedaço que tem o texto.", "trophies": "Olha suas conquistas na ilha.", "opening": "Luz, câmera…", "wardrobe": "Olha o guarda-roupa dele.", "tour": "Senta que lá vem. Dura um minutinho.",
           "big_lyrics": "Luzes baixas, é com você.", "dash": "Tá na mão.", "fps_test": "Bora medir. Te mostrei os passos na ilha."}
_DESK = {("dxs_bar", True): "Barra no topo.", ("dxs_bar", False): "Tirei a barra do topo.", ("dxs_dock", True): "O dock tá embaixo.", ("dxs_dock", False): "Tirei o dock.",
         ("dxs_hide_taskbar", True): "Escondi. Encosta o mouse embaixo que ela aparece.", ("dxs_hide_taskbar", False): "A barra do Windows voltou."}


def _original_tail(text: str, plain_tail: str) -> str:
    """The last words of ``text`` as the user wrote them."""
    words = re.findall(r"\S+", text)
    count = len(plain_tail.split())
    tail = " ".join(words[-count:]).strip(" ?!.")
    return tail if normalise(tail) == plain_tail else plain_tail


def parse_tool(text: str, routines: Optional[RoutineStore] = None) -> Optional[Request]:
    """``(what, detail)`` for one of the tools, else None."""
    if not text or len(text) > 1200:
        return None
    lesson = parse_teaching(text)
    if lesson:
        return ("teach", lesson)
    t = strip_addressing(text)
    for what, detail, pattern in _SIMPLE:
        if pattern.fullmatch(t):
            return (what, detail)
    note = _NOTE.match(text)
    if note and not _NOTE_KEEP.match(note.group("text")):
        return ("note", (note.group("text").strip(), "ideia" if note.group("idea") else "nota"))
    if not t or len(t) > 220:
        return None
    for what, pattern in (("forget", _FORGET), ("ideas", _IDEAS), ("titles", _TITLES), ("notes", _NOTES), ("played", _PLAYED), ("recap", _RECAP)):
        found = pattern.fullmatch(t)
        if not found:
            continue
        said = found.groupdict()
        if what == "forget":
            return (what, said["phrase"])
        if what in ("ideas", "titles"):
            return (what, _original_tail(text, said["about"]) if said["about"] else "")
        if what == "notes":
            return (what, (said["about"] or said["other"] or "", "ideia" if said["kind"] == "ideias" else ""))
        return (what, said.get("when") or said.get("when2") or "")
    found = _WEAR.fullmatch(t)
    if found:
        said = found.group("what")
        key = next((key for word, key in _CLOTHES.items() if said.startswith(word)), None)
        if key:
            return ("wear", key)
    answer = answer_sum(text)
    if answer:
        return ("sum", answer)
    known = (routines or RoutineStore()).find(text, strip_addressing)
    return ("routine", known) if known else None


def stays_here(text: str) -> bool:
    """True when a request must not join the conversation sent to the hosted model."""
    request = parse_tool(text)
    return bool(request and request[0] in _LOCAL_ONLY)


def _understood(step: str) -> bool:
    from ..dxs import is_private_order
    from .quick_commands import parse_close, parse_command, parse_web
    from .quick_life import parse_life

    if is_private_order(step):
        return False
    return any(read(step) is not None for read in (parse_life, parse_close, parse_web, parse_command))


def _dates(when: str, today: date) -> Tuple[date, date, str]:
    if "ontem" in when:
        return today - timedelta(days=1), today - timedelta(days=1), "ontem"
    if "hoje" in when:
        return today, today, "hoje"
    if "mes" in when:
        return today.replace(day=1), today, "esse mês"
    return today - timedelta(days=6), today, "nos últimos 7 dias"


def _played(when: str, log: LifeLog) -> str:
    first, last, said = _dates(when, date.today())
    data = log.between(first, last)
    games = data.get("jogo_por")
    if not games:
        return f"Não vi nenhum jogo aberto {said}. Eu conto o que roda pela Steam, Epic, Riot e outras lojas, com o Jarvis ligado."
    top = ", ".join(f"{name}: {spoken_minutes(minutes)}" for name, minutes in games.most_common(3))
    return f"Você jogou {spoken_minutes(data['jogo'])} {said}. {top}."


def run_tool(request: Request, tell: Callable[..., None], save: Callable[[dict], object], do_step: Callable[[str], Optional[str]],
             data_dir=None) -> str:
    """Do it and say what was done. ``do_step`` runs one step of a routine."""
    from pathlib import Path

    from ..utils import dxs_stores
    from ..utils.dxs_stores import NoteStore

    base = Path(data_dir) if data_dir else dxs_stores.data_dir()
    what, detail = request
    debug_log(f"tool request: {what}", "reply")
    routines, notes, log = RoutineStore(base / "rotinas.json"), NoteStore(base / "anotacoes.json"), LifeLog(base / "vida.json")
    if what == "sum":
        return str(detail)
    if what == "teach":
        phrase, steps = detail
        unknown = [step for step in steps if not _understood(step)]
        if not steps or unknown:
            return (f"Não entendi o passo “{unknown[0]}”. Usa pedidos que eu faço no PC, tipo abrir programa, tocar música, modo jogo ou tema."
                    if unknown else "Me fala também o que eu faço quando ouvir isso.")
        routines.teach(phrase, steps, strip_addressing)
        log.add("rotinas")
        return f"Aprendi. Quando você falar “{phrase}”, eu faço {len(steps)} coisa{'s' if len(steps) != 1 else ''}."
    if what == "routine":
        failed = [step for step in detail.steps if not do_step(step)]
        return "Prontinho, tudo feito." if not failed else f"Fiz, menos “{failed[0]}”."
    if what == "routines":
        known = routines.all()
        if not known:
            return "Você ainda não me ensinou nenhuma. Fala assim: quando eu falar cheguei, abre o Spotify e toca minhas curtidas."
        tell("lines", title="Suas rotinas", text="É só falar a frase", items=[[r.phrase, ", ".join(r.steps)] for r in known])
        return f"Você tem {len(known)}, estão na ilha."
    if what == "forget":
        return "Esqueci essa rotina." if routines.forget(str(detail), strip_addressing) else "Não achei essa rotina. Fala “minhas rotinas” pra ver a lista."
    if what == "note":
        text, kind = detail
        notes.add(text, kind)
        log.add("anotacoes")
        return "Ideia guardada." if kind == "ideia" else "Anotado."
    if what == "notes":
        query, kind = detail
        found = notes.find(query, kind)
        if not found:
            return "Não achei nada anotado sobre isso." if query else "Você ainda não anotou nada. Fala “anota aí” e o que quiser."
        tell("notes", ids=[n.id for n in found[:30]])
        return f"Achei {len(found)}, estão na ilha."
    if what == "wifi":
        tell("wifi")
        return "Mostrei na ilha."
    if what == "ip":
        from ..utils.wifi import local_address

        address = local_address()
        return f"O IP desse PC na rede é {address}." if address else "Esse PC está sem rede agora."
    if what == "played":
        return _played(str(detail), log)
    if what == "recap":
        tell("recap", when=str(detail))
        return "Montando sua retrospectiva."
    if what in ("ideas", "titles"):
        if what == "titles" and not detail:
            return "Sobre o que é o vídeo?"
        tell("create", what=what, about=str(detail))
        return "Tô pensando, já aparece na ilha."
    if what == "pet":
        save({"dxs_pet": bool(detail)})
        tell("choices")
        return "O Pingo tá aqui." if detail else "O Pingo foi descansar."
    if what == "desk":
        save({detail[0]: detail[1]})
        tell("choices")
        return _DESK[detail]
    if what == "sounds":
        save({"dxs_sounds": bool(detail)})
        tell("choices")
        return "Sons ligados." if detail else "Tirei os sons."
    if what == "wear":
        needed = CLOTHES_WON.get(str(detail))
        trophy = next((trophy for trophy, day, _ in log.trophies() if trophy.key == needed and not day), None)
        if trophy is not None:
            return f"Essa ele ainda não tem. Vem com a conquista “{trophy.title}”: {trophy.text.lower()}."
        save({"dxs_pet_wear": str(detail)})
        tell("choices")
        return "Ficou uma graça." if detail != "nada" else "Pronto, tirei."
    tell(what)
    return _ISLAND[what]
