"""Sums, percentages and conversions answered on the PC (DXS edition).

Only the exchange rate needs the network (the same daily reference the briefing
uses). Everything else is arithmetic on numbers written the Brazilian way.
"""

from __future__ import annotations

import ast
import operator
import re
import unicodedata
from typing import Callable, Optional

_NUMBER = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?"
_LEAD = re.compile(r"^(?:(?:ei |oi )?jarvis[ ,]*)?(?:quanto (?:e|da|fica|sao|vale|custa|ta|esta)|calcula|calcule|converte|converta|faz a conta(?: de)?|quantos? (?:sao|e|da))\s+(?:que\s+(?:e|da)\s+)?")
_WORDS = ((r"\bmais\b", "+"), (r"\bmenos\b", "-"), (r"\b(?:vezes|multiplicado por|x)\b", "*"), (r"\b(?:dividido (?:por|pra|para)|sobre)\b", "/"),
          (r"\belevado a\b", "**"), (r"÷", "/"), (r"×", "*"), (r"\^", "**"))
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow,
        ast.USub: operator.neg, ast.UAdd: operator.pos}
# unit -> (kind, how much of the base unit)
_UNITS = {
    **dict.fromkeys(("km", "quilometro", "quilometros"), ("comprimento", 1000.0)), **dict.fromkeys(("m", "metro", "metros"), ("comprimento", 1.0)),
    **dict.fromkeys(("cm", "centimetro", "centimetros"), ("comprimento", 0.01)), **dict.fromkeys(("mm", "milimetro", "milimetros"), ("comprimento", 0.001)),
    **dict.fromkeys(("milha", "milhas"), ("comprimento", 1609.344)), **dict.fromkeys(("polegada", "polegadas"), ("comprimento", 0.0254)),
    **dict.fromkeys(("pe", "pes"), ("comprimento", 0.3048)),
    **dict.fromkeys(("kg", "quilo", "quilos"), ("peso", 1.0)), **dict.fromkeys(("g", "grama", "gramas"), ("peso", 0.001)),
    **dict.fromkeys(("tonelada", "toneladas"), ("peso", 1000.0)), **dict.fromkeys(("libra", "libras"), ("peso", 0.45359237)),
    **dict.fromkeys(("litro", "litros", "l"), ("volume", 1.0)), **dict.fromkeys(("ml", "mililitro", "mililitros"), ("volume", 0.001)),
    **dict.fromkeys(("galao", "galoes"), ("volume", 3.785411784)),
    **dict.fromkeys(("hora", "horas"), ("tempo", 60.0)), **dict.fromkeys(("minuto", "minutos"), ("tempo", 1.0)),
    **dict.fromkeys(("segundo", "segundos"), ("tempo", 1 / 60)), **dict.fromkeys(("dia", "dias"), ("tempo", 1440.0)),
    **dict.fromkeys(("gb", "giga", "gigas"), ("dados", 1.0)), **dict.fromkeys(("mb", "mega", "megas"), ("dados", 1 / 1024)),
    **dict.fromkeys(("tb", "tera", "teras"), ("dados", 1024.0)),
}
_MONEY = {**dict.fromkeys(("dolar", "dolares", "usd"), "dollar"), **dict.fromkeys(("euro", "euros", "eur"), "euro"), **dict.fromkeys(("real", "reais", "brl"), "real")}
_MONEY_SAID = {"dollar": ("dólar", "dólares"), "euro": ("euro", "euros"), "real": ("real", "reais")}


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c)).lower().strip(" ?!.")


def to_number(text: str) -> float:
    """"1.250,50" is 1250.5, "2.5" is 2.5."""
    if "," in text:
        return float(text.replace(".", "").replace(",", "."))
    return float(text.replace(".", "")) if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", text) else float(text)


def show(value: float, places: int = 2) -> str:
    whole = f"{value:,.{places}f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return re.sub(r",?0+$", "", whole) if "," in whole else whole


