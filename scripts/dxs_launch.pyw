"""DXS Jarvis launcher (no console window).

Run by the shortcut with the project's own ``pythonw.exe``. When an update
changed the list of packages it hands over to ``DXS Jarvis.exe``, which
installs them in its own window and opens this again; ``--sem-conferir`` opens
with the packages that are there. ``--espera <process>`` waits for that one to
end first, as an app that updated itself asks.

Without a console ``sys.stdout``/``sys.stderr`` are None, so output goes to
``logs\\dxs-jarvis.log`` in the project folder instead. The in-app Logs
window still shows everything.
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

sys.path.insert(0, str(SRC))
os.environ["PYTHONPATH"] = str(SRC) + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else "")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
os.chdir(ROOT)



def packages_ready() -> bool:
    try:
        return (ROOT / ".venv" / "dxs-instalado.txt").read_bytes() == (ROOT / "requirements-dxs.lock.txt").read_bytes()
    except OSError:
        return False


def install_packages() -> bool:
    """True when somebody else took over and will open Jarvis afterwards."""
    try:
        subprocess.Popen([str(ROOT / "DXS Jarvis.exe"), "--atualizar", "--espera", str(os.getpid())], cwd=str(ROOT), close_fds=True)
        return True
    except OSError:
        pass  # not there, or Windows did not let it run
    try:
        os.startfile(ROOT / "ABRIR_DXS_JARVIS.bat")
        return True
    except OSError:
        return False


def wait_for(pid: int) -> None:
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = wintypes.HANDLE
    process = kernel.OpenProcess(0x100000, False, pid)
    if process:
        kernel.WaitForSingleObject(wintypes.HANDLE(process), 180_000)
        kernel.CloseHandle(wintypes.HANDLE(process))


as_it_is = "--sem-conferir" in sys.argv
if "--espera" in sys.argv and sys.platform == "win32":
    wait_for(int(sys.argv[sys.argv.index("--espera") + 1]))
sys.argv = sys.argv[:1]
if sys.platform == "win32" and not as_it_is and not packages_ready() and install_packages():
    raise SystemExit(0)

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
