"""DXS defaults: a fresh config talks to Groq with a fast model and a
rate-limit fallback, while an explicit Ollama setup keeps its own tiers."""

from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.unit


def _load(tmp_path, monkeypatch, data):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setenv("JARVIS_CONFIG_PATH", str(path))
    from jarvis.config import load_settings

    return load_settings()


def test_groq_connection_resolves_fast_and_fallback_models(tmp_path, monkeypatch):
    from jarvis.config import GROQ_BASE_URL, GROQ_FAST_MODEL

    cfg = _load(tmp_path, monkeypatch, {
        "llm_provider": "openai_compatible",
        "llm_base_url": GROQ_BASE_URL + "/",
        "llm_chat_model": "llama-3.3-70b-versatile",
    })

    assert cfg.fast_model == GROQ_FAST_MODEL
    assert cfg.llm_fallback_model == GROQ_FAST_MODEL


def test_notch_accent_colour_rejects_invalid_values(tmp_path, monkeypatch):
    cfg = _load(tmp_path, monkeypatch, {"notch_accent_colour": "roxo"})

    assert cfg.notch_accent_colour.startswith("#") and len(cfg.notch_accent_colour) == 7


def test_whatsapp_contacts_drop_blank_entries(tmp_path, monkeypatch):
    cfg = _load(tmp_path, monkeypatch, {"whatsapp_contacts": {"mãe": "5511999", "": "1", "pai": ""}})

    assert cfg.whatsapp_contacts == {"mãe": "5511999"}


def test_explicit_fallback_model_wins(tmp_path, monkeypatch):
    cfg = _load(tmp_path, monkeypatch, {"llm_fallback_model": "openai/gpt-oss-20b"})

    assert cfg.llm_fallback_model == "openai/gpt-oss-20b"


def test_ollama_setup_keeps_local_tiers(tmp_path, monkeypatch):
    from jarvis.config import DEFAULT_FAST_MODEL

    cfg = _load(tmp_path, monkeypatch, {"llm_provider": "ollama"})

    assert cfg.llm_provider == "ollama"
    assert cfg.fast_model == DEFAULT_FAST_MODEL
    assert cfg.llm_fallback_model == ""


def test_other_openai_server_has_no_automatic_fallback(tmp_path, monkeypatch):
    cfg = _load(
        tmp_path,
        monkeypatch,
        {
            "llm_provider": "openai_compatible",
            "llm_base_url": "http://localhost:1234/v1",
            "llm_chat_model": "local-model",
        },
    )

    assert cfg.fast_model == "local-model"
    assert cfg.llm_fallback_model == ""


def test_whatsapp_contacts_accept_settings_lines(tmp_path, monkeypatch):
    cfg = _load(tmp_path, monkeypatch, {
        "whatsapp_contacts": ["mãe -> +55 (11) 99999-0000", "sem numero ->", "lixo"],
    })

    assert cfg.whatsapp_contacts == {"mãe": "5511999990000"}
