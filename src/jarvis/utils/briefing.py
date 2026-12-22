"""Data and script for the DXS "Bom dia, Jarvis" briefing.

``collect_briefing_data`` gathers weather (Open-Meteo), news headlines from
RSS/Atom feeds, PC numbers, reminders and tasks. ``build_briefing`` turns that
into an ordered list of segments: the sentence Jarvis says and the card the
overlay shows while saying it. Everything here runs off the UI thread.
"""

from __future__ import annotations

import html
import random
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

from ..debug import debug_log

# Shopping posts that tech sites mix into their news feeds
PROMO_RE = re.compile(r"\b(promoç(?:ão|ões)|ofertas?|descontos?|cupo(?:m|ns)|black friday)\b", re.IGNORECASE)
MAX_FEED_BYTES = 3 * 1024 * 1024
MAX_IMAGE_BYTES = 2 * 1024 * 1024
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) DXS-Jarvis/1.0"

WEEKDAYS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")
MONTHS = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
          "setembro", "outubro", "novembro", "dezembro")

# WMO weather codes (Open-Meteo) → Portuguese description
WEATHER_TEXT = {
    0: "céu limpo", 1: "poucas nuvens", 2: "parcialmente nublado", 3: "nublado",
    45: "neblina", 48: "neblina", 51: "garoa fraca", 53: "garoa", 55: "garoa forte",
    61: "chuva fraca", 63: "chuva", 65: "chuva forte", 66: "chuva congelante", 67: "chuva congelante",
    71: "neve fraca", 73: "neve", 75: "neve forte", 80: "pancadas de chuva", 81: "pancadas de chuva",
    82: "pancadas fortes de chuva", 95: "trovoadas", 96: "trovoadas com granizo", 99: "trovoadas com granizo",
}


@dataclass
class Segment:
    kind: str          # greet, weather, agenda, news_intro, news, pc, music, close
    text: str          # what Jarvis says (also the caption)
    card: Dict[str, Any] = field(default_factory=dict)