def _work_out(text: str) -> float:
    def value(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            left, right = value(node.left), value(node.right)
            if isinstance(node.op, ast.Pow) and (abs(right) > 60 or abs(left) > 1e6):
                raise ValueError("too big")
            return _OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](value(node.operand))
        raise ValueError("not a sum")

    return value(ast.parse(text, mode="eval").body)


def answer_sum(text: str, rates: Optional[Callable[[], Optional[dict]]] = None) -> Optional[str]:
    """The answer to a sum or a conversion, None when the text is something else."""
    asked = _plain(text)
    lead = _LEAD.match(asked)
    t = re.sub(r"^r\$\s*|(?<= )r\$\s*", "", asked[lead.end():] if lead else asked)
    part = re.fullmatch(rf"({_NUMBER})\s*(?:%|por cento)\s+d[eo]\s+({_NUMBER})(?:\s+(?:reais|real))?", t)
    if part:
        percent, whole = map(to_number, part.groups())
        return f"{show(percent)}% de {show(whole)} é {show(percent * whole / 100)}."
    off = re.fullmatch(rf"({_NUMBER})\s*(?:reais\s+)?(?:com|menos)\s+({_NUMBER})\s*(?:%|por cento)(?:\s+de desconto)?", t)
    if off:
        whole, percent = map(to_number, off.groups())
        return f"{show(whole)} com {show(percent)}% de desconto fica {show(whole * (1 - percent / 100))}."
    change = re.fullmatch(rf"({_NUMBER}|um|uma)\s*(?:de\s+)?([a-z]+)\s+(?:em|pra|para|no|sao quantos|da quantos|vale quantos)\s+([a-z]+)", t)
    if change:
        amount = 1.0 if change.group(1) in ("um", "uma") else to_number(change.group(1))
        return _convert(amount, change.group(2), change.group(3), rates)
    worth = re.fullmatch(r"(?:o |um |uma )?(dolar|euro)(?: hoje| agora)?", t) if lead else None
    if worth:
        return _convert(1.0, worth.group(1), "real", rates)
    for pattern, sign in _WORDS:
        t = re.sub(pattern, sign, t)
    if not re.fullmatch(rf"(?:{_NUMBER}|[-+*/() ])+", t) or not re.search(r"\d\s*[-+*/]+\s*\(?\s*\d", t):
        return None
    if not lead and re.fullmatch(r"\d{1,2}/\d{1,2}(?:/\d{2,4})?|[\d-]+", t):
        return None  # a date or a code, not a sum
    try:
        return f"Dá {show(_work_out(re.sub(_NUMBER, lambda n: repr(to_number(n.group())), t)), 4)}."
    except ZeroDivisionError:
        return "Não dá pra dividir por zero."
    except (ValueError, SyntaxError, OverflowError, RecursionError):
        return None


def _convert(amount: float, source: str, target: str, rates) -> Optional[str]:
    if source in _MONEY and target in _MONEY and _MONEY[source] != _MONEY[target]:
        if rates is None:
            from .briefing import fetch_money as rates
        try:
            data = rates() or {}
            worth = {"real": 1.0, **{key: data[key]["value"] for key in ("dollar", "euro") if key in data}}
            result = amount * worth[_MONEY[source]] / worth[_MONEY[target]]
        except Exception:
            return "Não consegui ver a cotação agora."
        name = lambda value, key: f"{show(value)} {_MONEY_SAID[key][abs(value) != 1]}"  # noqa: E731
        return f"{name(amount, _MONEY[source])} dá {name(result, _MONEY[target])}, na última cotação de referência."
    temperature = {"celsius": "c", "fahrenheit": "f", "graus": "c"}
    if source in temperature and target in temperature and temperature[source] != temperature[target]:
        result = amount * 9 / 5 + 32 if temperature[source] == "c" else (amount - 32) * 5 / 9
        return f"{show(amount)} {source} dá {show(result, 1)} {target}."
    if source in _UNITS and target in _UNITS and _UNITS[source][0] == _UNITS[target][0] and source != target:
        return f"{show(amount)} {source} dá {show(amount * _UNITS[source][1] / _UNITS[target][1], 4)} {target}."
    return None
