"""Talk to Jarvis from the phone, through a Telegram bot of the user's own (DXS edition).

The user creates the bot, pastes its key in the panel and pairs one phone with
a code shown on this PC. Nobody else is answered. Work orders and the company's
system are refused here: what goes through Telegram leaves the PC.
"""

from __future__ import annotations

import hmac
import re
import secrets
import threading
from typing import Any, Callable, Dict, Optional

from ..debug import debug_log

API = "https://api.telegram.org/bot{token}/{method}"
KEY = re.compile(r"\d{6,12}:[A-Za-z0-9_-]{30,50}")
MOST_TRIES = 5
WELCOME = ("Pronto, agora eu te ouço por aqui. Tenta: “toca minhas curtidas”, “pausa”, “modo foco”, “desliga o pc” ou me pergunta alguma coisa.")
NOT_PAIRED = "Esse Jarvis já tem dono."
ONLY_ON_PC = "Coisa do sistema de O.S. e senha eu só faço no PC, pra não passar pelo Telegram."


def new_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


class PhoneBot:
    """``answer`` turns a message into a reply; ``save`` keeps the paired chat in the config."""

    def __init__(self, key: str, chat: str, code: str, answer: Callable[[str], Optional[str]], save: Callable[[Dict[str, Any]], object], http: Any = None):
        self._key, self.chat, self._code, self._answer, self._save = key, str(chat or ""), str(code or ""), answer, save
        self._http, self._tries, self._next = http, 0, 0
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # ── life ─────────────────────────────────────────────────────────
    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="dxs-phone", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _call(self, method: str, data: Dict[str, Any], patience: float = 15.0) -> Any:
        http = self._http
        if http is None:
            import requests as http
        reply = http.post(API.format(token=self._key, method=method), json=data, timeout=patience)
        if reply.status_code == 401:
            raise PermissionError
        reply.raise_for_status()
        return reply.json().get("result")

    def _loop(self) -> None:
        wait = 3.0
        try:  # what was sent while the PC was off is not obeyed now
            old = self._call("getUpdates", {"offset": -1, "timeout": 0}) or []
            self._next = old[-1]["update_id"] + 1 if old else 0
        except PermissionError:
            debug_log("phone key refused", "dxs")
            return
        except Exception as exc:
            debug_log(f"phone not reached ({type(exc).__name__})", "dxs")
        while not self._stop.is_set():
            try:
                self.poll()
                wait = 3.0
            except PermissionError:
                debug_log("phone key refused", "dxs")
                return
            except Exception as exc:  # the address holds the key, so only the kind of error is logged
                debug_log(f"phone poll failed ({type(exc).__name__})", "dxs")
                self._stop.wait(wait)
                wait = min(120.0, wait * 2)

    def poll(self) -> None:
        """Wait for messages once and answer them."""
        for update in self._call("getUpdates", {"offset": self._next, "timeout": 25, "allowed_updates": ["message"]}, 40.0) or []:
            self._next = max(self._next, int(update["update_id"]) + 1)
            message = update.get("message") or {}
            chat, text = message.get("chat") or {}, str(message.get("text") or "").strip()
            if chat.get("type") == "private" and text:
                reply = self.receive(str(chat.get("id")), text)
                if reply:
                    self.say(str(chat["id"]), reply)

    def say(self, chat: str, text: str) -> None:
        self._call("sendMessage", {"chat_id": chat, "text": text[:4000]})

    # ── who may talk ─────────────────────────────────────────────────
    def receive(self, chat: str, text: str) -> Optional[str]:
        if not self.chat:
            return self._pair(chat, text)
        if chat != self.chat:
            return None  # strangers get silence
        if text.startswith("/start"):
            return WELCOME
        return self._obey(text)

    def _pair(self, chat: str, text: str) -> Optional[str]:
        said = "".join(re.findall(r"\d", text))
        if not self._code or self._tries >= MOST_TRIES:
            return None
        if not said:
            return "Manda o código de 6 números que aparece no PC."
        if not hmac.compare_digest(said, self._code):
            self._tries += 1
            return "Código errado. Confere no PC." if self._tries < MOST_TRIES else "Muitas tentativas. Gera outro código no PC."
        self.chat, self._code = chat, ""
        self._save({"dxs_phone_chat": chat, "dxs_phone_code": ""})
        return WELCOME

    def _obey(self, text: str) -> str:
        from ..dxs import is_private_order
        from ..reply.quick_tools import parse_tool

        request = parse_tool(text)
        if is_private_order(text) or (request is not None and request[0] == "wifi"):
            return ONLY_ON_PC
        try:
            return self._answer(text) or "Feito."
        except Exception as exc:
            debug_log(f"phone request failed ({type(exc).__name__})", "dxs")
            return "Deu ruim aqui no PC. Tenta de novo."
