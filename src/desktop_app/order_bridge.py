"""Local bridge between Jarvis and the user's work order system.

The system is a website the user is already signed in to. A private
userscript, installed by the user and kept out of this repository, runs the
steps there with the user's own session; this module hands it one request at
a time and receives the answer. Jarvis never sees the password.

The server listens on 127.0.0.1 only. Every address starts with a random key,
and requests that come from a web page (an ``Origin`` header, a foreign
``Host``) are refused.
"""

from __future__ import annotations

import json
import re
import secrets
import select
import socket
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Dict, List, Optional

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from jarvis.debug import debug_log
from jarvis.utils.work_orders import SCRIPT_NAME, site_script_path

PORT = 47631
POLL_SECONDS = 25.0
WRITES = ("encerrar", "executar", "abrir", "lancar", "anotar")
READ_LIMIT, WRITE_LIMIT, PICKUP_LIMIT, WAIT_LIMIT = 60.0, 120.0, 20.0, 300.0
OFFER_LIMIT = 1.5            # a page that was closed or reloaded never says that it is opening the tab
MAX_BODY = 512 * 1024
CODE_MARK = "/* ==DXS-CODIGO== */"  # splits the private script: loader above, code below


@dataclass
class Job:
    id: str
    action: str
    data: dict
    created: float = field(default_factory=time.monotonic)
    state: str = "waiting"      # waiting, offered (to a page), opening (it is opening a tab), running
    since: float = field(default_factory=time.monotonic)
    tab: str = ""               # the tab that took it: only that one gets it again, after a reload

    @property
    def writes(self) -> bool:
        return self.action in WRITES


def read_header(script: str, name: str) -> str:
    """A ``// name: value`` line of the private script."""
    found = re.search(rf"^//\s*{re.escape(name)}:\s*(.+)$", script, re.MULTILINE)
    return found.group(1).strip() if found else ""


