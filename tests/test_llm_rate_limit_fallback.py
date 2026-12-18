"""Rate-limit fallback for hosted OpenAI-compatible providers (Groq).

When the provider answers HTTP 429 for the configured model, the backend
repeats the same request once with ``llm_fallback_model`` so the reply still
arrives. Without a fallback model the 429 behaves like any other HTTP error.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import requests

pytestmark = pytest.mark.unit


def _response(*, status_code=200, json_data=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data or {}
    resp.headers = {}
    if status_code >= 400:
        err = requests.exceptions.HTTPError(response=resp)
        resp.raise_for_status.side_effect = err
    else:
        resp.raise_for_status = MagicMock()
    resp.__enter__ = MagicMock(return_value=resp)
    resp.__exit__ = MagicMock(return_value=None)
    return resp


def _ok(text):
    return _response(json_data={"choices": [{"message": {"content": text}}]})


def _models_sent(mock_post):
    return [c.kwargs["json"]["model"] for c in mock_post.call_args_list]


@patch("jarvis.llm.http.post")
def test_chat_retries_with_fallback_model_after_429(mock_post):
    from jarvis.llm import OpenAICompatibleBackend

    mock_post.side_effect = [_response(status_code=429), _ok("olá")]
    backend = OpenAICompatibleBackend(
        "https://api.groq.com/openai/v1", api_key="k", fallback_model="small"
    )

    result = backend.chat("big", [{"role": "user", "content": "oi"}])

    assert result["message"]["content"] == "olá"
    assert _models_sent(mock_post) == ["big", "small"]


@patch("jarvis.llm.http.post")
def test_direct_retries_with_fallback_model_after_429(mock_post):
    from jarvis.llm import OpenAICompatibleBackend

    mock_post.side_effect = [_response(status_code=429), _ok("sim")]
    backend = OpenAICompatibleBackend("https://x/v1", fallback_model="small")

    assert backend.direct("big", "sys", "user") == "sim"
    assert _models_sent(mock_post) == ["big", "small"]


@patch("jarvis.llm.http.post")
def test_without_fallback_429_is_a_failed_request(mock_post):
    from jarvis.llm import OpenAICompatibleBackend

    mock_post.side_effect = [_response(status_code=429)]
    backend = OpenAICompatibleBackend("https://x/v1")

    assert backend.chat("big", [{"role": "user", "content": "oi"}]) is None
    assert _models_sent(mock_post) == ["big"]


@patch("jarvis.llm.http.post")
def test_fallback_model_is_not_retried_against_itself(mock_post):
    from jarvis.llm import OpenAICompatibleBackend

    mock_post.side_effect = [_response(status_code=429)]
    backend = OpenAICompatibleBackend("https://x/v1", fallback_model="small")

    assert backend.direct("small", "sys", "user") is None
    assert _models_sent(mock_post) == ["small"]


@patch("jarvis.llm.http.post")
def test_other_http_errors_do_not_trigger_fallback(mock_post):
    from jarvis.llm import OpenAICompatibleBackend

    mock_post.side_effect = [_response(status_code=500)]
    backend = OpenAICompatibleBackend("https://x/v1", fallback_model="small")

    assert backend.direct("big", "sys", "user") is None
    assert _models_sent(mock_post) == ["big"]


def test_factory_passes_configured_fallback_model():
    from jarvis.llm import get_llm_backend

    settings = SimpleNamespace(
        llm_provider="openai_compatible",
        llm_base_url="https://api.groq.com/openai/v1",
        llm_api_key="k",
        llm_fallback_model="small",
    )
    backend = get_llm_backend(settings)

    assert backend.fallback_model == "small"


@patch("jarvis.llm.http.post")
def test_http_errors_print_the_providers_reason(mock_post, capsys):
    from jarvis.llm import OpenAICompatibleBackend

    resp = _response(status_code=404)
    resp.json.return_value = {"error": {"message": "The model `x` does not exist"}}
    mock_post.side_effect = [resp]

    assert OpenAICompatibleBackend("https://x/v1").chat("x", [{"role": "user", "content": "oi"}]) is None
    assert "does not exist" in capsys.readouterr().out
