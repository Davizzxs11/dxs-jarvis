"""The island beyond talking: the screen, copied text, files, scenes, notices, themes and lyrics."""

from __future__ import annotations

import time

from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QPixmap, QRegion  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QWidget  # noqa: E402

from desktop_app import island_helper as helper_module  # noqa: E402
from desktop_app import notch as notch_module  # noqa: E402
from desktop_app.island_helper import IslandHelper, as_jpeg, screen_of  # noqa: E402
from desktop_app.notch import MusicInfo, NotchWindow, Tip  # noqa: E402
from jarvis.activity import JarvisState, get_jarvis_state  # noqa: E402
from jarvis.utils.lyrics import Line  # noqa: E402
from jarvis.utils.scenes import THEMES  # noqa: E402
from jarvis.utils.watchful import Notice  # noqa: E402
from jarvis.utils.windows_pc import FrontWindow, PcBackend  # noqa: E402
from jarvis.utils.work_orders import PRIVATE_MARK  # noqa: E402

pytestmark = pytest.mark.unit
PROSE = "Bom dia, conseguimos marcar a reunião de amanhã para depois das duas da tarde?"


class Pc(PcBackend):
    def __init__(self, title="Bloco de notas"):
        self.title, self.opened, self.power = title, [], []

    def front_window(self):
        return FrontWindow(self.title, 0, 0, 400, 300) if self.title else None

    def open_uri(self, uri):
        self.opened.append(uri)
        return True

    def power_off(self, seconds):
        self.power.append(seconds)
        return True

    def cancel_power_off(self):
        self.power.append("cancel")
        return True


@pytest.fixture
def island(qapp, monkeypatch):
    get_jarvis_state().set_state(JarvisState.IDLE)
    window = NotchWindow()
    monkeypatch.setattr(window, "activateWindow", lambda: None)
    yield window
    window.close()


@pytest.fixture
def make(island, monkeypatch):
    sent, built = [], []
    monkeypatch.setattr(helper_module, "look_at", lambda cfg, jpeg, question: sent.append((jpeg, question)) or "É um aviso de rede.")
    monkeypatch.setattr(helper_module, "help_with_text", lambda cfg, action, text: sent.append((action, text)) or "Resultado pronto.")
    monkeypatch.setattr(helper_module, "LOOK_AWAY_MS", 1)

    def build(pc=None, **kwargs):
        picture = QPixmap(400, 300)
        picture.fill(QColor("#336699"))
        kwargs.setdefault("grab", lambda front: picture)
        helper = IslandHelper(lambda: island, lambda: None, pc or Pc(), **kwargs)
        helper.sent = sent
        built.append(helper)
        return helper

    yield build
    for helper in built:
        helper.finish()


def wait(qapp, until, seconds=3.0):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.005)
    assert until()


# ── the screen ──────────────────────────────────────────────────────────
def test_the_picture_leaves_only_after_the_click(qapp, island, make):
    log = []
    helper = make(log=lambda heard, reply: log.append((heard, reply)))
    helper.look("que erro é esse?")
    wait(qapp, lambda: island._mode() == "order")
    assert helper.sent == [] and island.windowOpacity() == 1.0
    helper._sheet.confirm_button.click()
    wait(qapp, lambda: log)
    jpeg, question = helper.sent[0]
    assert jpeg[:2] == b"\xff\xd8" and question == "que erro é esse?"
    assert log == [("que erro é esse?", "É um aviso de rede.")]


@pytest.mark.parametrize("title", [f"Lista{PRIVATE_MARK} - Google Chrome", ""])
def test_the_company_system_is_never_even_captured(qapp, island, make, title):
    grabbed = []
    helper = make(Pc(title), grab=lambda front: grabbed.append(front))
    helper.look("o que é isso aqui?")
    wait(qapp, lambda: island._reply is not None)
    assert grabbed == [] and helper.sent == [] and island._mode() != "order" and island.windowOpacity() == 1.0


