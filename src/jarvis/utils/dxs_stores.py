"""Small local stores behind the DXS panel.

Tasks, clipboard history and the panel conversation are kept in small JSON
files next to the Jarvis database (the same folder as ``reminders.json``).
Every store guards its file with a lock, because the voice daemon and the
desktop app run as separate processes and both may write.

``pc_stats`` and the cleanup helpers feed the "Meu PC" page.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Dict, List, Optional

from filelock import FileLock

from ..debug import debug_log


# ── shared helpers ──────────────────────────────────────────────────────
def data_dir(cfg=None) -> Path:
    """The folder that holds the Jarvis database (and the DXS JSON files)."""
    db_path = getattr(cfg, "db_path", None) if cfg is not None else None
    if not db_path:
        from ..config import load_settings
        db_path = load_settings().db_path
    return Path(os.path.expanduser(str(db_path))).parent


def _now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower().strip()


class _JsonList:
    """A JSON list file with a lock and atomic writes."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = FileLock(str(self.path) + ".lock", timeout=5)

    def _read_raw(self) -> list:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return raw if isinstance(raw, list) else []

    def _write_raw(self, items: list) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(items, handle, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)


# ── tasks ───────────────────────────────────────────────────────────────
@dataclass
class Task:
    id: str
    text: str
    done: bool = False
    created: str = field(default_factory=_now_iso)
    done_at: str = ""


def tasks_path(cfg=None) -> Path:
    return data_dir(cfg) / "tarefas.json"


class TaskStore(_JsonList):
    def _read(self) -> List[Task]:
        items = []
        for entry in self._read_raw():
            try:
                task = Task(**entry)
            except TypeError:
                continue
            if task.text.strip():
                items.append(task)
        return items

    def _write(self, items: List[Task]) -> None:
        self._write_raw([asdict(t) for t in items])

    def all(self) -> List[Task]:
        """Pending first (oldest first), then done (latest first)."""
        with self._lock:
            items = self._read()
        pending = [t for t in items if not t.done]
        done = sorted((t for t in items if t.done), key=lambda t: t.done_at, reverse=True)
        return pending + done

    def pending(self) -> List[Task]:
        return [t for t in self.all() if not t.done]

    def add(self, text: str) -> Optional[Task]:
        text = " ".join((text or "").split())
        if not text:
            return None
        task = Task(id=uuid.uuid4().hex[:8], text=text[:300])
        with self._lock:
            items = self._read()
            items.append(task)
            self._write(items)
        debug_log("task added", "dxs")
        return task

    def find(self, query: str) -> List[Task]:
        needle = _fold(query)
        if not needle:
            return []
        return [t for t in self.all() if t.id == needle or needle in _fold(t.text)]

    def set_done(self, task_id: str, done: bool = True) -> bool:
        with self._lock:
            items = self._read()
            for task in items:
                if task.id == task_id:
                    task.done = bool(done)
                    task.done_at = _now_iso() if done else ""
                    self._write(items)
                    if done:
                        self._count_done()
                    return True
        return False

    def toggle(self, task_id: str) -> bool:
        with self._lock:
            items = self._read()
            for task in items:
                if task.id == task_id:
                    task.done = not task.done
                    task.done_at = _now_iso() if task.done else ""
                    self._write(items)
                    if task.done:
                        self._count_done()
                    return task.done
        return False

    def _count_done(self) -> None:
        """One more for the trophies, next to the tasks."""
        from .life_log import LifeLog

        LifeLog(self.path.parent / "vida.json").add("tarefas")

    def remove(self, task_id: str) -> bool:
        with self._lock:
            items = self._read()
            keep = [t for t in items if t.id != task_id]
            if len(keep) == len(items):
                return False
            self._write(keep)
        return True

    def clear_done(self) -> int:
        with self._lock:
            items = self._read()
            keep = [t for t in items if not t.done]
            removed = len(items) - len(keep)
            if removed:
                self._write(keep)
        return removed


# ── notes and ideas ─────────────────────────────────────────────────────
@dataclass
class Note:
    id: str
    text: str
    kind: str = "nota"          # nota, ideia
    created: str = field(default_factory=_now_iso)


