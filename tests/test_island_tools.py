"""The small tools of the island: every one that closes, moves or sends something waits for a click."""

from __future__ import annotations

import os
import time
from collections import Counter
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402

from desktop_app import island_pet, island_tools  # noqa: E402
from desktop_app.dxs_opening import FALL, DxsOpening, first_of_the_day  # noqa: E402
from desktop_app.island_helper import IslandHelper  # noqa: E402
from desktop_app.island_shows import LookBack, TrophyShelf, period_of, slides_for  # noqa: E402
from desktop_app.notch import MusicInfo, NotchWindow  # noqa: E402
from desktop_app.screen_picker import ScreenPicker  # noqa: E402
from jarvis.activity import JarvisState, get_jarvis_state  # noqa: E402
from jarvis.utils.dxs_stores import NoteStore, TaskStore  # noqa: E402
from jarvis.utils.life_log import TROPHIES, LifeLog  # noqa: E402
from jarvis.utils.ocr import read_text  # noqa: E402
from jarvis.utils.pc_doctor import Weight, heaviest, look_for_mess  # noqa: E402
from jarvis.utils.windows_pc import PcBackend, set_pc_backend  # noqa: E402

pytestmark = pytest.mark.unit


class Pc(PcBackend):
    def __init__(self):
        self.closed, self.binned, self.program = [], [], ""

    def close_app(self, name):
        self.closed.append(name)
        return 1

    def recycle(self, paths):
        self.binned += paths
        return len(paths)

    def foreground_program(self):
        return self.program


@pytest.fixture
def island(qapp, monkeypatch):
    get_jarvis_state().set_state(JarvisState.IDLE)
    window = NotchWindow()
    monkeypatch.setattr(window, "activateWindow", lambda: None)
    yield window
    window.stop_listening_to_music()
    window.close()


@pytest.fixture
def helper(island, tmp_path):
    made = IslandHelper(lambda: island, lambda: None, Pc())
    made.tools._base = tmp_path
    yield made
    made.finish()


def wait(qapp, until, seconds=4.0):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.005)
    assert until()


# ── what weighs, what is left over ──────────────────────────────────────
def test_a_program_closes_only_after_the_second_click(qapp, helper, monkeypatch):
    found = [Weight("chrome", "Chrome", 40, 3 * 10 ** 9, True), Weight("dwm", "Dwm", 5, 10 ** 8, False)]
    monkeypatch.setattr(island_tools, "heaviest", lambda: found)
    helper.handle({"action": "slow"})
    wait(qapp, lambda: helper._sheet.header.title == "É o Chrome")
    helper._sheet.picked.emit(1)
    assert helper._sheet.confirm_button is None
    helper._sheet.second_button.click()
    wait(qapp, lambda: helper._sheet.header.title == "É o Chrome")
    helper._sheet.picked.emit(0)
    assert helper.pc.closed == []
    helper._sheet.confirm_button.click()
    assert helper.pc.closed == ["chrome"]


def test_processes_of_a_program_are_added_up():
    def process(name, cpu, memory):
        return SimpleNamespace(info={"name": name}, cpu_percent=lambda _i: cpu, memory_info=lambda: SimpleNamespace(rss=memory))

    ps = SimpleNamespace(process_iter=lambda _f: [process("chrome.exe", 80, 100), process("chrome.exe", 80, 100), process("svchost.exe", 10, 50),
                                                  process("System Idle Process", 700, 0)],
                         cpu_count=lambda: 8, virtual_memory=lambda: SimpleNamespace(total=1000))
    top, other = heaviest(ps=ps, sleep=lambda _s: None)
    assert (top.name, top.cpu, top.memory, top.closable) == ("Chrome", 20, 200, True)
    assert not other.closable


def make_files(base):
    def add(name, content, days=0):
        path = base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        stamp = time.time() - days * 86400
        os.utime(path, (stamp, stamp))
        return str(path)

    big, other = b"a" * 100_000, b"b" * 100_000
    return SimpleNamespace(kept=add("Documents/contrato.pdf", big, 1), copy=add("Downloads/contrato.pdf", big, 9), first=add("Downloads/jogo.zip", other, 300),
                           again=add("Downloads/jogo (1).zip", other, 2), same_size=add("Downloads/foto.png", b"c" * 100_000),
                           outside=add("Desktop/x.bin", b"d" * 90_000), twin=add("Documents/x.bin", b"d" * 90_000))


