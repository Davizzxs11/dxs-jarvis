"""How many frames per second Jarvis costs, measured in the user's own game (DXS edition).

One click: a tool by Intel (PresentMon, MIT licence) notes every frame while
this module, running apart from the app, marks two stretches of the same
scene, one with Jarvis open and one with Jarvis closed, and then opens him
again. PresentMon listens to Windows, it does not touch the game.

``python -m jarvis.utils.fps_test <process of the app> <folder>`` is the part
that runs apart.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from .game_watch import is_game
from .windows_pc import normalise_name

TOOL_URL = "https://github.com/GameTechDev/PresentMon/releases/download/v2.3.1/PresentMon-2.3.1-x64.exe"
TOOL_SHA256 = "364e5d98d4d134bd54dd25c22ed2ca2f4883f8bc3ed6502bee0c151e3436d30c"
GET_BACK, STRETCH, SETTLE, CLOSING = 40.0, 45.0, 8.0, 40.0          # seconds: to the game, each stretch, after closing, to close
TOTAL = int(GET_BACK + STRETCH * 2 + SETTLE + CLOSING + 7)
LEAST_FRAMES, LEAST_SECONDS = 300, 20.0
Mark = Tuple[float, float]


@dataclass(frozen=True)
class Stretch:
    fps: float
    low: float                    # the worst 1% of the frames, as FPS
    wobble: float                 # how much the FPS changes by itself, from one moment to the next
    seconds: float


@dataclass(frozen=True)
class Outcome:
    game: str
    with_jarvis: Stretch
    without: Stretch

    @property
    def lost(self) -> float:
        """FPS that go away with Jarvis open; below zero when it did better with him."""
        return self.without.fps - self.with_jarvis.fps

    @property
    def share(self) -> float:
        return 100 * self.lost / self.without.fps if self.without.fps else 0.0

    @property
    def certain(self) -> bool:
        """The difference is larger than what the game does on its own."""
        return abs(self.lost) > max(1.0, 2 * (self.with_jarvis.wobble + self.without.wobble) / 2)


# ── reading what was noted ──────────────────────────────────────────────
def read_frames(text: str) -> Dict[str, List[Tuple[float, float]]]:
    """Program: [(when in ms of the machine's clock, how long the frame took)], from the CSV of PresentMon."""
    found: Dict[str, List[Tuple[float, float]]] = {}
    for row in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        try:
            when, took = float(row["CPUStartQPCTime"]), float(row["FrameTime"])
        except (KeyError, TypeError, ValueError):
            continue  # the last line may be cut
        if took > 0:
            found.setdefault(row.get("Application") or "", []).append((when, took))
    return found


def measure(frames: Iterable[Tuple[float, float]], mark: Mark) -> Optional[Stretch]:
    """The frames of one stretch; ``mark`` is (start, end) in seconds of the same clock."""
    inside = [(when, took) for when, took in frames if mark[0] * 1000 <= when < mark[1] * 1000]
    if len(inside) < LEAST_FRAMES:
        return None
    spent = [took for _when, took in inside]
    seconds = sum(spent) / 1000
    if seconds < LEAST_SECONDS:
        return None
    slowest = sorted(spent, reverse=True)[:max(1, len(spent) // 100)]
    pieces: Dict[int, List[float]] = {}
    for when, took in inside:
        pieces.setdefault(int((when / 1000 - mark[0]) // 5), []).append(took)
    rates = [1000 * len(piece) / sum(piece) for piece in pieces.values() if sum(piece) > 2500]
    middle = sum(rates) / len(rates)
    wobble = (sum((rate - middle) ** 2 for rate in rates) / max(1, len(rates) - 1)) ** 0.5
    return Stretch(len(spent) / seconds, 1000 * len(slowest) / sum(slowest), wobble, seconds)


def judge(frames: Dict[str, List[Tuple[float, float]]], with_jarvis: Mark, without: Mark) -> Optional[Outcome]:
    """The game is the program that drew the most in both stretches."""
    best: Optional[Tuple[int, Outcome]] = None
    for program, drawn in frames.items():
        name = normalise_name(Path(program.replace("\\", "/")).stem)
        if name in ("dwm", "steamwebhelper", "") or not is_game(name):
            continue
        first, second = measure(drawn, with_jarvis), measure(drawn, without)
        if first and second and (best is None or len(drawn) > best[0]):
            best = (len(drawn), Outcome(Path(program).stem, first, second))
    return best[1] if best else None


def verdict(outcome: Optional[Outcome]) -> Tuple[str, str]:
    """(title, text) to show the user."""
    if outcome is None:
        return "Não deu pra medir", "Não achei quadros suficientes do jogo. Deixa ele aberto e parado na mesma cena até ouvir os três bipes."
    a, b = outcome.with_jarvis, outcome.without
    numbers = f"{outcome.game}: {a.fps:.0f} FPS comigo aberto e {b.fps:.0f} comigo fechado. Nos piores momentos, {a.low:.0f} e {b.low:.0f}."
    if not outcome.certain:
        return "Não tô pesando no seu jogo", f"{numbers} Essa diferença é menor do que o jogo varia sozinho."
    if outcome.lost > 0:
        return f"Eu tiro {outcome.lost:.0f} FPS do seu jogo", f"{numbers} Dá {outcome.share:.0f}% a menos."
    return "Não tô pesando no seu jogo", f"{numbers} Comigo aberto foi até melhor, então a cena mudou um pouco."


# ── getting the tool ────────────────────────────────────────────────────
def fetch_tool(folder: Path, get: Optional[Callable] = None, expected: str = TOOL_SHA256) -> Path:
    """The tool on disk, downloaded once. Anything but the exact known file is refused."""
    path = Path(folder) / "PresentMon-2.3.1-x64.exe"
    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == expected:
        return path
    if get is None:
        import requests

        get = requests.get
    reply = get(TOOL_URL, timeout=60)
    reply.raise_for_status()
    if hashlib.sha256(reply.content).hexdigest() != expected:
        raise ValueError("the downloaded file is not the expected one")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(reply.content)
    return path


def tool_arguments(out: Path) -> List[str]:
    return ["--output_file", str(out), "--v2_metrics", "--qpc_time_ms", "--no_console_stats", "--no_track_gpu", "--no_track_input", "--no_track_display",
            "--session_name", "DXSJarvis", "--stop_existing_session", "--timed", str(TOTAL), "--terminate_after_timed"]


def start_tool(tool: Path, out: Path) -> bool:  # pragma: no cover - Windows only
    """Windows asks the user for permission here. False when they said no."""
    import ctypes

    run = ctypes.windll.shell32.ShellExecuteW
    run.restype = ctypes.c_size_t
    return run(None, "runas", str(tool), subprocess.list2cmdline(tool_arguments(out)), str(out.parent), 0) > 32


def start_marker(app_pid: int, folder: Path) -> None:  # pragma: no cover - Windows only
    """Run ``main`` in a process of its own, which goes on while Jarvis is closed."""
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    subprocess.Popen([sys.executable, "-m", "jarvis.utils.fps_test", str(app_pid), str(folder)], creationflags=flags, close_fds=True)


# ── the part that runs apart ────────────────────────────────────────────
class Marker:
    """Marks the stretches. The clock is ``time.perf_counter``, the one PresentMon writes."""

    def __init__(self, folder: Path, app_running: Callable[[], bool], beep: Callable[[int], None], open_jarvis: Callable[[], None],
                 covered: Callable[[], bool], now: Callable[[], float] = time.perf_counter, rest: Callable[[float], None] = time.sleep):
        self.folder, self.app_running, self.beep, self.open_jarvis = Path(folder), app_running, beep, open_jarvis
        self.covered, self.now, self.rest = covered, now, rest

    def run(self) -> Optional[Outcome]:
        began = self.now()
        try:
            self.rest(GET_BACK)
            self.beep(1)
            with_jarvis = self._stretch()
            self.beep(2)
            (self.folder / "fechar").write_text("", encoding="utf-8")      # the app sees it and closes itself
            limit = self.now() + CLOSING
            while self.app_running() and self.now() < limit:
                self.rest(0.5)
            outcome = None
            if not self.app_running():
                self.rest(SETTLE)
                without = self._stretch()
                self.beep(3)
                self.rest(max(0.0, TOTAL + 4 - (self.now() - began)))      # the file is only readable once PresentMon ends
                outcome = judge(read_frames(self._read()), with_jarvis, without)
            self._write(outcome)
            return outcome
        finally:
            (self.folder / "fechar").unlink(missing_ok=True)
            while self.covered():                                          # opening a window now would take the user out of the game
                self.rest(5)
            if not self.app_running():
                self.open_jarvis()

    def _stretch(self) -> Mark:
        start = self.now()
        self.rest(STRETCH)
        return start, self.now()

    def _read(self) -> str:
        path = self.folder / "quadros.csv"
        for _ in range(10):
            try:
                return path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                self.rest(2)
        return ""

    def _write(self, outcome: Optional[Outcome]) -> None:
        title, text = verdict(outcome)
        (self.folder / "resultado.json").write_text(json.dumps({"title": title, "text": text, "numbers": asdict(outcome) if outcome else None}, ensure_ascii=False), encoding="utf-8")
        (self.folder / "quadros.csv").unlink(missing_ok=True)


def take_result(folder: Path, log: Optional[Path] = None) -> Optional[Tuple[str, str]]:
    """The result not shown yet, once; its numbers go to ``log``."""
    path = Path(folder) / "resultado.json"
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        title, text = str(found["title"]), str(found["text"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if log is not None:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as out:
            out.write(f"{time.strftime('%d/%m/%Y %H:%M')} {title}. {text} {json.dumps(found.get('numbers'))}\n")
    path.unlink(missing_ok=True)
    return title, text


def main(arguments: List[str]) -> int:  # pragma: no cover - Windows only
    import winsound

    import psutil

    from .windows_pc import get_pc_backend

    pid, folder, root = int(arguments[0]), Path(arguments[1]), Path(__file__).resolve().parents[3]

    def beep(times: int) -> None:
        for _ in range(times):
            winsound.Beep(880, 170)
            time.sleep(0.09)

    def open_jarvis() -> None:
        subprocess.Popen(["cmd", "/c", "start", "", str(root / "ABRIR_DXS_JARVIS.bat")], creationflags=subprocess.CREATE_NO_WINDOW, cwd=str(root))

    Marker(folder, lambda: psutil.pid_exists(pid), beep, open_jarvis, get_pc_backend().foreground_is_fullscreen).run()
    return 0


if __name__ == "__main__":  # pragma: no cover - Windows only
    raise SystemExit(main(sys.argv[1:]))
