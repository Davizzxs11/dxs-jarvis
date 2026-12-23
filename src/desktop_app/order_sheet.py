"""Work orders in the island: what was found, what will change, and the confirmation.

``OrderSheet`` is the content shown inside the island. ``OrderDesk`` leads the
conversation between the request, the site (``OrderBridge``) and the sheet.
Nothing is written to the system before the user presses the confirm button,
and the result shown is what was read back from the system afterwards.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from jarvis.debug import debug_log
from jarvis.reply.quick_commands import normalise
from jarvis.utils.work_orders import OrderRequest
from desktop_app import island_art as art
from desktop_app.order_bridge import WRITES
from desktop_app.dxs_ui import (
    AMBER, GREEN, MUTED, TEXT, TEXT2, IconButton, Living, app_tile, muted_label, panel_stylesheet, start_painting, write,
)
from desktop_app.island_art import Weight, alpha, sans

WIDTH = 500
TONES = ("#ffb224", "#ff7a3d")
MOMENT = "%d/%m/%Y %H:%M:%S"


def parse_field_moment(text: str) -> Optional[datetime]:
    """"23/12/2026 14:05", with or without seconds."""
    for pattern in (MOMENT, "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime((text or "").strip(), pattern)
        except ValueError:
            continue
    return None


# ── the content of the island ───────────────────────────────────────────
class _Header(Living):
    """Tile, title and a line under it. The sphere takes the tile's place while working."""

    def __init__(self, accent: QColor):
        super().__init__()
        self.accent = QColor(accent)
        self.title, self.text, self.icon, self.tones, self.busy = "", "", "list", TONES, False
        self.setFixedHeight(52)

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        if self.busy:
            art.orb(p, QPointF(25, 26), 18, self.t(), art.companions(self.accent), 1.0)
        else:
            app_tile(p, QRectF(4, 5, 42, 42), self.icon, *self.tones)
        width = self.width() - 60 - 44
        write(p, QRectF(60, 3, width, 25), self.title, sans(18, Weight.Bold), TEXT)
        area = QRectF(60, 28, width, 20)
        if self.busy:
            art.shimmer_text(p, area, sans(14, Weight.DemiBold), self.text, self.t(), self.accent)
        else:
            write(p, area, self.text, sans(14), TEXT2)
        p.end()


class _Facts(QWidget):
    """Pairs of label and value, two to a line. A wide one takes a whole line."""

    ROW = 42

    def __init__(self, facts: Sequence[Tuple[str, str]]):
        super().__init__()
        self.places, x, y = [], 0, 0
        for label, value in facts:
            wide = art.text_width(value, sans(15, Weight.DemiBold)) > WIDTH / 2 - 50
            if wide and x:
                x, y = 0, y + 1
            self.places.append((label, value, x, y, wide))
            x, y = (0, y + 1) if wide or x else (1, y)
        self.setFixedHeight((y + (1 if x else 0)) * self.ROW)

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        half = self.width() / 2
        for label, value, x, y, wide in self.places:
            area = QRectF(x * half + 4, y * self.ROW, (self.width() if wide else half) - 12, 18)
            write(p, area, label, sans(12), MUTED)
            write(p, area.translated(0, 17), value, sans(15, Weight.DemiBold), TEXT)
        p.end()


