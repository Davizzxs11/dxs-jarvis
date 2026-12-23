"""The sounds of DXS Jarvis, made here from plain waves.

Each one is short and quiet, written once to a temporary WAV file and played
by Windows without waiting. Off Windows nothing is heard.
"""

from __future__ import annotations

import sys
import tempfile
import threading
import wave
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from jarvis.activity import JarvisState, get_jarvis_state
from jarvis.debug import debug_log

RATE = 44100
LOUDNESS = 0.22
VERSION = 1                      # of the files kept in the temporary folder

# note: (starts at, lasts, frequency, strength)
Note = Tuple[float, float, float, float]
C5, D5, E5, G5, A5, B5, C6, D6, E6, G6 = 523.25, 587.33, 659.25, 783.99, 880.0, 987.77, 1046.5, 1174.66, 1318.5, 1567.98
SOUNDS: Dict[str, List[Note]] = {
    "abre": [(0.0, 0.25, G5, 0.6), (0.06, 0.4, D6, 0.7)],
    "fecha": [(0.0, 0.22, D6, 0.5), (0.06, 0.35, G5, 0.5)],
    "aviso": [(0.0, 0.5, E6, 0.7), (0.11, 0.7, B5, 0.6)],
    "lembrete": [(0.0, 0.6, G5, 0.9), (0.16, 0.6, C6, 0.9), (0.32, 1.1, E6, 0.9)],
    "gol": [(0.0, 0.18, C5, 0.9), (0.14, 0.18, E5, 0.9), (0.28, 0.18, G5, 0.9), (0.42, 1.4, C6, 1.0), (0.42, 1.4, E6, 0.7), (0.42, 1.4, G5, 0.7)],
    "conquista": [(0.0, 0.5, G5, 0.7), (0.09, 0.5, B5, 0.7), (0.18, 0.6, D6, 0.8), (0.3, 1.5, G6, 0.8), (0.3, 1.5, D6, 0.5)],
    "evoluiu": [(i * 0.075, 0.5, f, 0.65) for i, f in enumerate((C5, D5, E5, G5, A5, C6, D6, E6))] + [(0.62, 1.3, G6, 0.8), (0.62, 1.3, C6, 0.6)],
    "conta": [(0.0, 0.35, A5, 0.9)],
    "no_ar": [(0.0, 1.3, A5 * 2, 0.8), (0.0, 1.3, E6, 0.6), (0.0, 1.3, A5, 0.6)],
    "jogo": [(0.0, 0.3, 110.0, 1.0), (0.12, 0.3, 164.81, 0.9), (0.24, 1.0, 220.0, 1.0), (0.24, 1.0, E5, 0.5), (0.36, 0.9, A5, 0.4)],
    "foco": [(0.0, 1.8, 261.63, 0.7), (0.1, 1.8, 392.0, 0.6), (0.2, 1.8, E5, 0.4)],
    "dormir": [(0.0, 0.9, E6, 0.45), (0.35, 0.9, C6, 0.45), (0.7, 1.0, G5, 0.45), (1.05, 1.9, C5, 0.5)],
    "normal": [(0.0, 0.4, C5, 0.5), (0.1, 0.8, G5, 0.5)],
}


def samples(name: str) -> np.ndarray:
    """The sound as mono 16-bit samples: soft bells with a little room around them."""
    notes = SOUNDS[name]
    sound = np.zeros(int(RATE * (max(start + lasts for start, lasts, _, _ in notes) + 0.25)))
    for start, lasts, pitch, strength in notes:
        t = np.arange(int(RATE * lasts)) / RATE
        shape = np.minimum(1.0, t / 0.006) * np.exp(-t * 4.6 / lasts) * np.minimum(1.0, (lasts - t) / 0.02)
        tone = np.sin(2 * np.pi * pitch * t) + 0.28 * np.sin(4 * np.pi * pitch * t) * np.exp(-t * 9) + 0.1 * np.sin(2 * np.pi * pitch * 3.01 * t) * np.exp(-t * 16)
        at = int(RATE * start)
        sound[at:at + len(t)] += tone * shape * strength
    for delay, amount in ((0.083, 0.2), (0.149, 0.1)):
        step = int(RATE * delay)
        sound[step:] += sound[:-step] * amount
    sound[-400:] *= np.linspace(1, 0, 400)
    return (sound / max(1e-9, np.abs(sound).max()) * LOUDNESS * 32767).astype(np.int16)


def _windows_play(path: Path) -> None:  # pragma: no cover - Windows only
    import winsound

    winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)


class Sounds:
    """``enabled`` follows the config and ``quiet`` a scene of silence."""

    def __init__(self, play: Optional[Callable[[Path], None]] = None, folder: Optional[Path] = None):
        self.enabled = self.quiet = False
        self._play = play or (_windows_play if sys.platform == "win32" else None)
        self._folder = folder or Path(tempfile.gettempdir()) / f"dxs-sons-{VERSION}"
        self._lock = threading.Lock()

    def play(self, name: str, even_quiet: bool = False) -> None:
        """Never over Jarvis's own voice, nor into the microphone while he listens."""
        if self._play is None or not self.enabled or (self.quiet and not even_quiet):
            return
        if get_jarvis_state().state in (JarvisState.SPEAKING, JarvisState.LISTENING, JarvisState.DICTATING):
            return
        threading.Thread(target=self._start, args=(name,), name="dxs-som", daemon=True).start()

    def _start(self, name: str) -> None:
        try:
            with self._lock:
                self._play(self._file(name))
        except Exception as exc:
            debug_log(f"sound not played ({type(exc).__name__})", "desktop")

    def _file(self, name: str) -> Path:
        path = self._folder / f"{name}.wav"
        if not path.exists():
            self._folder.mkdir(parents=True, exist_ok=True)
            making = path.with_suffix(".tmp")
            with wave.open(str(making), "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(RATE)
                out.writeframes(samples(name).tobytes())
            making.replace(path)
        return path


sounds = Sounds()