def test_only_copies_in_downloads_go_and_one_always_stays(tmp_path):
    files = make_files(tmp_path)
    mess = look_for_mess([tmp_path / "Documents", tmp_path / "Downloads", tmp_path / "Desktop"], tmp_path / "Downloads")
    assert set(mess.copies) == {files.copy, files.again}
    assert mess.copies_size == 200_000 and mess.forgotten == 100_000 and mess.biggest[0][1] == 100_000


def test_nothing_goes_to_the_bin_before_the_click(qapp, helper, tmp_path, monkeypatch):
    files = make_files(tmp_path)
    folders = [tmp_path / "Documents", tmp_path / "Downloads"]
    monkeypatch.setattr(island_tools, "user_folders", lambda: folders)
    monkeypatch.setattr(island_tools.Path, "home", lambda: tmp_path)
    helper.handle({"action": "broom"})
    wait(qapp, lambda: helper._sheet.confirm_button is not None)
    assert helper.pc.binned == []
    helper._sheet.confirm_button.click()
    wait(qapp, lambda: helper.pc.binned)
    assert set(helper.pc.binned) == {files.copy, files.again}


# ── colour and text of the screen ───────────────────────────────────────
@pytest.fixture
def photo(qapp):
    picture = QPixmap(300, 200)
    picture.fill(QColor("#336699"))
    painter = QPainter(picture)
    painter.fillRect(100, 50, 100, 80, QColor("#ff7a3d"))
    painter.end()
    return picture


def test_a_click_gives_the_colour_under_the_mouse(photo):
    picked = []
    picker = ScreenPicker("colour", photo)
    picker.colour_picked.connect(picked.append)
    QTest.mouseClick(picker, Qt.MouseButton.LeftButton, pos=QPoint(150, 90))
    assert picked == ["#FF7A3D"]


