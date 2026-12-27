import os
import sys
import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional
from dotenv import load_dotenv

from .utils.scenes import PERSONALITIES, THEMES


# ============================================================================
# SUPPORTED CHAT MODELS - Single Source of Truth
# ============================================================================
# This is the authoritative list of officially supported chat models.
# Other modules should import from here rather than defining their own lists.

SUPPORTED_CHAT_MODELS: Dict[str, Dict[str, str]] = {
    "gemma4:e2b": {
        "openai_id": "google/gemma-4-E2B-it",
        "name": "Gemma 4 E2B (Low memory)",
        "description": "Fast, multimodal, effective 2B, a little dumb, occasionally fumbles tool calls; ~7.2GB download",
        "size": "~7.2GB",
        "vram": "8GB+",
    },
    "gemma4:e4b": {
        "openai_id": "google/gemma-4-E4B-it",
        "name": "Gemma 4 E4B (Default)",
        "description": "Smarter tool use and reasoning, multimodal, effective 4B, ~9.6GB download",
        "size": "~9.6GB",
        "vram": "16GB+",
    },
    "qwen3.8:27b": {
        "openai_id": "Qwen/Qwen3.8-27B",
        "name": "Qwen 3.8 27B (High-end)",
        "description": "Best performance, ~18GB download",
        "size": "~18GB",
        "vram": "24GB+",
    },
    "qwen3.5:0.8b": {
        "openai_id": "Qwen/Qwen3.5-0.8B",
        "name": "Qwen 3.5 0.8B (Low-VRAM)",
        "description": "Tiny agentic model, strong reasoning for its size, built for tool-use flows; ~1.0GB download",
        "size": "~1.0GB",
        "vram": "2GB+",
    },
}

# The quality-first chat default; setup adapts it to the memory budget.
DEFAULT_CHAT_MODEL = "gemma4:e4b"
DEFAULT_EMBEDDING_MODEL = "nomic-embed-text"
SUPPORTED_EMBEDDING_MODEL_IDS = (DEFAULT_EMBEDDING_MODEL,)
SUPPORTED_OPENAI_EMBEDDING_MODEL_IDS = ("nomic-ai/nomic-embed-text-v1.5",)
# Ollama-path default for the fast tier (voice intent, tool routing, and the
# other real-time classification passes). On an OpenAI-compatible chat
# provider an unset fast model resolves to the active chat model instead —
# this pull-name only exists on Ollama.
DEFAULT_FAST_MODEL = "gemma4:e2b"

# DXS defaults: Groq hosts open models behind a free OpenAI-compatible API.
# The large model answers; the small one handles fast-tier work (intent, tool
# routing) and takes over when the large free quota runs out (HTTP 429).
# The desktop replaces either one when Groq stops serving it (jarvis.dxs).
GROQ_BASE_URL = "https://api.groq.com/openai/v1"
GROQ_CHAT_MODEL = "openai/gpt-oss-120b"
GROQ_FAST_MODEL = "openai/gpt-oss-20b"
SUPPORTED_FAST_MODEL_IDS = ("qwen3.5:0.8b", "gemma4:e2b", "gemma4:e4b")


def get_model_recommendations(provider: str) -> dict[str, tuple[str, ...]]:
    """Model-family names for each role; names do not certify a server runtime."""
    if provider == "ollama":
        return {"Chat": tuple(SUPPORTED_CHAT_MODELS), "Fast": SUPPORTED_FAST_MODEL_IDS,
                "Embedding": SUPPORTED_EMBEDDING_MODEL_IDS}
    if provider == "openai_compatible":
        return {
            "Chat": tuple(info["openai_id"] for info in SUPPORTED_CHAT_MODELS.values()),
            "Fast": tuple(SUPPORTED_CHAT_MODELS[model]["openai_id"] for model in SUPPORTED_FAST_MODEL_IDS),
            "Embedding": SUPPORTED_OPENAI_EMBEDDING_MODEL_IDS,
        }
    return {"Chat": (), "Fast": (), "Embedding": ()}


def get_supported_model_ids() -> set[str]:
    """Get set of supported model IDs for quick lookup."""
    return set(SUPPORTED_CHAT_MODELS.keys())


def _default_dictation_hotkey() -> str:
    """Return the platform-appropriate default dictation hotkey.

    Aligned with WisprFlow defaults:
    - Windows: Ctrl+Win (pynput maps Win to ``cmd``)
    - macOS: Fn is not detectable by pynput, so use Ctrl+Option (WisprFlow
      fallback when Fn is unavailable)
    - Linux: Ctrl+Alt (mirrors macOS fallback)
    """
    if sys.platform == "win32":
        return "ctrl+cmd"
    elif sys.platform == "darwin":
        return "ctrl+alt"
    else:
        return "ctrl+alt"


def _default_db_path() -> str:
    base = Path.home() / ".local" / "share" / "jarvis"
    base.mkdir(parents=True, exist_ok=True)
    return str(base / "jarvis.db")