def test_the_island_comes_back_when_the_capture_fails(qapp, island, make):
    def broken(front):
        raise OSError

    helper = make(grab=broken)
    helper.look("que erro é esse?")
    wait(qapp, lambda: island._reply is not None)
    assert island.windowOpacity() == 1.0


def test_an_answer_that_arrives_after_closing_is_dropped(qapp, island, make):
    helper = make()
    helper.help("resumir", PROSE)
    helper.close()
    wait(qapp, lambda: not any(job.isRunning() for job in helper._jobs))
    for _ in range(5):
        qapp.processEvents()
    assert island._mode() != "order"


def test_an_open_work_order_is_not_interrupted(island, make):
    helper = make(busy=lambda: True)
    helper.look("que erro é esse?")
    helper.show_files([{"name": "a", "path": "a", "touched": 0}])
    assert island._mode() == "reply" and helper._sheet is None


def test_the_window_is_found_on_the_right_screen():
    screens = [(0, 0, 1920, 1080), (1920, 0, 4480, 1440)]
    assert screen_of((100, 100, 900, 700), screens) == 0
    assert screen_of((2000, 0, 4000, 1400), screens) == 1
    assert screen_of((9000, 0, 9100, 100), screens) is None


def test_big_pictures_shrink_before_leaving(qapp):
    big = QPixmap(3840, 2160)
    big.fill(QColor("white"))
    image = QImage.fromData(as_jpeg(big))
    assert max(image.width(), image.height()) == helper_module.PICTURE_SIDE


# ── copied text ─────────────────────────────────────────────────────────
def click(island, name):
    island.snap()
    canvas = QImage(island.size(), QImage.Format.Format_ARGB32_Premultiplied)
    island.render(canvas, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)
    QTest.mouseClick(island, Qt.MouseButton.LeftButton, pos=island._hot[name].center().toPoint())


def test_help_with_a_copied_text(qapp, island, make):
    helper = make()
    helper.copied(PROSE)
    assert island._mode() == "tip" and helper.sent == []
    click(island, "tip:traduzir")
    wait(qapp, lambda: helper._sheet is not None and helper._sheet.confirm_button is not None)
    assert helper.sent == [("traduzir", PROSE)]
    helper._sheet.confirm_button.click()
    assert qapp.clipboard().text() == "Resultado pronto."
    helper.copied("Resultado pronto.")
    assert not island._tips


def test_nothing_is_offered_when_it_would_be_wrong(island, make):
    make(Pc(f"x{PRIVATE_MARK} - Google Chrome")).copied(PROSE)
    helper = make()
    helper.copied("abc")
    helper.set_scene("foco")
    helper.copied(PROSE)
    helper.set_scene("normal")
    helper.copy_help = False
    helper.copied(PROSE)
    helper.copy_help = True
    get_jarvis_state().set_state(JarvisState.DICTATION_PROCESSING)
    helper.copied(PROSE)
    assert not island._tips
    get_jarvis_state().set_state(JarvisState.IDLE)
    helper.copied(PROSE)
    assert island._tips


# ── files, scenes and notices ───────────────────────────────────────────
def test_a_file_opens_from_the_list(island, make):
    pc = Pc()
    helper = make(pc)
    helper.handle({"action": "files", "files": [{"name": "a.xlsx", "path": "C:/a.xlsx", "touched": 1}, {"name": "b.xlsx", "path": "C:/b.xlsx", "touched": 2}]})
    assert island._mode() == "order"
    helper._sheet.picked.emit(1)
    assert pc.opened == ["C:/b.xlsx"] and island._mode() != "order"


def test_the_pc_turns_off_only_after_a_click_and_can_be_stopped(island, make):
    pc = Pc()
    helper = make(pc)
    helper.handle({"action": "scene", "name": "dormir"})
    assert pc.power == []
    click(island, "tip:desligar")
    assert pc.power == [helper_module.OFF_SECONDS]
    click(island, "tip:cancelar")
    assert pc.power[-1] == "cancel"


