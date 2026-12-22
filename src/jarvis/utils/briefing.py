"""Data and script for the DXS "Bom dia, Jarvis" briefing.

``collect_briefing_data`` gathers weather (Open-Meteo), exchange rates
(Frankfurter), football (ESPN scoreboard), news from RSS/Atom feeds, PC
numbers, reminders and tasks. ``build_briefing`` turns that into an ordered
list of segments: the sentence Jarvis says and the card the overlay shows
while saying it. Everything here runs off the UI thread, and a source that
fails only drops its own segment.
"""

from __future__ import annotations

import html
import random
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

from ..debug import debug_log
from .plain_text import plain_separators

# Shopping posts that tech sites mix into their news feeds
PROMO_RE = re.compile(
    r"\b(promoç(?:ão|ões)|ofertas?|descontos?|cupo(?:m|ns)|black friday|mais barat[oa]s?|economizar|"
    r"menor preço|opções para comprar|melhores? .{0,30}para comprar|frete grátis)\b", re.IGNORECASE)
MAX_FEED_BYTES = 3 * 1024 * 1024
MAX_IMAGE_BYTES = 3 * 1024 * 1024
MAX_CREST_BYTES = 200 * 1024
NEWS_MAX_AGE_HOURS = 48
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) DXS-Jarvis/1.0"

WEEKDAYS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")
MONTHS = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
          "setembro", "outubro", "novembro", "dezembro")

# WMO weather codes (Open-Meteo) → Portuguese description
WEATHER_TEXT = {
    0: "céu limpo", 1: "poucas nuvens", 2: "céu parcialmente nublado", 3: "céu nublado",
    45: "neblina", 48: "neblina", 51: "garoa fraca", 53: "garoa", 55: "garoa forte",
    61: "chuva fraca", 63: "chuva", 65: "chuva forte", 66: "chuva congelante", 67: "chuva congelante",
    71: "neve fraca", 73: "neve", 75: "neve forte", 80: "pancadas de chuva", 81: "pancadas de chuva",
    82: "pancadas fortes de chuva", 95: "trovoadas", 96: "trovoadas com granizo", 99: "trovoadas com granizo",
}


@dataclass
class Segment:
    kind: str          # greet, weather, week, agenda, money, games, news, headlines, pc, music, close
    text: str          # what Jarvis says (also the caption)
    card: Dict[str, Any] = field(default_factory=dict)