class OrderBridge(QObject):
    """The queue, the little server and the state of the connection."""

    finished = pyqtSignal(str, dict)     # job id, answer
    progress = pyqtSignal(str, str)      # job id, what it is doing now
    connection_changed = pyqtSignal(bool)

    def __init__(self, data_dir: Path, port: int = PORT, parent=None, clock: Callable[[], float] = time.monotonic):
        super().__init__(parent)
        self.data_dir = Path(data_dir)
        self.port = port
        self._now = clock
        self._lock = threading.Condition()
        self._jobs: Dict[str, Job] = {}
        self._pollers = 0
        self._newest = 0  # number of the page call that waits for work
        self._last_contact = self._old_contact = float("-inf")
        self.trouble = ""  # why the script could not run in the browser
        self._show = False
        self._was_connected = False
        self._server: Optional[ThreadingHTTPServer] = None
        self._stopping = False
        self.installed = False  # True once the script has called from the browser
        self.key = self._load_key()
        self._watch = QTimer(self)
        self._watch.setInterval(400)
        self._watch.timeout.connect(self.check)

    # ── files ────────────────────────────────────────────────────────
    def _load_key(self) -> str:
        path = self.data_dir / "ponte-os.json"
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            if re.fullmatch(r"[\w-]{24,}", saved["key"]):
                self.installed = saved.get("installed") is True
                return saved["key"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        key = secrets.token_urlsafe(24)
        self._save(key)
        return key

    def _save(self, key: str) -> None:
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            (self.data_dir / "ponte-os.json").write_text(json.dumps({"key": key, "installed": self.installed}), encoding="utf-8")
        except OSError as exc:
            debug_log(f"order bridge state not saved: {type(exc).__name__}", "desktop")

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}/{self.key}"

    @property
    def install_url(self) -> str:
        return f"{self.base}/{SCRIPT_NAME}"

    def _source(self) -> str:
        try:
            return site_script_path(self.data_dir).read_text(encoding="utf-8")
        except OSError:
            return ""

    def script(self) -> str:
        """What the userscript manager installs: only the loader, so new code needs no update there."""
        source = self._source()
        return source.partition(CODE_MARK)[0].replace("__BASE__", self.base).replace("__VERSAO__", read_header(source, "dxs-versao") or "1.0")

    def code(self) -> str:
        """The part that the loader asks for each time a page of the system opens."""
        source = self._source()
        return source.partition(CODE_MARK)[2].replace("__CODIGO__", read_header(source, "dxs-codigo") or "1")

    @property
    def home_url(self) -> str:
        return read_header(self._source(), "dxs-home")

    def _pairs(self, name: str) -> Dict[str, str]:
        pairs = (p.split("=") for p in read_header(self._source(), name).split(","))
        return {p[0].strip(): p[1].strip() for p in pairs if len(p) == 2}

    def known_types(self) -> Dict[str, str]:
        """Codes the script gives for words such as "corretiva"."""
        return self._pairs("dxs-tipos")

    def usual_type(self) -> str:
        """The type of a new order when none was said."""
        return self._pairs("dxs-abertura").get("tipo", "")

    def usual_service(self) -> Dict[str, str]:
        """The reason and cause used when none was said."""
        return self._pairs("dxs-servico")

    def known_causes(self) -> List[str]:
        """Causes that a service can name by itself, such as "verificar vazamento"."""
        return [cause.strip() for cause in read_header(self._source(), "dxs-causas").split(",") if cause.strip()]

    # ── life ─────────────────────────────────────────────────────────
    def start(self) -> bool:
        if self._server is not None:
            return True
        try:
            server = ThreadingHTTPServer(("127.0.0.1", self.port), self._handler())
        except OSError as exc:
            debug_log(f"order bridge could not listen: {exc}", "desktop")
            return False
        server.daemon_threads = True
        self.port = server.server_address[1]
        self._server, self._stopping = server, False
        threading.Thread(target=server.serve_forever, name="dxs-order-bridge", daemon=True).start()
        self._watch.start()
        debug_log("order bridge listening on this PC only", "desktop")
        return True

    def stop(self) -> None:
        self._watch.stop()
        with self._lock:
            self._stopping = True
            self._lock.notify_all()
        server, self._server = self._server, None
        if server is not None:
            server.shutdown()
            server.server_close()

    # ── jobs ─────────────────────────────────────────────────────────
    @property
    def connected(self) -> bool:
        """A signed-in page of the system is waiting for requests."""
        with self._lock:
            return self._pollers > 0 or self._now() - self._last_contact < 5.0

    @property
    def outdated(self) -> bool:
        """Only pages with an older script are calling: it has to be updated in the browser."""
        with self._lock:
            return not self._pollers and self._now() - self._old_contact < POLL_SECONDS * 2

    def is_waiting(self, job_id: str) -> bool:
        """No page has taken this request yet."""
        with self._lock:
            job = self._jobs.get(job_id)
            return job is not None and job.state in ("waiting", "offered")

    def _opening(self, job_id: str) -> dict:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None and job.state in ("waiting", "offered"):
                job.state, job.since = "opening", self._now()
        return {}

    def show_system(self) -> bool:
        """Have a signed-in page open the system in front. False when there is none."""
        if not self.connected and not self.outdated:
            return False
        with self._lock:
            self._show = True
            self._lock.notify_all()
        return True

    def submit(self, action: str, data: Optional[dict] = None) -> str:
        job = Job(secrets.token_hex(8), action, dict(data or {}), created=self._now(), since=self._now())
        with self._lock:
            self._jobs[job.id] = job
            self._lock.notify_all()
        return job.id

    def cancel(self, job_id: str) -> bool:
        """Drop a job that no tab has taken yet. False when it is already running."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.state == "running":
                return False
            del self._jobs[job_id]
            return True

    def check(self) -> None:
        """Expire jobs that got stuck and announce a change of connection."""
        now, failed = self._now(), []
        with self._lock:
            for job in list(self._jobs.values()):
                age = now - job.since
                if (job.state == "offered" and age > OFFER_LIMIT) or (job.state == "opening" and age > PICKUP_LIMIT):
                    job.state, job.since = "waiting", now  # that tab never came up: ask again
                    self._lock.notify_all()
                elif job.state == "running" and age > (WRITE_LIMIT if job.writes else READ_LIMIT):
                    failed.append((job, {"ok": False, "incerto": job.writes, "erro": "O sistema demorou demais pra responder."}))
                elif job.state != "running" and now - job.created > WAIT_LIMIT:
                    failed.append((job, {"ok": False, "erro": "Ninguém respondeu no sistema. Abre ele no navegador e pede de novo."}))
            for job, _ in failed:
                del self._jobs[job.id]
        for job, answer in failed:
            self.finished.emit(job.id, answer)
        connected = self.connected
        if connected != self._was_connected:
            self._was_connected = connected
            if connected and not self.installed:
                self.installed = True
                self._save(self.key)
            self.connection_changed.emit(connected)

    # ── what the script asks (server threads) ────────────────────────
    def _wait(self, version: str = "", alive: Callable[[], bool] = lambda: True, code: str = "") -> Optional[dict]:
        """The next thing for a page to do. None sends it away for some seconds: the browser allows only
        six connections to one address, and pages that wait here would hold up the ones that work."""
        end = self._now() + POLL_SECONDS
        source = self._source()
        with self._lock:
            if version and version != read_header(source, "dxs-versao"):
                # An old loader gets no work, but it can open a page, where the updated one runs
                self._old_contact = self._now()
                if self._show:
                    self._show = False
                    return {"mostrar": True}
                return None
            if code and code != read_header(source, "dxs-codigo"):
                return {"novo": True}
            self._newest += 1
            mine = self._newest
            self._lock.notify_all()
            self._pollers += 1
            self.trouble = ""
            try:
                while not self._stopping and alive():
                    # The script lets one page wait at a time, so a newer call means that the older one was
                    # closed or reloaded: it must neither swallow a request nor hold a connection
                    if mine != self._newest:
                        return None
                    if self._show:
                        self._show = False
                        return {"mostrar": True}
                    job = next((j for j in self._jobs.values() if j.state == "waiting"), None)
                    if job is not None:
                        job.state, job.since = "offered", self._now()
                        return {"id": job.id}
                    left = end - self._now()
                    if left <= 0:
                        break
                    self._lock.wait(min(left, 1.0))
                return {}
            finally:
                self._pollers -= 1
                self._last_contact = self._now()

    def _take(self, job_id: str, tab: str = "") -> dict:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or (job.state == "running" and job.tab != tab):
                return {}  # finished, or in the hands of another tab: never done twice
            if job.state != "running":
                job.state, job.since, job.tab = "running", self._now(), tab
            return {"acao": job.action, "dados": job.data}

    def _answer(self, job_id: str, answer: dict) -> dict:
        with self._lock:
            job = self._jobs.pop(job_id, None)
        if job is not None:
            self.finished.emit(job_id, answer if isinstance(answer, dict) else {"ok": False, "erro": "Resposta inválida."})
        return {}

    def _handler(self):
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:  # requests hold company data: never logged
                pass

            def _reply(self, status: int, body: bytes = b"{}", kind: str = "application/json") -> None:
                self.send_response(status)
                self.send_header("Content-Type", f"{kind}; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

            def _path(self) -> Optional[str]:
                """The address after the key, or None when the request is refused."""
                host = (self.headers.get("Host") or "").lower()
                origin = (self.headers.get("Origin") or "").lower()
                if host != f"127.0.0.1:{bridge.port}" or origin.startswith(("http:", "https:", "null")):
                    return None
                key, _, rest = self.path.lstrip("/").partition("/")
                return rest.partition("?")[0] if secrets.compare_digest(key.encode(), bridge.key.encode()) else None

            def _alive(self) -> bool:
                try:
                    ready, _, _ = select.select([self.connection], [], [], 0)
                    return not ready or bool(self.connection.recv(1, socket.MSG_PEEK))
                except (OSError, ValueError):
                    return False

            def do_GET(self) -> None:  # noqa: N802 - http.server API
                served = {SCRIPT_NAME: bridge.script, "codigo.js": bridge.code}.get(self._path() or "")
                if served and bridge._source():
                    self._reply(200, served().encode("utf-8"), "text/javascript")
                else:
                    self._reply(404)

            def do_POST(self) -> None:  # noqa: N802 - http.server API
                path = self._path()
                try:
                    size = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(size) or b"{}") if 0 <= size <= MAX_BODY else None
                except (ValueError, OSError):
                    body = None
                if path is None or not isinstance(body, dict):
                    return self._reply(404)
                if path == "esperar":
                    answer = bridge._wait(str(body.get("versao") or ""), self._alive, str(body.get("codigo") or ""))
                elif path == "abrindo":
                    answer = bridge._opening(str(body.get("id") or ""))
                elif path == "pegar":
                    answer = bridge._take(str(body.get("id") or ""), str(body.get("aba") or ""))
                elif path == "problema":
                    bridge.trouble, answer = str(body.get("erro") or "")[:200], {}
                elif path == "andamento":
                    bridge.progress.emit(str(body.get("id") or ""), str(body.get("texto") or "")[:80])
                    answer = {}
                elif path == "resposta":
                    answer = bridge._answer(str(body.get("id") or ""), body.get("r"))
                else:
                    return self._reply(404)
                if answer is None:
                    return self._reply(503)
                self._reply(200, json.dumps(answer, ensure_ascii=False).encode("utf-8"))

        return Handler
