"""DXS updater: version checks and safe archive application."""

from __future__ import annotations

import zipfile

import pytest

pytestmark = pytest.mark.unit


def test_version_file_parsing():
    from desktop_app.dxs_updater import parse_version_file

    info = parse_version_file("\n1.2.0\nNovidade A\nNovidade B\n")
    assert info.version == "1.2.0"
    assert info.notes == "Novidade A\nNovidade B"
    assert parse_version_file("") is None
    assert parse_version_file("versao nova") is None


@pytest.mark.parametrize("remote,local,newer", [
    ("1.0.1", "1.0.0", True), ("1.10.0", "1.9.9", True), ("2", "1.9", True),
    ("1.0.0", "1.0.0", False), ("1.0", "1.0.0", False), ("0.9", "1.0", False),
    ("lixo", "1.0", False),
])
def test_is_newer(remote, local, newer):
    from desktop_app.dxs_updater import is_newer

    assert is_newer(remote, local) is newer


def test_check_for_update_compares_with_local(tmp_path):
    from desktop_app.dxs_updater import VersionInfo, check_for_update

    (tmp_path / "DXS_VERSION").write_text("1.0.0\n", encoding="utf-8")

    assert check_for_update(tmp_path, fetch=lambda: VersionInfo("1.1.0")).version == "1.1.0"
    assert check_for_update(tmp_path, fetch=lambda: VersionInfo("1.0.0")) is None
    assert check_for_update(tmp_path, fetch=lambda: None) is None


def test_archive_overwrites_code_but_keeps_installed_environment(tmp_path):
    from desktop_app.dxs_updater import apply_archive

    root = tmp_path / "DXS-Jarvis"
    (root / ".venv").mkdir(parents=True)
    (root / ".venv" / "keep.txt").write_text("python", encoding="utf-8")
    (root / "src").mkdir()
    (root / "src" / "a.py").write_text("old", encoding="utf-8")

    archive = tmp_path / "update.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("dxs-jarvis-main/src/a.py", "new")
        zf.writestr("dxs-jarvis-main/src/novo/b.py", "b")
        zf.writestr("dxs-jarvis-main/.venv/keep.txt", "hacked")
        zf.writestr("dxs-jarvis-main/../fora.txt", "x")
        zf.writestr("dxs-jarvis-main/DXS_VERSION", "1.1.0\n")

    written = apply_archive(archive, root)

    assert (root / "src" / "a.py").read_text(encoding="utf-8") == "new"
    assert (root / "src" / "novo" / "b.py").exists()
    assert (root / ".venv" / "keep.txt").read_text(encoding="utf-8") == "python"
    assert not (tmp_path / "fora.txt").exists()
    assert written == 3


def test_the_restart_goes_through_no_console(tmp_path, monkeypatch):
    import os
    from types import SimpleNamespace

    from desktop_app import dxs_updater

    opened = []
    monkeypatch.setattr(dxs_updater, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(dxs_updater.subprocess, "Popen", lambda command, **options: opened.append(command))
    assert not dxs_updater.restart_through_launcher(tmp_path)
    for name in (".venv/Scripts/pythonw.exe", "scripts/dxs_launch.pyw"):
        (tmp_path / name).parent.mkdir(parents=True)
        (tmp_path / name).write_text("", encoding="utf-8")
    assert dxs_updater.restart_through_launcher(tmp_path)
    [command] = opened
    assert command[0].endswith("pythonw.exe") and command[1].endswith("dxs_launch.pyw") and command[2:] == ["--espera", str(os.getpid())]


def test_shipped_version_file_is_valid():
    from desktop_app.dxs_updater import INSTALL_ROOT, local_version

    assert local_version(INSTALL_ROOT) is not None