@dataclass(frozen=True)
class Settings:
    # Database & Storage
    db_path: str
    sqlite_vss_path: str | None

    # LLM & AI Models
    # Provider-aware fields (see src/jarvis/llm/llm.spec.md). The
    # `ollama_*` fields below are kept as aliases so any caller still
    # reading them keeps working when the provider is Ollama.
    llm_provider: str  # "ollama" | "openai_compatible"
    llm_base_url: str
    llm_api_key: str
    llm_chat_model: str
    llm_fallback_model: str  # retried once on HTTP 429 (Groq free quota)
    llm_thinking_enabled: bool
    embedding_provider: str  # "" (= same as llm_provider) | "ollama" | "openai_compatible"
    embedding_base_url: str
    embedding_api_key: str
    embedding_model: str
    # Disk-format aliases. Older config files name these fields, so they
    # stay readable here; the loader promotes their values into the
    # provider-aware fields above so everything inside the codebase reads
    # ``llm_*`` / ``embedding_*`` only.
    ollama_base_url: str
    ollama_embed_model: str
    ollama_chat_model: str
    llm_chat_timeout_sec: float
    llm_tools_timeout_sec: float
    # Tight deadline for the cheap distil passes used by memory_digest and
    # tool_result_digest. Separate from `llm_tools_timeout_sec` because
    # those paths run a small classification-shaped LLM call, not a
    # long-running tool — a 5-minute ceiling there would stall replies.
    llm_digest_timeout_sec: float
    llm_embedding_timeout_sec: float

    # Runtime flags
    use_stdin: bool
    voice_debug: bool

    # Text-to-Speech
    tts_enabled: bool
    tts_engine: str  # "piper" (default) or "chatterbox"
    tts_voice: str | None
    tts_rate: int | None  # Words per minute (WPM), 200=normal
    tts_chatterbox_device: str  # "cuda", "auto", or "cpu" for Chatterbox
    tts_chatterbox_audio_prompt: str | None  # Path to audio file for voice cloning with Chatterbox
    tts_chatterbox_exaggeration: float  # Emotion exaggeration control (0.0-1.0+)
    tts_chatterbox_cfg_weight: float  # CFG weight for quality/speed trade-off

    # Piper TTS
    tts_piper_model_path: str | None  # Path to .onnx voice model
    tts_piper_speaker: int | None  # Speaker ID for multi-speaker models
    tts_piper_length_scale: float  # Speed: <1.0 faster, >1.0 slower
    tts_piper_noise_scale: float  # Audio variation
    tts_piper_noise_w: float  # Phoneme width variation
    tts_piper_sentence_silence: float  # Post-sentence silence in seconds

    # Voice Input & Audio
    voice_device: str | None
    sample_rate: int
    voice_min_energy: float

    # Voice Collection & Timing
    voice_collect_seconds: float
    voice_max_collect_seconds: float

    # Wake Word Detection
    wake_word: str
    wake_aliases: list[str]
    wake_fuzzy_ratio: float
    stop_commands: list[str]
    stop_command_fuzzy_ratio: float

    # Whisper Speech Recognition
    whisper_model: str
    whisper_backend: str  # "auto", "mlx", or "faster-whisper"
    whisper_device: str  # "cuda", "auto", or "cpu" (only for faster-whisper)
    whisper_compute_type: str
    whisper_language: str
    whisper_beam_size: int
    whisper_adapt: bool
    whisper_min_confidence: float
    whisper_no_speech_threshold: float
    whisper_min_audio_duration: float

    # Voice Activity Detection (VAD)
    vad_enabled: bool
    vad_aggressiveness: int
    vad_frame_ms: int
    vad_pre_roll_ms: int
    endpoint_silence_ms: int
    max_utterance_ms: int
    tts_max_utterance_ms: int

    # UI/UX Features
    tune_enabled: bool
    hot_window_enabled: bool
    hot_window_seconds: float
    low_power_mode: bool

    # Echo Detection
    echo_energy_threshold: float
    echo_tolerance: float

    # Fast tier — the small, warm, low-latency model behind the real-time
    # classification passes (the Model tiers table in llm.spec.md is the
    # authoritative context list).
    # Always resolved at config load: an explicit user value wins; unset
    # resolves to the small Ollama default on the Ollama chat path and to
    # the active chat model on an OpenAI-compatible provider. Read via
    # ``jarvis.llm.resolve_model(cfg, Tier.FAST)``.
    fast_model: str
    intent_judge_timeout_sec: float
    intent_judge_thinking_enabled: bool

    # Transcript Buffer - ambient speech context for intent judge
    transcript_buffer_duration_sec: float

    # Memory & Dialogue
    # Drives both the short-term memory window and forced diary update interval
    dialogue_memory_timeout: float
    memory_enrichment_max_results: int
    memory_enrichment_source: str  # "all", "diary", or "graph"
    # Tool-call + tool-result messages from prior replies in the hot window
    # are re-injected into the next turn so follow-ups can reuse them instead
    # of re-fetching. These knobs cap how many prior tool turns survive and
    # how much of each tool payload is retained (the fence markers of
    # UNTRUSTED WEB EXTRACT blocks are preserved on truncation).
    tool_carryover_max_turns: int
    tool_carryover_per_entry_chars: int
    # Distil diary + graph into a short relevance-filtered note via a cheap
    # LLM pass before injecting into the reply system prompt. When None
    # (the default), it auto-enables for SMALL models (≤7B) and stays off
    # for larger models that can handle raw dumps. Set explicitly to force.
    memory_digest_enabled: Optional[bool]
    # Distil raw tool-result payloads (e.g. webSearch extracts) into a
    # short, attributed fact note via a cheap LLM pass before appending
    # them as tool-role messages. When None (the default), it auto-enables
    # for SMALL models (≤7B) and stays off for larger models that ground
    # on the raw payload reliably. Set explicitly to force on/off.
    tool_result_digest_enabled: Optional[bool]

    # Agentic Loop
    agentic_max_turns: int
    tool_selection_strategy: str  # "all", "keyword", "embedding", or "llm"
    # Upper bound on toolSearchTool invocations per reply turn. The cap
    # prevents a small model from churning through the escape hatch forever
    # when no tool really fits.
    tool_search_max_calls: int
    # Whether the pre-loop planner is enabled. True = planner always runs;
    # False = planner never runs (legacy behaviour, with the
    # compound_query fallback still active). Default True — the planner
    # fails open to an empty plan so the cost of a miss is one cheap LLM
    # round-trip, and the upside is multi-step queries actually complete.
    planner_enabled: bool
    # Timeout for the planner LLM call. Short because the planner is on
    # the critical path — a long timeout would dominate first-token
    # latency for every query. Planner fails open on timeout.
    planner_timeout_sec: float

    # Location Services
    location_enabled: bool
    location_cache_minutes: int
    location_ip_address: str | None
    location_auto_detect: bool
    location_cgnat_resolve_public_ip: bool

    # Web Search
    web_search_enabled: bool
    # Optional Brave Search API key. When set, Brave is used as the primary
    # fallback when DuckDuckGo is rate-limited or returns no usable content.
    # Empty string means "not configured" — the tool then falls through to
    # the always-on Wikipedia fallback. Free tier is 2,000 queries/month.
    brave_search_api_key: str
    # Zero-config Wikipedia fallback toggle. When True (default), the tool
    # queries Wikipedia's REST summary API as a last resort before giving up
    # with the honest "blocked" envelope. Privacy-light (public API, no key,
    # no account) and language-aware via the Whisper-detected utterance
    # language.
    wikipedia_fallback_enabled: bool

    # Optional background child runs
    background_tasks_enabled: bool

    # Explicitly authorised local documents
    document_search_enabled: bool
    document_search_paths: list[str]

    # Dictation (hold-to-dictate)
    dictation_enabled: bool
    dictation_hotkey: str
    dictation_filler_removal: bool
    dictation_thinking_enabled: bool
    dictation_custom_dictionary: list

    # MCP Integration
    mcps: Dict[str, Any]

    # DXS edition: notch bar at the top of the screen and PC controls
    notch_enabled: bool
    notch_accent_colour: str
    notch_hide_in_fullscreen: bool
    whatsapp_contacts: Dict[str, str]
    spotify_client_id: str
    dxs_user_name: str
    dxs_clipboard_history: bool
    dxs_news_feeds: list
    dxs_city: str
    dxs_team: str
    dxs_island_theme: str
    dxs_personality: str
    dxs_notices: bool
    dxs_leave_time: str
    dxs_copy_help: bool
    dxs_lyrics: bool
    dxs_video_pauses_music: bool
    dxs_duck: bool
    dxs_score: bool
    dxs_fps: bool
    dxs_kick: str
    dxs_twitch: str
    dxs_youtube: str
    dxs_se_token: str
    dxs_phone_key: str
    dxs_phone_chat: str
    dxs_phone_code: str
    dxs_pet: bool
    dxs_pet_wear: str
    dxs_volume: bool
    dxs_sounds: bool
    dxs_shows: bool
    dxs_video: bool
    dxs_video_fullscreen: bool
    dxs_beat: bool
    dxs_opening: bool
    dxs_game_mode: bool
    dxs_bar: bool
    dxs_dock: bool
    dxs_dock_pins: list[str]
    dxs_hide_taskbar: bool
    dxs_panel_shortcut: str



