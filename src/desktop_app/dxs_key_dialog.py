"""First-run dialog that connects the DXS edition to Groq.

Shown at startup while Groq is the provider and no API key is saved. The key
is checked against Groq's model list before it is stored, so a typo is caught
here instead of as a silent failure on the first voice request.
"""

from __future__ import annotations

from typing import Callable, Optional

import requests
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QVBoxLayout,
)

from jarvis.config import GROQ_BASE_URL
from jarvis.debug import debug_log
from jarvis.dxs import GROQ_KEYS_URL, save_groq_key
from desktop_app.themes import COLORS, apply_theme


def check_groq_key(key: str, timeout_sec: float = 10.0) -> Optional[str]:
    """Return None when Groq accepts ``key``, otherwise a short reason in Portuguese."""
    try:
        resp = requests.get(
            f"{GROQ_BASE_URL}/models",
            headers={"Authorization": f"Bearer {key}"},
            timeout=timeout_sec,
        )
    except requests.exceptions.RequestException as exc:
        debug_log(f"groq key check failed ({type(exc).__name__})", "desktop")
        return "Não consegui falar com a Groq. Confira sua internet e tente de novo."
    if resp.status_code in (401, 403):
        return "A Groq recusou essa chave. Copie de novo e cole aqui."
    if resp.status_code >= 400:
        return f"A Groq respondeu com erro {resp.status_code}. Tente de novo em instantes."
    return None


class GroqKeyDialog(QDialog):
    """Ask for the Groq API key, check it and save it."""

    def __init__(self, parent=None, checker: Callable[[str], Optional[str]] = check_groq_key,
                 saver: Callable[[str], bool] = save_groq_key):
        super().__init__(parent)
        self._checker = checker
        self._saver = saver
        self.setWindowTitle("DXS Jarvis · Conectar a IA")
        self.setMinimumWidth(480)
        apply_theme(self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(12)

        eyebrow = QLabel("DXS · JARVIS")
        eyebrow.setStyleSheet(f"color: {COLORS['accent_primary']}; font-size: 11px; "
                              "font-weight: 700; letter-spacing: 3px;")
        layout.addWidget(eyebrow)

        title = QLabel("Conecte o cérebro do Jarvis")
        title.setStyleSheet("font-size: 22px; font-weight: 700;")
        layout.addWidget(title)

        body = QLabel(
            "O Jarvis usa a IA da Groq, que é grátis. Crie uma conta, "
            "gere uma chave (API Key) e cole aqui. Só precisa fazer isso uma vez."
        )
        body.setWordWrap(True)
        body.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 13px;")
        layout.addWidget(body)

        open_btn = QPushButton("1. Abrir o site da Groq e criar a chave")
        open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(GROQ_KEYS_URL)))
        layout.addWidget(open_btn)

        self.key_input = QLineEdit()
        self.key_input.setPlaceholderText("2. Cole a chave aqui (começa com gsk_)")
        self.key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_input.returnPressed.connect(self._on_save)
        layout.addWidget(self.key_input)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet(f"color: {COLORS['error_light']}; font-size: 12px;")
        layout.addWidget(self.status)

        buttons = QHBoxLayout()
        skip = QPushButton("Depois")
        skip.clicked.connect(self.reject)
        self.save_btn = QPushButton("3. Testar e salvar")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._on_save)
        buttons.addWidget(skip)
        buttons.addStretch(1)
        buttons.addWidget(self.save_btn)
        layout.addLayout(buttons)

    def _on_save(self) -> None:
        key = self.key_input.text().strip()
        if not key:
            self.status.setText("Cole a chave antes de salvar.")
            return
        self.save_btn.setEnabled(False)
        self.status.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12px;")
        self.status.setText("Testando a chave…")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            QApplication.processEvents()
            problem = self._checker(key)
        finally:
            QApplication.restoreOverrideCursor()
            self.save_btn.setEnabled(True)
        if problem:
            self.status.setStyleSheet(f"color: {COLORS['error_light']}; font-size: 12px;")
            self.status.setText(problem)
            return
        if not self._saver(key):
            self.status.setStyleSheet(f"color: {COLORS['error_light']}; font-size: 12px;")
            self.status.setText("Não consegui salvar a configuração. Tente abrir como administrador.")
            return
        self.accept()


def ensure_dxs_ready(parent=None, before_dialog: Optional[Callable[[], None]] = None) -> None:
    """Seed the DXS config and ask for the Groq key when it is missing."""
    from jarvis.config import load_settings
    from jarvis.dxs import needs_groq_key, seed_dxs_config

    try:
        seed_dxs_config()
        cfg = load_settings()
    except Exception as exc:
        debug_log(f"DXS seed failed ({type(exc).__name__})", "desktop")
        return
    if needs_groq_key(cfg):
        print("🔑 Groq API key missing - asking the user", flush=True)
        if before_dialog is not None:
            before_dialog()
        GroqKeyDialog(parent).exec()
        try:
            cfg = load_settings()
        except Exception:
            return

    # Keep only models Groq still serves for this account.
    from jarvis.dxs import sync_groq_models
    try:
        sync_groq_models(cfg)
    except Exception as exc:
        debug_log(f"groq model sync failed ({type(exc).__name__})", "desktop")
