"""Turns written Brazilian Portuguese into text a Piper voice reads well.

The phonemiser reads "08:00" as "oito zero zero", "2 tarefas" as "dois
tarefas" and "R$ 5,43" letter by letter. This module spells out numbers,
times, money and units with the right gender, and respells brands and
acronyms the way Brazilians say them. It only feeds the synthesiser: captions
and echo detection keep the original text.
"""

from __future__ import annotations

import re

_UNITS = ("zero um dois três quatro cinco seis sete oito nove dez onze doze treze quatorze quinze "
          "dezesseis dezessete dezoito dezenove").split()
_TENS = ("", "", "vinte", "trinta", "quarenta", "cinquenta", "sessenta", "setenta", "oitenta", "noventa")
_HUNDREDS = ("", "cento", "duzentos", "trezentos", "quatrocentos", "quinhentos", "seiscentos",
             "setecentos", "oitocentos", "novecentos")

# Words ending in "a" that are masculine
_MASCULINE_A = {"dia", "dias", "problema", "problemas", "programa", "programas", "sistema", "sistemas",
                "grama", "gramas", "quilograma", "quilogramas", "mapa", "mapas", "tema", "temas", "planeta",
                "planetas", "cinema", "cinemas", "atleta", "atletas"}
_FEMININE = {"vez", "vezes", "mensagem", "mensagens", "playlist", "playlists", "imagem", "imagens", "noite",
             "noites", "parte", "partes", "live", "lives", "mulher", "mulheres"}

# How Brazilians say them, spelled so the pt-br phonemiser gets there
RESPELL = {
    "jarvis": "Járvis", "dxs": "dê xis ésse", "cpu": "cê pê u", "gpu": "gê pê u", "rtx": "érre tê xis",
    "gtx": "gê tê xis", "pc": "pê cê", "pcs": "pê cês", "ia": "i á", "ias": "i ás", "ai": "ei ai", "g1": "gê um",
    "usb": "u ésse bê", "hd": "agá dê", "ssd": "ésse ésse dê", "tv": "tê vê", "nvidia": "envídia",
    "amd": "á ême dê", "iphone": "aifone", "iphones": "aifones", "ipad": "aipéd", "ios": "ai ou ésse",
    "windows": "uíndous", "spotify": "espótifai", "youtube": "iutúbi", "whatsapp": "uatizápi",
    "google": "gúgou", "apple": "épou", "chrome": "croume", "discord": "díscord", "wi-fi": "uai fai",
    "wifi": "uai fai", "tiktok": "tique tóque", "netflix": "nétflics", "tecmundo": "téc mundo",
    "tecnoblog": "técno blógui", "online": "onláine", "offline": "ófláine", "smartphone": "ismartifone",
    "smartphones": "ismartifones", "game": "guêime", "games": "guêimes", "gamer": "guêimer",
    "gamers": "guêimers", "streaming": "istrímin", "trailer": "trêiler", "app": "épi", "apps": "épis",
    "microsoft": "maicrossófti", "steam": "istím", "xbox": "éks bóks", "playstation": "plei istêichon",
    "openai": "oupen ei ai", "chatgpt": "tchét gê pê tê", "samsung": "sansúngui", "galaxy": "gálaksi",
    "facebook": "fêicibúqui", "notebook": "noutibúqui", "notebooks": "noutibúquis", "download": "daunlôudi",
}
_RESPELL_RE = re.compile(r"(?<![\w-])(" + "|".join(sorted(map(re.escape, RESPELL), key=len, reverse=True))
                         + r")(?![\w-])", re.IGNORECASE)
# These collide with everyday words in lower case ("ai", "ia fazer", "app" is fine)
_ONLY_UPPER = {"ia", "ias", "ai", "pc", "pcs", "hd", "tv"}


def number_words(value: int, feminine: bool = False) -> str:
    """1234 → 'mil duzentos e trinta e quatro'."""
    if value < 0:
        return "menos " + number_words(-value, feminine)
    if value < 20:
        if feminine and value in (1, 2):
            return ("uma", "duas")[value - 1]
        return _UNITS[value]
    if value < 100:
        tens, rest = divmod(value, 10)
        return _TENS[tens] + (f" e {number_words(rest, feminine)}" if rest else "")
    if value == 100:
        return "cem"
    if value < 1000:
        hundreds, rest = divmod(value, 100)
        word = _HUNDREDS[hundreds]
        if feminine and hundreds > 1:
            word = word[:-2] + "as"
        return word + (f" e {number_words(rest, feminine)}" if rest else "")
    for size, one, many in ((10 ** 9, "um bilhão", "bilhões"), (10 ** 6, "um milhão", "milhões"), (1000, "mil", "mil")):
        if value >= size:
            count, rest = divmod(value, size)
            head = one if count == 1 else f"{number_words(count, feminine and size == 1000)} {many}"
            if not rest:
                return head
            joiner = " e " if rest < 100 or rest % 100 == 0 and rest < 1000 else " "
            return head + joiner + number_words(rest, feminine)
    return str(value)


