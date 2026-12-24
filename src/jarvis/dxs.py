"""DXS edition: first-run configuration and the Groq key check.

The upstream defaults target a local Ollama install. The DXS edition starts
on Groq (free hosted OpenAI-compatible API) and Brazilian Portuguese instead,
so a fresh install needs nothing but a Groq API key.

``seed_dxs_config`` writes the DXS starting values into the shared config
file, keeping every value the user already saved. It runs on each desktop
start and is idempotent: once the seed marker is stored it never touches the
file again, so later changes in Settings are respected.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .config import (
    GROQ_BASE_URL,
    GROQ_CHAT_MODEL,
    GROQ_FAST_MODEL,
    _load_json,
    _save_json,
    get_config_path,
)
from .debug import debug_log

# Bumped when the seed gains new keys that existing DXS installs should get.
DXS_SEED_VERSION = 2
_SEED_MARKER = "dxs_seed_version"

GROQ_KEYS_URL = "https://console.groq.com/keys"

DXS_SEED_CONFIG: Dict[str, Any] = {
    "llm_provider": "openai_compatible",
    "llm_base_url": GROQ_BASE_URL,
    "llm_chat_model": GROQ_CHAT_MODEL,
    "fast_model": GROQ_FAST_MODEL,
    "llm_fallback_model": GROQ_FAST_MODEL,
    # Groq serves no embeddings: memory search uses keywords.
    "embedding_provider": "",
    "wake_word": "jarvis",
    "notch_enabled": True,
    # Hearing: quick to answer, in Portuguese, and light beside a game.
    "whisper_language": "pt",
    "whisper_beam_size": 2,
    "whisper_compute_type": "int8_float16",
    "whisper_adapt": True,
    "endpoint_silence_ms": 500,
    "voice_min_energy": 0.008,
    "intent_judge_timeout_sec": 2.5,
    "stop_commands": ["stop", "quiet", "shush", "silence", "enough", "shut up", "pare", "chega", "silêncio", "cala a boca", "pode parar",
                      "para de falar", "jarvis para", "para!", "tá bom!", "ok!"],
}


def seed_dxs_config(path: Optional[Path] = None) -> bool:
    """Write the DXS starting values once. Returns True when the file changed.

    An existing OpenAI-compatible server choice (provider plus base URL) is
    kept with its models; otherwise the Groq connection is written. Other
    values the user already saved win over the seed.
    """
    cfg_path = Path(path) if path is not None else get_config_path()
    data = _load_json(cfg_path)
    try:
        seeded = int(data.get(_SEED_MARKER, 0) or 0)
    except (TypeError, ValueError):
        seeded = 0
    if seeded >= DXS_SEED_VERSION:
        return False

    connection_keys = {"llm_provider", "llm_base_url", "llm_chat_model",
                       "fast_model", "llm_fallback_model"}
    own_server = (
        data.get("llm_provider") == "openai_compatible"
        and str(data.get("llm_base_url", "") or "").strip()
    )
    for key, value in DXS_SEED_CONFIG.items():
        if key in connection_keys:
            if not own_server and not seeded:
                data[key] = value
            continue
        if key not in data or data.get(key) in ("", None):
            data[key] = value
    data[_SEED_MARKER] = DXS_SEED_VERSION

    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    ok = _save_json(cfg_path, data)
    debug_log(f"DXS seed written to config (ok={ok})", "config")
    return bool(ok)


def uses_groq(cfg: Any) -> bool:
    """True when the active chat provider is Groq."""
    return (
        str(getattr(cfg, "llm_provider", "") or "") == "openai_compatible"
        and str(getattr(cfg, "llm_base_url", "") or "").rstrip("/") == GROQ_BASE_URL
    )


def needs_groq_key(cfg: Any) -> bool:
    """True when Groq is the provider but no API key is saved yet."""
    return uses_groq(cfg) and not str(getattr(cfg, "llm_api_key", "") or "").strip()


def save_groq_key(key: str, path: Optional[Path] = None) -> bool:
    """Store the Groq API key in the shared config, keeping other values."""
    key = (key or "").strip()
    if not key:
        return False
    cfg_path = Path(path) if path is not None else get_config_path()
    data = _load_json(cfg_path)
    data["llm_api_key"] = key
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    return bool(_save_json(cfg_path, data))


# ── Groq model choice ───────────────────────────────────────────────────
# Groq retires and adds models over time. Instead of trusting fixed names,
# the desktop asks Groq which models the account can use and keeps the
# configured ones only while they are still served.

_CHAT_PREFERENCE = (
    "llama-3.3-70b-versatile",
    "openai/gpt-oss-120b",
    "moonshotai/kimi-k2-instruct",
    "qwen/qwen3-32b",
    "openai/gpt-oss-20b",
)
_FAST_PREFERENCE = (
    "llama-3.1-8b-instant",
    "openai/gpt-oss-20b",
    "qwen/qwen3-32b",
)
# Families that are not general chat models (speech, safety, agents).
_NOT_CHAT = ("whisper", "tts", "orpheus", "playai", "guard", "compound",
             "distil", "embed", "vision", "safeguard")


def _is_chat_model(model_id: str) -> bool:
    low = model_id.lower()
    return not any(word in low for word in _NOT_CHAT)


def choose_groq_models(available, current_chat: str = "",
                       current_fast: str = "") -> Optional[Dict[str, str]]:
    """Pick chat and fast models from the ids Groq serves.

    Configured models that are still available are kept. Returns None when
    nothing usable is served (the caller then leaves the config alone).
    """
    ids = [m for m in available if isinstance(m, str) and m]
    chat_ids = [m for m in ids if _is_chat_model(m)]
    if not chat_ids:
        return None

    def pick(current: str, preference) -> str:
        if current and current in chat_ids:
            return current
        for name in preference:
            if name in chat_ids:
                return name
        for name in preference:  # same family under a new version suffix
            stem = name.split("/")[-1].rsplit("-", 1)[0]
            for model in chat_ids:
                if stem and stem in model:
                    return model
        return chat_ids[0]

    chat = pick(current_chat, _CHAT_PREFERENCE)
    fast = pick(current_fast, _FAST_PREFERENCE)
    return {"llm_chat_model": chat, "fast_model": fast, "llm_fallback_model": fast}


def sync_groq_models(cfg: Any, list_models: Optional[Callable[[], list]] = None,
                     path: Optional[Path] = None) -> Optional[Dict[str, str]]:
    """Replace configured Groq models that Groq no longer serves.

    Returns the models written, or None when nothing changed or Groq could
    not be asked.
    """
    if not uses_groq(cfg) or needs_groq_key(cfg):
        return None
    if list_models is None:
        from .llm import OpenAICompatibleBackend

        backend = OpenAICompatibleBackend(cfg.llm_base_url, api_key=cfg.llm_api_key)
        list_models = lambda: backend.list_models(timeout_sec=8.0)  # noqa: E731
    try:
        available = list_models() or []
    except Exception as exc:
        debug_log(f"groq model list failed ({type(exc).__name__})", "config")
        return None
    if not available:
        return None
    chosen = choose_groq_models(available, cfg.llm_chat_model, cfg.fast_model)
    if chosen is None:
        return None
    current = {"llm_chat_model": cfg.llm_chat_model, "fast_model": cfg.fast_model,
               "llm_fallback_model": cfg.llm_fallback_model}
    if chosen == current:
        return None
    cfg_path = Path(path) if path is not None else get_config_path()
    data = _load_json(cfg_path)
    data.update(chosen)
    if not _save_json(cfg_path, data):
        return None
    print(f"🔁 Groq: usando {chosen['llm_chat_model']} (rápido: {chosen['fast_model']})", flush=True)
    return chosen


# ── replies shown in the desktop notch ──────────────────────────────────
DXS_SAY_PREFIX = "__DXS_SAY__:"


def announce_reply(heard: str, reply: str) -> None:
    """Tell the desktop what was heard and answered by voice (one stdout line).

    The desktop shows it in the notch as a live activity. Text is the
    already redacted query and the spoken reply.
    """
    import json

    try:
        print(DXS_SAY_PREFIX + json.dumps({"heard": heard, "reply": reply}, ensure_ascii=False),
              flush=True)
    except Exception:
        pass


# ── requests the island carries out ─────────────────────────────────────
DXS_ISLAND_PREFIX = "__DXS_ISLAND__:"


def tell_island(action: str, **data: Any) -> None:
    """Ask the desktop for something only it can do (one stdout line, never logged)."""
    import json

    print(DXS_ISLAND_PREFIX + json.dumps({"action": action, **data}, ensure_ascii=False), flush=True)


def count(what: str, name: str = "", cfg: Any = None) -> None:
    """Count something for the trophies. Never gets in the way of the request."""
    from .utils import dxs_stores
    from .utils.life_log import LifeLog

    try:
        LifeLog(dxs_stores.data_dir(cfg) / "vida.json").add(what, name=name)
    except Exception as exc:
        debug_log(f"life log not written ({type(exc).__name__})", "dxs")


def save_choice(values: Dict[str, Any], path: Optional[Path] = None) -> bool:
    """Keep a choice made by voice or text in the config, next to the other values."""
    cfg_path = Path(path) if path is not None else get_config_path()
    data = _load_json(cfg_path)
    data.update(values)
    return bool(_save_json(cfg_path, data))


def current_personality(path: Optional[Path] = None) -> str:
    """How Jarvis speaks right now, read at every reply so a change needs no restart."""
    from .utils.scenes import PERSONALITIES

    chosen = str(_load_json(Path(path) if path is not None else get_config_path()).get("dxs_personality") or "")
    return chosen if chosen in PERSONALITIES else "mordomo"


# ── work orders ─────────────────────────────────────────────────────────
def is_private_order(text: str) -> bool:
    """True for speech or text about the company's work orders, which stays on this PC."""
    from .utils.work_orders import is_clear_request, mentions_order, orders_enabled

    return mentions_order(text) and (orders_enabled() or is_clear_request(text))


def take_order(text: str) -> Optional[str]:
    """Hand a work order request to the desktop (one stdout line).

    Returns what to answer, or None when the text is about something else.
    Nothing of it goes to a model, the dialogue memory or the diary.
    """
    if not is_private_order(text):
        return None
    from .debug import debug_log
    from .utils.work_orders import HELP, NOT_CONNECTED, orders_enabled, parse_order

    request = parse_order(text)
    if request is None or request.action == "ajuda":
        return HELP
    debug_log(f"work order request: {request.action}", "reply")
    print(request.to_line(), flush=True)
    return "Beleza, olha na ilha." if orders_enabled() else NOT_CONNECTED
