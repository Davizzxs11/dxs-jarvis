"""The Groq key dialog only stores keys that Groq accepts."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture
def qapp():
    from PyQt6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_accepted_key_is_saved(qapp):
    from desktop_app.dxs_key_dialog import GroqKeyDialog

    saved = []
    dialog = GroqKeyDialog(checker=lambda key: None, saver=lambda key: saved.append(key) or True)
    dialog.key_input.setText("  gsk_ok ")
    dialog._on_save()

    assert saved == ["gsk_ok"]
    assert dialog.result() == dialog.DialogCode.Accepted


def test_rejected_key_is_not_saved_and_reason_is_shown(qapp):
    from desktop_app.dxs_key_dialog import GroqKeyDialog

    saved = []
    dialog = GroqKeyDialog(checker=lambda key: "recusou", saver=lambda key: saved.append(key) or True)
    dialog.key_input.setText("gsk_bad")
    dialog._on_save()

    assert saved == []
    assert "recusou" in dialog.status.text()


def test_empty_key_asks_for_a_key(qapp):
    from desktop_app.dxs_key_dialog import GroqKeyDialog

    calls = []
    dialog = GroqKeyDialog(checker=lambda key: calls.append(key), saver=lambda key: True)
    dialog._on_save()

    assert calls == []
    assert dialog.status.text()


def test_check_reports_refused_key(monkeypatch):
    from desktop_app import dxs_key_dialog

    class _Resp:
        status_code = 401

    monkeypatch.setattr(dxs_key_dialog.requests, "get", lambda *a, **k: _Resp())

    assert dxs_key_dialog.check_groq_key("gsk_x")


def test_check_accepts_valid_key(monkeypatch):
    from desktop_app import dxs_key_dialog

    class _Resp:
        status_code = 200

    monkeypatch.setattr(dxs_key_dialog.requests, "get", lambda *a, **k: _Resp())

    assert dxs_key_dialog.check_groq_key("gsk_x") is None