class NoteStore(_JsonList):
    def __init__(self, path: Optional[Path] = None):
        super().__init__(Path(path) if path else data_dir() / "anotacoes.json")

    def all(self, kind: str = "") -> List[Note]:
        """Newest first."""
        with self._lock:
            raw = self._read_raw()
        notes = []
        for entry in raw:
            try:
                notes.append(Note(**entry))
            except TypeError:
                continue
        return [n for n in reversed(notes) if not kind or n.kind == kind]

    def add(self, text: str, kind: str = "nota") -> Note:
        note = Note(uuid.uuid4().hex[:8], text.strip()[:4000], kind)
        with self._lock:
            self._write_raw(self._read_raw() + [asdict(note)])
        return note

    def find(self, query: str, kind: str = "") -> List[Note]:
        """Notes with every word of the query, newest first."""
        words = _fold(query).split()
        return [n for n in self.all(kind) if all(word in _fold(n.text) for word in words)]

    def remove(self, note_id: str) -> bool:
        with self._lock:
            raw = self._read_raw()
            kept = [entry for entry in raw if entry.get("id") != note_id]
            self._write_raw(kept)
        return len(kept) < len(raw)


# ── clipboard history ───────────────────────────────────────────────────
CLIPBOARD_LIMIT = 60
CLIPBOARD_MAX_CHARS = 20000

# Formats password managers put on the clipboard to ask history tools to
# skip the copy (Windows clipboard conventions).
SKIP_CLIPBOARD_FORMATS = (
    "excludeclipboardcontentfrommonitorprocessing",
    "clipboard viewer ignore",
    "canincludeinclipboardhistory",
    "canuploadtocloudclipboard",
)


def should_skip_clipboard(formats) -> bool:
    """True when the copy carries a 'do not record me' marker."""
    for fmt in formats or ():
        low = str(fmt).lower()
        if any(marker in low for marker in SKIP_CLIPBOARD_FORMATS):
            return True
    return False


@dataclass
class Clip:
    id: str
    text: str
    at: str = field(default_factory=_now_iso)
    pinned: bool = False


def clipboard_path(cfg=None) -> Path:
    return data_dir(cfg) / "copiados.json"


class ClipboardHistory(_JsonList):
    def __init__(self, path: Path, limit: int = CLIPBOARD_LIMIT):
        super().__init__(path)
        self.limit = limit

    def _read(self) -> List[Clip]:
        items = []
        for entry in self._read_raw():
            try:
                clip = Clip(**entry)
            except TypeError:
                continue
            if clip.text:
                items.append(clip)
        return items

    def _write(self, items: List[Clip]) -> None:
        self._write_raw([asdict(c) for c in items])

    def all(self) -> List[Clip]:
        """Pinned first, then newest first."""
        with self._lock:
            items = self._read()
        return sorted(items, key=lambda c: (not c.pinned, _neg_time(c.at)))

    def add(self, text: str) -> Optional[Clip]:
        if not isinstance(text, str) or not text.strip() or len(text) > CLIPBOARD_MAX_CHARS:
            return None
        with self._lock:
            items = self._read()
            pinned = False
            for old in items:
                if old.text == text:
                    pinned = old.pinned
            items = [c for c in items if c.text != text]
            clip = Clip(id=uuid.uuid4().hex[:8], text=text, pinned=pinned)
            items.insert(0, clip)
            unpinned = [c for c in items if not c.pinned]
            if len(unpinned) > self.limit:
                drop = {c.id for c in unpinned[self.limit:]}
                items = [c for c in items if c.id not in drop]
            self._write(items)
        return clip

    def toggle_pin(self, clip_id: str) -> bool:
        with self._lock:
            items = self._read()
            for clip in items:
                if clip.id == clip_id:
                    clip.pinned = not clip.pinned
                    self._write(items)
                    return clip.pinned
        return False

    def remove(self, clip_id: str) -> bool:
        with self._lock:
            items = self._read()
            keep = [c for c in items if c.id != clip_id]
            if len(keep) == len(items):
                return False
            self._write(keep)
        return True

    def clear(self, keep_pinned: bool = True) -> int:
        with self._lock:
            items = self._read()
            keep = [c for c in items if c.pinned] if keep_pinned else []
            removed = len(items) - len(keep)
            self._write(keep)
        return removed


