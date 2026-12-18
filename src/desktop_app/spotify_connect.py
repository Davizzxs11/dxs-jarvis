"""Connect the DXS edition to the user's Spotify account (Premium).

The user creates a free Spotify developer app once and pastes its Client ID.
"Conectar" opens the Spotify login in the browser; a one-shot local server
on 127.0.0.1:8765 receives the answer, and the tokens are saved next to the
Jarvis database. No client secret is involved (PKCE).
"""

from __future__ import annotations

import secrets
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Optional
from urllib.parse import parse_qs, urlsplit

from PyQt6.QtCore import QTimer, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout,
)

from jarvis.config import _load_json, _save_json, get_config_path, load_settings
from jarvis.debug import debug_log
from jarvis.utils.spotify_api import (
    DASHBOARD_URL, REDIRECT_PORT, REDIRECT_URI, SpotifyClient, SpotifyError,
    build_auth_url, make_verifier, token_path,
)
from desktop_app.themes import COLORS, apply_theme

_DONE_PAGE = """<!doctype html><html lang="pt-BR"><meta charset="utf-8">
<title>DXS Jarvis</title>
<body style="background:#0a0b0f;color:#f4f4f5;font-family:Segoe UI,sans-serif;
display:grid;place-items:center;height:100vh;margin:0">
<div style="text-align:center"><div style="color:#8b5cf6;letter-spacing:4px;font-weight:700">DXS · JARVIS</div>
<h1>{title}</h1><p style="color:#a1a1aa">{body}</p></div></body></html>"""


class CallbackResult:
    def __init__(self) -> None:
        self.code: Optional[str] = None
        self.error: Optional[str] = None
        self.state: Optional[str] = None
        self.event = threading.Event()


