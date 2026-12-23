"""What is weighing on the PC, and what could be tidied up (DXS edition).

Reads only. Closing a program and sending files to the recycle bin happen in
``windows_pc`` after a click.
"""

from __future__ import annotations

import hashlib
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .find_files import _walk

_FRIENDLY = {"chrome": "Chrome", "msedge": "Edge", "obs64": "OBS", "eurotrucks2": "Euro Truck 2", "ms-teams": "Teams", "code": "VS Code", "winword": "Word",
             "powerpnt": "PowerPoint", "devenv": "Visual Studio", "explorer": "Explorador do Windows", "python": "Jarvis", "pythonw": "Jarvis"}
# Windows itself, the antivirus and Jarvis: shown, never offered to close.
_KEEP = {"system", "system idle process", "registry", "memcompression", "memory compression", "svchost", "dwm", "csrss", "wininit", "winlogon", "services", "lsass",
         "smss", "explorer", "msmpeng", "searchindexer", "searchhost", "audiodg", "fontdrvhost", "sihost", "taskhostw", "runtimebroker", "startmenuexperiencehost",
         "shellexperiencehost", "ctfmon", "conhost", "spoolsv", "python", "pythonw", "nvcontainer", "nvdisplay.container", "wudfhost", "applicationframehost"}


@dataclass(frozen=True)
class Weight:
    program: str        # executable stem
    name: str           # as shown
    cpu: float          # percent of the whole processor
    memory: int         # bytes
    closable: bool


def stem_of(name: str) -> str:
    low = (name or "").lower()
    return low[:-4] if low.endswith(".exe") else low


def heaviest(seconds: float = 1.2, limit: int = 5, ps=None, sleep=time.sleep) -> List[Weight]:
    """The programs that weigh the most right now, all their processes added up."""
    if ps is None:
        import psutil as ps
    alive = []
    for proc in ps.process_iter(["name"]):
        try:
            proc.cpu_percent(None)
            alive.append(proc)
        except Exception:
            continue
    sleep(seconds)
    cpu: Dict[str, float] = defaultdict(float)
    memory: Dict[str, int] = defaultdict(int)
    for proc in alive:
        try:
            stem = stem_of(proc.info["name"])
            cpu[stem] += proc.cpu_percent(None)
            memory[stem] += proc.memory_info().rss
        except Exception:
            continue
    cpu.pop("system idle process", None)
    cores, total = ps.cpu_count() or 1, ps.virtual_memory().total or 1
    rank = sorted((s for s in memory if s and s in cpu), key=lambda s: cpu[s] / cores / 100 + memory[s] / total, reverse=True)
    return [Weight(s, _FRIENDLY.get(s, s.title()), cpu[s] / cores, memory[s], s not in _KEEP) for s in rank[:limit]]


@dataclass
class Mess:
    copies: List[str] = field(default_factory=list)       # repeated files in Downloads that can go
    copies_size: int = 0
    biggest: List[tuple] = field(default_factory=list)    # (path, size)
    forgotten: int = 0                                    # bytes in Downloads untouched for half a year


def _fingerprint(path: str) -> Optional[str]:
    digest = hashlib.blake2b(digest_size=20)
    try:
        with open(path, "rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
    except OSError:
        return None
    return digest.hexdigest()


def look_for_mess(folders: Sequence[Path], downloads: Path, seconds: float = 25.0, now: Optional[float] = None) -> Mess:
    """Equal files, the biggest ones and what Downloads forgot.

    Only copies inside Downloads are ever listed to go, and one of each always
    stays: the one kept elsewhere when there is one, otherwise the oldest.
    """
    deadline, now = time.monotonic() + seconds, now or time.time()
    downloads = Path(downloads)
    by_size: Dict[int, List[tuple]] = defaultdict(list)
    mess, everything, seen = Mess(), [], set()
    for folder in folders:
        for entry in _walk(Path(folder), deadline, 6):
            try:
                info = entry.stat()
            except OSError:
                continue
            if entry.path in seen or not info.st_size:
                continue
            seen.add(entry.path)
            inside = downloads in Path(entry.path).parents
            everything.append((entry.path, info.st_size))
            if info.st_size > 64 * 1024:
                by_size[info.st_size].append((inside, info.st_mtime, entry.path))
            if inside and now - max(info.st_mtime, info.st_atime) > 180 * 86400:
                mess.forgotten += info.st_size
    for size, group in sorted(by_size.items(), reverse=True):
        if len(group) < 2 or not any(inside for inside, _, _ in group):
            continue
        same: Dict[str, List[tuple]] = defaultdict(list)
        for item in group:
            if time.monotonic() > deadline:
                break
            mark = _fingerprint(item[2])
            if mark:
                same[mark].append(item)
        for equal in same.values():
            for inside, _, path in sorted(equal)[1:]:  # outside Downloads first, then the oldest
                if inside:
                    mess.copies.append(path)
                    mess.copies_size += size
    mess.biggest = sorted(everything, key=lambda item: item[1], reverse=True)[:4]
    return mess