def _neg_time(stamp: str) -> float:
    try:
        return -datetime.fromisoformat(stamp).timestamp()
    except (TypeError, ValueError):
        return 0.0


# ── panel conversation ──────────────────────────────────────────────────
CONVERSATION_LIMIT = 80


def conversation_path(cfg=None) -> Path:
    return data_dir(cfg) / "conversa_painel.json"


class ConversationLog(_JsonList):
    """The last exchanges shown in the panel (typed, island or voice)."""

    def __init__(self, path: Path, limit: int = CONVERSATION_LIMIT):
        super().__init__(path)
        self.limit = limit

    def recent(self, count: int = CONVERSATION_LIMIT) -> List[Dict[str, str]]:
        with self._lock:
            items = [m for m in self._read_raw()
                     if isinstance(m, dict) and m.get("role") in ("user", "jarvis")
                     and str(m.get("text") or "").strip()]
        return items[-count:]

    def add(self, role: str, text: str) -> None:
        text = str(text or "").strip()
        if role not in ("user", "jarvis") or not text:
            return
        with self._lock:
            items = self._read_raw()
            items.append({"role": role, "text": text[:4000], "at": _now_iso()})
            self._write_raw(items[-self.limit:])

    def clear(self) -> None:
        with self._lock:
            self._write_raw([])


# ── "when" in plain Portuguese, for the reminder form ───────────────────
_UNITS = {"min": 1, "minuto": 1, "minutos": 1, "m": 1,
          "h": 60, "hora": 60, "horas": 60, "hr": 60, "hrs": 60}
_REL_RE = re.compile(r"^(daqui a |daqui |em |dentro de )?(\d+(?:[.,]\d+)?)\s*"
                     r"(min|minutos?|m|h|horas?|hrs?)$")
_CLOCK_RE = re.compile(r"^(?:(hoje|amanha)\s*)?(?:as\s*|a\s*)?(\d{1,2})\s*(?:[:h]\s*(\d{2})?)?\s*(?:h|hs|horas)?$")


def parse_when_text(now: datetime, text: str) -> datetime:
    """'10 min', 'em 2 horas', '15:30', '9h', 'amanhã às 8h' → a datetime."""
    raw = _fold(text).replace("  ", " ")
    raw = raw.replace("as ", "as ").strip()
    if not raw:
        raise ValueError("Diga quando: tipo '10 min', '15:30' ou 'amanhã às 9h'.")
    rel = _REL_RE.match(raw)
    # A bare "9h" is a clock time; "em 9h" or "2 horas" is a duration.
    if rel and (rel.group(1) or rel.group(3) not in ("h", "hs")):
        amount = float(rel.group(2).replace(",", "."))
        unit = rel.group(3)
        minutes = amount * _UNITS.get(unit, _UNITS.get(unit.rstrip("s"), 1))
        if minutes <= 0:
            raise ValueError("O tempo precisa ser maior que zero.")
        return (now + timedelta(minutes=minutes)).replace(second=0, microsecond=0)
    clock = _CLOCK_RE.match(raw)
    if clock:
        day, hour, minute = clock.group(1), int(clock.group(2)), int(clock.group(3) or 0)
        if hour > 23 or minute > 59:
            raise ValueError(f"Horário inválido: {text}")
        due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if day == "amanha":
            due += timedelta(days=1)
        elif due <= now:
            due += timedelta(days=1)
        return due
    raise ValueError("Não entendi o horário. Tente '10 min', '15:30' ou 'amanhã às 9h'.")


