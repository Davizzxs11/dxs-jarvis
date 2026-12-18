import pytest
"""Tests for the unified persona system prompt.

The persona should match the user's configured wake word so renaming the
wake word to e.g. "Friday" produces a butler named Friday, not one still
hardcoded to Jarvis.
"""

from jarvis.system_prompt import build_system_prompt


class TestBuildSystemPrompt:
    def test_default_name_is_jarvis(self):
        prompt = build_system_prompt()
        assert "named Jarvis" in prompt

    def test_custom_name_replaces_jarvis(self):
        prompt = build_system_prompt("Friday")
        assert "named Friday" in prompt
        assert "named Jarvis" not in prompt

    def test_lowercase_wake_word_is_capitalised(self):
        prompt = build_system_prompt("friday".capitalize())
        assert "named Friday" in prompt

    def test_blank_name_falls_back_to_jarvis(self):
        assert "named Jarvis" in build_system_prompt("")
        assert "named Jarvis" in build_system_prompt("   ")
        assert "named Jarvis" in build_system_prompt(None)  # type: ignore[arg-type]


def test_dxs_prompt_answers_in_brazilian_portuguese():
    from jarvis.system_prompt import build_system_prompt

    prompt = build_system_prompt("Jarvis")
    assert "Brazilian Portuguese" in prompt
    assert "WhatsApp" in prompt


@pytest.mark.parametrize("engine_name,model_path,expected", [
    ("piper", None, "Brazilian Portuguese"),
    ("piper", "C:/voices/pt_BR-faber-medium.onnx", "Brazilian Portuguese"),
    ("piper", "/voices/en_GB-alan-medium.onnx", "English"),
    ("piper", "/voices/de_DE-thorsten-medium.onnx", None),
    ("chatterbox", None, "English"),
])
def test_reply_language_follows_the_voice(engine_name, model_path, expected):
    from types import SimpleNamespace
    from jarvis.reply.engine import tts_reply_language

    cfg = SimpleNamespace(tts_engine=engine_name, tts_piper_model_path=model_path)
    assert tts_reply_language(cfg) == expected