class _Lines(QWidget):
    """Services or orders, one to a line, with a coloured mark. Lines can be clickable."""

    clicked = pyqtSignal(int)
    ROW, MOST = 32, 5

    def __init__(self, lines: Sequence[Tuple[str, str, str]], clickable: bool = False):
        """``lines``: (text, note, colour of the mark)."""
        super().__init__()
        self.lines, self.clickable, self._over = list(lines), clickable, -1
        self.extra = max(0, len(self.lines) - self.MOST)
        self.setFixedHeight(min(len(self.lines), self.MOST) * self.ROW + (20 if self.extra else 0))
        self.setMouseTracking(True)
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _at(self, y: float) -> int:
        row = int(y // self.ROW)
        return row if 0 <= row < min(len(self.lines), self.MOST) else -1

    def mouseMoveEvent(self, event) -> None:
        self._over = self._at(event.position().y())
        self.update()

    def leaveEvent(self, event) -> None:
        self._over = -1
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        row = self._at(event.position().y())
        if self.clickable and row >= 0:
            self.clicked.emit(row)

    def paintEvent(self, event) -> None:
        p = start_painting(self)
        for i, (text, note, colour) in enumerate(self.lines[:self.MOST]):
            r = QRectF(0, i * self.ROW + 1, self.width(), self.ROW - 3)
            p.fillPath(art.squircle(r, 12), alpha("#ffffff", 0.14 if self.clickable and i == self._over else 0.06))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(colour))
            p.drawEllipse(QPointF(15, r.center().y()), 4, 4)
            space = art.text_width(note, sans(13)) + 16
            write(p, r.adjusted(28, 0, -space - 6, 0), text, sans(14, Weight.DemiBold), TEXT)
            write(p, r.adjusted(0, 0, -12, 0), note, sans(13), TEXT2, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        if self.extra:
            write(p, QRectF(4, self.MOST * self.ROW, self.width(), 18), f"e mais {self.extra}", sans(13), MUTED)
        p.end()


class OrderSheet(QWidget):
    """What the island shows about a work order."""

    confirmed = pyqtSignal(dict)       # the fields as typed
    second = pyqtSignal()              # the extra button
    picked = pyqtSignal(int)           # a line of a list
    dismissed = pyqtSignal()
    resized = pyqtSignal()

    def __init__(self, accent: str = "#8b5cf6", parent=None):
        super().__init__(parent)
        self.accent = QColor(accent)
        self.fields: Dict[str, QLineEdit] = {}
        self.confirm_button: Optional[QPushButton] = None
        self.second_button: Optional[QPushButton] = None
        self.setFixedWidth(WIDTH)
        self.setStyleSheet(panel_stylesheet(accent))
        self.header = _Header(self.accent)
        self.close_button = IconButton("close", "Fechar (Esc)", 32, accent, parent=self)
        self.close_button.clicked.connect(self.dismissed.emit)
        self.close_button.move(WIDTH - 32 - 16, 16)
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(20, 14, 20, 18)
        self._column.setSpacing(10)
        self._column.addWidget(self.header)
        self._body: Optional[QWidget] = None
        self._error: Optional[QLabel] = None

    def _start(self, title: str, text: str, icon: str = "list", tones: Tuple[str, str] = TONES, busy: bool = False) -> QVBoxLayout:
        h = self.header
        h.title, h.text, h.icon, h.tones, h.busy = title, text, icon, tones, busy
        h.update()
        if self._body is not None:
            self._column.removeWidget(self._body)
            self._body.hide()
            self._body.deleteLater()
        self.fields, self.confirm_button, self.second_button, self._error = {}, None, None, None
        self._body = QWidget()
        column = QVBoxLayout(self._body)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        self._column.addWidget(self._body)
        self.close_button.raise_()
        return column

    def _finish(self) -> None:
        self._body.show()
        self._column.activate()
        self.setFixedHeight(self._column.sizeHint().height())
        self.resized.emit()

    def _add_fields(self, column: QVBoxLayout, fields: Sequence[Tuple[str, str, str, str]]) -> None:
        """``fields``: (key, label, value, hint), two to a line; a key ending in * takes a whole one."""
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(3)
        x = y = 0
        for key, label, value, hint in fields:
            wide, key = key.endswith("*"), key.rstrip("*")
            if wide and x:
                x, y = 0, y + 2
            edit = QLineEdit(value)
            edit.setPlaceholderText(hint)
            edit.setAccessibleName(label)
            edit.returnPressed.connect(self._confirm)
            grid.addWidget(muted_label(label, wrap=False), y, x, 1, 2 if wide else 1)
            grid.addWidget(edit, y + 1, x, 1, 2 if wide else 1)
            self.fields[key] = edit
            x, y = (0, y + 2) if wide or x else (1, y)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        column.addLayout(grid)

    def _add_buttons(self, column: QVBoxLayout, confirm: str = "", second: str = "", close: str = "Cancelar") -> None:
        self._error = QLabel("")
        self._error.setWordWrap(True)
        self._error.setStyleSheet("color: #ff9b9b; font-size: 13px;")
        self._error.hide()
        column.addWidget(self._error)
        row = QHBoxLayout()
        row.setSpacing(8)
        if confirm:
            self.confirm_button = QPushButton(confirm)
            self.confirm_button.setProperty("accent", True)
            self.confirm_button.clicked.connect(self._confirm)
            row.addWidget(self.confirm_button)
        if second:
            self.second_button = QPushButton(second)
            self.second_button.clicked.connect(self.second.emit)
            row.addWidget(self.second_button)
        cancel = QPushButton(close)
        cancel.clicked.connect(self.dismissed.emit)
        row.addWidget(cancel)
        row.addStretch(1)
        for i in range(row.count()):
            if row.itemAt(i).widget() is not None:
                row.itemAt(i).widget().setCursor(Qt.CursorShape.PointingHandCursor)
        column.addLayout(row)

    def _confirm(self) -> None:
        if self.confirm_button is not None and self.confirm_button.isEnabled():
            self.confirmed.emit({key: edit.text().strip() for key, edit in self.fields.items()})

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.dismissed.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def show_error(self, text: str) -> None:
        if self._error is not None:
            self._error.setText(text)
            self._error.show()
            self._finish()

    def set_accent(self, accent: str) -> None:
        self.accent = QColor(accent)
        self.header.accent = QColor(accent)
        self.setStyleSheet(panel_stylesheet(accent))

    # ── what it can show ─────────────────────────────────────────────
    def show_busy(self, title: str, text: str, second: str = "") -> None:
        column = self._start(title, text, busy=True)
        if second:
            self._add_buttons(column, second=second)
        self._finish()

    def show_page(self, title: str, text: str, *, icon: str = "list", tones: Tuple[str, str] = TONES,
                  facts: Sequence[Tuple[str, str]] = (), lines: Sequence[Tuple[str, str, str]] = (), clickable: bool = False,
                  fields: Sequence[Tuple[str, str, str, str]] = (), note: str = "", confirm: str = "", second: str = "",
                  close: str = "Cancelar") -> None:
        column = self._start(title, text, icon, tones)
        if facts:
            column.addWidget(_Facts(facts))
        if lines:
            listing = _Lines(lines, clickable)
            listing.clicked.connect(self.picked.emit)
            column.addWidget(listing)
        if fields:
            self._add_fields(column, fields)
        if note:
            column.addWidget(muted_label(note))
        self._add_buttons(column, confirm, second, close)
        self._finish()

    def focus_first(self) -> None:
        empty = next((e for e in self.fields.values() if not e.text()), None)
        target = empty or next(iter(self.fields.values()), None) or self.confirm_button
        if target is not None:
            target.setFocus()


# ── the conversation ────────────────────────────────────────────────────
OK_TONES = ("#4be38f", "#159a55")
BAD_TONES = ("#ff7b7b", "#d92d4a")
FIELD_NAMES = {"condutor": "condutor", "box": "box", "tipo": "tipo de manutenção", "servico": "serviço", "motivo": "motivo",
               "causa": "causa", "destino": "destino"}
SERVICE_FIELDS = ("servico", "motivo", "causa", "destino")
PATIENCE_MS = 6000  # before saying that no page of the system answered
REQUIRED = (("equipamento", "o equipamento"), ("condutor", "o condutor"), ("box", "o box"), ("tipo", "o tipo de manutenção"),
            ("servico", "o serviço"), ("prognostico", "o prognóstico"))


class OrderDesk(QObject):
    """Turns a request into steps. Closing and running services ask first; the rest goes straight to the system."""

    opened = pyqtSignal()
    closed = pyqtSignal()

    def __init__(self, bridge, sheet: OrderSheet, data_dir: Path, open_url: Callable[[str], None],
                 now: Callable[[], datetime] = datetime.now, parent=None):
        super().__init__(parent)
        self.bridge, self.sheet, self.data_dir = bridge, sheet, Path(data_dir)
        self.open_url, self.now = open_url, now
        self._job = ""
        self._then: Optional[Callable[[dict], None]] = None
        self._writing = False
        self._on_confirm: Optional[Callable[[dict], None]] = None
        self._on_second: Optional[Callable[[], None]] = None
        self._on_pick: Optional[Callable[[int], None]] = None
        self._busy_text = ("", "")
        self.active = False
        self._patience = QTimer(self)  # goes away with the desk, unlike a loose single shot
        self._patience.setSingleShot(True)
        self._patience.setInterval(PATIENCE_MS)
        self._patience.timeout.connect(self._still_waiting)
        sheet.destroyed.connect(self._patience.stop)
        bridge.finished.connect(self._answered)
        bridge.progress.connect(self._progress)
        bridge.connection_changed.connect(self._connection)
        sheet.confirmed.connect(lambda fields: self._on_confirm and self._on_confirm(fields))
        sheet.second.connect(lambda: self._on_second and self._on_second())
        sheet.picked.connect(lambda row: self._on_pick and self._on_pick(row))
        sheet.dismissed.connect(self.dismiss)

    # ── start and end ────────────────────────────────────────────────
    def handle(self, request: OrderRequest) -> None:
        if self._writing:  # never leave a write halfway through
            return
        self._drop_job()
        self.active = True
        if request.action == "abrir":
            self._new_order(self._opening_defaults(request.fields))
        elif request.action == "listar":
            self._list(request.fields.get("equipamento", ""))
        elif request.action == "servico":
            self._add_service(request)
        elif request.action == "anotar":
            self._add_note({"numero": request.number, "ano": request.year}, request.fields.get("prognostico", ""))
        elif request.action in ("consultar", "encerrar", "executar"):
            self._find(request)
        else:
            self.active = False
            return
        self.opened.emit()

    def dismiss(self) -> None:
        if self._writing:
            return
        self._drop_job()
        self.active = False
        self.closed.emit()

    def _drop_job(self) -> None:
        if self._job:
            self.bridge.cancel(self._job)
        self._patience.stop()
        self._job, self._then = "", None

    # ── the bridge ───────────────────────────────────────────────────
    def _run(self, action: str, data: dict, title: str, text: str, then: Callable[[dict], None]) -> None:
        if self._writing:  # a second click never sends the same thing twice
            return
        self._then, self._busy_text = then, (title, text)
        self._writing = action in WRITES
        self._job = self.bridge.submit(action, data)
        self.sheet.show_busy(title, text)
        self._patience.start()

    def _open_system(self) -> None:
        """Through a signed-in page when there is one: the bare address would sign the user out."""
        if not self.bridge.show_system():
            self.open_url(self.bridge.home_url)

    def _still_waiting(self) -> None:
        """Say what is missing, but only while no page has taken the request."""
        if not self._job or not self.bridge.is_waiting(self._job):
            return
        title = self._busy_text[0]
        self._on_second = lambda: self.open_url(self.bridge.install_url)
        if self.bridge.trouble:
            self.sheet.show_busy(title, f"O script não rodou no navegador: {self.bridge.trouble}", "Instalar de novo")
        elif self.bridge.outdated or not self.bridge.installed:
            self._on_confirm = lambda _f: self._open_system()
            self.sheet.show_page(title, "Falta atualizar no Tampermonkey" if self.bridge.installed else "Falta instalar no Tampermonkey",
                                 icon="refresh", confirm="Já fiz isso", second="Abrir o Tampermonkey",
                                 note="Clica em Atualizar ou Instalar lá, volta aqui e clica em Já fiz isso. O pedido continua sozinho.")
        else:
            self._on_second = self._open_system
            self.sheet.show_busy(title, "Esperando o sistema. Abre e entra nele.", "Abrir o sistema")

    def _progress(self, job: str, text: str) -> None:
        if text and job == self._job:
            self._busy_text = (self._busy_text[0], text)
            self.sheet.show_busy(*self._busy_text)

    def _connection(self, connected: bool) -> None:
        if self._job and connected:
            self.sheet.show_busy(*self._busy_text)

    def _answered(self, job: str, answer: dict) -> None:
        if job != self._job:
            return
        then, wrote = self._then, self._writing
        self._job, self._then, self._writing = "", None, False
        data = answer.get("dados")
        if answer.get("ok") and isinstance(data, dict):
            try:
                then(data)
            except Exception as exc:
                debug_log(f"order answer not understood: {type(exc).__name__}: {exc}", "desktop")
                self._uncertain() if wrote else self._fail("O sistema respondeu de um jeito que eu não entendi.")
        elif wrote and answer.get("incerto"):
            self._uncertain()
        else:
            text = str(answer.get("erro") or "Deu erro no sistema.")
            self._record("erro", text)
            self._fail(text)

    def _fail(self, text: str) -> None:
        self._on_second = self._open_system
        self.sheet.show_page("Não deu certo", "Nada foi gravado", icon="close", tones=BAD_TONES, note=text,
                             second="Abrir o sistema", close="Fechar")

    def _uncertain(self) -> None:
        self._on_second = self._open_system
        self.sheet.show_page("Confere no sistema", "Não consegui confirmar se gravou", icon="refresh", tones=TONES,
                             note="Mandei gravar, mas o sistema não me mostrou o resultado. Olha lá antes de pedir de novo, "
                                  "pra não fazer duas vezes.", second="Abrir o sistema", close="Fechar")

    def _choose(self, data: dict, fields: dict, again: Callable[[dict], None], back: Callable[[], None]) -> bool:
        """True when a name fits several entries: they are listed, and a click goes on with its code."""
        choice = data.get("escolher")
        if not choice:
            return False
        options, key = choice["opcoes"], choice["campo"]
        self._on_pick = lambda row: again({**fields, key: str(options[row]["codigo"])})
        self._on_second = back
        more = int(choice.get("total") or len(options)) > _Lines.MOST
        self.sheet.show_page(f"Qual {FIELD_NAMES.get(key, key)}?", f"“{fields.get(key, '')}” tem mais de um resultado", icon="search",
                             lines=[(o["nome"], str(o["codigo"]), TONES[0]) for o in options], clickable=True, second="Voltar",
                             note="Se não for nenhum desses, volta e escreve mais um pedaço do nome." if more else "")
        return True

    def _record(self, action: str, order: str) -> None:
        """A small local list of what Jarvis wrote in the system, and of what went wrong."""
        try:
            with open(self.data_dir / "ordens_jarvis.jsonl", "a", encoding="utf-8") as log:
                log.write(json.dumps({"quando": self.now().isoformat(timespec="seconds"), "acao": action, "os": order},
                                     ensure_ascii=False) + "\n")
        except OSError as exc:
            debug_log(f"order log not written: {type(exc).__name__}", "desktop")

    # ── one order ────────────────────────────────────────────────────
    def _find(self, request: OrderRequest) -> None:
        def then(data: dict) -> None:
            order, services = data["os"], data["servicos"]
            waiting = [s for s in services if not s.get("executado")]
            closed = str(order["status"]).strip().lower() == "encerrada"
            if request.action == "encerrar" and not closed:
                return self._ask_closing(order, services, waiting, request.fields)
            if request.action == "executar" and closed and waiting:
                return self._ask_services(order, waiting)
            self._show_order(order, services, waiting, closed, request.action)

        self._run("consultar", {"numero": request.number, "ano": request.year}, f"O.S. {request.number}",
                  "Procurando no sistema…", then)

    @staticmethod
    def _facts(order: dict) -> List[Tuple[str, str]]:
        pairs = (("Equipamento", order.get("equipamento") or order.get("objeto")), ("Tipo", order.get("tipo")),
                 ("Aberta em", order.get("abertura")), ("Encerrada em", order.get("encerramento")),
                 ("Km/Horas", order.get("km")), ("Condutor", order.get("condutor")), ("Box", order.get("box")))
        return [(label, str(value)) for label, value in pairs if value and value != "-"]

    @staticmethod
    def _service_lines(services: Sequence[dict]) -> List[Tuple[str, str, str]]:
        return [(str(s.get("nome") or s.get("descricao") or "Serviço"), str(s.get("situacao") or ""),
                 GREEN if s.get("executado") else AMBER) for s in services]

    def _show_order(self, order: dict, services: list, waiting: list, closed: bool, asked: str) -> None:
        count = len(waiting)
        text = str(order["status"])
        if asked == "encerrar":
            text = "Essa O.S. já está encerrada"
        elif asked == "executar":
            text = "Só mexo em O.S. encerrada, e essa não está" if not closed else "Nenhum serviço pendente"
        confirm = ""
        if closed and count:
            confirm = f"Executar {count} pendente{'s' if count > 1 else ''}"
            self._on_confirm = lambda _f: self._ask_services(order, waiting)
        elif not closed and asked == "consultar":
            confirm = "Encerrar"
            self._on_confirm = lambda _f: self._ask_closing(order, services, waiting, {})
        self.sheet.show_page(f"O.S. {order['numero']}/{order['ano']}", text, facts=self._facts(order),
                             lines=self._service_lines(services), confirm=confirm, close="Fechar",
                             note="" if services else "Sem serviço solicitado.")

    def _ask_closing(self, order: dict, services: list, waiting: list, said: dict) -> None:
        opened = parse_field_moment(str(order.get("abertura") or ""))

        def confirm(fields: dict) -> None:
            moment = parse_field_moment(fields["data"])
            if moment is None:
                return self.sheet.show_error("A data precisa ser assim: 23/12/2026 14:05")
            if moment > self.now() + timedelta(minutes=1):
                return self.sheet.show_error("Essa data ainda não chegou.")
            if opened and moment < opened:
                return self.sheet.show_error(f"A O.S. foi aberta depois disso, em {order['abertura']}.")
            self._close(order, moment, fields.get("justificativa", ""))

        self._on_confirm = confirm
        count = len(waiting)
        note = f"{count} serviço{'s' if count > 1 else ''} ainda não executado{'s' if count > 1 else ''}." if count else ""
        self.sheet.show_page(f"Encerrar a O.S. {order['numero']}/{order['ano']}?", str(order["status"]), icon="check",
                             facts=[f for f in self._facts(order) if f[0] in ("Equipamento", "Aberta em", "Tipo")],
                             lines=self._service_lines(services), note=note, confirm="Encerrar O.S.",
                             fields=(("data", "Data de encerramento", said.get("data") or self.now().strftime(MOMENT), "23/12/2026 14:05"),
                                     ("justificativa", "Justificativa (se o sistema pedir)", said.get("justificativa", ""), "")))

    def _close(self, order: dict, moment: datetime, reason: str) -> None:
        def then(data: dict) -> None:
            if data.get("precisa_justificativa"):
                self._on_confirm = lambda f: (self._close(order, moment, f["justificativa"]) if f["justificativa"]
                                              else self.sheet.show_error("Escreve a justificativa."))
                return self.sheet.show_page("O sistema pediu uma justificativa", f"O.S. {order['numero']}, ainda não gravada",
                                            icon="chat", confirm="Encerrar O.S.",
                                            fields=(("justificativa*", "Justificativa", "", "Por que está encerrando assim?"),))
            if not data.get("gravou"):
                return self._uncertain()
            self._record("encerrar", f"{order['ano']}/{order['numero']}")
            result = data.get("os") or {}
            self.sheet.show_page(f"O.S. {order['numero']} encerrada", "Conferi no sistema", icon="check", tones=OK_TONES,
                                 facts=self._facts({**order, **result}), close="Fechar")

        self._run("encerrar", {"numero": order["numero"], "ano": order["ano"], "data": moment.strftime(MOMENT), "justificativa": reason},
                  f"O.S. {order['numero']}", "Encerrando no sistema…", then)

    def _ask_services(self, order: dict, waiting: list) -> None:
        count = len(waiting)
        self._on_confirm = lambda _f: self._run_services(order)
        self.sheet.show_page("Marcar como executado?", f"O.S. {order['numero']}/{order['ano']}, encerrada", icon="tasks",
                             facts=[f for f in self._facts(order) if f[0] in ("Equipamento", "Encerrada em")],
                             lines=self._service_lines(waiting), confirm=f"Marcar {count} serviço{'s' if count > 1 else ''}")

    def _run_services(self, order: dict) -> None:
        def then(data: dict) -> None:
            done, left = int(data["feitos"]), int(data.get("restam") or 0)
            if left:
                return self.sheet.show_page("Ficou serviço pendente", f"{done} executado(s), {left} ainda não", icon="refresh",
                                            lines=self._service_lines(data.get("servicos") or []), close="Fechar")
            self._record("executar", f"{order['ano']}/{order['numero']}")
            self.sheet.show_page("Serviços executados" if done else "Já estavam executados", f"O.S. {order['numero']}, conferi no sistema",
                                 icon="check", tones=OK_TONES, lines=self._service_lines(data.get("servicos") or []), close="Fechar")

        self._run("executar", {"numero": order["numero"], "ano": order["ano"]}, f"O.S. {order['numero']}",
                  "Marcando os serviços…", then)

    # ── orders of an equipment ───────────────────────────────────────
    def _list(self, code: str) -> None:
        def then(data: dict) -> None:
            orders = data["abertas"]
            name = data.get("equipamento") or f"Equipamento {code}"
            if not orders:
                self._on_confirm = lambda _f: self._ask_opening(self._opening_defaults({"equipamento": code}))
                return self.sheet.show_page(name, "Nenhuma O.S. aberta", confirm="Abrir uma O.S.", close="Fechar")
            self._on_pick = lambda row: self._find(OrderRequest("consultar", orders[row]["numero"], orders[row]["ano"]))
            self.sheet.show_page(name, f"{len(orders)} O.S. aberta{'s' if len(orders) > 1 else ''}", clickable=True, close="Fechar",
                                 lines=[(f"{o['numero']}/{o['ano']}  {o.get('tipo') or ''}".strip(), f"{o['status']}, {o['abertura'][:16]}", AMBER)
                                        for o in orders], note="Clica numa pra ver os detalhes.")

        self._run("listar", {"equipamento": code}, f"Equipamento {code}", "Procurando as O.S. abertas…", then)

    # ── a new order ──────────────────────────────────────────────────
    def _opening_defaults(self, said: dict) -> dict:
        values = self._with_usual(said)
        kind = normalise(values.get("tipo", "")) or values.get("tipo_nome", "")
        values["tipo"] = self.bridge.known_types().get(kind, kind) or self.bridge.usual_type()
        service = values.get("servico", "")
        values["prognostico"] = (values.get("prognostico") or ("" if service.isdigit() else service)).upper()
        values["local"] = values.get("local") or "Oficina"
        return values

    def _new_order(self, values: dict) -> None:
        """Straight to the system when nothing is missing; otherwise ask only for that."""
        missing = [key for key, _ in (*REQUIRED, ("causa", "")) if not values.get(key)]
        if missing:
            self._ask_opening(values, missing)
        else:
            self._open(values)

    def _ask_opening(self, values: dict, only: Sequence[str] = ()) -> None:
        def confirm(typed: dict) -> None:
            fields = {**values, **typed}
            if not fields.get("prognostico") and not fields.get("servico", "").isdigit():
                fields["prognostico"] = fields.get("servico", "").upper()
            missing = [name for key, name in (*REQUIRED, ("causa", "a causa do serviço")) if not fields.get(key)]
            if missing:
                return self.sheet.show_error("Falta preencher " + ", ".join(missing) + ".")
            if not re.fullmatch(r"\d{1,8}", fields["equipamento"]):
                return self.sheet.show_error("O equipamento é pelo código, só números.")
            if fields.get("data"):
                moment = parse_field_moment(fields["data"])
                if moment is None or moment > self.now() + timedelta(minutes=1):
                    return self.sheet.show_error("A data precisa ser assim: 23/12/2026 14:05, e não pode ser no futuro.")
                fields["data"] = moment.strftime(MOMENT)
            place = fields.get("local", "").strip().capitalize() or "Oficina"
            if place not in ("Oficina", "Campo"):
                return self.sheet.show_error("O local é Oficina ou Campo.")
            fields["local"] = place
            self._open(self._opening_defaults(fields))

        self._on_confirm = confirm
        self._on_second = lambda: self._ask_opening({**values, **{key: edit.text().strip() for key, edit in self.sheet.fields.items()}})
        every = (
            ("equipamento", "Equipamento (código)", "Só números"), ("condutor", "Condutor", "Matrícula ou nome"),
            ("box", "Box inicial", "Código ou nome"), ("tipo", "Tipo de manutenção", "Código ou nome"),
            ("local", "Local", "Oficina ou Campo"), ("km", "Km/Horas", "Vazio: o do sistema, ou 0"),
            ("data", "Data de abertura", "Vazio usa agora"), ("servico", "Serviço solicitado", "Código ou nome"),
            ("motivo", "Motivo do serviço", "Código ou nome"), ("causa", "Causa do serviço", "Código ou nome"),
            ("prognostico*", "Prognóstico (vai em Observações)", "Vazio usa o serviço"))
        shown = [(key, label, str(values.get(key.rstrip("*")) or ""), hint) for key, label, hint in every
                 if not only or key.rstrip("*") in only]
        said = [values.get("equipamento", ""), values.get("servico", "")]
        self.sheet.show_page("Nova O.S.", ", ".join(text for text in said if text) if only and any(said) else "Pode ser código ou nome", icon="plus",
                             confirm="Abrir O.S.", second="Ver tudo" if only else "", fields=shown)

    def _open(self, fields: dict) -> None:
        def then(data: dict) -> None:
            if not data.get("numero") and self._choose(data, fields, self._open, lambda: self._ask_opening(fields)):
                return
            if data.get("existe"):
                return self._already_open(data["existe"], fields)
            if not data.get("gravou") or not data.get("numero"):
                return self._uncertain()
            self._record("abrir", f"{data['ano']}/{data['numero']}")
            order = {"numero": str(data["numero"]), "ano": str(data["ano"])}
            title = f"O.S. {order['numero']}/{order['ano']} aberta"
            if data.get("escolher"):  # the service fits several names: only it is left
                service = {key: fields.get(key, "") for key in SERVICE_FIELDS}
                self._choose(data, service, lambda chosen: self._launch(order, chosen), lambda: self._ask_service(order, service))
                return
            missing = [str(text) for text in data.get("faltou") or []]
            no_meter = "O sistema não puxou o km desse equipamento, foi com 0." if (data.get("nova") or {}).get("km_zerado") else ""
            self._on_confirm = lambda _f: self._ask_service(order, {key: fields.get(key, "") for key in SERVICE_FIELDS})
            self.sheet.show_page(title, "Mas faltou uma parte" if missing else "Já está aberta aí pra você ver",
                                 icon="refresh" if missing else "check", tones=TONES if missing else OK_TONES,
                                 facts=self._opening_facts(fields, data), note=" ".join(text for text in (*missing, no_meter, str(data.get("aviso") or "")) if text),
                                 confirm="Lançar serviço" if missing else "", close="Fechar")

        self._run("abrir", {key: value for key, value in fields.items() if key != "tipo_nome"}, "Nova O.S.", "Abrindo no sistema…", then)

    def _already_open(self, found: dict, fields: dict) -> None:
        """The system refuses a second order for the same equipment: offer the one that is there."""
        order = {"numero": str(found["numero"]), "ano": str(found["ano"])}
        self._on_confirm = lambda _f: self._launch(order, {key: fields.get(key, "") for key in (*SERVICE_FIELDS, "prognostico")})
        self._on_second = lambda: self._find(OrderRequest("consultar", order["numero"], order["ano"]))
        self.sheet.show_page("Esse equipamento já tem O.S.", f"O.S. {order['numero']}, aberta em {found.get('abertura', '')}", icon="list",
                             note="O sistema não aceita outra no mesmo período. Posso pôr o serviço e o prognóstico nela.",
                             confirm="Pôr nessa O.S.", second="Ver a O.S.", close="Fechar")

    @staticmethod
    def _opening_facts(fields: dict, data: dict) -> List[Tuple[str, str]]:
        seen, names = data.get("nova") or {}, data.get("nomes") or {}
        pairs = [("Equipamento", f"{fields['equipamento']} {seen.get('equipamento', '')}"), ("Condutor", seen.get("condutor")),
                 ("Box inicial", seen.get("box")), ("Tipo", seen.get("tipo")), ("Km/Horas", seen.get("km")),
                 ("Serviço", names.get("servico")), ("Motivo e causa", ", ".join(n for n in (names.get("motivo"), names.get("causa")) if n)),
                 ("Prognóstico", fields.get("prognostico"))]
        return [(label, str(value).strip()) for label, value in pairs if value]

    # ── the notes of an order ────────────────────────────────────────
    def _add_note(self, order: dict, note: str) -> None:
        def then(data: dict) -> None:
            if not data.get("gravou"):
                return self._uncertain()
            self._record("prognóstico", f"{order.get('ano', '')}/{order['numero']}")
            self.sheet.show_page("Prognóstico gravado", f"O.S. {order['numero']}", icon="check", tones=OK_TONES,
                                 facts=[("Observações", str(data.get("observacao") or ""))], close="Fechar")

        self._run("anotar", {**order, "texto": note.upper()}, f"O.S. {order['numero']}", "Procurando no sistema…", then)

    # ── a requested service ──────────────────────────────────────────
    def _with_usual(self, fields: dict) -> dict:
        """Fill in the usual reason and the cause the service names, or the usual one. A different reason keeps its cause open."""
        usual, filled = self.bridge.usual_service(), dict(fields)
        reason = usual.get("motivo", "")
        filled["motivo"] = filled.get("motivo") or reason
        if not filled.get("causa") and filled["motivo"].lower() == reason.lower():
            named = (cause for cause in self.bridge.known_causes() if cause in normalise(filled.get("servico", "")).split())
            filled["causa"] = next(named, usual.get("causa", ""))
        return filled

    def _add_service(self, request: OrderRequest) -> None:
        order = {"numero": request.number, "ano": request.year}
        fields = self._with_usual({**request.fields, "prognostico": request.fields.get("prognostico", "").upper()})
        if fields.get("servico") and fields.get("causa"):
            self._launch(order, fields)
        else:
            self._ask_service(order, fields)

    def _ask_service(self, order: dict, values: dict) -> None:
        def confirm(typed: dict) -> None:
            missing = [name for key, name in (("servico", "o serviço"), ("motivo", "o motivo"), ("causa", "a causa")) if not typed[key]]
            if missing:
                return self.sheet.show_error("Falta preencher " + ", ".join(missing) + ".")
            self._launch(order, {**values, **typed})

        self._on_confirm = confirm
        values = self._with_usual(values)
        get = lambda key: str(values.get(key) or "")  # noqa: E731
        self.sheet.show_page("Lançar serviço", f"O.S. {order['numero']}, pode ser código ou nome", icon="plus", confirm="Lançar serviço", fields=(
            ("servico*", "Serviço solicitado", get("servico"), "Ex.: trocar óleo motor"),
            ("motivo", "Motivo", get("motivo"), "Código ou nome"), ("causa", "Causa", get("causa"), "Código ou nome")))

    def _launch(self, order: dict, fields: dict) -> None:
        def then(data: dict) -> None:
            if self._choose(data, fields, lambda chosen: self._launch(order, chosen), lambda: self._ask_service(order, fields)):
                return
            if not data.get("gravou"):
                return self._uncertain()
            self._record("lancar serviço", f"{order.get('ano', '')}/{order['numero']}")
            self._on_second = lambda: self._ask_service(order, {})
            self.sheet.show_page("Serviço lançado", f"O.S. {order['numero']}, conferi no sistema", icon="check", tones=OK_TONES,
                                 lines=self._service_lines(data.get("servicos") or []), note=str(data.get("faltou") or ""),
                                 second="Lançar outro", close="Fechar")

        self._run("lancar", {**fields, "numero": order["numero"], "ano": order.get("ano", "")}, f"O.S. {order['numero']}", "Procurando no sistema…", then)
