"""Local reminders for the DXS edition.

The voice tool writes reminders; the desktop app watches the same file and
alerts the user when one is due (notification, sound and the notch). The
store is one small JSON file next to the Jarvis database, guarded by a file
lock because the daemon and the desktop can be separate processes.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional

from filelock import FileLock

from ..debug import debug_log

_TIME_RE = re.compile(r"^\s*(\d{1,2})\s*(?:[:hH]\s*(\d{2})?)?\s*$")


@dataclass
class Reminder:
    id: str
    text: str
    due: str  # local ISO datetime, minute precision
    fired: bool = False

    @property
    def due_dt(self) -> datetime:
        return datetime.fromisoformat(self.due)


def reminders_path(cfg=None) -> Path:
    """The reminders file, next to the configured database."""
    db_path = getattr(cfg, "db_path", None) if cfg is not None else None
    if not db_path:
        from ..config import load_settings
        db_path = load_settings().db_path
    return Path(os.path.expanduser(str(db_path))).parent / "reminders.json"


def parse_due(now: datetime, minutes_from_now: Optional[float] = None,
              at: Optional[str] = None) -> datetime:
    """Turn the tool arguments into a due time.

    ``at`` accepts "15:30", "15h", "15h30", "9" or an ISO datetime. A clock
    time that already passed today means tomorrow.
    """
    if minutes_from_now is not None:
        minutes = float(minutes_from_now)
        if minutes <= 0:
            raise ValueError("O tempo do lembrete precisa ser maior que zero.")
        return (now + timedelta(minutes=minutes)).replace(second=0, microsecond=0)
    if at:
        text = str(at).strip()
        try:
            due = datetime.fromisoformat(text)
            if due.tzinfo is not None:
                due = due.astimezone().replace(tzinfo=None)
            return due.replace(second=0, microsecond=0)
        except ValueError:
            pass
        match = _TIME_RE.match(text)
        if match:
            hour, minute = int(match.group(1)), int(match.group(2) or 0)
            if hour > 23 or minute > 59:
                raise ValueError(f"Horário inválido: {text}")
            due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if due <= now:
                due += timedelta(days=1)
            return due
        raise ValueError(f"Não entendi o horário: {text}")
    raise ValueError("Diga quando: em quantos minutos ou a que horas.")


class ReminderStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = FileLock(str(self.path) + ".lock", timeout=5)

    def _read(self) -> List[Reminder]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        items = []
        for entry in raw if isinstance(raw, list) else []:
            try:
                reminder = Reminder(**entry)
                reminder.due_dt  # validate
                items.append(reminder)
            except (TypeError, ValueError):
                continue
        return items

    def _write(self, items: List[Reminder]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump([asdict(r) for r in items], handle, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def add(self, text: str, due: datetime) -> Reminder:
        reminder = Reminder(id=uuid.uuid4().hex[:8], text=text.strip(),
                            due=due.replace(second=0, microsecond=0).isoformat())
        with self._lock:
            items = self._read()
            items.append(reminder)
            self._write(items)
        debug_log(f"reminder added for {reminder.due}", "reminders")
        return reminder

    def pending(self) -> List[Reminder]:
        with self._lock:
            items = [r for r in self._read() if not r.fired]
        return sorted(items, key=lambda r: r.due_dt)

    def cancel(self, query: str) -> List[Reminder]:
        """Cancel pending reminders whose id or text contains ``query``."""
        needle = (query or "").strip().lower()
        if not needle:
            return []
        with self._lock:
            items = self._read()
            removed = [r for r in items if not r.fired
                       and (r.id == needle or needle in r.text.lower())]
            if removed:
                self._write([r for r in items if r not in removed])
        return removed

    def take_due(self, now: datetime) -> List[Reminder]:
        """Mark due reminders as fired and return them (each fires once).

        Fired reminders older than a day are dropped from the file.
        """
        with self._lock:
            items = self._read()
            due = [r for r in items if not r.fired and r.due_dt <= now]
            for r in due:
                r.fired = True
            keep = [r for r in items if not (r.fired and r.due_dt < now - timedelta(days=1))]
            if due or len(keep) != len(items):
                self._write(keep)
        return due
