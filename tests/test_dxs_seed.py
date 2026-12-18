"""DXS first-run configuration: Groq connection, idempotent, keeps user values."""

from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.unit


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_fresh_install_gets_groq_connection(tmp_path, monkeypatch):
    from jarvis.config import GROQ_BASE_URL, GROQ_CHAT_MODEL, GROQ_FAST_MODEL, load_settings
    from jarvis.dxs import needs_groq_key, seed_dxs_config

    path = tmp_path / "config.json"
    monkeypatch.setenv("JARVIS_CONFIG_PATH", str(path))

    assert seed_dxs_config() is True
    cfg = load_settings()

    assert cfg.llm_provider == "openai_compatible"
    assert cfg.llm_base_url == GROQ_BASE_URL
    assert cfg.llm_chat_model == GROQ_CHAT_MODEL
    assert cfg.fast_model == GROQ_FAST_MODEL
    assert cfg.llm_fallback_model == GROQ_FAST_MODEL
    assert needs_groq_key(cfg)


def test_seed_runs_once_and_respects_later_changes(tmp_path):
    from jarvis.dxs import seed_dxs_config

    path = tmp_path / "config.json"
    seed_dxs_config(path)
    data = _read(path)
    data["llm_provider"] = "ollama"
    path.write_text(json.dumps(data), encoding="utf-8")

    assert seed_dxs_config(path) is False
    assert _read(path)["llm_provider"] == "ollama"


def test_existing_values_survive_the_seed(tmp_path):
    from jarvis.dxs import seed_dxs_config

    path = tmp_path / "config.json"
    path.write_text(json.dumps({"whisper_model": "small", "wake_word": "sexta"}), encoding="utf-8")

    seed_dxs_config(path)
    data = _read(path)

    assert data["whisper_model"] == "small"
    assert data["wake_word"] == "sexta"


def test_existing_own_server_is_kept(tmp_path):
    from jarvis.dxs import seed_dxs_config

    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "llm_provider": "openai_compatible",
        "llm_base_url": "http://localhost:1234/v1",
        "llm_chat_model": "local",
    }), encoding="utf-8")

    seed_dxs_config(path)
    data = _read(path)

    assert data["llm_base_url"] == "http://localhost:1234/v1"
    assert data["llm_chat_model"] == "local"


def test_saving_key_clears_the_key_request(tmp_path, monkeypatch):
    from jarvis.config import load_settings
    from jarvis.dxs import needs_groq_key, save_groq_key, seed_dxs_config

    path = tmp_path / "config.json"
    monkeypatch.setenv("JARVIS_CONFIG_PATH", str(path))
    seed_dxs_config()

    assert save_groq_key("  gsk_test  ") is True
    cfg = load_settings()

    assert cfg.llm_api_key == "gsk_test"
    assert not needs_groq_key(cfg)


def test_blank_key_is_not_saved(tmp_path):
    from jarvis.dxs import save_groq_key

    assert save_groq_key("   ", tmp_path / "config.json") is False


def test_groq_models_raise_no_recommendation_warning(tmp_path, monkeypatch):
    from jarvis.config import load_settings
    from jarvis.dxs import seed_dxs_config
    from desktop_app.app import check_model_support

    path = tmp_path / "config.json"
    monkeypatch.setenv("JARVIS_CONFIG_PATH", str(path))
    seed_dxs_config()

    assert check_model_support(load_settings()) == {}


GROQ_NOW = ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b",
            "whisper-large-v3", "canopylabs/orpheus-v1-english", "meta-llama/llama-guard-4-12b"]


def test_retired_models_are_replaced_by_served_ones():
    from jarvis.dxs import choose_groq_models

    chosen = choose_groq_models(GROQ_NOW, "llama-3.3-70b-versatile", "llama-3.1-8b-instant")

    assert chosen == {"llm_chat_model": "openai/gpt-oss-120b",
                      "fast_model": "openai/gpt-oss-20b",
                      "llm_fallback_model": "openai/gpt-oss-20b"}


def test_served_configured_models_are_kept():
    from jarvis.dxs import choose_groq_models

    chosen = choose_groq_models(GROQ_NOW, "qwen/qwen3.8-27b", "openai/gpt-oss-20b")

    assert chosen["llm_chat_model"] == "qwen/qwen3.8-27b"
    assert chosen["fast_model"] == "openai/gpt-oss-20b"


def test_speech_and_safety_models_are_never_chosen():
    from jarvis.dxs import choose_groq_models

    assert choose_groq_models(["whisper-large-v3", "llama-guard-4"]) is None
    chosen = choose_groq_models(["whisper-large-v3", "some/new-chat-model"])
    assert chosen["llm_chat_model"] == "some/new-chat-model"


def test_sync_writes_served_models_to_config(tmp_path, monkeypatch):
    from jarvis.config import load_settings
    from jarvis.dxs import save_groq_key, seed_dxs_config, sync_groq_models

    path = tmp_path / "config.json"
    monkeypatch.setenv("JARVIS_CONFIG_PATH", str(path))
    seed_dxs_config()
    save_groq_key("gsk_x")
    data = _read(path)
    data.update({"llm_chat_model": "llama-3.3-70b-versatile",
                 "fast_model": "llama-3.1-8b-instant",
                 "llm_fallback_model": "llama-3.1-8b-instant"})
    path.write_text(json.dumps(data), encoding="utf-8")

    written = sync_groq_models(load_settings(), list_models=lambda: GROQ_NOW)
    cfg = load_settings()

    assert written is not None
    assert cfg.llm_chat_model == "openai/gpt-oss-120b"
    assert cfg.fast_model == "openai/gpt-oss-20b"
    assert sync_groq_models(cfg, list_models=lambda: GROQ_NOW) is None  # already in sync


def test_sync_leaves_config_alone_when_groq_is_unreachable(tmp_path, monkeypatch):
    from jarvis.config import GROQ_CHAT_MODEL, load_settings
    from jarvis.dxs import save_groq_key, seed_dxs_config, sync_groq_models

    path = tmp_path / "config.json"
    monkeypatch.setenv("JARVIS_CONFIG_PATH", str(path))
    seed_dxs_config()
    save_groq_key("gsk_x")

    assert sync_groq_models(load_settings(), list_models=lambda: []) is None
    assert load_settings().llm_chat_model == GROQ_CHAT_MODEL