# ── Meu PC ──────────────────────────────────────────────────────────────
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def gpu_stats(run: Optional[Callable] = None) -> Optional[Dict[str, float]]:
    """NVIDIA GPU use, VRAM and temperature via nvidia-smi (None without it)."""
    run = run or subprocess.run
    try:
        result = run(
            ["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, creationflags=_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if getattr(result, "returncode", 1) != 0 or not result.stdout.strip():
        return None
    parts = [p.strip() for p in result.stdout.strip().splitlines()[0].split(",")]
    if len(parts) < 5:
        return None
    try:
        return {"name": parts[0], "util": float(parts[1]), "vram_used": float(parts[2]),
                "vram_total": float(parts[3]), "temp": float(parts[4])}
    except ValueError:
        return None


def format_bytes(value: float) -> str:
    value = float(value or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit in ("B", "KB") else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def format_uptime(seconds: float) -> str:
    seconds = int(max(0, seconds))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes:02d}min"
    return f"{minutes} min"


def pc_meters(with_gpu: bool = True) -> Dict[str, object]:
    """CPU, RAM, disk and GPU: what is cheap to read every couple of seconds."""
    import psutil

    stats: Dict[str, object] = {"cpu": psutil.cpu_percent(interval=None)}
    mem = psutil.virtual_memory()
    stats.update(ram=mem.percent, ram_used=mem.used, ram_total=mem.total)
    root = os.environ.get("SystemDrive", "C:") + "\\" if sys.platform == "win32" else "/"
    try:
        disk = psutil.disk_usage(root)
        stats.update(disk=disk.percent, disk_used=disk.used, disk_total=disk.total)
    except OSError:
        stats.update(disk=0.0, disk_used=0, disk_total=0)
    stats["gpu"] = gpu_stats() if with_gpu else None
    return stats


def pc_stats(with_gpu: bool = True) -> Dict[str, object]:
    """The meters plus uptime and the heaviest processes."""
    import psutil

    stats = pc_meters(with_gpu)
    try:
        stats["uptime"] = time.time() - psutil.boot_time()
    except Exception:
        stats["uptime"] = 0
    procs = []
    for proc in psutil.process_iter(["name", "memory_info"]):
        try:
            info = proc.info
            rss = info["memory_info"].rss if info.get("memory_info") else 0
            if info.get("name") and rss:
                procs.append((rss, info["name"]))
        except Exception:
            continue
    merged: Dict[str, int] = {}
    for rss, name in procs:
        merged[name] = merged.get(name, 0) + rss
    stats["top"] = sorted(merged.items(), key=lambda kv: kv[1], reverse=True)[:5]
    return stats


def temp_dirs() -> List[Path]:
    seen, out = set(), []
    for value in (os.environ.get("TEMP"), os.environ.get("TMP"), tempfile.gettempdir()):
        if value:
            path = Path(value)
            key = str(path).lower()
            if key not in seen and path.is_dir():
                seen.add(key)
                out.append(path)
    return out


def clean_temp(older_than_hours: float = 24.0, dirs: Optional[List[Path]] = None,
               now: Optional[float] = None) -> Dict[str, int]:
    """Delete temp files older than ``older_than_hours``. Files in use are skipped."""
    now = time.time() if now is None else now
    limit = now - older_than_hours * 3600
    removed = freed = skipped = 0
    for base in dirs if dirs is not None else temp_dirs():
        try:
            entries = list(base.iterdir())
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir():
                    if entry.stat().st_mtime > limit:
                        continue
                    size = sum(f.stat().st_size for f in entry.rglob("*") if f.is_file() and not f.is_symlink())
                    shutil.rmtree(entry)
                else:
                    stat = entry.stat()
                    if stat.st_mtime > limit:
                        continue
                    size = stat.st_size
                    entry.unlink()
                removed += 1
                freed += size
            except (OSError, ValueError):
                skipped += 1
    debug_log(f"temp cleanup removed={removed} skipped={skipped}", "dxs")
    return {"removed": removed, "freed": freed, "skipped": skipped}


def empty_recycle_bin() -> bool:  # pragma: no cover - Windows only
    if sys.platform != "win32":
        return False
    import ctypes

    flags = 0x00000001 | 0x00000002 | 0x00000004  # no confirm, no progress, no sound
    result = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, flags)
    return result in (0, -2147418113)  # S_OK, or E_UNEXPECTED when already empty


def time_ago(stamp: str, now: Optional[datetime] = None) -> str:
    """'agora', 'há 5 min', 'há 2 h', 'ontem', '12/12'."""
    now = now or datetime.now()
    try:
        then = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return ""
    seconds = (now - then).total_seconds()
    if seconds < 60:
        return "agora"
    if seconds < 3600:
        return f"há {int(seconds // 60)} min"
    if seconds < 86400 and then.date() == now.date():
        return f"há {int(seconds // 3600)} h"
    if (now.date() - then.date()).days == 1:
        return "ontem"
    return then.strftime("%d/%m")
