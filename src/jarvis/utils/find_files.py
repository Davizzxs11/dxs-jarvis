"""Find the user's own files by kind, date and words in the name (DXS edition).

Looks at names and dates only, never inside a file, and nothing leaves the PC.
Windows keeps shortcuts to what was opened recently, network drives included;
those count as well and open like the file itself.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

from .windows_pc import normalise_name

KINDS = {
    "planilha": (".xlsx", ".xlsm", ".xls", ".xlsb", ".csv", ".ods"),
    "documento": (".docx", ".doc", ".odt", ".rtf", ".txt", ".pdf"),
    "pdf": (".pdf",),
    "apresentacao": (".pptx", ".ppt", ".ppsx", ".odp"),
    "imagem": (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".heic"),
    "video": (".mp4", ".mkv", ".mov", ".avi", ".webm"),
    "musica": (".mp3", ".wav", ".flac", ".m4a", ".ogg"),
    "zip": (".zip", ".rar", ".7z"),
    "arquivo": (),
}
_SKIP_DIRS = {"node_modules", "appdata", "__pycache__", "site-packages", "$recycle.bin", "venv", ".git"}
_SKIP_ENDS = (".tmp", ".crdownload", ".part", ".ini", ".lnk", ".db", ".url")


@dataclass(frozen=True)
class FileQuery:
    kind: str = "arquivo"
    words: Tuple[str, ...] = ()
    when: str = ""          # "", hoje, ontem, semana, mes
    open_it: bool = False   # asked to open, not only to find


@dataclass(frozen=True)
class Found:
    name: str
    path: str
    touched: float


def user_folders(home: Optional[Path] = None, env=os.environ) -> List[Path]:
    """The places people keep files, OneDrive copies included."""
    home = Path(home) if home else Path.home()
    roots = [home] + [Path(env[k]) for k in ("OneDrive", "OneDriveCommercial") if env.get(k)]
    names = ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music", "Área de Trabalho", "Documentos", "Imagens")
    found = [root / name for root in roots for name in names]
    return [folder for folder in dict.fromkeys(found) if folder.is_dir()]


def recent_folder(env=os.environ) -> Optional[Path]:
    folder = Path(env.get("APPDATA", "")) / "Microsoft" / "Windows" / "Recent"
    return folder if env.get("APPDATA") and folder.is_dir() else None


def period(when: str, now: datetime) -> Tuple[float, float]:
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start, end = {"hoje": (day, now + timedelta(days=1)), "ontem": (day - timedelta(days=1), day),
                  "semana": (day - timedelta(days=7), now + timedelta(days=1)),
                  "mes": (day - timedelta(days=31), now + timedelta(days=1))}.get(when, (datetime(2000, 1, 1), now + timedelta(days=1)))
    return start.timestamp(), end.timestamp()


def _walk(folder: Path, deadline: float, depth: int) -> Iterable[os.DirEntry]:
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    for entry in entries:
        if time.monotonic() > deadline:
            return
        try:
            if entry.is_dir(follow_symlinks=False):
                if depth and entry.name.lower() not in _SKIP_DIRS and not entry.name.startswith("."):
                    yield from _walk(Path(entry.path), deadline, depth - 1)
            elif not entry.name.startswith(("~$", ".")):
                yield entry
        except OSError:
            continue


def find_files(query: FileQuery, folders: Optional[Sequence[Path]] = None, recent: Optional[Path] = None,
               now: Optional[datetime] = None, limit: int = 5, seconds: float = 4.0) -> List[Found]:
    """The newest files that match, at most ``limit``."""
    folders = user_folders() if folders is None else folders
    endings = KINDS[query.kind]
    first, last = period(query.when, now or datetime.now())
    words = [normalise_name(word) for word in query.words]
    best: dict = {}

    def consider(name: str, path: str, touched: float) -> None:
        plain = normalise_name(name)
        if (plain.endswith(_SKIP_ENDS) or (endings and not plain.endswith(endings)) or not first <= touched < last
                or not all(word in plain for word in words)):
            return
        if plain not in best or touched > best[plain].touched:
            best[plain] = Found(name, path, touched)

    deadline = time.monotonic() + seconds
    if recent is not None:  # shortcuts keep the name: "contas.xlsx.lnk"
        for entry in _walk(recent, deadline, 0):
            stem = entry.name[:-4]
            if entry.name.lower().endswith(".lnk") and "." in stem:
                consider(stem, entry.path, entry.stat().st_mtime)
    for folder in folders:
        for entry in _walk(folder, deadline, 5):
            consider(entry.name, entry.path, entry.stat().st_mtime)
    return sorted(best.values(), key=lambda f: f.touched, reverse=True)[:limit]