def test_an_area_is_cut_and_a_slip_is_ignored(photo):
    pieces, left = [], []
    picker = ScreenPicker("area", photo)
    picker.area_picked.connect(pieces.append)
    picker.cancelled.connect(lambda: left.append(1))
    QTest.mouseClick(picker, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
    assert not pieces
    QTest.mousePress(picker, Qt.MouseButton.LeftButton, pos=QPoint(180, 120))
    QTest.mouseMove(picker, QPoint(110, 60))
    QTest.mouseRelease(picker, Qt.MouseButton.LeftButton, pos=QPoint(110, 60))
    assert (pieces[0].width(), pieces[0].height()) == (70, 60)
    assert pieces[0].toImage().pixelColor(5, 5) == QColor("#ff7a3d") and not left


def test_escape_leaves_the_screen_alone(photo):
    left = []
    picker = ScreenPicker("area", photo)
    picker.cancelled.connect(lambda: left.append(1))
    QTest.keyClick(picker, Qt.Key.Key_Escape)
    assert left == [1]


def test_the_read_text_is_shown_and_the_picture_erased(qapp, helper, photo, monkeypatch):
    paths = []
    monkeypatch.setattr(island_tools, "read_text", lambda path: paths.append((path, os.path.isfile(path))) or "linha um\nlinha dois")
    helper.tools.read(photo)
    wait(qapp, lambda: helper._sheet.confirm_button is not None)
    assert paths[0][1] and not os.path.exists(paths[0][0])
    helper._sheet.confirm_button.click()
    assert qapp.clipboard().text() == "linha um\nlinha dois"


def test_the_windows_reader_answers_text_nothing_or_failure():
    run = lambda code, out: lambda *a, **k: SimpleNamespace(returncode=code, stdout=out)  # noqa: E731
    assert read_text("x", run(0, "ação \r\nfim\r\n".encode())) == "ação\nfim"
    assert read_text("x", run(0, b"")) == "" and read_text("x", run(1, b"")) is None


# ── Wi-Fi, notes, ideas ─────────────────────────────────────────────────
def test_a_tool_that_breaks_says_so_and_the_island_goes_on(qapp, helper, island, monkeypatch):
    def broken():
        raise OSError

    monkeypatch.setattr(helper.tools, "slow", broken)
    helper.handle({"action": "slow"})
    assert "Tenta de novo" in island._reply["text"]
    monkeypatch.setattr(island_tools, "wifi_password", broken)
    helper.handle({"action": "wifi"})
    wait(qapp, lambda: helper._sheet.header.title == "Sem Wi-Fi agora")


def test_the_wifi_password_is_only_on_the_sheet(qapp, helper, island, monkeypatch):
    log = []
    helper.log = lambda *said: log.append(said)
    monkeypatch.setattr(island_tools, "wifi_password", lambda: ("Casa", "segredo123"))
    helper.handle({"action": "wifi"})
    wait(qapp, lambda: helper._sheet.header.title == "Casa")
    helper._sheet.confirm_button.click()
    assert qapp.clipboard().text() == "segredo123" and log == [] and "segredo" not in str(island._reply)


def test_a_note_is_read_copied_and_erased(helper, qapp, tmp_path):
    store = NoteStore(tmp_path / "anotacoes.json")
    first, second = store.add("uma"), store.add("duas palavras")
    helper.handle({"action": "notes", "ids": [first.id, second.id]})
    helper._sheet.picked.emit(0)
    helper._sheet.confirm_button.click()
    assert qapp.clipboard().text() == "duas palavras"
    helper.handle({"action": "notes", "ids": [first.id, second.id]})
    helper._sheet.picked.emit(1)
    helper._sheet.second_button.click()
    assert [n.text for n in store.all()] == ["duas palavras"]


def test_ideas_can_be_kept(qapp, helper, tmp_path, monkeypatch):
    monkeypatch.setattr(island_tools, "create_for_video", lambda cfg, what, about: f"{what}: {about}")
    helper.handle({"action": "create", "what": "ideas", "about": "ETS2"})
    wait(qapp, lambda: helper._sheet.second_button is not None)
    helper._sheet.second_button.click()
    assert [(n.text, n.kind) for n in NoteStore(tmp_path / "anotacoes.json").all()] == [("ideas: ETS2", "ideia")]


# ── trophies, playtime and the look back ────────────────────────────────
def test_a_new_trophy_is_told_once_and_old_ones_are_not_news(helper, island, tmp_path):
    log = LifeLog(tmp_path / "vida.json")
    log.add("musicas")
    helper.tools.announce_trophies()
    assert not island._tips
    log.add("rotinas")
    os.utime(tmp_path / "vida.json", (1, 1))
    helper.tools.announce_trophies()
    helper.tools.announce_trophies()
    assert [tip.title for tip in island._tips] == ["Conquista: Professor"] and island._joy > 0


def test_the_game_in_front_counts_minutes(helper, tmp_path):
    helper.tools.count_play()
    helper.pc.program = r"D:\SteamLibrary\steamapps\common\Euro Truck Simulator 2\bin\eurotrucks2.exe"
    helper.tools.count_play()
    helper.tools.count_play()
    data = LifeLog(tmp_path / "vida.json").between(date.today(), date.today())
    assert data["jogo_por"] == {"Euro Truck Simulator 2": 2}


def test_finished_tasks_count(tmp_path):
    store = TaskStore(tmp_path / "tarefas.json")
    task = store.add("algo")
    store.set_done(task.id)
    assert LifeLog(tmp_path / "vida.json").between(date.today(), date.today())["tarefas"] == 1


def test_the_look_back_tells_only_what_happened():
    assert len(slides_for({"days": 1}, "Seu março")) == 1
    data = {"days": 3, "musicas": 4, "musicas_por": Counter({"A": 3, "B": 1}), "jogo": 90, "jogo_por": Counter({"X": 90}), "pedidos": 9}
    assert [slide.small for slide in slides_for(data, "Seu março")] == ["Retrospectiva", "Você pediu", "Quem mais tocou", "Você jogou", "Você me pediu"]
    assert period_of("mes passado", date(2026, 1, 9))[:2] == (date(2025, 12, 1), date(2025, 12, 31))
    assert period_of("", date(2026, 3, 9))[0] == date(2026, 3, 1)


def test_the_shows_paint_and_move_on(qapp, helper, tmp_path):
    LifeLog(tmp_path / "vida.json").add("musicas", name="Alguém")
    helper.handle({"action": "recap", "when": "mes"})
    show = helper._sheet.findChild(LookBack)
    show.grab()
    QTest.mouseClick(show, Qt.MouseButton.LeftButton, pos=QPoint(show.width() - 20, 60))
    assert show.index == 1
    helper._sheet.second_button.click()
    assert show.index == 0
    helper.handle({"action": "trophies"})
    shelf = helper._sheet.findChild(TrophyShelf)
    assert len(shelf.trophies) == len(TROPHIES) and not shelf.grab().isNull()


# ── opening, Pingo and the beat ─────────────────────────────────────────
def test_the_opening_plays_once_a_day_and_a_click_skips_it(qapp, tmp_path):
    marker = tmp_path / "abertura.txt"
    today = date(2026, 3, 9)
    assert first_of_the_day(marker, today) and not first_of_the_day(marker, today)
    assert first_of_the_day(marker, today + timedelta(days=1))
    opening, ended = DxsOpening(size=(320, 180)), []
    opening.finished.connect(lambda: ended.append(1))
    canvas = QImage(320, 180, QImage.Format.Format_ARGB32_Premultiplied)
    for step in range(12):
        painter = QPainter(canvas)
        opening.paint_at(painter, FALL * step / 11)
        painter.end()
    opening.play()
    QTest.mouseClick(opening, Qt.MouseButton.LeftButton)
    assert ended == [1]


@pytest.mark.parametrize("hour,kwargs,expected", [
    (15, {}, "calm"), (15, {"music": True}, "dance"), (23, {}, "sleep"), (3, {"near": True}, "calm"), (15, {"quiet": True}, "sleep"),
    (23, {"music": True}, "dance"), (23, {"joy": 1.0}, "joy"), (15, {"listening": True, "music": True}, "listen"), (15, {"thinking": True}, "think"),
])
def test_pingo_knows_what_is_going_on(hour, kwargs, expected):
    now = dict(music=False, listening=False, thinking=False, joy=0.0, quiet=False, near=False)
    assert island_pet.mood(datetime(2026, 3, 9, hour), **{**now, **kwargs}) == expected


def test_pingo_takes_room_only_when_he_is_home(island):
    alone = island._bar_width()
    island.pet_on = True
    assert island._bar_width() > alone
    for how in ("calm", "dance", "joy", "sleep", "listen", "think"):
        canvas = QImage(60, 60, QImage.Format.Format_ARGB32_Premultiplied)
        canvas.fill(0)
        painter = QPainter(canvas)
        island_pet.paint(painter, QPoint(30, 50).toPointF(), 1.5, 1.0, [QColor("#8b5cf6")], how, "natal", 0.5)
        painter.end()
        assert canvas.pixelColor(30, 35).alpha() > 200


def test_the_island_follows_loud_music_and_stops_with_it(qapp, island):
    class Loud(PcBackend):
        def sound_meter(self, app):
            start = time.monotonic()
            return lambda: 0.9 if int((time.monotonic() - start) * 4) % 2 else 0.1

    set_pc_backend(Loud())
    try:
        island.show()
        island._api_music = MusicInfo("a", "b", 0, 200000, True, None, time.monotonic())
        island.beat_on = True
        felt = []

        def loud_enough():
            island.advance(0.016)
            felt.append(island._beat)
            return max(felt) > 0.5

        wait(qapp, loud_enough)
        island._api_music = None
        island.advance(0.016)
        wait(qapp, lambda: not island._beat_worker.isRunning())
        assert island._beat == 0.0
    finally:
        set_pc_backend(None)