# ── news ────────────────────────────────────────────────────────────────
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _clean_text(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    return plain_separators(" ".join(html.unescape(text).split()))


def _first_img(value: str) -> str:
    match = re.search(r"<img[^>]+src=[\"']([^\"']+)", value or "", re.IGNORECASE)
    return html.unescape(match.group(1)) if match else ""


def _safe_url(url: str) -> str:
    url = (url or "").strip()
    return url if urlparse(url).scheme in ("http", "https") else ""


def parse_feed(xml_text: str, source: str = "") -> List[Dict[str, str]]:
    """RSS 2.0 or Atom → [{title, url, image, summary, source}]."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    channel_title = ""
    for el in root.iter():
        if _local(el.tag) == "title" and (el.text or "").strip():
            channel_title = _clean_text(el.text)
            break
    items = []
    for item in root.iter():
        if _local(item.tag) not in ("item", "entry"):
            continue
        entry = {"title": "", "url": "", "image": "", "summary": "", "published": "",
                 "source": source or channel_title}
        description = ""
        for child in item:
            name = _local(child.tag)
            if name == "title":
                entry["title"] = _clean_text(child.text or "")
            elif name == "link":
                href = child.get("href") or (child.text or "")
                if href and (not entry["url"] or child.get("rel") in (None, "alternate")):
                    entry["url"] = _safe_url(href)
            elif name in ("content", "thumbnail") and child.get("url"):
                if (child.get("medium") or "image") == "image" or name == "thumbnail":
                    entry["image"] = entry["image"] or child.get("url", "")
            elif name in ("description", "summary", "encoded", "content"):
                raw = child.text or ""
                description = description or raw
                entry["image"] = entry["image"] or _first_img(raw)
            elif name == "enclosure" and (child.get("type") or "").startswith("image"):
                entry["image"] = entry["image"] or child.get("url", "")
            elif name == "imagem-destaque":  # Agência Brasil
                entry["image"] = entry["image"] or (child.text or "").strip()
            elif name in ("pubdate", "published", "updated", "date"):
                entry["published"] = entry["published"] or (child.text or "").strip()
            elif name == "group":
                for sub in child:
                    if _local(sub.tag) in ("content", "thumbnail") and sub.get("url"):
                        entry["image"] = entry["image"] or sub.get("url", "")
        entry["summary"] = _clean_text(description)[:280]
        entry["image"] = _safe_url(entry["image"])
        if entry["title"] and entry["url"]:
            items.append(entry)
    return items


def _get(url: str, get: Callable, max_bytes: int, timeout: float = 6.0) -> Optional[bytes]:
    response = get(url, timeout=timeout, headers={"User-Agent": USER_AGENT}, stream=True)
    try:
        response.raise_for_status()
        chunks, size = [], 0
        for chunk in response.iter_content(65536):
            size += len(chunk)
            if size > max_bytes:
                return None
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        close = getattr(response, "close", None)
        if close:
            close()


def _published_at(value: str) -> Optional[datetime]:
    """RFC 822 (RSS) or ISO 8601 (Atom) date, timezone aware."""
    value = (value or "").strip()
    if not value:
        return None
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            when = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def fetch_news(feeds, limit: int = 3, get: Optional[Callable] = None, with_images: bool = True,
               more: int = 0, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Fresh headlines, alternating the feeds.

    The first ``limit`` come with their photo (``image_bytes``); up to ``more``
    extra headlines follow, text only. Shopping posts and items older than
    ``NEWS_MAX_AGE_HOURS`` are left out.
    """
    if get is None:
        import requests
        get = requests.get
    now = now or datetime.now(timezone.utc)

    def read(url: str) -> List[Dict[str, Any]]:
        try:
            raw = _get(url, get, MAX_FEED_BYTES)
        except Exception as exc:
            debug_log(f"briefing feed failed ({type(exc).__name__}): {urlparse(url).netloc}", "dxs")
            return []
        if not raw:
            return []
        host = urlparse(url).netloc.replace("www.", "").replace("rss.", "")
        kept = []
        for item in parse_feed(raw.decode("utf-8", errors="replace"), source=_source_name(host)):
            when = _published_at(item["published"])
            if PROMO_RE.search(item["title"]):
                continue
            if when is not None and (now - when).total_seconds() > NEWS_MAX_AGE_HOURS * 3600:
                continue
            kept.append(item)
        return kept

    urls = [u for u in (_safe_url(str(f)) for f in feeds or ()) if u]
    with ThreadPoolExecutor(max_workers=4) as pool:
        per_feed = list(pool.map(read, urls))
    picked, seen = [], set()
    for row in range(max((len(items) for items in per_feed), default=0)):
        for items in per_feed:
            if row < len(items) and len(picked) < limit + more:
                key = items[row]["title"].lower()
                if key not in seen:
                    seen.add(key)
                    picked.append(dict(items[row]))
    if with_images:
        for item in picked[:limit]:
            if item.get("image"):
                try:
                    item["image_bytes"] = _get(item["image"], get, MAX_IMAGE_BYTES, timeout=5.0)
                except Exception:
                    item["image_bytes"] = None
    return picked


def _source_name(host: str) -> str:
    names = {"tecmundo.com.br": "Tecmundo", "g1.globo.com": "g1", "olhardigital.com.br": "Olhar Digital",
             "canaltech.com.br": "Canaltech", "agenciabrasil.ebc.com.br": "Agência Brasil",
             "tecnoblog.net": "Tecnoblog", "theenemy.com.br": "The Enemy", "uol.com.br": "UOL"}
    for key, name in names.items():
        if host.endswith(key):
            return name
    return host


# ── weather ─────────────────────────────────────────────────────────────
def scene_for(code: Optional[int]) -> str:
    """Which sky the card draws: clear, cloudy, fog, rain, storm or snow."""
    code = int(code or 0)
    if code in (0, 1):
        return "clear"
    if code in (45, 48):
        return "fog"
    if code in (71, 73, 75, 77, 85, 86):
        return "snow"
    if code >= 95:
        return "storm"
    return "rain" if code >= 51 else "cloudy"


def resolve_place(cfg, get: Optional[Callable] = None) -> Optional[Dict[str, Any]]:
    """The configured city (geocoded by Open-Meteo) or the detected location."""
    if get is None:
        import requests
        get = requests.get
    city = str(getattr(cfg, "dxs_city", "") or "").strip()
    if city:
        response = get("https://geocoding-api.open-meteo.com/v1/search",
                       params={"name": city.split(",")[0].strip(), "count": 10, "language": "pt"}, timeout=8)
        response.raise_for_status()
        results = response.json().get("results") or []
        hint = city.split(",")[1].strip().lower() if "," in city else ""
        results.sort(key=lambda r: (bool(hint) and hint not in str(r.get("admin1", "")).lower(),
                                    r.get("country_code") != "BR"))
        if results:
            best = results[0]
            return {"city": best.get("name") or city, "latitude": best["latitude"], "longitude": best["longitude"]}
        debug_log("briefing city not found", "dxs")
    if not getattr(cfg, "location_enabled", True):
        return None
    from .location import get_location_info

    info = get_location_info(
        config_ip=cfg.location_ip_address,
        auto_detect=cfg.location_auto_detect,
        resolve_cgnat_public_ip=cfg.location_cgnat_resolve_public_ip,
        location_cache_minutes=cfg.location_cache_minutes,
    )
    if info.get("latitude") is None or info.get("longitude") is None:
        return None
    return {"city": info.get("city") or "", "latitude": info["latitude"], "longitude": info["longitude"]}


def fetch_weather(cfg, get: Optional[Callable] = None, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """Now, the next hours and the week."""
    if get is None:
        import requests
        get = requests.get
    place = resolve_place(cfg, get)
    if place is None:
        return None
    response = get(
        "https://api.open-meteo.com/v1/forecast",
        params={"latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto",
                "forecast_days": 7,
                "current": "temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,"
                           "weather_code,is_day",
                "hourly": "temperature_2m,precipitation_probability,weather_code",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,"
                         "sunrise,sunset,uv_index_max"},
        timeout=8,
    )
    response.raise_for_status()
    return parse_forecast(response.json(), place["city"], now or datetime.now())


def parse_forecast(body: Dict[str, Any], city: str, now: datetime) -> Dict[str, Any]:
    current, daily, hourly = body.get("current") or {}, body.get("daily") or {}, body.get("hourly") or {}

    def at(table, key, i=0):
        values = table.get(key) or []
        return values[i] if i < len(values) else None

    hours = []
    for i, stamp in enumerate(hourly.get("time") or []):
        when = datetime.fromisoformat(stamp)
        if when >= now.replace(minute=0, second=0, microsecond=0, tzinfo=None) and len(hours) < 13:
            if at(hourly, "temperature_2m", i) is not None:
                hours.append({"hour": when.hour, "temp": at(hourly, "temperature_2m", i),
                              "rain": at(hourly, "precipitation_probability", i) or 0})
    days = []
    for i, stamp in enumerate(daily.get("time") or []):
        if at(daily, "temperature_2m_max", i) is None or at(daily, "temperature_2m_min", i) is None:
            continue
        day = date.fromisoformat(stamp)
        code = at(daily, "weather_code", i)
        days.append({"name": "hoje" if day == now.date() else WEEKDAYS[day.weekday()].split("-")[0],
                     "date": stamp, "max": at(daily, "temperature_2m_max", i), "min": at(daily, "temperature_2m_min", i),
                     "rain": at(daily, "precipitation_probability_max", i) or 0, "scene": scene_for(code), "code": code})
    code = current.get("weather_code")
    return {
        "city": city, "temp": current.get("temperature_2m"), "feels": current.get("apparent_temperature"),
        "humidity": current.get("relative_humidity_2m"), "wind": current.get("wind_speed_10m"),
        "code": code, "is_day": bool(current.get("is_day", 1)), "scene": scene_for(code),
        "desc": WEATHER_TEXT.get(code, ""),
        "max": at(daily, "temperature_2m_max"), "min": at(daily, "temperature_2m_min"),
        "rain": at(daily, "precipitation_probability_max"), "uv": at(daily, "uv_index_max"),
        "sunrise": (at(daily, "sunrise") or "")[11:16], "sunset": (at(daily, "sunset") or "")[11:16],
        "hours": hours, "days": days,
    }


# ── exchange rates ──────────────────────────────────────────────────────
def fetch_money(get: Optional[Callable] = None, today: Optional[date] = None) -> Optional[Dict[str, Any]]:
    """Dollar and euro in reais: the last reference rate and the past month."""
    if get is None:
        import requests
        get = requests.get
    start = (today or date.today()) - timedelta(days=45)
    out: Dict[str, Any] = {}
    for code, key in (("USD", "dollar"), ("EUR", "euro")):
        response = get(f"https://api.frankfurter.dev/v1/{start.isoformat()}..",
                       params={"base": code, "symbols": "BRL"}, timeout=8)
        response.raise_for_status()
        rates = response.json().get("rates") or {}
        series = [(day, rates[day]["BRL"]) for day in sorted(rates) if rates[day].get("BRL")]
        if len(series) < 2:
            continue
        last, previous = series[-1][1], series[-2][1]
        out[key] = {"value": last, "change": round((last / previous - 1) * 100, 2),
                    "date": series[-1][0], "history": [round(v, 4) for _, v in series[-30:]]}
    return out if "dollar" in out else None


# ── football ────────────────────────────────────────────────────────────
# (part of the competition slug, name shown, how much a Brazilian fan cares)
LEAGUES = (
    ("fifa.world", "Copa do Mundo", 95), ("world-cup", "Copa do Mundo", 95), ("fifa-club", "Mundial de Clubes", 94),
    ("intercontinental", "Copa Intercontinental", 92), ("copa-libertadores", "Libertadores", 90),
    ("libertadores", "Libertadores", 90), ("sudamericana", "Sul-Americana", 85), ("copa-do-bra", "Copa do Brasil", 88),
    ("brazilian-serie-a", "Brasileirão", 90), ("serie-b", "Série B", 70), ("paulista", "Paulistão", 84),
    ("carioca", "Carioca", 82), ("mineiro", "Mineiro", 78), ("gaucho", "Gauchão", 78), ("brazil", "Futebol brasileiro", 75),
    ("champions-league", "Champions League", 80), ("uefa-champions", "Champions League", 80),
    ("europa-league", "Europa League", 60), ("premier-league", "Premier League", 66), ("english", "Futebol inglês", 58),
    ("laliga", "La Liga", 64), ("la-liga", "La Liga", 64), ("spanish-super", "Supercopa da Espanha", 65),
    ("spanish", "Futebol espanhol", 56), ("italian-super", "Supercopa da Itália", 65), ("italian", "Futebol italiano", 57),
    ("german", "Futebol alemão", 52), ("bundesliga", "Bundesliga", 58), ("french", "Futebol francês", 48),
    ("saudi", "Liga Saudita", 35),
)
MIN_GAME_SCORE = 45


def _league(event: Dict[str, Any], competition: Dict[str, Any]) -> tuple:
    text = " ".join((str((event.get("season") or {}).get("slug") or ""), str(competition.get("altGameNote") or "")))
    text = re.sub(r"[\s_]+", "-", text.lower())
    if "women" in text or "u20" in text or "u-20" in text:
        return "", 0
    for part, name, score in LEAGUES:
        if part in text:
            return name, score
    return "", 0


def parse_games(body: Dict[str, Any], team: str = "", now: Optional[datetime] = None,
                limit: int = 4) -> List[Dict[str, Any]]:
    """Today's matches worth mentioning, the user's team first."""
    now = (now or datetime.now()).astimezone()
    team = _fold(team)
    games = []
    for event in body.get("events") or []:
        try:
            start = datetime.fromisoformat(event["date"].replace("Z", "+00:00")).astimezone(now.tzinfo)
            competition = event["competitions"][0]
            sides = {c["homeAway"]: c for c in competition["competitors"]}
            home, away = sides["home"], sides["away"]
            if start.date() != now.date():
                continue
            league, score = _league(event, competition)
            names = [_side_name(home), _side_name(away)]
            mine = bool(team) and any(team in _fold(n) for n in names)
            if not mine and score < MIN_GAME_SCORE:
                continue
            state = ((competition.get("status") or event.get("status") or {}).get("type") or {}).get("state", "pre")
            games.append({
                "home": names[0], "away": names[1], "home_logo": _safe_url((home.get("team") or {}).get("logo") or ""),
                "away_logo": _safe_url((away.get("team") or {}).get("logo") or ""),
                "home_score": str(home.get("score") or ""), "away_score": str(away.get("score") or ""),
                "time": start.strftime("%H:%M"), "state": state, "league": league, "mine": mine,
                "rank": (0 if mine else 1, -score, start.isoformat()),
            })
        except (KeyError, IndexError, TypeError, ValueError):
            continue
    games.sort(key=lambda g: g["rank"])
    for game in games:
        del game["rank"]
    return games[:limit]


def _side_name(side: Dict[str, Any]) -> str:
    team = side.get("team") or {}
    return plain_separators(str(team.get("displayName") or team.get("name") or "")).strip()


def _fold(text: str) -> str:
    import unicodedata

    text = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c)).strip()


