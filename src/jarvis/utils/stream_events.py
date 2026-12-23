"""New followers, subscribers and tips of the user's live, from StreamElements (DXS edition).

StreamElements already gathers Twitch, YouTube and Kick for the alerts of the
user's overlay. This listens to the same activities with the user's own token,
which stays in the config of this PC.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Optional

from ..debug import debug_log

GATEWAY = "wss://astro.streamelements.com"
_KINDS = {"follow": ("Novo seguidor!", "{who} te seguiu na {where}"), "subscriber": ("Novo inscrito!", "{who} virou inscrito na {where}"),
          "sponsor": ("Novo membro!", "{who} virou membro na {where}"), "tip": ("Doação!", "{who} mandou {amount}"),
          "cheer": ("Bits!", "{who} mandou {amount} bits"), "superchat": ("Super Chat!", "{who} mandou {amount}"), "raid": ("Raid!", "{who} chegou com {amount} pessoas")}
_PLACES = {"twitch": "Twitch", "youtube": "YouTube", "kick": "Kick", "facebook": "Facebook", "trovo": "Trovo"}


@dataclass(frozen=True)
class LiveEvent:
    kind: str
    title: str
    text: str


def clean_token(text: str) -> str:
    """The token as pasted, without spaces, quotes or line breaks; "" when it does not look like one."""
    token = re.sub(r"[\s\"']", "", text or "")
    return token if token.count(".") == 2 and len(token) > 60 else ""


def read_event(message: Any) -> Optional[LiveEvent]:
    """One activity of the gateway as something to show, None for everything else."""
    if not isinstance(message, dict) or message.get("topic") != "channel.activities" or message.get("type") != "message":
        return None
    data = message.get("data") or {}
    details, words = data.get("data") or {}, _KINDS.get(str(data.get("type")))
    if words is None:
        return None
    who = " ".join(str(details.get("displayName") or details.get("username") or "Alguém").split())[:40]
    amount = details.get("amount")
    shown = f"{amount:g}".replace(".", ",") if isinstance(amount, (int, float)) else str(amount or "")
    if data.get("type") in ("tip", "superchat") and details.get("currency"):
        shown = f"{details['currency']} {shown}"
    where = _PLACES.get(str(data.get("provider")), "live")
    return LiveEvent(str(data["type"]), words[0], words[1].format(who=who, where=where, amount=shown or "algo"))


class ActivityListener:
    """Blocking loop for a worker thread. ``tell`` gets each event, ``refused`` the reason when the token is not taken."""

    def __init__(self, token: str, tell: Callable[[LiveEvent], None], refused: Callable[[str], None], connect: Optional[Callable] = None):
        self._token, self._tell, self._refused, self._connect = token, tell, refused, connect
        self._ws, self.stopped = None, False

    def stop(self) -> None:
        self.stopped = True
        try:
            if self._ws is not None:
                self._ws.close()
        except Exception:
            pass

    def run(self, sleep: Callable[[float], None]) -> None:
        wait = 5.0
        while not self.stopped:
            try:
                if self._listen():
                    return
                wait = 5.0
            except Exception as exc:
                debug_log(f"live events lost ({type(exc).__name__})", "dxs")
            if self.stopped:
                return
            sleep(wait)
            wait = min(300.0, wait * 2)

    def _listen(self) -> bool:
        """One connection, until it drops. True when there is no use in trying again."""
        connect = self._connect
        if connect is None:
            import websocket

            connect = websocket.create_connection
        self._ws = connect(GATEWAY, timeout=75)
        try:
            self._ws.send(json.dumps({"type": "subscribe", "nonce": str(uuid.uuid4()), "data": {
                "topic": "channel.activities", "token": self._token, "token_type": "jwt"}}))
            while not self.stopped:
                try:
                    message = json.loads(self._ws.recv() or "null")
                except TimeoutError:
                    self._ws.ping()
                    continue
                except Exception as exc:
                    if type(exc).__name__ == "WebSocketTimeoutException":
                        self._ws.ping()
                        continue
                    raise
                if isinstance(message, dict) and message.get("type") == "response" and message.get("error"):
                    self._refused(str(message.get("error")))
                    return True
                event = read_event(message)
                if event is not None:
                    self._tell(event)
        finally:
            self._ws.close()
        return self.stopped