def test_a_scene_dresses_the_island_and_the_normal_one_undresses_it(island, make):
    helper = make()
    island.set_theme("lava")
    helper.set_scene("jogo")
    assert island.theme == "neon" and helper.quiet
    helper.set_scene("normal")
    assert island.theme == "lava" and not helper.quiet


def test_notices_open_documents_but_never_programs(island, make, tmp_path):
    pc = Pc()
    helper = make(pc)
    helper.say_notices([Notice("download", "Download pronto", "a.pdf", str(tmp_path / "a.pdf"))])
    click(island, "tip:abrir")
    assert pc.opened == [str(tmp_path / "a.pdf")]
    helper.say_notices([Notice("download", "Download pronto", "a.exe", str(tmp_path / "a.exe"))])
    assert [key for key, _ in island._tips[0].buttons] == ["pasta"]
    helper.quiet, island._tips = True, []
    helper.say_notices([Notice("rain", "Chuva", "80%")])
    assert not island._tips


def test_choices_follow_the_config(island, make):
    helper = make()
    cfg = SimpleNamespace(dxs_copy_help=False, dxs_notices=False, dxs_leave_time="16:00", dxs_lyrics=True, dxs_island_theme="gelo",
                          dxs_pet=True, dxs_beat=False, dxs_video=True, dxs_video_fullscreen=False, dxs_video_pauses_music=True, dxs_duck=False,
                          dxs_score=False, dxs_team="", dxs_fps=False, dxs_se_token="", dxs_pet_wear="auto", dxs_volume=False, dxs_sounds=False, dxs_bar=False, dxs_dock=False, dxs_dock_pins=[], dxs_hide_taskbar=False, dxs_panel_shortcut="", dxs_shows=False)
    helper.configure(cfg)
    assert island.theme == "gelo" and island.lyrics_on and island.pet_on and helper.watch.leave_time == "16:00"


# ── the island itself ───────────────────────────────────────────────────
def test_a_tip_goes_away_alone_and_waits_under_the_mouse(island):
    island.show_tip(Tip("rain", "Chuva", "80%", left=0.2))
    island._near = True
    for _ in range(10):
        island.advance(0.05)
    assert island._tips
    island._near, island._mouse = False, None
    for _ in range(10):
        island.advance(0.05)
    assert not island._tips


def test_an_answer_comes_before_a_tip(island):
    island.show_tip(Tip("rain", "Chuva", "80%"))
    island.show_reply("oi", "Oi.")
    assert island._mode() == "reply"


def paint(island):
    canvas = QImage(island.size(), QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(0)
    island.render(canvas, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)
    return canvas


def test_every_theme_paints_in_every_shape(island):
    seen = []
    for theme in THEMES:
        island.set_theme(theme)
        for opened in (False, True):
            island._hovered = opened
            island.snap()
            picture = paint(island)
            if not opened and theme != "auto":
                seen.append(bytes(picture.constBits().asarray(picture.sizeInBytes())))
    assert len(set(seen)) == len(seen)


def test_lyrics_stretch_the_drop_and_rest_with_it(island):
    now = time.monotonic()
    island._api_music = MusicInfo("Nome", "Alguém", 11000, 200000, True, None, now)
    island._announce_until = 0
    island._book._songs[("Nome", "Alguém")] = [Line(10000, "uma linha qualquer inventada pra testar"), Line(60000, "")]
    island.snap()
    resting = island._drop_w.target
    island.lyrics_on = True
    island.snap()
    assert island._drop_w.target > resting + 60 and island._drop_w.target <= 94 + notch_module.LYRIC_W
    paint(island)
    island._api_music.progress_ms = 70000
    island.snap()
    assert island._drop_w.target == resting


def test_a_long_line_wraps_in_two(qapp):
    rows = NotchWindow._lyric_rows("palavra inventada " * 12)
    assert len(rows) == 2 and all(width <= notch_module.LYRIC_W for _, _, width in rows)
