"""DXS Jarvis launcher (no console window).

Run by ``ABRIR_DXS_JARVIS.bat`` with the project's own ``pythonw.exe``.
Without a console ``sys.stdout``/``sys.stderr`` are None, so output goes to
``logs\\dxs-jarvis.log`` in the project folder instead. The in-app Logs
window still shows everything.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

sys.path.insert(0, str(SRC))
os.environ["PYTHONPATH"] = str(SRC) + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else "")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
os.chdir(ROOT)

if sys.stdout is None or sys.stderr is None:
    log_dir = ROOT / "logs"
    log_dir.mkdir(exist_ok=True)
    log_file = open(log_dir / "dxs-jarvis.log", "w", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = log_file
    if sys.stderr is None:
        sys.stderr = log_file

from desktop_app import main  # noqa: E402

raise SystemExit(main())
