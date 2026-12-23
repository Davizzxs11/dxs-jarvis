"""Games whose price the user watches on Steam (DXS edition).

Uses the public search and price pages of the store, in reais. Only the name
of the game is sent. The list lives in ``steam.json`` in the data folder.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, List, Optional

from . import dxs_stores
from .windows_pc import normalise_name

SEARCH = "https://store.steampowered.com/api/storesearch/"
DETAILS = "https://store.steampowered.com/api/appdetails"
CHECK_HOURS = 6


@dataclass
class Watched:
    id: int
    name: str
    price: int = 0          # cents when last seen
    discount: int = 0       # percent when last seen


@dataclass(frozen=True)
class Offer:
    id: int
    name: str
    price: int
    discount: int

    @property
    def url(self) -> str:
        return f"https://store.steampowered.com/app/{self.id}/"


def money(cents: int) -> str:
    return "de graça" if cents <= 0 else f"R$ {cents // 100:,}".replace(",", ".") + f",{cents % 100:02d}"


def _json(get: Optional[Callable], url: str, params: dict) -> Any:
    if get is None:
        import requests

        get = requests.get
    reply = get(url, params=params, timeout=10)
    reply.raise_for_status()
    return reply.json()


def search(name: str, get: Optional[Callable] = None) -> Optional[Offer]:
    """The game that best matches a name, with its price now."""
    items = [i for i in (_json(get, SEARCH, {"term": name, "l": "brazilian", "cc": "br"}) or {}).get("items") or [] if i.get("id")]
    wanted = normalise_name(name)
    best = next((i for i in items if normalise_name(str(i.get("name"))) == wanted), items[0] if items else None)
    return price_of(int(best["id"]), str(best.get("name") or name), get) if best else None


def price_of(app: int, name: str, get: Optional[Callable] = None) -> Optional[Offer]:
    data = ((_json(get, DETAILS, {"appids": app, "cc": "br", "l": "brazilian", "filters": "basic,price_overview"}) or {}).get(str(app)) or {}).get("data")
    if not isinstance(data, dict):
        return None
    price = data.get("price_overview") or {}
    if not price and not data.get("is_free"):
        return None  # not on sale at all yet
    return Offer(app, str(data.get("name") or name), int(price.get("final") or 0), int(price.get("discount_percent") or 0))


class SteamList(dxs_stores._JsonList):
    def __init__(self, path: Optional[Path] = None):
        super().__init__(Path(path) if path else dxs_stores.data_dir() / "steam.json")

    def all(self) -> List[Watched]:
        with self._lock:
            return [Watched(int(e["id"]), str(e["name"]), int(e.get("price") or 0), int(e.get("discount") or 0)) for e in self._read_raw() if e.get("id")]

    def _save(self, items: List[Watched]) -> None:
        with self._lock:
            self._write_raw([asdict(item) for item in items])

    def add(self, offer: Offer) -> None:
        self._save([w for w in self.all() if w.id != offer.id] + [Watched(offer.id, offer.name, offer.price, offer.discount)])

    def remove(self, name: str) -> Optional[str]:
        wanted = normalise_name(name)
        gone = next((w for w in self.all() if wanted and wanted in normalise_name(w.name)), None)
        if gone is not None:
            self._save([w for w in self.all() if w.id != gone.id])
        return gone.name if gone else None

    def check(self, get: Optional[Callable] = None) -> List[Offer]:
        """The watched games that got cheaper since the last look."""
        news, now = [], []
        for game in self.all():
            try:
                offer = price_of(game.id, game.name, get)
            except Exception:
                offer = None
            if offer is None:
                now.append(game)
                continue
            if offer.discount > game.discount or (game.price and offer.price < game.price):
                news.append(offer)
            now.append(Watched(game.id, offer.name, offer.price, offer.discount))
        if now:
            self._save(now)
        return news
