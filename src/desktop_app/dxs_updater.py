"""DXS Jarvis updates from github.com/Davizzxs11/dxs-jarvis.

The repository root holds ``DXS_VERSION``: the first line is the version
("1.2.0"), the next lines are the release notes shown to the user. The app
compares it with its own copy, asks before updating, then downloads the
repository archive, copies it over the install folder (keeping the Python
environment, tools and logs) and restarts through ``ABRIR_DXS_JARVIS.bat``,
which installs new dependencies when the lock file changed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import requests

from jarvis.debug import debug_log

REPO = "Davizzxs11/dxs-jarvis"
BRANCH = "main"
VERSION_URL = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/DXS_VERSION"
ARCHIVE_URL = f"https://github.com/{REPO}/archive/refs/heads/{BRANCH}.zip"

# Never touched by an update: the installed Python, uv, logs and caches.
PROTECTED = {".venv", "tools", "logs", ".cache", ".git"}

INSTALL_ROOT = Path(__file__).resolve().parents[2]


@dataclass
class VersionInfo:
    version: str
    notes: str = ""


def parse_version_file(text: str) -> Optional[VersionInfo]:
    lines = [line.rstrip() for line in (text or "").splitlines()]
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return None
    version = lines[0].strip()
    if not version_key(version):
        return None
    return VersionInfo(version, "\n".join(lines[1:]).strip())


def version_key(version: str) -> tuple:
    parts = []
    for piece in (version or "").strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        if digits == "":
            return ()
        parts.append(int(digits))
    return tuple(parts)


def is_newer(remote: str, local: str) -> bool:
    remote_key, local_key = version_key(remote), version_key(local)
    if not remote_key:
        return False
    width = max(len(remote_key), len(local_key))
    pad = lambda key: key + (0,) * (width - len(key))  # noqa: E731
    return pad(remote_key) > pad(local_key)


def local_version(root: Path = INSTALL_ROOT) -> Optional[VersionInfo]:
    try:
        return parse_version_file((root / "DXS_VERSION").read_text(encoding="utf-8"))
    except OSError:
        return None


def fetch_remote_version(timeout_sec: float = 8.0) -> Optional[VersionInfo]:
    try:
        resp = requests.get(VERSION_URL, timeout=timeout_sec, headers={"Cache-Control": "no-cache"})
        if resp.status_code != 200:
            debug_log(f"update check: HTTP {resp.status_code}", "desktop")
            return None
        return parse_version_file(resp.text)
    except requests.exceptions.RequestException as exc:
        debug_log(f"update check failed ({type(exc).__name__})", "desktop")
        return None


def check_for_update(root: Path = INSTALL_ROOT,
                     fetch: Callable[[], Optional[VersionInfo]] = fetch_remote_version
                     ) -> Optional[VersionInfo]:
    """The remote version when it is newer than this install, else None."""
    remote = fetch()
    if remote is None:
        return None
    local = local_version(root)
    return remote if is_newer(remote.version, local.version if local else "0") else None


def apply_archive(archive: Path, root: Path) -> int:
    """Copy the repository archive over ``root``. Returns files written.

    GitHub archives hold one top folder ("dxs-jarvis-main/"); its contents
    map onto ``root``. Protected folders are skipped and no path may leave
    ``root``.
    """
    root = root.resolve()
    written = 0
    with zipfile.ZipFile(archive) as zf:
        names = [n for n in zf.namelist() if n and not n.endswith("/")]
        if not names:
            raise ValueError("Pacote de atualização vazio.")
        prefix = names[0].split("/", 1)[0] + "/"
        if not all(n.startswith(prefix) for n in names):
            prefix = ""
        for name in names:
            rel = name[len(prefix):]
            if not rel:
                continue
            parts = Path(rel).parts
            if parts[0] in PROTECTED or ".." in parts or Path(rel).is_absolute():
                continue
            target = (root / rel).resolve()
            if root not in target.parents:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(name) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            written += 1
    return written


def download_and_apply(root: Path = INSTALL_ROOT, timeout_sec: float = 120.0) -> int:
    with tempfile.TemporaryDirectory(prefix="dxs-update-") as tmp:
        archive = Path(tmp) / "update.zip"
        with requests.get(ARCHIVE_URL, stream=True, timeout=timeout_sec) as resp:
            resp.raise_for_status()
            with open(archive, "wb") as out:
                for chunk in resp.iter_content(chunk_size=1 << 16):
                    out.write(chunk)
        return apply_archive(archive, root)


def restart_script(pid: int, launcher: Path) -> str:
    """cmd script: wait for this process to exit, then start the launcher."""
    return (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        ":wait\r\n"
        f'tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul && '
        "(ping -n 3 127.0.0.1 >nul & goto wait)\r\n"
        f'start "" "{launcher}"\r\n'
    )


def restart_through_launcher(root: Path = INSTALL_ROOT) -> bool:
    """Start the launcher once this app process has exited."""
    launcher = root / "ABRIR_DXS_JARVIS.bat"
    if sys.platform != "win32" or not launcher.exists():
        return False
    script = Path(tempfile.gettempdir()) / "dxs-jarvis-restart.cmd"
    script.write_text(restart_script(os.getpid(), launcher), encoding="utf-8")
    flags = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
    subprocess.Popen(["cmd", "/c", str(script)], creationflags=flags, close_fds=True,
                     cwd=str(root), env=dict(os.environ))
    return True
