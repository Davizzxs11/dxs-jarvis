"""The match of the user's team, minute by minute (DXS edition). Same source as the briefing."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from .briefing import USER_AGENT, parse_games

SCORES = "https://site.api.espn.com/apis/site/v2/sports/soccer/all/scoreboard"


@dataclass(frozen=True)
class MatchNews:
    kind: str               # start, goal, against, end
    title: str
    text: str
    home: str = ""
    away: str = ""
    before: Tuple[int, int] = (0, 0)
    score: Tuple[int, int] = (0, 0)


def today(team: str, get: Optional[Callable] = None, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Today's matches of the team, without the crests."""
    if get is None:
        import requests

        get = requests.get
    reply = get(SCORES, params={"limit": 300}, timeout=8, headers={"User-Agent": USER_AGENT})
    reply.raise_for_status()
    return [game for game in parse_games(reply.json(), team, now) if game["mine"]]


def line(game: Dict[str, Any]) -> str:
    if game["state"] == "pre":
        return f"{game['home']} x {game['away']}, às {game['time']}"
    return f"{game['home']} {game['home_score'] or 0} x {game['away_score'] or 0} {game['away']}"


class MatchWatch:
    """Tells what changed since the last look. What had already happened is not news."""

    def __init__(self, team: str):
        self.team = team
        self._seen: Dict[str, tuple] = {}

    def news(self, games: List[Dict[str, Any]]) -> List[MatchNews]:
        from .briefing import _fold

        found = []
        for game in games:
            key = f"{game['home']}|{game['away']}"
            home, away = (int(game[side] or 0) if str(game[side] or "0").isdigit() else 0 for side in ("home_score", "away_score"))
            now, before = (game["state"], home, away), self._seen.get(key)
            self._seen[key] = now
            if before is None or before == now:
                continue
            at_home = _fold(self.team) in _fold(game["home"])
            mine, theirs = (home, away) if at_home else (away, home)
            was_mine, was_theirs = (before[1], before[2]) if at_home else (before[2], before[1])
            if mine > was_mine:
                found.append(MatchNews("goal", f"GOOOL do {game['home'] if at_home else game['away']}!", line(game),
                                       game["home"], game["away"], before[1:], now[1:]))
            elif theirs > was_theirs:
                found.append(MatchNews("against", f"Gol do {game['away'] if at_home else game['home']}", line(game)))
            elif mine < was_mine or theirs < was_theirs:
                found.append(MatchNews("against", "Gol anulado", line(game)))
            if before[0] == "pre" and now[0] == "in":
                found.append(MatchNews("start", "Começou o jogo", line(game)))
            elif before[0] != "post" and now[0] == "post":
                how = "Vitória!" if mine > theirs else "Empate" if mine == theirs else "Fim de jogo"
                found.append(MatchNews("end", how, line(game)))
        return found

    @staticmethod
    def pause(games: List[Dict[str, Any]], now: datetime) -> int:
        """Seconds until the next look: a minute during a match, longer when there is none."""
        if any(game["state"] == "in" for game in games):
            return 45
        for game in games:
            if game["state"] == "pre":
                hour, minute = map(int, game["time"].split(":"))
                wait = (now.replace(hour=hour, minute=minute, second=0, microsecond=0) - now).total_seconds()
                return int(max(60, min(3600, wait - 60)))
        return 3600