def fetch_games(team: str = "", get: Optional[Callable] = None, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    if get is None:
        import requests
        get = requests.get
    response = get("https://site.api.espn.com/apis/site/v2/sports/soccer/all/scoreboard",
                   params={"limit": 300}, timeout=8, headers={"User-Agent": USER_AGENT})
    response.raise_for_status()
    games = parse_games(response.json(), team, now)
    for game in games:
        for side in ("home", "away"):
            url = game.pop(f"{side}_logo", "")
            if url:
                try:
                    game[f"{side}_logo_bytes"] = _get(url, get, MAX_CREST_BYTES, timeout=4.0)
                except Exception:
                    pass
    return games


# ── the calendar ────────────────────────────────────────────────────────
def easter(year: int) -> date:
    """Gregorian Easter Sunday (anonymous algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    j = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * j) // 451
    month, day = divmod(h + j - 7 * m + 114, 31)
    return date(year, month, day + 1)


def special_days(year: int) -> Dict[date, tuple]:
    """Brazilian holidays and well-known dates: day → (name, article)."""
    sunday = easter(year)

    def second_sunday(month: int) -> date:
        first = date(year, month, 1)
        return first + timedelta(days=(6 - first.weekday()) % 7 + 7)

    return {
        date(year, 1, 1): ("Ano Novo", "o"), sunday - timedelta(days=47): ("Carnaval", "o"),
        sunday - timedelta(days=2): ("Sexta-feira Santa", "a"), sunday: ("Páscoa", "a"),
        date(year, 4, 21): ("feriado de Tiradentes", "o"), date(year, 5, 1): ("Dia do Trabalho", "o"),
        second_sunday(5): ("Dia das Mães", "o"), sunday + timedelta(days=60): ("Corpus Christi", ""),
        date(year, 6, 12): ("Dia dos Namorados", "o"), second_sunday(8): ("Dia dos Pais", "o"),
        date(year, 9, 7): ("feriado da Independência", "o"),
        date(year, 10, 12): ("feriado de Nossa Senhora Aparecida", "o"), date(year, 11, 2): ("Finados", ""),
        date(year, 11, 15): ("feriado da República", "o"), date(year, 11, 20): ("Dia da Consciência Negra", "o"),
        date(year, 12, 25): ("Natal", "o"),
    }


def next_special_day(today: date, within: int = 10) -> Optional[tuple]:
    """(name, article, days until it) for the closest one coming up."""
    upcoming = [(day, *names) for year in (today.year, today.year + 1)
                for day, names in special_days(year).items() if 0 <= (day - today).days <= within]
    if not upcoming:
        return None
    day, name, article = min(upcoming)
    return name, article, (day - today).days


# ── the script ──────────────────────────────────────────────────────────
def _num(value: Any) -> str:
    """25.4 → '25', spoken-friendly."""
    try:
        return str(int(round(float(value))))
    except (TypeError, ValueError):
        return ""


def _comma(value: float, places: int = 2) -> str:
    return f"{value:.{places}f}".replace(".", ",")


def date_spoken(now: datetime) -> str:
    return f"{WEEKDAYS[now.weekday()]}, {now.day} de {MONTHS[now.month - 1]}"


def greeting_word(now: datetime) -> str:
    if 5 <= now.hour < 12:
        return "Bom dia"
    return "Boa tarde" if 12 <= now.hour < 18 else "Boa noite"


def _join(parts: List[str]) -> str:
    parts = [p for p in parts if p]
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " e " + parts[-1]


def _lower_first(text: str) -> str:
    """'Revisar X' → 'revisar X', keeping acronyms."""
    return text if text[1:2].isupper() else text[:1].lower() + text[1:]


def _greet(now: datetime, name: str, rng: random.Random) -> Segment:
    hello = greeting_word(now) + (f", {name}" if name else "")
    lines = [f"{hello}! {rng.choice(('Hoje é', 'É'))} {date_spoken(now)}."]
    special = next_special_day(now.date())
    mark = ""
    if special:
        what, article, days = special
        label = what[:1].upper() + what[1:]
        mark = f"Hoje é {what}" if days == 0 else f"{label} {'amanhã' if days == 1 else f'em {days} dias'}"
        if days == 0:
            lines.append(f"E hoje é {what}!")
        elif days == 1:
            lines.append(f"Amanhã já é {what}.")
        else:
            lines.append(f"Faltam só {days} dias {'pro' if article == 'o' else 'pra'} {what}.")
    elif now.weekday() == 4:
        lines.append(rng.choice(("Sextou!", "Chegou a sexta, hein.")))
    elif now.weekday() == 0:
        lines.append(rng.choice(("Semana nova, bora com tudo.", "Segundou, mas eu te ajudo.")))
    elif now.weekday() >= 5:
        lines.append("Fim de semana, dá pra ir com calma.")
    lines.append(rng.choice(("Deixa eu te contar como tá o dia.", "Separei o que importa pra você.",
                             "Vem comigo que é rapidinho.")))
    return Segment("greet", " ".join(lines), {
        "hello": greeting_word(now), "name": name, "weekday": WEEKDAYS[now.weekday()].split("-")[0],
        "day": now.day, "month": MONTHS[now.month - 1], "year": now.year, "mark": mark,
        "progress": round(now.timetuple().tm_yday / (366 if now.year % 4 == 0 else 365), 4)})


def _weather(data: Dict[str, Any], now: datetime, rng: random.Random) -> Segment:
    temp, feels = data["temp"], data.get("feels")
    where = f"Em {data['city']}" if data.get("city") else "Aí fora"
    text = f"{where} {rng.choice(('tá fazendo', 'faz'))} {_num(temp)}° agora"
    text += f", com {data['desc']}." if data.get("desc") else "."
    if feels is not None and abs(float(feels) - float(temp)) >= 2.5:
        text += f" A sensação é de {_num(feels)}°."
    high, low = data.get("max"), data.get("min")
    if high is not None and low is not None:
        text += (f" A máxima chega a {_num(high)}°" if now.hour < 15 else f" A máxima do dia foi de {_num(high)}°")
        text += f" e a mínima fica em {_num(low)}°."
    wet = [h for h in data.get("hours") or [] if h["rain"] >= 50 and h["hour"] >= now.hour]
    rain = float(data.get("rain") or 0)
    if wet:
        when = "já já" if wet[0]["hour"] <= now.hour + 1 else f"lá pelas {wet[0]['hour']}h"
        text += rng.choice((f" Pode chover {when}, então leva o guarda-chuva.",
                            f" E olha, a chance de chuva sobe {when}. Melhor garantir o guarda-chuva."))
    elif rain >= 40:
        text += f" Tem {_num(rain)}% de chance de chuva em algum momento."
    elif high is not None and float(high) >= 32:
        text += rng.choice((" Vai esquentar, então bebe bastante água.", " Calorão, hein. Água do lado."))
    elif high is not None and float(high) <= 18:
        text += " Pega um casaco."
    return Segment("weather", text, dict(data))


def _week(days: List[Dict[str, Any]], rng: random.Random) -> Optional[Segment]:
    ahead = days[1:7]
    if len(ahead) < 3:
        return None
    hot, cold = max(ahead, key=lambda d: d["max"]), min(ahead, key=lambda d: d["min"])
    wet = [d["name"] for d in ahead if d["rain"] >= 60]
    text = rng.choice(("Olhando pra semana:", "Pros próximos dias:"))
    text += f" o dia mais quente vai ser {hot['name']}, com {_num(hot['max'])}°"
    if float(cold["min"]) <= 14:
        text += f", e o mais frio {cold['name']}, com {_num(cold['min'])}°"
    text += "."
    if len(wet) >= 5:
        text += " Chuva quase todo dia."
    elif wet:
        text += f" Chuva mais provável {_join(wet)}."
    else:
        text += " E nada de chuva forte à vista."
    return Segment("week", text, {"days": days[:7]})


def _agenda(data: Dict[str, Any], now: datetime, rng: random.Random) -> Segment:
    reminders = [r for r in data.get("reminders") or [] if r.get("due") and r["due"].date() == now.date()]
    tasks = list(data.get("tasks") or [])
    card = {"reminders": [{"text": r["text"], "time": r["due"].strftime("%H:%M"),
                           "at": r["due"].hour + r["due"].minute / 60} for r in reminders[:5]],
            "tasks": tasks[:5], "task_count": len(tasks), "now": round(now.hour + now.minute / 60, 2),
            "free": not reminders and not tasks}
    if card["free"]:
        return Segment("agenda", rng.choice(("Sua agenda tá livre: nenhum lembrete e nenhuma tarefa esperando.",
                                             "Nada marcado pra hoje. O dia é todo seu.")), card)
    parts = []
    if reminders:
        items = _join([f"{_lower_first(r['text'])} às {r['due']:%H:%M}" for r in reminders[:3]])
        parts.append(f"Hoje eu te lembro de {items}." if len(reminders) == 1 else
                     f"Você tem {len(reminders)} lembretes hoje: {items}" + (", entre outros." if len(reminders) > 3 else "."))
    if tasks:
        word = "tarefa esperando" if len(tasks) == 1 else "tarefas esperando"
        parts.append(f"{'E tem' if reminders else 'Você tem'} {len(tasks)} {word}"
                     + (f": {_lower_first(tasks[0])}." if len(tasks) == 1 else f". Eu começaria por {_lower_first(tasks[0])}."))
    return Segment("agenda", " ".join(parts), card)


def _money(data: Dict[str, Any], rng: random.Random) -> Segment:
    dollar, euro = data["dollar"], data.get("euro")
    change = float(dollar["change"])
    text = f"O dólar tá em R$ {_comma(dollar['value'])}"
    if abs(change) < 0.05:
        text += ", praticamente parado"
    else:
        text += f", {'subiu' if change > 0 else 'caiu'} {_comma(abs(change), 1)}% no último fechamento"
    text += f". O euro, R$ {_comma(euro['value'])}." if euro else "."
    history = dollar.get("history") or []
    if len(history) >= 20:
        if dollar["value"] <= min(history):
            text += " É o menor valor em um mês."
        elif dollar["value"] >= max(history):
            text += " É o maior valor em um mês."
    day = date.fromisoformat(dollar["date"])
    return Segment("money", text, {**data, "date": f"{day.day:02d}/{day.month:02d}"})


def _games(games: List[Dict[str, Any]], rng: random.Random) -> Segment:
    def line(game):
        if game["state"] == "pre":
            text = f"{game['home']} e {game['away']} às {game['time']}"
        else:
            text = f"{game['home']} {game['home_score']} a {game['away_score']} {game['away']}"
            text += ", rolando agora" if game["state"] == "in" else ""
        return text

    first, rest = games[0], games[1:2]
    if first.get("mine"):
        text = ("Hoje tem o seu time em campo! " if first["state"] == "pre" else "E o seu time: ") + line(first)
    else:
        text = rng.choice(("No futebol, ", "Pra quem gosta de bola, ")) + line(first)
    if first.get("league"):
        text += f", pelo {first['league']}" if first["league"] in (
            "Brasileirão", "Paulistão", "Carioca", "Mineiro", "Gauchão", "Mundial de Clubes") else f" ({first['league']})"
    text += "."
    if rest:
        text += f" Também tem {line(rest[0])}." if rest[0]["state"] == "pre" else f" E {line(rest[0])}."
    return Segment("games", text, {"games": games})


def _news(news: List[Dict[str, Any]], spoken: int, rng: random.Random) -> List[Segment]:
    segments = []
    main, extra = news[:spoken], news[spoken:]
    opening = rng.choice(("Bora pras notícias.", "Agora o que tá rolando por aí."))
    links = rng.sample(("O {source} conta que:", "Também saiu no {source}:", "E no {source}:", "Mais uma, do {source}:",
                        "Outra do {source}:"), k=5)
    for i, item in enumerate(main):
        title = item["title"].strip().rstrip(".")
        source = item.get("source") or "noticiário"
        lead = f"{opening} Do {source}:" if i == 0 else links[i - 1].format(source=source)
        lead = lead.replace("Do g1", "No g1").replace("do g1", "no g1")
        lead = lead.replace("Do Agência", "Da Agência").replace("O Agência", "A Agência").replace(
            "no Agência", "na Agência").replace("do Agência", "da Agência")
        end = "" if title.endswith(("?", "!")) else "."
        segments.append(Segment("news", f"{lead} {title}{end}", {**item, "index": i + 1, "total": len(main)}))
    if extra:
        segments.append(Segment("headlines", rng.choice((
            "Deixei mais algumas manchetes na tela. É só clicar na que te interessar.",
            "E tem mais essas aqui, clica se quiser ler.")),
            {"items": [{k: e.get(k, "") for k in ("title", "url", "source")} for e in extra]}))
    return segments


def _pc(pc: Dict[str, Any], rng: random.Random) -> Segment:
    gpu = pc.get("gpu") or {}
    cpu, ram = float(pc.get("cpu") or 0), float(pc.get("ram") or 0)
    disk = pc.get("disk")
    if cpu > 80 or ram > 85:
        heavy = (pc.get("top") or [("", 0)])[0][0].replace(".exe", "")
        text = f"Seu PC tá meio pesado: processador em {_num(cpu)}% e memória em {_num(ram)}%."
        if heavy:
            text += f" Quem mais tá usando memória é o {heavy}."
    else:
        text = rng.choice((f"Seu PC tá de boa, com {_num(cpu)}% de processador e {_num(ram)}% de memória.",
                           f"O PC tá tranquilo: {_num(cpu)}% de processador, {_num(ram)}% de memória."))
    if gpu.get("temp") is not None:
        text += f" A placa de vídeo tá a {_num(gpu['temp'])}°" + (", bem fria." if float(gpu["temp"]) < 50 else ".")
    if disk is not None and float(disk) >= 90:
        text += f" Só o disco que tá quase cheio, em {_num(disk)}%."
    keep = {k: pc.get(k) for k in ("cpu", "ram", "disk", "gpu")}
    keep["top"] = [name.replace(".exe", "") for name, _ in (pc.get("top") or [])[:3]]
    return Segment("pc", text, keep)


def build_briefing(data: Dict[str, Any], name: str, now: datetime, rng: Optional[random.Random] = None,
                   spoken_news: int = 3) -> List[Segment]:
    """Turn collected data into what Jarvis says, card by card."""
    rng = rng or random.Random()
    segments: List[Segment] = [_greet(now, name, rng)]
    weather = data.get("weather")
    if weather and weather.get("temp") is not None:
        segments.append(_weather(weather, now, rng))
        week = _week(weather.get("days") or [], rng)
        if week is not None:
            segments.append(week)
    segments.append(_agenda(data, now, rng))
    if (data.get("money") or {}).get("dollar"):
        segments.append(_money(data["money"], rng))
    news = [n for n in data.get("news") or [] if n.get("title")]
    if news:
        segments.extend(_news(news, spoken_news, rng))
    if data.get("games"):
        segments.append(_games(data["games"], rng))
    if data.get("pc"):
        segments.append(_pc(data["pc"], rng))

    music = data.get("music") or {}
    if music.get("title"):
        artist = f", de {music['artist']}" if music.get("artist") else ""
        text = (f"E já tem trilha sonora: {music['title']}{artist}." if music.get("playing") else
                f"A música parou em {music['title']}{artist}. É só dar o play pra continuar.")
        segments.append(Segment("music", text, dict(music)))
    else:
        segments.append(Segment("music", rng.choice((
            "Quer começar com música? Clica em tocar que eu coloco as suas curtidas.",
            "Tá muito silêncio aqui. Clica em tocar que eu coloco as suas curtidas.")), {"title": ""}))

    if now.hour >= 18 or now.hour < 5:
        closing = ("Era isso. Boa noite, e se precisar é só chamar.", "Pronto, tudo em dia. Bom descanso.")
    elif now.weekday() >= 5:
        closing = ("Era isso. Aproveita o fim de semana!", "Pronto. Agora vai descansar um pouco.")
    else:
        closing = ("Era isso. Bom trabalho, e se precisar é só chamar.", "Pronto, tudo em dia. Bora fazer acontecer!",
                   "É isso. Tô por aqui se precisar.")
    segments.append(Segment("close", rng.choice(closing)))
    for segment in segments:
        segment.text = plain_separators(segment.text)
    return segments


def estimate_seconds(text: str) -> float:
    """How long the voice takes to say ``text`` (about 16 characters a second)."""
    return max(1.8, len(text or "") / 16.0 + 0.6)


# ── gathering everything ────────────────────────────────────────────────
def collect_briefing_data(cfg, news_limit: int = 3, more_news: int = 5,
                          progress: Optional[Callable[[str, bool], None]] = None) -> Dict[str, Any]:
    """Every source in parallel. ``progress(name, ok)`` is called as each one ends."""
    from .dxs_stores import TaskStore, pc_stats, tasks_path
    from .reminders import ReminderStore, reminders_path

    def pc():
        try:
            import psutil
            psutil.cpu_percent(interval=0.6)
        except Exception:
            pass
        return pc_stats(with_gpu=True)

    sources = {
        "weather": lambda: fetch_weather(cfg),
        "money": fetch_money,
        "games": lambda: fetch_games(cfg.dxs_team),
        "news": lambda: fetch_news(cfg.dxs_news_feeds, limit=news_limit, more=more_news),
        "pc": pc,
        "reminders": lambda: [{"text": r.text, "due": r.due_dt} for r in ReminderStore(reminders_path(cfg)).pending()],
        "tasks": lambda: [t.text for t in TaskStore(tasks_path(cfg)).pending()],
    }

    def run(name: str) -> Any:
        try:
            value = sources[name]()
        except Exception as exc:
            debug_log(f"briefing {name} failed ({type(exc).__name__})", "dxs")
            value = None
        if progress is not None:
            progress(name, bool(value))
        return value

    with ThreadPoolExecutor(max_workers=len(sources)) as pool:
        data = dict(zip(sources, pool.map(run, sources)))
    debug_log("briefing data ready: " + ", ".join(k for k, v in data.items() if v), "dxs")
    return data
