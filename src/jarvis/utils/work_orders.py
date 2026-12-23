"""Work orders ("ordens de serviço"): understanding the request on this PC.

Requests such as "encerra a O.S. 12345" or "abre uma O.S. pro 6000" name
equipment and orders of the user's company, so they are recognised here with
plain rules and never reach a hosted model, the dialogue memory or the diary.
The feature only exists while the user's private site script is installed
(see ``desktop_app/order_bridge.py``).
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Optional, Tuple

from ..reply.quick_commands import normalise

DXS_ORDER_PREFIX = "__DXS_ORDER__:"
SCRIPT_NAME = "sistema-os.user.js"

ACTIONS = ("consultar", "listar", "abrir", "encerrar", "executar", "servico", "anotar", "ajuda")


def site_script_path(data_dir: Optional[Path] = None) -> Path:
    """Where the private site script lives, next to the other DXS data."""
    if data_dir is None:
        from .dxs_stores import tasks_path

        data_dir = Path(tasks_path()).parent
    return Path(data_dir) / SCRIPT_NAME


def orders_enabled(data_dir: Optional[Path] = None) -> bool:
    try:
        return site_script_path(data_dir).is_file()
    except Exception:
        return False


# Invisible characters the private script adds to the title of every page of the company's system.
PRIVATE_MARK = "\u2063\u2064\u2063"


def private_window_words(data_dir: Optional[Path] = None) -> List[str]:
    """Words of the ``dxs-janelas`` line of the private script: titles that must never reach a hosted model."""
    try:
        found = re.search(r"^// dxs-janelas:\s*(.+)$", site_script_path(data_dir).read_text(encoding="utf-8"), re.MULTILINE)
    except (OSError, UnicodeDecodeError):
        return []
    from .windows_pc import normalise_name

    return [word for word in (normalise_name(part) for part in found.group(1).split(",")) if word] if found else []


def newest_download(folder: Path) -> Optional[Path]:
    """The newest copy of the script in ``folder``; browsers add " (1)" to repeated names."""
    stem = SCRIPT_NAME.partition(".")[0]
    try:
        copies = [f for f in folder.glob(f"{stem}*.js") if f.is_file()]
        return max(copies, key=lambda f: f.stat().st_mtime, default=None)
    except OSError:
        return None


def script_version(path: Path) -> tuple:
    """The ``dxs-versao`` of a script as numbers; empty when there is none."""
    try:
        found = re.search(r"^// dxs-versao:\s*([\d.]+)", Path(path).read_text(encoding="utf-8"), re.MULTILINE)
    except (OSError, UnicodeDecodeError):
        return ()
    return tuple(int(part) for part in found.group(1).split(".") if part) if found else ()


def install_site_script(source: Path, data_dir: Optional[Path] = None) -> Path:
    """Copy the private script to the data folder, unless a newer one is there. Raises ValueError for another file."""
    text = Path(source).read_text(encoding="utf-8")
    if "==UserScript==" not in text or "__BASE__" not in text or "dxs-home:" not in text:
        raise ValueError("Ele não parece ser o arquivo do sistema de O.S.")
    target = site_script_path(data_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    if script_version(source) >= script_version(target):
        target.write_text(text, encoding="utf-8")
    return target


@dataclass
class OrderRequest:
    """What was asked. ``fields`` holds what was said, as codes and text."""

    action: str
    number: str = ""
    year: str = ""
    fields: Dict[str, str] = field(default_factory=dict)

    def to_line(self) -> str:
        return DXS_ORDER_PREFIX + json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_line(cls, line: str) -> Optional["OrderRequest"]:
        try:
            data = json.loads(line[len(DXS_ORDER_PREFIX):])
            if data["action"] not in ACTIONS:
                return None
            return cls(str(data["action"]), str(data.get("number") or ""), str(data.get("year") or ""),
                       {str(k): str(v) for k, v in (data.get("fields") or {}).items()})
        except (ValueError, KeyError, TypeError, AttributeError):
            return None


# "O.S." however it was typed or heard. A bare "os" is also the article, so it only counts next to a
# number, after "a/uma/da/na", in capitals, or when the verb has nothing else to act on.
_DOTTED = re.compile(r"\b[oO]\s?\.\s?[sS]\b\.?")
_CAPITALS = re.compile(r"\bO\.?S\b")
_SPACED = re.compile(r"\bo s\b")  # "o s", "O/S", "ó.s."
_VERBS = r"(?:abr[aei]r?|cri[ae]r?|ger[ae]r?|encerr[ae]r?|fech[ae]r?|finaliz[ae]r?|consult[ae]r?|mostr[ae]r?|nova)"
_FULL = re.compile(r"\bordem\s+(?:de\s+)?servicos?\b|\bordens\s+(?:de\s+)?servicos?\b|\bordem\s+(?:n(?:umero|o)?\s+)?(?=\d{4,}\b)"
                   rf"|(?<=\babrir )ordem$|\b(?:um|uma|nova)\s+ordem(?=\s*$|\s+(?:para|pra|pro|no|na|do|da|corretiva|preventiva)\b)")
_ARTICLE = re.compile(r"\b(?:a|um|uma|da|na|nova|essa|esta|minha)\s+(?:os|oss|oes)\b")
_SEVERAL = re.compile(r"\b(?:as|umas|das|nas)\s+os\b")
_ALONE = re.compile(rf"\b{_VERBS}\s+os(?=\s*$|\s+(?:agora|por favor)\b|\s+(?:corretiva|preventiva)\b|\s+(?:para|pra|pro|no|na|do|da|em)\b.*\d{{2,}})")
_NUMBERED = re.compile(r"\bos\s+(?:n(?:umero|o)?\s+)?\d{4,}\b")

_OPEN = re.compile(r"\b(?:abre|abra|abrir|cria|crie|criar|nova|gera|gerar|lanca|lancar|registra|registrar)\b")
_CLOSE = re.compile(r"\b(?:encerra|encerre|encerrar|fecha|feche|fechar|finaliza|finalize|finalizar|baixa|conclui|concluir|"
                    r"termina|terminar)\b")
_RUN = re.compile(r"\b(?:executa|execute|executar|marca|marque|marcar|resolve|resolver)\b.*\b(?:servicos?|executados?|pendentes?)\b")
_PUT = (r"(?:coloca|coloque|colocar|poe|ponha|adiciona|adicione|adicionar|inclui|inclua|incluir|lanca|lance|lancar|bota|bote|"
        r"acrescenta|acrescente|insere|insira)")
_ADD = re.compile(rf"\b{_PUT}\b.*\bservico\b")
# "abre uma os ... e coloca o serviço ...": still one new order. "abre a os 12345 e coloca ..." is about that one.
_NEW = re.compile(r"\b(?:abre|abra|abrir|cria|crie|criar|gera|gerar|nova)\s+(?:(?:a|o|um|uma|nova|outra|pra mim|para mim|ai)\s+)*os\b(?!\s+(?:n(?:umero|o)?\s+)?\d)")
# "coloque o serviço solicitado" with nothing after it only repeats what was said
_FILLER = re.compile(rf"\b(?:e\s+)?{_PUT}\s+(?:(?:o|um|esse|este)\s+)?servico(?:\s+solicitado)?(?=\s*(?:virgula\b|$))")
_LIST = re.compile(r"\b(?:abertas?|pendentes?|em execucao)\b")


def mentions_order(text: str) -> bool:
    plain = normalise(text)
    return bool(_DOTTED.search(text or "") or _CAPITALS.search(text or "")
                or any(said.search(plain) for said in (_SPACED, _FULL, _ARTICLE, _SEVERAL, _ALONE, _NUMBERED)))


def is_clear_request(text: str) -> bool:
    """True for something to do with an order, not a passing mention or an operating system."""
    request = parse_order(text)
    if request is None or request.action == "ajuda":
        return False
    heard, plain = normalise(text), _prepare(text)
    if _DOTTED.search(text) or any(said.search(heard) for said in (_SPACED, _FULL, _ALONE, _NUMBERED)):
        return True
    return not _SEVERAL.search(heard) and any(verb.search(plain) for verb in (_OPEN, _CLOSE, _RUN, _ADD))


def _prepare(text: str) -> str:
    """Accent-free text with "O.S." as ``os`` and 12.345 as 12345. Slashes and colons stay."""
    t = _DOTTED.sub(" os ", text or "")
    t = re.sub(r"(?<=\d)[.](?=\d{3}\b)", "", t)
    t = re.sub(r"(\d{1,2})\s*(?:h|:)\s*(\d{2})\b", r"\1h\2", t)
    t = t.replace("/", " barra ")
    t = _SPACED.sub(" os ", _FULL.sub(" os ", normalise(t)))
    t = re.sub(r"\b(um|uma|a|nova|da|na) (?:oss|oes)\b", r"\1 os", t)
    return re.sub(r"\s+", " ", t).strip()


def parse_moment(plain: str, now: datetime) -> Optional[datetime]:
    """"às 15:30", "ontem às 17h", "22/12 às 8h": a past moment, or None when none was said."""
    clock = re.search(r"\b(?:as|a|de|umas)\s+(\d{1,2})(?:h(\d{2})?| horas?)\b|\b(\d{1,2})h(\d{2})?\b", plain)
    day = re.search(r"\b(?:dia\s+)?(\d{1,2}) barra (\d{1,2})(?: barra (\d{4}))?\b", plain)
    moment = now
    if day:
        try:
            moment = now.replace(year=int(day.group(3) or now.year), month=int(day.group(2)), day=int(day.group(1)))
        except ValueError:
            return None
        if not day.group(3) and moment > now + timedelta(days=1):
            moment = moment.replace(year=moment.year - 1)
    elif re.search(r"\bontem\b", plain):
        moment = now - timedelta(days=1)
    elif not clock:
        return None
    if clock:
        hour, minute = int(clock.group(1) or clock.group(3)), int(clock.group(2) or clock.group(4) or 0)
        if hour > 23 or minute > 59:
            return None
        moment = moment.replace(hour=hour, minute=minute, second=0)
    return moment


_CODES = (
    ("condutor", re.compile(r"\b(?:condutor|motorista|operador|funcionario|matricula|cracha)\s+(?:n(?:umero|o)?\s+)?(\d{2,7})\b")),
    ("box", re.compile(r"\b(?:box|setor)\s+(?:inicial\s+)?(\d{1,4})\b")),
    ("tipo", re.compile(r"\btipo\s+(\d{1,3})\b")),
    ("km", re.compile(r"\b(?:km|quilometragem|horimetro)\s+(\d{1,8})\b")),
    ("km", re.compile(r"\b(\d{2,8})\s*km\b")),
    ("equipamento", re.compile(r"\b(?:equipamento|frota|prefixo|veiculo|carro|caminhao|trator|maquina)\s+(?:n(?:umero|o)?\s+)?(\d{1,6})\b")),
)


# "serviço trocar óleo, motivo corretiva": each name runs until the next comma or known word
_STOP = (r"(?=\s*(?:virgula|$|\b(?:e\s+)?(?:motivo|causa|destino|condutor|motorista|operador|box|setor|equipamento|frota|km|tipo|servico|"
         r"no campo|na oficina|(?:na|no|a|da) os|corretiva|preventiva|por|foi|ontem|hoje|agora|" + _PUT + r"|as \d{1,2}|(?:pr[oa]|para o) \d{2,6})\b))")
_VERB = r"\b(?!(?:abrir|criar|gerar|registrar)\b)[a-z]{3,}[aei]r\b"
_NAMES = {key: re.compile(rf"\b(?:{words})\s+(?:solicitado\s+|inicial\s+|e\s+|de\s+|o\s+|a\s+)*(?!virgula|(?:na|no|a|da) os\b)(\S.*?)"
                          + (rf"(?:{_STOP}|(?=\s+{_VERB}))" if key == "box" else _STOP))
          for key, words in (("servico", "servico"), ("motivo", "motivo"), ("causa", "causa"), ("destino", "destino"),
                             ("condutor", "condutor|motorista|operador"), ("box", "box|setor|oficina(?= d[eo] )"))}
# "... para o" left at the end of a name when the next field starts
_LOOSE_END = re.compile(r"(?:\s+(?:pr[oa]|para|no|na|do|da|de|e|o|a|com))+$")

# "abre uma O.S. pro 6000 trocar mangueira": the work said right after the equipment, or before it
_WORK_AFTER = re.compile(r"\b\d{1,6}\s+(?:virgula\s+)?(?:(?:pr[oa]|para|com|de|e)\s+)?(?=(?!(?:virgula|pr[oa]|para|agora|hoje|ontem|urgente|dia|as|por|foi|km|na|no|"
                         r"em|e|condutor|motorista|operador|box|setor|oficina|tipo|corretiva|preventiva|revisao|vistoria|servico|motivo|causa|destino)\b)[a-z]{4,})")
_WORK_BEFORE = re.compile(r"\bos\s+(?:(?:pr[oa]|para|de|com)\s+)?(?=" + _VERB + ")")
_WORK_LATER = re.compile(r"\b\d{1,6}\b.*?\s(?=" + _VERB + ")")


# "corretiva vazamento" or "por vazamento": the reason and the cause, said without naming the fields
_NOT_A_CAUSE = (r"(?!(?:virgula|favor|pr[oa]|para|por|no|na|do|da|de|em|e|a|o|os|as|um|uma|condutor|motorista|operador|box|setor|equipamento|frota|"
                r"km|tipo|servico|motivo|causa|destino|ontem|hoje|dia|feito|feita)\b)")
_REASON = re.compile(r"\b(corretiva(?:\s+(?:de\s+)?emergencia)?|preventiva)\b(?:\s+(?:por\s+|de\s+|com\s+)?" + _NOT_A_CAUSE + r"([a-z]+))?")
_CAUSE = re.compile(r"\b(?:por|foi)\s+(?:(?:causa|conta)\s+d[eoa]\s+)?" + _NOT_A_CAUSE + r"([a-z]+)")


def parse_names(prepared: str) -> Dict[str, str]:
    """Codes or names said for the fields that the system can look up."""
    found = {key: pattern.search(prepared) for key, pattern in _NAMES.items()}
    names = {key: _LOOSE_END.sub("", m.group(1).strip()) for key, m in found.items() if m}
    if "servico" not in names:
        return names
    # What follows the service is about it; before it, "corretiva" may only be the type of the order
    after = prepared[found["servico"].start():]
    reason, cause = _REASON.search(after) or _REASON.search(prepared), _CAUSE.search(after)
    if reason:
        names.setdefault("motivo", reason.group(1).replace(" de ", " "))
    said = (reason and reason.group(2)) or (cause and cause.group(1))
    if said:
        names.setdefault("causa", said)
    return names


# "prognóstico trocar a mangueira", "nas observações da O.S. 12345 trocar a mangueira"
_NOTE_WORD = r"(?:progn[oó]sticos?|diagn[oó]sticos?|observa[cç](?:[aã]o|[oõ]es))"
_NOTE = re.compile(rf"(?i)\b{_NOTE_WORD}\b")
_NOTE_ORDER = re.compile(r"(?i)\b(?:[nd]?[ao]\s+)?(?:o\s?\.?\s?s\b\.?|ordem(?:\s+de\s+servi[cç]o)?)\s*(?:n[uú]mero\s+)?\d[\d.]*(?:/\d{4})?")
_NOTE_LEAD = re.compile(rf"(?i)^(?:[\s:,\"“]+|(?:é|eh|e|com|que|como|de|do|da|o|a|os|as|em|n[ao]s?)\s+|{_NOTE_WORD}\b)+")
_NOTE_END = re.compile(r"(?i)[,;]|\s+(?:e\s+)?(?:(?:o|a|no|na|com|para o|pro)\s+)?(?:condutor|motorista|operador|box|setor|tipo|km|servi[cç]o|motivo|causa|coloque|coloca)\b")
_NOTE_BEFORE = re.compile(r"(?i)[\s,]*\b(?:e\s+)?(?:coloca|coloque|colocar|p[oõ]e|ponha|adiciona|adicione|bota|bote|escreve|escreva|anota|anote|inclui|inclua|com)?"
                          r"\s*(?:(?:o|a|os|as|um|uma|l[aá]|em|n[ao]s?)\s+)*$")


def split_note(text: str) -> Tuple[str, str]:
    """``(text without it, note)``: what goes in the order's own notes, in the user's spelling."""
    found = _NOTE.search(text or "")
    if not found:
        return text, ""
    before, after = text[:found.start()], text[found.end():]
    order = _NOTE_ORDER.search(after)
    if order:
        before, after = _NOTE_BEFORE.sub("", before) + " " + order.group(0), after[:order.start()] + after[order.end():]
    else:
        before = _NOTE_BEFORE.sub("", before)
    after = _NOTE_LEAD.sub("", after)
    end = _NOTE_END.search(after)
    note, rest = (after[:end.start()], after[end.start():]) if end else (after, "")
    return f"{before}, {rest.lstrip(' ,;')}".strip(" ,"), note.strip(" .\"”")


def parse_order(text: str, now: Optional[datetime] = None) -> Optional[OrderRequest]:
    """The request about a work order, ``ajuda`` when it is one but unclear, or None."""
    if not mentions_order(text):
        return None
    text, note = split_note(text)
    request = _parse_request(text, now) or OrderRequest("ajuda")
    if note and request.action in ("consultar", "abrir", "servico"):
        action = "anotar" if request.action == "consultar" else request.action
        request = OrderRequest(action, request.number, request.year, {**request.fields, "prognostico": note})
    return request


def _parse_request(text: str, now: Optional[datetime] = None) -> Optional[OrderRequest]:
    now = now or datetime.now()
    with_commas = _prepare((text or "").replace(",", " virgula "))
    plain = _prepare(text)
    opening_new = bool(_NEW.search(plain))
    adding = bool(_ADD.search(plain)) and not opening_new
    if opening_new:
        with_commas, plain = _FILLER.sub("", with_commas).strip(), _FILLER.sub("", plain).strip()
    closing = bool(_CLOSE.search(plain)) and not adding
    reason = re.search(r"\b(?:justificativa|motivo|porque)\s+(.+)$", plain) if closing else None
    said: Dict[str, str] = {}
    if reason:  # keep the user's own spelling
        original = re.search(r"(?i)\b(?:justificativa|motivo|porque)\b[\s:,]+(.+)$", text or "")
        said["justificativa"] = (original.group(1) if original else reason.group(1)).strip().rstrip(".")
        plain = plain[:reason.start()].strip()
    codes = re.sub(r"\bservico\s+(?:solicitado\s+)?\d+\b", " ", plain)  # not the number of the order
    for name, pattern in _CODES:
        found = None if name in said else pattern.search(codes)
        if found:
            said[name] = found.group(1)
            codes = (codes[:found.start()] + " " + codes[found.end():]).strip()
    moment = parse_moment(plain, now)
    if moment is not None:
        said["data"] = moment.strftime("%d/%m/%Y %H:%M:%S")
    if re.search(r"\bcampo\b", plain):
        said["local"] = "Campo"
    elif re.search(r"\boficina\b", plain):
        said["local"] = "Oficina"
    if "tipo" not in said:
        for word in ("corretiva", "preventiva", "revisao", "vistoria"):
            if word in plain:
                said["tipo_nome"] = word

    number = year = ""
    found = re.search(r"\b(20\d{2}) barra (\d{1,7})\b", codes)
    if found:
        year, number = found.groups()
    else:
        found = (re.search(r"\bos\s+(?:n(?:umero|o)?\s+)?(\d{1,7})(?: barra (20\d{2}))?\b(?!h)", codes)
                 or re.search(r"\b(\d{4,7})(?: barra (20\d{2}))?\b", codes))
        if found:
            number, year = found.group(1), found.group(2) or ""

    if adding:
        names = parse_names(with_commas)
        fields = {key: names[key] for key in ("servico", "motivo", "causa", "destino") if key in names}
        return OrderRequest("servico", number, year, fields) if number else OrderRequest("ajuda")
    if _RUN.search(plain):
        return OrderRequest("executar", number, year) if number else OrderRequest("ajuda")
    if closing:
        fields = {k: said[k] for k in ("data", "justificativa") if k in said}
        return OrderRequest("encerrar", number, year, fields) if number else OrderRequest("ajuda")
    opening = _OPEN.search(plain)
    # "abre a OS 12345" shows that order; "abre uma OS pro 6000" makes a new one
    if opening and not re.search(r"\b(?:a|essa|esta|da) os (?:n(?:umero|o)? )?\d", plain) \
            and not re.search(r"\b(?:abrir?|abre) os \d", plain):
        if "equipamento" not in said:
            target = re.search(r"\b(?:pro|pra|para|no|na|do|da|ao)\s+(?:o |a )?(\d{1,6})\b", codes) or re.search(r"\b(\d{3,6})\b", codes)
            if target:
                said["equipamento"] = target.group(1)
        if not re.search(r"\bservico\b", with_commas):
            work = _WORK_BEFORE.search(with_commas) or _WORK_AFTER.search(with_commas) or _WORK_LATER.search(with_commas)
            if work:
                with_commas = f"{with_commas[:work.end()]}servico {with_commas[work.end():]}"
        for key, name in parse_names(with_commas).items():
            said.setdefault(key, name)
        return OrderRequest("abrir", fields=said)
    if _LIST.search(plain) or "equipamento" in said:
        code = said.get("equipamento") or (re.search(r"\b(\d{1,6})\b", codes) or [None, ""])[1]
        if code:
            return OrderRequest("listar", fields={"equipamento": code})
    if number:
        return OrderRequest("consultar", number, year)
    return OrderRequest("ajuda")


NOT_CONNECTED = "O sistema de O.S. ainda não está ligado. Clica em Ligar agora, aí na ilha."
HELP = "Me fala o número. Exemplos: “consulta a O.S. 1234”, “encerra a O.S. 1234” ou “abre uma O.S. pro 567”."
