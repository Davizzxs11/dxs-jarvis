"""OBS on this PC, through the WebSocket server that comes with it (DXS edition).

The port and the password are read from OBS's own settings file, so there is
nothing to type. Only 127.0.0.1 is ever contacted.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .windows_pc import normalise_name

NOT_OPEN = "O OBS não está aberto."
TURN_ON = "Falta ligar uma vez no OBS: menu Ferramentas, Configurações do servidor WebSocket, marca Ativar e clica em OK."


class ObsError(RuntimeError):
    """The message is ready to be shown."""


def obs_settings(env=os.environ) -> Dict[str, Any]:
    path = Path(env.get("APPDATA", "")) / "obs-studio" / "plugin_config" / "obs-websocket" / "config.json"
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def answer_challenge(password: str, salt: str, challenge: str) -> str:
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()


class Obs:
    """One short conversation with OBS. Use it as a context manager."""

    def __init__(self, connect: Optional[Callable[..., Any]] = None, settings: Optional[Dict[str, Any]] = None):
        self._connect, self._settings, self._ws, self._count = connect, settings, None, 0

    def __enter__(self) -> "Obs":
        settings = obs_settings() if self._settings is None else self._settings
        if not settings.get("server_enabled"):
            raise ObsError(TURN_ON)
        if self._connect is None:
            import websocket

            self._connect = websocket.create_connection
        try:
            self._ws = self._connect(f"ws://127.0.0.1:{int(settings.get('server_port') or 4455)}", timeout=4)
            hello = json.loads(self._ws.recv())["d"]
            identify: Dict[str, Any] = {"rpcVersion": 1, "eventSubscriptions": 0}
            if "authentication" in hello:
                needed = hello["authentication"]
                identify["authentication"] = answer_challenge(str(settings.get("server_password") or ""), needed["salt"], needed["challenge"])
            self._ws.send(json.dumps({"op": 1, "d": identify}))
            if json.loads(self._ws.recv()).get("op") != 2:
                raise ObsError("O OBS não aceitou a conexão.")
        except ObsError:
            raise
        except Exception as exc:
            raise ObsError(NOT_OPEN) from exc
        return self

    def __exit__(self, *_exc) -> None:
        if self._ws is not None:
            self._ws.close()

    def ask(self, request: str, **data: Any) -> Dict[str, Any]:
        self._count += 1
        mark = str(self._count)
        try:
            self._ws.send(json.dumps({"op": 6, "d": {"requestType": request, "requestId": mark, "requestData": data}}))
            while True:
                message = json.loads(self._ws.recv())
                if message.get("op") == 7 and message["d"].get("requestId") == mark:
                    break
        except Exception as exc:
            raise ObsError("O OBS parou de responder.") from exc
        status = message["d"].get("requestStatus") or {}
        if not status.get("result"):
            raise ObsError({501: "Isso já estava parado no OBS.", 500: "Isso já estava ligado no OBS."}.get(status.get("code"), "O OBS não deixou fazer isso."))
        return message["d"].get("responseData") or {}

    # ── what Jarvis does with it ─────────────────────────────────────
    def scenes(self) -> List[str]:
        return [str(scene["sceneName"]) for scene in reversed(self.ask("GetSceneList").get("scenes") or [])]

    def go_to(self, spoken: str) -> str:
        """Switch to the scene that sounds most like what was said; returns its name."""
        from rapidfuzz import fuzz

        names, wanted = self.scenes(), normalise_name(spoken)
        best = max(names, key=lambda name: max(fuzz.ratio(wanted, normalise_name(name)), fuzz.partial_ratio(wanted, normalise_name(name)) - 8), default=None)
        if best is None or max(fuzz.ratio(wanted, normalise_name(best)), fuzz.partial_ratio(wanted, normalise_name(best)) - 8) < 70:
            raise ObsError("Não achei essa cena. Você tem: " + ", ".join(names[:8]) + ".")
        self.ask("SetCurrentProgramScene", sceneName=best)
        return best

    def status(self) -> Dict[str, Any]:
        """``live``, ``live_ms``, ``recording`` and ``skipped`` (percent of frames lost on the way)."""
        stream, record = self.ask("GetStreamStatus"), self.ask("GetRecordStatus")
        total = stream.get("outputTotalFrames") or 0
        return {"live": bool(stream.get("outputActive")), "live_ms": int(stream.get("outputDuration") or 0), "recording": bool(record.get("outputActive")),
                "skipped": round(100 * (stream.get("outputSkippedFrames") or 0) / total, 1) if total else 0.0}

    def clip(self, sleep: Callable[[float], None] = time.sleep) -> str:
        """Save the last seconds; returns the file, "" when OBS did not say it."""
        try:
            running = self.ask("GetReplayBufferStatus").get("outputActive")
        except ObsError as exc:
            raise ObsError("Falta ligar o Buffer de Replay no OBS: Configurações, Saída, Buffer de replay.") from exc
        if not running:
            self.ask("StartReplayBuffer")
            raise ObsError("Liguei o buffer de replay agora. O próximo clipe já pega os últimos segundos.")
        self.ask("SaveReplayBuffer")
        sleep(1.2)
        return str(self.ask("GetLastReplayBufferReplay").get("savedReplayPath") or "")

    def microphone(self, muted: bool) -> bool:
        """Mute or open every microphone OBS knows; False when it knows none."""
        special = self.ask("GetSpecialInputs")
        names = [name for key, name in special.items() if key.startswith("mic") and name]
        if not names:
            names = [i["inputName"] for i in self.ask("GetInputList").get("inputs") or [] if i.get("inputKind") == "wasapi_input_capture"]
        for name in names:
            self.ask("SetInputMute", inputName=name, inputMuted=muted)
        return bool(names)
