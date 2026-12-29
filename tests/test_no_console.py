"""Opening, updating and installing without a console window."""

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from desktop_app.dxs_shortcut import open_without_console

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[1]


class Shell:
    def __init__(self, base, targets):
        self.base, self.links = base, {}
        for place, target in targets.items():
            (base / place).mkdir()
            (base / place / "DXS Jarvis.lnk").write_bytes(b"L\0" + target.encode("utf-16-le"))
            self.links[place] = SimpleNamespace(TargetPath=target, Arguments="", saved=0)
            self.links[place].Save = lambda place=place: self.save(place)

    def save(self, place):
        self.links[place].saved = 1
        (self.base / place / "DXS Jarvis.lnk").write_bytes(self.links[place].TargetPath.encode("utf-16-le"))

    def SpecialFolders(self, place):
        return str(self.base / place)

    def CreateShortcut(self, path):
        return self.links[Path(path).parent.name]


@pytest.fixture
def root(tmp_path):
    (tmp_path / ".venv" / "Scripts").mkdir(parents=True)
    (tmp_path / ".venv" / "Scripts" / "pythonw.exe").write_text("", encoding="utf-8")
    return tmp_path


def test_only_the_shortcuts_that_open_a_console_are_corrected(root):
    shell = Shell(root, {"Desktop": r"C:\J\ABRIR_DXS_JARVIS.bat", "Startup": r"C:\other\thing.exe"})
    assert open_without_console(root, lambda: shell) == 1
    desktop, startup = shell.links["Desktop"], shell.links["Startup"]
    assert desktop.TargetPath.endswith("pythonw.exe") and "dxs_launch.pyw" in desktop.Arguments and desktop.saved
    assert startup.TargetPath == r"C:\other\thing.exe" and not startup.saved
    assert open_without_console(root, lambda: shell) == 0


def test_a_windows_that_refuses_does_not_stop_jarvis(root):
    def refuse():
        raise OSError("no")

    assert open_without_console(root, refuse) == 0


def launch(root, *arguments):
    """Run the launcher in a folder of its own, as Windows would, writing down what it opens."""
    (root / "scripts").mkdir(exist_ok=True)
    (root / "src" / "desktop_app").mkdir(parents=True, exist_ok=True)
    (root / "src" / "desktop_app" / "__init__.py").write_text("import sys\ndef main():\n    print('JARVIS', sys.argv[1:])\n    return 0\n", encoding="utf-8")
    script = root / "scripts" / "dxs_launch.pyw"
    script.write_text((ROOT / "scripts" / "dxs_launch.pyw").read_text(encoding="utf-8"), encoding="utf-8")
    prelude = ("import sys, os, subprocess, runpy\nsys.platform = 'win32'\n"
               "subprocess.Popen = lambda command, **k: print('ABRIU', os.path.basename(command[0]), command[1:3])\n"
               f"sys.argv = [{str(script)!r}, *{list(arguments)!r}]\nrunpy.run_path(sys.argv[0], run_name='__main__')\n")
    return subprocess.run([sys.executable, "-c", prelude], capture_output=True, text=True, timeout=60).stdout


def test_the_launcher_has_new_packages_installed_before_opening(root):
    (root / "requirements-dxs.lock.txt").write_text("a==2\n", encoding="utf-8")
    stamp = root / ".venv" / "dxs-instalado.txt"
    stamp.write_text("a==1\n", encoding="utf-8")
    assert launch(root).strip() == "ABRIU DXS Jarvis.exe ['--atualizar', '--espera']"
    assert launch(root, "--sem-conferir").strip() == "JARVIS []"
    stamp.write_text("a==2\n", encoding="utf-8")
    assert launch(root).strip() == "JARVIS []"


def test_the_batch_file_never_leaves_its_window_open():
    lines = (ROOT / "ABRIR_DXS_JARVIS.bat").read_text(encoding="ascii").lower().splitlines()
    commands = [line for line in lines if not line.startswith("rem")]
    assert not any("exit /b" in line for line in commands)
    assert commands[-1].strip() == "exit 1"


def test_the_installer_is_shipped():
    installer = ROOT / "DXS Jarvis.exe"
    assert installer.read_bytes()[:2] == b"MZ"
    source = (ROOT / "installer" / "dxs" / "instalador.manifest").read_text(encoding="utf-8")
    assert "asInvoker" in source  # no administrator password