def _is_feminine(word: str) -> bool:
    word = word.lower()
    if word in _MASCULINE_A:
        return False
    return word in _FEMININE or bool(re.search(r"(as?|ção|ções|são|sões|dades?|gens?)$", word))


def _clock(match: re.Match) -> str:
    article, hour, minute = match.group(1) or "", int(match.group(2)), int(match.group(3) or 0)
    if hour > 23 or minute > 59:
        return match.group(0)
    if hour in (0, 12):
        word = "meia-noite" if hour == 0 else "meio-dia"
        article = {"às ": "à " if hour == 0 else "ao ", "as ": "a " if hour == 0 else "o "}.get(article.lower(), article)
        if not minute:
            return article + word
        return article + word + (" e meia" if minute == 30 else f" e {number_words(minute)}")
    if hour == 1:
        article = {"às ": "à ", "as ": "a "}.get(article.lower(), article)
    spoken = number_words(hour, feminine=True)
    if not minute:
        return f"{article}{spoken} {'hora' if hour == 1 else 'horas'}"
    return f"{article}{spoken} e " + ("meia" if minute == 30 else number_words(minute))


def _money(match: re.Match) -> str:
    one, many = {"R$": ("real", "reais"), "US$": ("dólar", "dólares"), "€": ("euro", "euros")}[match.group(1).upper()]
    whole = int(match.group(2).replace(".", ""))
    cents = int((match.group(3) or "0").ljust(2, "0")[:2])
    scale = match.group(4)
    if scale:
        amount = number_words(whole) + (f" vírgula {_decimals(match.group(3))}" if match.group(3) else "")
        return f"{amount} {scale} de {many}"
    parts = []
    if whole or not cents:
        parts.append(f"{number_words(whole)} {one if whole == 1 else many}")
    if cents:
        parts.append(f"{number_words(cents)} {'centavo' if cents == 1 else 'centavos'}")
    return " e ".join(parts)


def _decimals(digits: str) -> str:
    lead = len(digits) - len(digits.lstrip("0"))
    rest = digits.lstrip("0")
    words = ["zero"] * lead
    if rest:
        words.append(number_words(int(rest)) if len(rest) <= 2 else " ".join(_UNITS[int(d)] for d in rest))
    return " ".join(words)


def _number(match: re.Match) -> str:
    whole, decimals, following = match.group(1), match.group(2), match.group(3)
    digits = whole.replace(".", "")
    if len(digits) > 12:
        return match.group(0)
    following_word = (following or "").strip()
    feminine = len(following_word) > 2 and _is_feminine(following_word)
    if decimals:
        return f"{number_words(int(digits))} vírgula {_decimals(decimals)}{following or ''}"
    return number_words(int(digits), feminine) + (following or "")


def speakable_pt(text: str) -> str:
    """Written Portuguese → what the voice should read."""
    if not text:
        return text
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]", "", text)
    text = re.sub(r"[\"“”«»*_]", "", text)
    text = re.sub(r"\s*[\u2014\u2013]\s*", ", ", text)
    text = re.sub(r"\s+·\s+", ", ", text)
    text = re.sub(r"\s*\(([^)]*)\)", r", \1,", text)
    text = _RESPELL_RE.sub(
        lambda m: m.group(0) if m.group(0).lower() in _ONLY_UPPER and m.group(0) != m.group(0).upper()
        else RESPELL[m.group(0).lower()], text)
    text = re.sub(r"(?i)(R\$|US\$|€)\s*(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d+))?(?:\s+(milhão|milhões|bilhão|bilhões|mil)\b)?",
                  _money, text)
    text = re.sub(r"(?i)\b([aà]s\s)?(\d{1,2}):(\d{2})\b(?:\s*h\b)?", _clock, text)
    text = re.sub(r"(?i)\b([aà]s\s)?(\d{1,2})h(\d{2})?\b", _clock, text)
    text = re.sub(r"(-?\d)\s*%", r"\1 por cento", text)
    text = re.sub(r"(\d)\s*°\s*C?\b|(\d)\s*°", lambda m: f"{m.group(1) or m.group(2)} graus ", text)
    text = re.sub(r"(?i)(\d)\s*km/h\b", r"\1 quilômetros por hora", text)
    text = re.sub(r"(?i)(\d)\s*GB\b", r"\1 giga", text)
    text = re.sub(r"\b1º\s", "primeiro ", text)
    text = re.sub(r"(?<!\w)-(?=\d)", "menos ", text)
    text = re.sub(r"(?<![\w.,])(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d+))?(?![\d])(\s+[^\W\d_]+)?", _number, text)
    text = re.sub(r"\s+([,.!?;:])", r"\1", text)
    text = re.sub(r",\s*([,.!?;:])", r"\1", text)
    return " ".join(text.split())