# ── news ────────────────────────────────────────────────────────────────
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _clean_text(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    return " ".join(html.unescape(text).split())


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
        entry = {"title": "", "url": "", "image": "", "summary": "", "source": source or channel_title}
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


def fetch_news(feeds, limit: int = 3, get: Optional[Callable] = None,
               with_images: bool = True) -> List[Dict[str, Any]]:
    """Newest headlines across the feeds, alternating sources, images included."""
    if get is None:
        import requests
        get = requests.get
    per_feed: List[List[Dict[str, Any]]] = []
    for url in feeds or ():
        url = _safe_url(str(url))
        if not url:
            continue
        try:
            raw = _get(url, get, MAX_FEED_BYTES)
        except Exception as exc:
            debug_log(f"briefing feed failed ({type(exc).__name__}): {urlparse(url).netloc}", "dxs")
            continue
        if raw:
            host = urlparse(url).netloc.replace("www.", "").replace("rss.", "")
            items = parse_feed(raw.decode("utf-8", errors="replace"), source=_source_name(host))
            per_feed.append([i for i in items if not PROMO_RE.search(i["title"])])
    picked, seen = [], set()
    for round_ in range(limit):
        for items in per_feed:
            if round_ < len(items) and len(picked) < limit:
                key = items[round_]["title"].lower()
                if key not in seen:
                    seen.add(key)
                    picked.append(dict(items[round_]))
    if with_images:
        for item in picked:
            if item.get("image"):
                try:
                    item["image_bytes"] = _get(item["image"], get, MAX_IMAGE_BYTES, timeout=5.0)
                except Exception:
                    item["image_bytes"] = None
    return picked


def _source_name(host: str) -> str:
    names = {"tecmundo.com.br": "Tecmundo", "g1.globo.com": "g1", "olhardigital.com.br": "Olhar Digital",
             "canaltech.com.br": "Canaltech", "theenemy.com.br": "The Enemy", "uol.com.br": "UOL"}
    for key, name in names.items():
        if host.endswith(key):
            return name
    return host


# ── weather ─────────────────────────────────────────────────────────────
def fetch_weather(cfg, get: Optional[Callable] = None) -> Optional[Dict[str, Any]]:
    if not getattr(cfg, "location_enabled", True):
        return None
    if get is None:
        import requests
        get = requests.get
    from .location import get_location_info

    info = get_location_info(
        config_ip=cfg.location_ip_address,
        auto_detect=cfg.location_auto_detect,
        resolve_cgnat_public_ip=cfg.location_cgnat_resolve_public_ip,
        location_cache_minutes=cfg.location_cache_minutes,
    )
    lat, lon = info.get("latitude"), info.get("longitude")
    if lat is None or lon is None:
        return None
    response = get(
        "https://api.open-meteo.com/v1/forecast",
        params={"latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 1,
                "current": "temperature_2m,weather_code,is_day",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max"},
        timeout=8,
    )
    response.raise_for_status()
    body = response.json()
    current, daily = body.get("current", {}), body.get("daily", {})

    def first(key):
        values = daily.get(key) or []
        return values[0] if values else None

    return {
        "city": info.get("city") or "",
        "temp": current.get("temperature_2m"),
        "code": current.get("weather_code"),
        "is_day": bool(current.get("is_day", 1)),
        "max": first("temperature_2m_max"),
        "min": first("temperature_2m_min"),
        "rain": first("precipitation_probability_max"),
    }


# ── the script ──────────────────────────────────────────────────────────
def _num(value: Any) -> str:
    """25.4 → '25', spoken-friendly."""
    try:
        return str(int(round(float(value))))
    except (TypeError, ValueError):
        return ""


def date_spoken(now: datetime) -> str:
    return f"{WEEKDAYS[now.weekday()]}, {now.day} de {MONTHS[now.month - 1]}"


def _greeting_word(now: datetime) -> str:
    if 5 <= now.hour < 12:
        return "Bom dia"
    if 12 <= now.hour < 18:
        return "Boa tarde"
    return "Boa noite"


def _join(parts: List[str]) -> str:
    parts = [p for p in parts if p]
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " e " + parts[-1]


def build_briefing(data: Dict[str, Any], name: str, now: datetime,
                   rng: Optional[random.Random] = None) -> List[Segment]:
    """Turn collected data into what Jarvis says, card by card."""
    rng = rng or random.Random(now.strftime("%Y%m%d"))
    segments: List[Segment] = []
    hello = _greeting_word(now) + (f", {name}" if name else "")
    segments.append(Segment("greet", f"{hello}! Hoje é {date_spoken(now)}. "
                            + rng.choice(("Vamos ver como está o seu dia.", "Aqui vai o resumo do seu dia.",
                                          "Preparei um resumo rapidinho pra você.")),
                            {"weekday": WEEKDAYS[now.weekday()].capitalize(),
                             "date": f"{now.day} de {MONTHS[now.month - 1]}", "time": now.strftime("%H:%M")}))

    weather = data.get("weather")
    if weather and weather.get("temp") is not None:
        desc = WEATHER_TEXT.get(weather.get("code"), "")
        where = f"Em {weather['city']}" if weather.get("city") else "Aí fora"
        text = f"{where} agora faz {_num(weather['temp'])} graus" + (f", com {desc}" if desc else "") + "."
        if weather.get("max") is not None and weather.get("min") is not None:
            text += f" A máxima hoje é de {_num(weather['max'])} e a mínima de {_num(weather['min'])}"
            rain = weather.get("rain")
            if rain is not None and float(rain) >= 30:
                text += f", com {_num(rain)}% de chance de chuva. " + rng.choice(
                    ("Melhor levar um guarda-chuva.", "Vale ficar de olho no céu."))
            else:
                text += "."
        segments.append(Segment("weather", text, dict(weather, desc=desc)))

    reminders = [r for r in data.get("reminders") or [] if r.get("due") and r["due"].date() == now.date()]
    tasks = list(data.get("tasks") or [])
    if reminders or tasks:
        parts = []
        if reminders:
            items = [f"{r['text']} às {r['due']:%H:%M}" for r in reminders[:3]]
            word = "lembrete" if len(reminders) == 1 else "lembretes"
            parts.append(f"Você tem {len(reminders)} {word} pra hoje: {_join(items)}.")
        if tasks:
            word = "tarefa pendente" if len(tasks) == 1 else "tarefas pendentes"
            lead = "E" if reminders else "Você tem"
            first = tasks[0][:1].lower() + tasks[0][1:]
            parts.append(f"{lead} {len(tasks)} {word}, a primeira é {first}.")
        segments.append(Segment("agenda", " ".join(parts),
                                {"reminders": [{"text": r["text"], "time": r["due"].strftime("%H:%M")} for r in reminders[:4]],
                                 "tasks": tasks[:4], "task_count": len(tasks), "free": False}))
    else:
        segments.append(Segment("agenda", rng.choice(("Sua agenda está livre hoje, nenhum lembrete nem tarefa pendente.",
                                                      "Nada marcado pra hoje. Agenda livre!")),
                                {"reminders": [], "tasks": [], "task_count": 0, "free": True}))

    news = [n for n in data.get("news") or [] if n.get("title")]
    if news:
        ordinals = ("Primeira", "Segunda", "Terceira", "Quarta", "Quinta")
        for i, item in enumerate(news):
            lead = rng.choice(("Nas notícias de hoje.", "Agora, as notícias.")) + " " if i == 0 else ""
            title = item["title"].rstrip(".")
            segments.append(Segment("news", f"{lead}{ordinals[min(i, 4)]}, no {item.get('source') or 'jornal'}: {title}.",
                                    dict(item, index=i + 1, total=len(news))))

    pc = data.get("pc")
    if pc:
        bits = [f"processador em {_num(pc.get('cpu'))}%", f"memória em {_num(pc.get('ram'))}%"]
        gpu = pc.get("gpu") or {}
        if gpu.get("temp") is not None:
            bits.append(f"placa de vídeo a {_num(gpu['temp'])} graus")
        heavy = float(pc.get("cpu") or 0) > 80 or float(pc.get("ram") or 0) > 85
        lead = "Seu PC está meio pesado agora" if heavy else "Seu PC está tranquilo"
        segments.append(Segment("pc", f"{lead}: {_join(bits)}.", dict(pc)))

    music = data.get("music")
    if music and music.get("title"):
        verb = "Está tocando" if music.get("playing") else "Pausado no Spotify"
        artist = f", de {music['artist']}" if music.get("artist") else ""
        segments.append(Segment("music", f"{verb}: {music['title']}{artist}.", dict(music)))
    else:
        segments.append(Segment("music", rng.choice(("Quer começar o dia com música? É só clicar em tocar.",
                                                     "Se quiser uma trilha sonora, clique em tocar.")), {"title": ""}))

    segments.append(Segment("close", rng.choice(("É isso. Tenha um ótimo dia! Se precisar, é só chamar.",
                                                 "Pronto, esse é o seu dia. Estou por aqui se precisar.",
                                                 "Era isso. Bom trabalho hoje!"))))
    return segments


def estimate_seconds(text: str) -> float:
    """How long the voice takes to say ``text`` (about 14 characters a second)."""
    return max(1.6, len(text or "") / 14.0 + 0.5)


def collect_briefing_data(cfg, news_limit: int = 3) -> Dict[str, Any]:
    """Weather, news, PC numbers, today's reminders and pending tasks (in parallel)."""
    from concurrent.futures import ThreadPoolExecutor

    from .dxs_stores import TaskStore, pc_stats, tasks_path
    from .reminders import ReminderStore, reminders_path

    def weather():
        return fetch_weather(cfg)

    def news():
        return fetch_news(cfg.dxs_news_feeds, limit=news_limit)

    def pc():
        try:
            import psutil
            psutil.cpu_percent(interval=0.6)
        except Exception:
            pass
        return pc_stats(with_gpu=True)

    data: Dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {"weather": pool.submit(weather), "news": pool.submit(news), "pc": pool.submit(pc)}
        try:
            data["reminders"] = [{"text": r.text, "due": r.due_dt}
                                 for r in ReminderStore(reminders_path(cfg)).pending()]
        except Exception as exc:
            debug_log(f"briefing reminders failed ({type(exc).__name__})", "dxs")
            data["reminders"] = []
        try:
            data["tasks"] = [t.text for t in TaskStore(tasks_path(cfg)).pending()]
        except Exception as exc:
            debug_log(f"briefing tasks failed ({type(exc).__name__})", "dxs")
            data["tasks"] = []
        for key, job in jobs.items():
            try:
                data[key] = job.result(timeout=20)
            except Exception as exc:
                debug_log(f"briefing {key} failed ({type(exc).__name__})", "dxs")
                data[key] = None if key != "news" else []
    debug_log(f"briefing data ready: news={len(data.get('news') or [])} weather={bool(data.get('weather'))}", "dxs")
    return data