def is_voice_debug_enabled() -> bool:
    """Read the process diagnostic switch without configuration I/O."""
    return os.environ.get("JARVIS_VOICE_DEBUG", "0") == "1"


def get_config_path() -> Path:
    """Select the explicit override or normal per-user configuration file."""
    override = os.environ.get("JARVIS_CONFIG_PATH")
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg) / "jarvis" / "config.json"
    return Path.home() / ".config" / "jarvis" / "config.json"


def _load_json(path: Path) -> Dict[str, Any]:
    try:
        if path.exists():
            with path.open("r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
    except Exception:
        pass
    return {}


def _save_json(path: Path, data: Dict[str, Any]) -> bool:
    """Save config data to JSON file. Returns True on success.

    Writes to a temp file in the same directory and ``os.replace()``s it
    over the target, so a crash mid-write leaves the existing config
    untouched instead of truncated.

    Restricts the saved file to ``0o600`` on POSIX so credentials in
    config (``llm_api_key``, ``embedding_api_key``, ``brave_search_api_key``)
    are not readable by other users on multi-user systems. ``chmod`` is a
    no-op on Windows but is wrapped in a try so platform quirks never
    fail the save.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            try:
                tmp_path.chmod(0o600)
            except OSError:
                pass
            os.replace(tmp_path, path)
        except Exception:
            try:
                tmp_path.unlink()
            except OSError:
                pass
            raise
        return True
    except Exception:
        return False


def _migrate_config(cfg_path: Path, cfg_json: Dict[str, Any]) -> Dict[str, Any]:
    """
    Apply config migrations for version upgrades.

    Returns the (possibly modified) config dict.
    """
    modified = False

    # Get current migration version (0 if not set = pre-migration config)
    migration_version = cfg_json.get("_config_version", 0)

    # Migration v1: tts_engine "system" -> "piper"
    # Piper is now the default TTS with auto-download support.
    if migration_version < 1:
        if cfg_json.get("tts_engine") == "system":
            cfg_json["tts_engine"] = "piper"
            print("📢 Upgraded TTS engine: system → piper (neural voice with auto-download)", flush=True)
            print("   To revert: set \"tts_engine\": \"system\" in config.json", flush=True)
        cfg_json["_config_version"] = 1
        modified = True

    # Migration v2: promote any ``ollama_*`` keys on disk into the
    # provider-aware ``llm_*`` / ``embedding_*`` shape. Default
    # ``llm_provider`` is ``"ollama"`` so existing installs keep their
    # behaviour. The old keys are left in place on disk so a downgrade
    # to an older Jarvis build still finds them.
    if migration_version < 2:
        if "llm_provider" not in cfg_json:
            cfg_json["llm_provider"] = "ollama"
        ollama_url = cfg_json.get("ollama_base_url")
        if ollama_url and not cfg_json.get("llm_base_url"):
            cfg_json["llm_base_url"] = ollama_url
        chat_model = cfg_json.get("ollama_chat_model")
        if chat_model and not cfg_json.get("llm_chat_model"):
            cfg_json["llm_chat_model"] = chat_model
        embed_model = cfg_json.get("ollama_embed_model")
        if embed_model and not cfg_json.get("embedding_model"):
            cfg_json["embedding_model"] = embed_model
        cfg_json["_config_version"] = 2
        modified = True

    # Migration v3: fold the per-context model keys into the two-tier
    # model system. An explicitly chosen judge (or, failing that, router)
    # model becomes ``fast_model``; the old default value does not promote,
    # so default upgrades keep reaching existing installs. The retired keys
    # are removed — every fast-tier context reads ``fast_model`` now.
    if migration_version < 3:
        if not str(cfg_json.get("fast_model", "") or "").strip():
            for old_key in ("intent_judge_model", "tool_router_model"):
                candidate = str(cfg_json.get(old_key, "") or "").strip()
                if candidate and candidate != DEFAULT_FAST_MODEL:
                    cfg_json["fast_model"] = candidate
                    print(f"🧠 Model tiers: kept your {old_key} as fast_model ({candidate})", flush=True)
                    break
        for dead_key in ("intent_judge_model", "tool_router_model",
                         "evaluator_model", "planner_model"):
            cfg_json.pop(dead_key, None)
        cfg_json["_config_version"] = 3
        modified = True

    # Save migrated config
    if modified:
        if _save_json(cfg_path, cfg_json):
            pass  # Silent success
        else:
            print("   ⚠️ Could not save config migration (using new settings in memory).", flush=True)

    return cfg_json


def load_config() -> Dict[str, Any]:
    """
    Load and return the merged configuration dictionary.

    Returns defaults merged with any values from the config file.
    Unlike load_settings(), this returns the raw dict instead of a Settings object.
    """
    cfg_path = get_config_path()
    cfg_json = _load_json(cfg_path)

    # Apply config migrations for version upgrades
    if cfg_json:
        cfg_json = _migrate_config(cfg_path, cfg_json)

    defaults = get_default_config()
    return {**defaults, **cfg_json}


def _ensure_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value]
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    return [str(value)]


def _expand_path(value: Any) -> Optional[str]:
    """Normalise a user-supplied path setting: tilde-expanded string or None.

    User-authored config files and our docs use paths like
    "~/.local/share/jarvis/jarvis.db"; without expansion, mkdir creates or
    fails on a literal '~' directory and the daemon dies at boot (#467).
    """
    if value in (None, "", "null"):
        return None
    try:
        return str(Path(str(value)).expanduser())
    except Exception:
        return str(value)


def _expand_model_reference(value: Any) -> Optional[str]:
    """Normalise a model setting that may name a model rather than a file.

    A Whisper model is given as a size ("medium"), a Hugging Face repo ID
    ("owner/model"), or a directory on disk. Only the last is a path, and
    path normalisation would rewrite the repo ID's separator to a backslash
    on Windows, leaving an identifier the loader cannot resolve. Expansion
    therefore applies to what is recognisably a path and nothing else.
    """
    if value in (None, "", "null"):
        return None
    raw = str(value)
    try:
        is_a_path = raw.startswith("~") or Path(raw).is_absolute() or Path(raw).exists()
    except Exception:
        is_a_path = False
    return _expand_path(raw) if is_a_path else raw


def _parse_news_feeds(value) -> list:
    """A list of http(s) feed URLs, from a list or one URL per line."""
    if isinstance(value, str):
        value = value.splitlines()
    if not isinstance(value, (list, tuple)):
        return []
    feeds = []
    for item in value:
        url = str(item or "").strip()
        if re.match(r"^https?://", url, re.IGNORECASE) and url not in feeds:
            feeds.append(url)
    return feeds[:8]


def _one_of(value: Any, choices, default: str) -> str:
    return value if isinstance(value, str) and value in choices else default


def _parse_whatsapp_contacts(value: Any) -> Dict[str, str]:
    """Accept ``{"name": "number"}`` or Settings lines ``"name -> number"``."""
    pairs: list[tuple[Any, Any]] = []
    if isinstance(value, dict):
        pairs = list(value.items())
    elif isinstance(value, list):
        for line in value:
            if isinstance(line, str) and "->" in line:
                name, _, number = line.partition("->")
                pairs.append((name, number))
    contacts: Dict[str, str] = {}
    for name, number in pairs:
        name_s = str(name or "").strip()
        digits = "".join(ch for ch in str(number or "") if ch.isdigit())
        if name_s and digits:
            contacts[name_s] = digits
    return contacts


def _ensure_dict(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return value
    # Accept list of pairs like [{"name":..., ...}] and convert to dict by name if present
    try:
        if isinstance(value, list):
            out: Dict[str, Any] = {}
            for item in value:
                if isinstance(item, dict):
                    key = str(item.get("name")) if item.get("name") is not None else None
                    if key:
                        out[key] = {k: v for k, v in item.items() if k != "name"}
            if out:
                return out
    except Exception:
        pass
    return {}


def get_default_config() -> Dict[str, Any]:
    """Returns the default configuration values."""
    return {
        # Database & Storage
        "db_path": _default_db_path(),
        "sqlite_vss_path": None,

        # LLM & AI Models
        # Provider-aware fields. Default provider is ``ollama`` so a fresh
        # install needs no extra configuration. The ``ollama_*`` fields are
        # disk-format aliases for older config files; the loader promotes
        # their values into ``llm_*`` / ``embedding_*`` so everything inside
        # the codebase reads the provider-aware keys only.
        "llm_provider": "ollama",
        "llm_base_url": "",  # falls back to ollama_base_url when empty
        "llm_api_key": "",
        "llm_chat_model": "",  # falls back to ollama_chat_model when empty
        # Retried once when the provider answers HTTP 429 (quota reached).
        # Empty = automatic: the Groq fast model when the provider is Groq.
        "llm_fallback_model": "",
        "embedding_provider": "",  # "" = same as llm_provider
        "embedding_base_url": "",
        "embedding_api_key": "",
        "embedding_model": "",  # falls back to ollama_embed_model when empty
        "ollama_base_url": "http://127.0.0.1:11434",
        "ollama_embed_model": DEFAULT_EMBEDDING_MODEL,
        "ollama_chat_model": DEFAULT_CHAT_MODEL,
        "llm_chat_timeout_sec": 180.0,
        "llm_tools_timeout_sec": 300.0,
        # Cheap distil passes should fail fast — a hung digest call would
        # block the reply loop per tool call, amplified by agentic turns.
        "llm_digest_timeout_sec": 8.0,
        "llm_embedding_timeout_sec": 60.0,

        # Runtime flags
        "use_stdin": False,


        # Text-to-Speech
        "tts_enabled": True,
        "tts_engine": "piper",  # "piper" (default) or "chatterbox"
        "tts_voice": None,
        "tts_rate": 200,  # Words per minute (WPM), 200=normal
        "tts_chatterbox_device": "cuda",  # "cuda" (recommended), "auto", or "cpu"
        "tts_chatterbox_audio_prompt": None,  # Path to audio file for voice cloning
        "tts_chatterbox_exaggeration": 0.5,  # Emotion exaggeration (0.0-1.0+)
        "tts_chatterbox_cfg_weight": 0.5,  # CFG weight for quality/speed trade-off

        # Piper TTS
        "tts_piper_model_path": None,  # Path to .onnx voice model
        "tts_piper_speaker": None,  # Speaker ID for multi-speaker models
        "tts_piper_length_scale": 0.9,  # Speed: <1.0 faster, >1.0 slower
        "tts_piper_noise_scale": 0.6,  # Audio variation (higher = more expressive)
        "tts_piper_noise_w": 0.7,  # Phoneme width variation (higher = less regular)
        "tts_piper_sentence_silence": 0.28,  # Post-sentence silence in seconds

        # Voice Input & Audio
        "voice_device": None,
        "sample_rate": 16000,
        "voice_min_energy": 0.02,

        # Voice Collection & Timing
        "voice_collect_seconds": 4.5,
        "voice_max_collect_seconds": 180.0,

        # Wake Word Detection
        "wake_word": "jarvis",
        "wake_aliases": ["joris", "charis", "chavis", "jar is", "jaivis", "jervis", "jarvus", "jarviz", "javis", "jairus", "jarryst", "chyrus",
                         # Brazilian Portuguese pronunciations Whisper tends to produce
                         "jarves", "jarbas", "jarvi", "djarvis", "jarvix", "járvis", "jarvys"],
        "wake_fuzzy_ratio": 0.78,

        # Whisper Speech Recognition
        "whisper_model": "medium",
        "whisper_backend": "auto",  # "auto" (MLX on Apple Silicon, else faster-whisper), "mlx", or "faster-whisper"
        "whisper_device": "auto",  # "cuda" (recommended if available), "auto", or "cpu" (only for faster-whisper)
        "whisper_compute_type": "int8",
        "whisper_language": "",  # Language spoken, such as "pt". Empty detects it in every sentence
        "whisper_beam_size": 5,  # Fewer is faster; a CPU always uses 1
        "whisper_adapt": False,  # Change to a smaller model by itself when speech is read too slowly
        "whisper_min_confidence": 0.3,  # Filter low-confidence segments (hallucinations)
        "whisper_no_speech_threshold": 0.5,  # Hard cutoff: reject segments where no_speech_prob >= this
        "whisper_min_audio_duration": 0.15,

        # Voice Activity Detection (VAD)
        "vad_enabled": True,
        "vad_aggressiveness": 2,
        "vad_frame_ms": 20,
        "vad_pre_roll_ms": 240,
        "endpoint_silence_ms": 800,
        "max_utterance_ms": 12000,
        "tts_max_utterance_ms": 3000,  # Shorter timeout during TTS for quick stop detection

        # UI/UX Features
        "tune_enabled": True,
        "hot_window_enabled": True,
        "hot_window_seconds": 3.0,
        "low_power_mode": False,
        "echo_energy_threshold": 2.0,
        "echo_tolerance": 0.3,  # Time tolerance for echo detection timing

        # Audio Wake Word Detection
        # Intent Judge (LLM-based intent classification)
        # Always used when available, falls back to simple wake word detection
        "llm_thinking_enabled": False,  # Enable thinking/reasoning mode for chat (slower but may improve quality)
        # Fast tier: the small, quick model behind real-time work (voice
        # intent, tool routing, quick classifications). Empty = automatic:
        # DEFAULT_FAST_MODEL on the Ollama chat path, the chat model on an
        # OpenAI-compatible provider.
        "fast_model": "",
        "intent_judge_timeout_sec": 6.0,
        "intent_judge_thinking_enabled": False,  # Enable thinking for intent judge (adds latency to wake detection)

        # Transcript Buffer - used for both retention and context passed to intent judge
        # 120s (2 min) provides enough ambient speech context for intent judging
        # in group conversations. Separate from dialogue memory.
        "transcript_buffer_duration_sec": 120.0,

        # Memory & Dialogue
        # dialogue_memory_timeout drives the short-term memory window AND the forced
        # diary update interval. After a diary update, enrichment retrieves older context.
        "dialogue_memory_timeout": 300.0,
        "memory_enrichment_max_results": 3,
        "memory_enrichment_source": "all",  # "all", "diary", or "graph"
        # Tool carryover: cap re-injected prior tool turns + chars per entry.
        "tool_carryover_max_turns": 2,
        "tool_carryover_per_entry_chars": 1200,
        # None = auto (on for small models ≤7B, off for large). Set true/false to force.
        "memory_digest_enabled": None,
        # Distil raw tool results (e.g. webSearch extracts) into a short
        # attributed fact note for small models. Defaults to off: the extra
        # None = auto (on for small models ≤7B, off for large). Set true/false to force.
        # Auto-on for small models mitigates fetch_web_page's 50k-char payloads
        # blowing the 8192 num_ctx window before the main model sees them.
        "tool_result_digest_enabled": None,

        # Agentic Loop
        "agentic_max_turns": 8,
        "tool_selection_strategy": "llm",
        # Cap the number of toolSearchTool invocations per reply.
        "tool_search_max_calls": 3,
        # Task-list planner (see src/jarvis/reply/planner.spec.md). Runs on
        # the chat model; the fast tier resolves its steps for small models.
        "planner_enabled": True,
        "planner_timeout_sec": 3.0,

        # Stop Commands
        "stop_commands": ["stop", "quiet", "shush", "silence", "enough", "shut up"],
        "stop_command_fuzzy_ratio": 0.8,

        # Location Services
        "location_enabled": True,
        "location_cache_minutes": 60,
        "location_ip_address": None,
        "location_auto_detect": True,
        # When behind CGNAT (100.64.0.0/10), attempt a privacy-light external DNS query to discover true public IP.
        # Uses a single OpenDNS resolver lookup of myip.opendns.com over DNS (no HTTP services). Disable to avoid any external request.
        "location_cgnat_resolve_public_ip": True,

        # Web Search
        "web_search_enabled": True,
        "brave_search_api_key": "",
        "wikipedia_fallback_enabled": True,
        "background_tasks_enabled": False,
        "document_search_enabled": False,
        "document_search_paths": [],

        # Dictation (hold-to-dictate, WisprFlow-like)
        "dictation_enabled": True,
        "dictation_hotkey": _default_dictation_hotkey(),
        "dictation_filler_removal": False,
        "dictation_thinking_enabled": False,  # Enable thinking for dictation filler removal (adds latency)
        "dictation_custom_dictionary": [],

        # MCP Integration (external servers Jarvis can use). No defaults.
        "mcps": {},

        # DXS edition
        "notch_enabled": True,  # Bar at the top centre of the screen
        "notch_accent_colour": "#8b5cf6",  # DXS violet
        "notch_hide_in_fullscreen": True,  # Get out of the way in games/videos
        "whatsapp_contacts": [],  # ["mae -> 5511999999999"] for sendWhatsApp
        "spotify_client_id": "",  # Spotify developer app Client ID (PKCE, Premium)
        "dxs_user_name": "",  # Name in the DXS panel greeting (empty: Windows user)
        "dxs_clipboard_history": True,  # Keep a local history of copied text
        "dxs_news_feeds": [  # RSS/Atom feeds read in the "Bom dia" briefing
            "https://olhardigital.com.br/feed/",
            "https://agenciabrasil.ebc.com.br/rss/ultimasnoticias/feed.xml",
            "https://tecnoblog.net/feed/",
            "https://g1.globo.com/rss/g1/tecnologia/",
            "https://rss.tecmundo.com.br/feed",
        ],
        "dxs_city": "",  # City for the weather, e.g. "Ourinhos, São Paulo" (empty: detected)
        "dxs_team": "",  # Football team mentioned first in the briefing
        "dxs_island_theme": "auto",  # auto, padrao, neon, gelo, lava, natal
        "dxs_personality": "mordomo",  # mordomo, zoeiro, serio
        "dxs_notices": True,  # Jarvis speaks up about heat, rain and finished downloads
        "dxs_leave_time": "17:15",  # When the work day ends, for the rain notice (empty: never)
        "dxs_copy_help": True,  # Offer to translate, summarise or answer a copied text
        "dxs_lyrics": True,  # Synced lyrics in the island while Spotify plays
        "dxs_video": True,  # The island follows the video playing in the browser
        "dxs_video_fullscreen": True,  # and stays, faint, over a video in full screen (games still hide it)
        "dxs_video_pauses_music": True,  # Spotify waits while a video plays
        "dxs_duck": True,  # Music and video go lower while Jarvis speaks or listens
        "dxs_score": True,  # Goals of dxs_team in the island
        "dxs_fps": False,  # FPS of the game in the island (needs RivaTuner running)
        "dxs_kick": "",  # Channels, for the chat of the live
        "dxs_twitch": "",
        "dxs_youtube": "",
        "dxs_se_token": "",  # StreamElements token of the user, for new followers
        "dxs_phone_key": "",  # Key of the user's own Telegram bot
        "dxs_phone_chat": "",  # The one paired phone
        "dxs_phone_code": "",  # Code shown while pairing
        "dxs_pet": True,  # Pingo, the little creature that lives in the island
        "dxs_beat": True,  # The island follows how loud the music is
        "dxs_pet_wear": "auto",  # What Pingo wears; auto follows the day, the weather and the scene
        "dxs_volume": True,  # The volume of the PC shown as liquid in the island
        "dxs_sounds": True,  # The sounds of DXS Jarvis
        "dxs_shows": True,  # Scenes and the count of the live over the whole screen
        "dxs_opening": True,  # The DXS opening, on the first start of the day
        "dxs_game_mode": True,  # The voice leaves the graphics card while a game is open
        "dxs_bar": True,  # The top bar, at the sides of the island
        "dxs_dock": True,  # The dock with the programs, at the bottom
        "dxs_dock_pins": [],  # Programs kept in the dock (empty: the ones on the Windows taskbar)
        "dxs_hide_taskbar": False,  # The Windows taskbar slides away until the mouse touches the edge
        "dxs_panel_shortcut": "ctrl+alt+d",  # Opens the quick panel (empty: none)
    }


def export_example_config(include_db_path: bool = False) -> Dict[str, Any]:
    """Returns example config suitable for JSON export (with adjusted db_path)."""
    config = get_default_config().copy()
    if not include_db_path:
        # Use a user-friendly path for examples
        config["db_path"] = "~/.local/share/jarvis/jarvis.db"
    return config


def load_settings() -> Settings:
    # Load environment for debug toggles and optional config file path only
    load_dotenv(override=False)

    # Resolve config path
    cfg_path = get_config_path()
    cfg_dir = cfg_path.parent
    try:
        cfg_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass

    # Load JSON configuration (non-debug settings)
    cfg_json = _load_json(cfg_path)

    # Apply config migrations for version upgrades
    if cfg_json:
        cfg_json = _migrate_config(cfg_path, cfg_json)

    # Get defaults and merge with JSON (JSON wins)
    defaults = get_default_config()
    merged: Dict[str, Any] = {**defaults, **cfg_json}

    # Build Settings. Some fields support env var overrides.
    # Env overrides: JARVIS_VOICE_DEBUG, JARVIS_WHISPER_BACKEND
    voice_debug = is_voice_debug_enabled()

    # Normalize/convert fields
    db_path = _expand_path(merged.get("db_path")) or _default_db_path()
    sqlite_vss_path = _expand_path(merged.get("sqlite_vss_path"))

    ollama_base_url = str(merged.get("ollama_base_url"))
    ollama_embed_model = str(merged.get("ollama_embed_model"))
    ollama_chat_model = str(merged.get("ollama_chat_model"))

    # Provider-aware fields. The two field sets are per-provider: the
    # ``ollama_*`` fields are authoritative when the provider is Ollama,
    # the ``llm_*`` / ``embedding_*`` fields when it is OpenAI-compatible.
    # Resolving the active model this way (rather than a blanket
    # ``llm_chat_model or ollama_chat_model``) keeps the Ollama model
    # picker — which writes ``ollama_chat_model`` — authoritative on the
    # Ollama path, so a stale ``llm_chat_model`` (e.g. promoted by the v2
    # migration) can never shadow it.
    llm_provider = str(merged.get("llm_provider", "ollama") or "ollama").strip().lower()
    if llm_provider not in ("ollama", "openai_compatible"):
        llm_provider = "ollama"
    llm_base_url = str(merged.get("llm_base_url", "") or "").strip() or ollama_base_url
    llm_api_key = str(merged.get("llm_api_key", "") or "").strip()
    llm_fallback_model = str(merged.get("llm_fallback_model", "") or "").strip()
    uses_groq = (
        llm_provider == "openai_compatible"
        and llm_base_url.rstrip("/") == GROQ_BASE_URL
    )
    if not llm_fallback_model and uses_groq:
        llm_fallback_model = GROQ_FAST_MODEL
    if llm_provider == "openai_compatible":
        llm_chat_model = str(merged.get("llm_chat_model", "") or "").strip() or ollama_chat_model
    else:
        llm_chat_model = ollama_chat_model
    embedding_provider_raw = str(merged.get("embedding_provider", "") or "").strip().lower()
    if embedding_provider_raw not in ("", "ollama", "openai_compatible"):
        embedding_provider_raw = ""
    embedding_provider = embedding_provider_raw
    embedding_base_url = str(merged.get("embedding_base_url", "") or "").strip()
    embedding_api_key = str(merged.get("embedding_api_key", "") or "").strip()
    # Effective embedding provider inherits the chat provider when unset.
    _effective_embed_provider = embedding_provider or llm_provider
    if _effective_embed_provider == "openai_compatible":
        embedding_model = str(merged.get("embedding_model", "") or "").strip() or ollama_embed_model
    else:
        embedding_model = ollama_embed_model
    use_stdin = bool(merged.get("use_stdin", False))
    tts_enabled = bool(merged.get("tts_enabled", True))
    tts_engine = str(merged.get("tts_engine", "piper")).lower()
    if tts_engine not in ("piper", "chatterbox"):
        tts_engine = "piper"  # Default to piper if invalid value
    tts_voice_val = merged.get("tts_voice")
    tts_voice = None if tts_voice_val in (None, "", "null") else str(tts_voice_val)
    tts_rate_val = merged.get("tts_rate")
    try:
        tts_rate = None if tts_rate_val in (None, "", "null") else int(tts_rate_val)
    except Exception:
        tts_rate = None
    tts_chatterbox_device = str(merged.get("tts_chatterbox_device", "cuda")).lower()
    if tts_chatterbox_device not in ("cuda", "auto", "cpu"):
        tts_chatterbox_device = "cuda"  # Default to cuda if invalid value
    tts_chatterbox_audio_prompt = _expand_path(merged.get("tts_chatterbox_audio_prompt"))
    tts_chatterbox_exaggeration = float(merged.get("tts_chatterbox_exaggeration", 0.5))
    tts_chatterbox_cfg_weight = float(merged.get("tts_chatterbox_cfg_weight", 0.5))

    # Piper TTS settings
    tts_piper_model_path = _expand_path(merged.get("tts_piper_model_path"))
    tts_piper_speaker_val = merged.get("tts_piper_speaker")
    try:
        tts_piper_speaker = None if tts_piper_speaker_val in (None, "", "null") else int(tts_piper_speaker_val)
    except Exception:
        tts_piper_speaker = None
    tts_piper_length_scale = float(merged.get("tts_piper_length_scale", 0.9))
    tts_piper_noise_scale = float(merged.get("tts_piper_noise_scale", 0.6))
    tts_piper_noise_w = float(merged.get("tts_piper_noise_w", 0.7))
    tts_piper_sentence_silence = float(merged.get("tts_piper_sentence_silence", 0.28))

    voice_device_val = merged.get("voice_device")
    voice_device = None if voice_device_val in (None, "", "default", "system") else str(voice_device_val)
    voice_collect_seconds = float(merged.get("voice_collect_seconds", 2.5))
    voice_max_collect_seconds = float(merged.get("voice_max_collect_seconds", 60.0))
    wake_word = str(merged.get("wake_word", "jarvis")).strip().lower()
    wake_aliases = [a.strip().lower() for a in _ensure_list(merged.get("wake_aliases")) if a.strip()]
    wake_fuzzy_ratio = float(merged.get("wake_fuzzy_ratio", 0.78))
    whisper_model = _expand_model_reference(merged.get("whisper_model")) or "medium"
    whisper_backend = os.environ.get("JARVIS_WHISPER_BACKEND", "").lower() or str(merged.get("whisper_backend", "auto")).lower()
    if whisper_backend not in ("auto", "mlx", "faster-whisper"):
        whisper_backend = "auto"
    whisper_device = str(merged.get("whisper_device", "auto")).lower()
    if whisper_device not in ("cuda", "auto", "cpu"):
        whisper_device = "auto"
    whisper_compute_type = str(merged.get("whisper_compute_type", "int8"))
    voice_min_energy = float(merged.get("voice_min_energy", 0.02))
    vad_enabled = bool(merged.get("vad_enabled", True))
    vad_aggressiveness = int(merged.get("vad_aggressiveness", 2))
    vad_frame_ms = int(merged.get("vad_frame_ms", 20))
    vad_pre_roll_ms = int(merged.get("vad_pre_roll_ms", 240))
    endpoint_silence_ms = int(merged.get("endpoint_silence_ms", 800))
    max_utterance_ms = int(merged.get("max_utterance_ms", 12000))
    tts_max_utterance_ms = int(merged.get("tts_max_utterance_ms", 3000))
    sample_rate = int(merged.get("sample_rate", 16000))
    tune_enabled = bool(merged.get("tune_enabled", True))
    hot_window_enabled = bool(merged.get("hot_window_enabled", True))
    hot_window_seconds = float(merged.get("hot_window_seconds", 3.0))
    low_power_mode = bool(merged.get("low_power_mode", False))
    echo_energy_threshold = float(merged.get("echo_energy_threshold", 2.0))
    echo_tolerance = float(merged.get("echo_tolerance", 0.3))

    # Fast tier — the small, warm model behind the real-time classification
    # passes (see the Model tiers table in llm.spec.md for the context
    # list). An explicit value wins; the
    # automatic default is the small Ollama pull on the Ollama chat path and
    # the active chat model on an OpenAI-compatible provider, where that
    # pull-name does not exist and the chat model is the one name the user's
    # server is known to serve.
    fast_model = str(merged.get("fast_model", "") or "").strip()
    if not fast_model:
        if uses_groq:
            fast_model = GROQ_FAST_MODEL
        else:
            fast_model = (
                llm_chat_model if llm_provider == "openai_compatible" else DEFAULT_FAST_MODEL
            )
    intent_judge_timeout_sec = float(merged.get("intent_judge_timeout_sec", 6.0))

    # Transcript Buffer - ambient speech context for intent judge (separate from dialogue)
    transcript_buffer_duration_sec = float(merged.get("transcript_buffer_duration_sec", 120.0))

    # Dialogue memory window and forced diary update share this duration
    dialogue_memory_timeout = float(merged.get("dialogue_memory_timeout", 300.0))
    memory_enrichment_max_results = int(merged.get("memory_enrichment_max_results", 3))
    memory_enrichment_source = str(merged.get("memory_enrichment_source", "all")).lower()
    if memory_enrichment_source not in ("all", "diary", "graph"):
        memory_enrichment_source = "all"
    tool_carryover_max_turns = max(0, int(merged.get("tool_carryover_max_turns", 2)))
    tool_carryover_per_entry_chars = max(200, int(merged.get("tool_carryover_per_entry_chars", 1200)))
    _digest_raw = merged.get("memory_digest_enabled", None)
    memory_digest_enabled: Optional[bool]
    if _digest_raw is None:
        memory_digest_enabled = None
    else:
        memory_digest_enabled = bool(_digest_raw)
    _tool_digest_raw = merged.get("tool_result_digest_enabled", None)
    tool_result_digest_enabled: Optional[bool]
    if _tool_digest_raw is None:
        tool_result_digest_enabled = None
    else:
        tool_result_digest_enabled = bool(_tool_digest_raw)
    agentic_max_turns = int(merged.get("agentic_max_turns", 8))
    tool_selection_strategy = str(merged.get("tool_selection_strategy", "llm")).lower()
    if tool_selection_strategy not in ("all", "keyword", "embedding", "llm"):
        tool_selection_strategy = "llm"
    planner_enabled = bool(merged.get("planner_enabled", True))
    try:
        planner_timeout_sec = float(merged.get("planner_timeout_sec", 3.0))
    except (TypeError, ValueError):
        planner_timeout_sec = 3.0
    try:
        tool_search_max_calls = int(merged.get("tool_search_max_calls", 3))
    except (TypeError, ValueError):
        tool_search_max_calls = 3
    if tool_search_max_calls < 0:
        tool_search_max_calls = 0
    location_enabled = bool(merged.get("location_enabled", True))
    location_cache_minutes = int(merged.get("location_cache_minutes", 60))
    location_ip_address_val = merged.get("location_ip_address")
    location_ip_address = None if location_ip_address_val in (None, "", "null") else str(location_ip_address_val)
    location_auto_detect = bool(merged.get("location_auto_detect", True))
    location_cgnat_resolve_public_ip = bool(merged.get("location_cgnat_resolve_public_ip", True))
    web_search_enabled = bool(merged.get("web_search_enabled", True))
    brave_search_api_key = str(merged.get("brave_search_api_key", "") or "").strip()
    wikipedia_fallback_enabled = bool(merged.get("wikipedia_fallback_enabled", True))
    background_tasks_enabled = merged["background_tasks_enabled"] is True
    document_search_enabled = bool(merged.get("document_search_enabled", False))
    raw_document_paths = merged.get("document_search_paths", [])
    document_search_paths = [path.strip() for path in raw_document_paths
                             if isinstance(path, str) and path.strip()] if isinstance(raw_document_paths, list) else []
    dictation_enabled = bool(merged.get("dictation_enabled", True))
    dictation_hotkey = str(merged.get("dictation_hotkey", _default_dictation_hotkey())).strip()
    dictation_filler_removal = bool(merged.get("dictation_filler_removal", False))
    raw_dict = merged.get("dictation_custom_dictionary", [])
    dictation_custom_dictionary = list(raw_dict) if isinstance(raw_dict, list) else []
    mcps = _ensure_dict(merged.get("mcps"))
    notch_accent_colour = str(merged.get("notch_accent_colour", "") or "").strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", notch_accent_colour):
        notch_accent_colour = "#8b5cf6"
    whatsapp_contacts = _parse_whatsapp_contacts(merged.get("whatsapp_contacts"))
    whisper_min_confidence = float(merged.get("whisper_min_confidence", 0.4))
    whisper_no_speech_threshold = float(merged.get("whisper_no_speech_threshold", 0.5))
    whisper_min_audio_duration = float(merged.get("whisper_min_audio_duration", 0.3))
    llm_chat_timeout_sec = float(merged.get("llm_chat_timeout_sec", 180.0))
    llm_tools_timeout_sec = float(merged.get("llm_tools_timeout_sec", 300.0))
    llm_digest_timeout_sec = float(merged.get("llm_digest_timeout_sec", 8.0))
    llm_embedding_timeout_sec = float(merged.get("llm_embedding_timeout_sec", 60.0))

    return Settings(
        # Database & Storage
        db_path=db_path,
        sqlite_vss_path=sqlite_vss_path,

        # LLM & AI Models — provider-aware
        llm_provider=llm_provider,
        llm_base_url=llm_base_url,
        llm_api_key=llm_api_key,
        llm_chat_model=llm_chat_model,
        llm_fallback_model=llm_fallback_model,
        llm_thinking_enabled=bool(merged["llm_thinking_enabled"]),
        embedding_provider=embedding_provider,
        embedding_base_url=embedding_base_url,
        embedding_api_key=embedding_api_key,
        embedding_model=embedding_model,
        ollama_base_url=ollama_base_url,
        ollama_embed_model=ollama_embed_model,
        ollama_chat_model=ollama_chat_model,
        llm_chat_timeout_sec=llm_chat_timeout_sec,
        llm_tools_timeout_sec=llm_tools_timeout_sec,
        llm_digest_timeout_sec=llm_digest_timeout_sec,
        llm_embedding_timeout_sec=llm_embedding_timeout_sec,

        # Runtime flags
        use_stdin=use_stdin,
        voice_debug=voice_debug,

        # Text-to-Speech
        tts_enabled=tts_enabled,
        tts_engine=tts_engine,
        tts_voice=tts_voice,
        tts_rate=tts_rate,
        tts_chatterbox_device=tts_chatterbox_device,
        tts_chatterbox_audio_prompt=tts_chatterbox_audio_prompt,
        tts_chatterbox_exaggeration=tts_chatterbox_exaggeration,
        tts_chatterbox_cfg_weight=tts_chatterbox_cfg_weight,

        # Piper TTS
        tts_piper_model_path=tts_piper_model_path,
        tts_piper_speaker=tts_piper_speaker,
        tts_piper_length_scale=tts_piper_length_scale,
        tts_piper_noise_scale=tts_piper_noise_scale,
        tts_piper_noise_w=tts_piper_noise_w,
        tts_piper_sentence_silence=tts_piper_sentence_silence,

        # Voice Input & Audio
        voice_device=voice_device,
        sample_rate=sample_rate,
        voice_min_energy=voice_min_energy,

        # Voice Collection & Timing
        voice_collect_seconds=voice_collect_seconds,
        voice_max_collect_seconds=voice_max_collect_seconds,

        # Wake Word Detection
        wake_word=wake_word,
        wake_aliases=wake_aliases,
        wake_fuzzy_ratio=wake_fuzzy_ratio,
        stop_commands=_ensure_list(merged["stop_commands"]),
        stop_command_fuzzy_ratio=float(merged["stop_command_fuzzy_ratio"]),

        # Whisper Speech Recognition
        whisper_model=whisper_model,
        whisper_backend=whisper_backend,
        whisper_device=whisper_device,
        whisper_compute_type=whisper_compute_type,
        whisper_language=str(merged.get("whisper_language", "") or "").strip().lower(),
        whisper_beam_size=max(1, min(10, int(merged.get("whisper_beam_size", 5) or 5))),
        whisper_adapt=bool(merged.get("whisper_adapt", False)),
        whisper_min_confidence=whisper_min_confidence,
        whisper_no_speech_threshold=whisper_no_speech_threshold,
        whisper_min_audio_duration=whisper_min_audio_duration,

        # Voice Activity Detection (VAD)
        vad_enabled=vad_enabled,
        vad_aggressiveness=vad_aggressiveness,
        vad_frame_ms=vad_frame_ms,
        vad_pre_roll_ms=vad_pre_roll_ms,
        endpoint_silence_ms=endpoint_silence_ms,
        max_utterance_ms=max_utterance_ms,
        tts_max_utterance_ms=tts_max_utterance_ms,

        # UI/UX Features
        tune_enabled=tune_enabled,
        hot_window_enabled=hot_window_enabled,
        hot_window_seconds=hot_window_seconds,
        low_power_mode=low_power_mode,
        echo_energy_threshold=echo_energy_threshold,
        echo_tolerance=echo_tolerance,
        # Fast tier (voice intent, tool routing, quick classifications)
        fast_model=fast_model,
        intent_judge_timeout_sec=intent_judge_timeout_sec,
        intent_judge_thinking_enabled=bool(merged["intent_judge_thinking_enabled"]),

        # Transcript Buffer
        transcript_buffer_duration_sec=transcript_buffer_duration_sec,

        # Memory & Dialogue
        dialogue_memory_timeout=dialogue_memory_timeout,
        memory_enrichment_max_results=memory_enrichment_max_results,
        memory_enrichment_source=memory_enrichment_source,
        tool_carryover_max_turns=tool_carryover_max_turns,
        tool_carryover_per_entry_chars=tool_carryover_per_entry_chars,
        memory_digest_enabled=memory_digest_enabled,
        tool_result_digest_enabled=tool_result_digest_enabled,
        agentic_max_turns=agentic_max_turns,
        tool_selection_strategy=tool_selection_strategy,
        tool_search_max_calls=tool_search_max_calls,
        planner_enabled=planner_enabled,
        planner_timeout_sec=planner_timeout_sec,

        # Location Services
        location_enabled=location_enabled,
        location_cache_minutes=location_cache_minutes,
        location_ip_address=location_ip_address,
        location_auto_detect=location_auto_detect,
        location_cgnat_resolve_public_ip=location_cgnat_resolve_public_ip,

        # Web Search
        web_search_enabled=web_search_enabled,
        brave_search_api_key=brave_search_api_key,
        wikipedia_fallback_enabled=wikipedia_fallback_enabled,
        background_tasks_enabled=background_tasks_enabled,
        document_search_enabled=document_search_enabled,
        document_search_paths=document_search_paths,

        # Dictation
        dictation_enabled=dictation_enabled,
        dictation_hotkey=dictation_hotkey,
        dictation_filler_removal=dictation_filler_removal,
        dictation_thinking_enabled=bool(merged["dictation_thinking_enabled"]),
        dictation_custom_dictionary=dictation_custom_dictionary,

        # MCP Integration
        mcps=mcps,

        # DXS edition
        notch_enabled=bool(merged.get("notch_enabled", True)),
        notch_accent_colour=notch_accent_colour,
        notch_hide_in_fullscreen=bool(merged.get("notch_hide_in_fullscreen", True)),
        whatsapp_contacts=whatsapp_contacts,
        spotify_client_id=str(merged.get("spotify_client_id", "") or "").strip(),
        dxs_user_name=str(merged.get("dxs_user_name", "") or "").strip()[:40],
        dxs_clipboard_history=bool(merged.get("dxs_clipboard_history", True)),
        dxs_news_feeds=_parse_news_feeds(merged.get("dxs_news_feeds")),
        dxs_city=str(merged.get("dxs_city", "") or "").strip()[:80],
        dxs_team=str(merged.get("dxs_team", "") or "").strip()[:40],
        dxs_island_theme=_one_of(merged.get("dxs_island_theme"), THEMES, "auto"),
        dxs_personality=_one_of(merged.get("dxs_personality"), PERSONALITIES, "mordomo"),
        dxs_notices=bool(merged.get("dxs_notices", True)),
        dxs_leave_time=str(merged.get("dxs_leave_time", "") or "").strip()[:8],
        dxs_copy_help=bool(merged.get("dxs_copy_help", True)),
        dxs_lyrics=bool(merged.get("dxs_lyrics", True)),
        dxs_video=bool(merged.get("dxs_video", True)),
        dxs_video_fullscreen=bool(merged.get("dxs_video_fullscreen", True)),
        dxs_video_pauses_music=bool(merged.get("dxs_video_pauses_music", True)),
        dxs_duck=bool(merged.get("dxs_duck", True)),
        dxs_score=bool(merged.get("dxs_score", True)),
        dxs_fps=bool(merged.get("dxs_fps", False)),
        dxs_kick=str(merged.get("dxs_kick", "") or "").strip().lstrip("@")[:40],
        dxs_twitch=str(merged.get("dxs_twitch", "") or "").strip().lstrip("@")[:40],
        dxs_youtube=str(merged.get("dxs_youtube", "") or "").strip().lstrip("@")[:60],
        dxs_se_token=str(merged.get("dxs_se_token", "") or "").strip(),
        dxs_phone_key=str(merged.get("dxs_phone_key", "") or "").strip(),
        dxs_phone_chat=str(merged.get("dxs_phone_chat", "") or "").strip(),
        dxs_phone_code=str(merged.get("dxs_phone_code", "") or "").strip(),
        dxs_pet=bool(merged.get("dxs_pet", True)),
        dxs_pet_wear=str(merged.get("dxs_pet_wear", "auto") or "auto").strip().lower(),
        dxs_volume=bool(merged.get("dxs_volume", True)),
        dxs_sounds=bool(merged.get("dxs_sounds", True)),
        dxs_shows=bool(merged.get("dxs_shows", True)),
        dxs_beat=bool(merged.get("dxs_beat", True)),
        dxs_opening=bool(merged.get("dxs_opening", True)),
        dxs_game_mode=bool(merged.get("dxs_game_mode", True)),
        dxs_bar=bool(merged.get("dxs_bar", True)),
        dxs_dock=bool(merged.get("dxs_dock", True)),
        dxs_dock_pins=[str(path) for path in merged.get("dxs_dock_pins") or [] if isinstance(path, str)][:18],
        dxs_hide_taskbar=bool(merged.get("dxs_hide_taskbar", False)),
        dxs_panel_shortcut=str(merged.get("dxs_panel_shortcut", "ctrl+alt+d") or "").strip().lower(),
    )