def parse_callback(path: str) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Return (code, state, error) from the redirect path."""
    parts = urlsplit(path)
    if parts.path != "/callback":
        return None, None, None
    query = parse_qs(parts.query)
    first = lambda key: (query.get(key) or [None])[0]  # noqa: E731
    return first("code"), first("state"), first("error")


def start_callback_server(result: CallbackResult) -> HTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            code, state, error = parse_callback(self.path)
            if code is None and error is None:
                self.send_response(404)
                self.end_headers()
                return
            result.code, result.state, result.error = code, state, error
            ok = code is not None
            page = _DONE_PAGE.format(
                title="Spotify conectado!" if ok else "Conexão cancelada",
                body="Pode fechar esta aba e voltar pro Jarvis." if ok
                else "Volte pro Jarvis e tente de novo.",
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)
            result.event.set()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", REDIRECT_PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def save_client_id(client_id: str) -> bool:
    path = get_config_path()
    data = _load_json(path)
    data["spotify_client_id"] = client_id.strip()
    return bool(_save_json(path, data))


class SpotifyConnectDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("DXS Jarvis · Conectar Spotify")
        self.setMinimumWidth(520)
        apply_theme(self)
        self._server: Optional[HTTPServer] = None
        self._result: Optional[CallbackResult] = None
        self._verifier = ""
        self._state = ""
        self._poll = QTimer(self)
        self._poll.setInterval(300)
        self._poll.timeout.connect(self._check_callback)
        self._ticks = 0

        cfg = load_settings()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(10)

        eyebrow = QLabel("DXS · JARVIS")
        eyebrow.setStyleSheet(f"color: {COLORS['accent_primary']}; font-size: 11px; "
                              "font-weight: 700; letter-spacing: 3px;")
        layout.addWidget(eyebrow)
        title = QLabel("Conectar o Spotify")
        title.setStyleSheet("font-size: 22px; font-weight: 700;")
        layout.addWidget(title)

        steps = QLabel(
            "Só na primeira vez:<br>"
            "1. Clique em <b>Abrir o painel do Spotify</b> e entre com a sua conta Premium.<br>"
            "2. <b>Create app</b>: nome <i>DXS Jarvis</i>, qualquer descrição.<br>"
            f"3. Em <b>Redirect URIs</b> cole exatamente: <b>{REDIRECT_URI}</b> e clique em Add.<br>"
            "4. Marque <b>Web API</b>, aceite os termos e salve.<br>"
            "5. Copie o <b>Client ID</b> do app e cole aqui embaixo."
        )
        steps.setWordWrap(True)
        steps.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 13px;")
        layout.addWidget(steps)

        open_btn = QPushButton("Abrir o painel do Spotify")
        open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(DASHBOARD_URL)))
        copy_btn = QPushButton("Copiar o Redirect URI")
        copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(REDIRECT_URI))
        row = QHBoxLayout()
        row.addWidget(open_btn)
        row.addWidget(copy_btn)
        layout.addLayout(row)

        self.client_input = QLineEdit(cfg.spotify_client_id)
        self.client_input.setPlaceholderText("Client ID (32 letras e números)")
        layout.addWidget(self.client_input)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        buttons = QHBoxLayout()
        close_btn = QPushButton("Fechar")
        close_btn.clicked.connect(self.reject)
        self.connect_btn = QPushButton("Conectar")
        self.connect_btn.setDefault(True)
        self.connect_btn.clicked.connect(self._start)
        buttons.addWidget(close_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.connect_btn)
        layout.addLayout(buttons)

        existing = SpotifyClient(cfg.spotify_client_id, token_path(cfg))
        if existing.is_connected() and existing.has_library_access():
            self._say("✅ O Spotify já está conectado. Conecte de novo só se parar de tocar.", ok=True)
        elif existing.is_connected():
            self._say("⚠️ Clique em Conectar de novo pra liberar suas playlists e músicas curtidas.")

    def _say(self, text: str, ok: bool = False) -> None:
        colour = COLORS["success_light"] if ok else COLORS["text_secondary"]
        self.status.setStyleSheet(f"color: {colour}; font-size: 12px;")
        self.status.setText(text)

    def _error(self, text: str) -> None:
        self.status.setStyleSheet(f"color: {COLORS['error_light']}; font-size: 12px;")
        self.status.setText(text)

    def _start(self) -> None:
        client_id = self.client_input.text().strip()
        if len(client_id) < 20:
            self._error("Cole o Client ID do app (fica na página do app, em Basic Information).")
            return
        if not save_client_id(client_id):
            self._error("Não consegui salvar a configuração.")
            return
        self._stop_server()
        self._result = CallbackResult()
        try:
            self._server = start_callback_server(self._result)
        except OSError:
            self._error(f"A porta {REDIRECT_PORT} está ocupada. Feche outros programas e tente de novo.")
            return
        self._verifier = make_verifier()
        self._state = secrets.token_urlsafe(16)
        QDesktopServices.openUrl(QUrl(build_auth_url(client_id, self._verifier, self._state)))
        self._say("Abri o navegador. Entre no Spotify e clique em Concordar…")
        self.connect_btn.setEnabled(False)
        self._ticks = 0
        self._poll.start()

    def _check_callback(self) -> None:
        self._ticks += 1
        result = self._result
        if result is None:
            return
        if not result.event.is_set():
            if self._ticks > 600:  # 3 minutes
                self._finish_error("O tempo acabou. Clique em Conectar de novo.")
            return
        self._poll.stop()
        if result.error or not result.code:
            self._finish_error("A conexão foi cancelada no Spotify.")
            return
        if result.state != self._state:
            self._finish_error("Resposta inválida do navegador. Tente de novo.")
            return
        cfg = load_settings()
        client = SpotifyClient(self.client_input.text().strip(), token_path(cfg))
        try:
            client.exchange_code(result.code, self._verifier)
        except SpotifyError as exc:
            self._finish_error(str(exc))
            return
        except Exception as exc:
            debug_log(f"spotify exchange failed: {type(exc).__name__}", "desktop")
            self._finish_error("Não consegui falar com o Spotify. Confira a internet.")
            return
        self._stop_server()
        self.connect_btn.setEnabled(True)
        self._say("✅ Spotify conectado! Agora é só pedir: “toca Matuê É Sal”.", ok=True)
        print("🎵 Spotify conectado", flush=True)

    def _finish_error(self, text: str) -> None:
        self._poll.stop()
        self._stop_server()
        self.connect_btn.setEnabled(True)
        self._error(text)

    def _stop_server(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None

    def done(self, result: int) -> None:  # noqa: D401 - Qt override
        self._poll.stop()
        self._stop_server()
        super().done(result)
