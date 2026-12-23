"""DXS panel: pages, conversation routing, stores behind the pages, island click."""

import math
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from desktop_app.dxs_panel import (
    PAGE_KEYS,
    countdown,
    day_label,
    default_user_name,
    greeting_for,
    radial_layout,
)


class TestHelpers:
    def test_greeting_follows_the_time_of_day(self):
        assert greeting_for(datetime(2026, 12, 19, 7, 0), "Davi") == "Bom dia, Davi!"
        assert greeting_for(datetime(2026, 12, 19, 14, 0), "Davi") == "Boa tarde, Davi!"
        assert greeting_for(datetime(2026, 12, 19, 22, 0), "") == "Boa noite!"

    def test_default_name_uses_the_windows_user(self, monkeypatch):
        monkeypatch.setenv("USERNAME", "davi.oliveira")
        assert default_user_name("") == "Davi"
        assert default_user_name("davizinho") == "Davizinho"

    def test_day_label_and_countdown(self):
        now = datetime(2026, 12, 19, 10, 0)
        assert day_label(now + timedelta(hours=2), now) == "hoje"
        assert day_label(now + timedelta(days=1), now) == "amanhã"
        assert countdown(now + timedelta(minutes=25), now) == "em 25 min"
        assert countdown(now + timedelta(hours=2, minutes=5), now) == "em 2h05"
        assert countdown(now - timedelta(minutes=1), now) == "agora"

    def test_radial_layout_places_every_node_by_depth(self):
        nodes = [{"id": i} for i in ("root", "a", "b", "a1", "a2")]
        edges = [{"source": "root", "target": "a"}, {"source": "root", "target": "b"},
                 {"source": "a", "target": "a1"}, {"source": "a", "target": "a2"}]
        layout = radial_layout(nodes, edges)
        assert set(layout) == {n["id"] for n in nodes}
        assert layout["root"][1] == 0 and layout["a"][1] == 1 and layout["a2"][1] == 2
        # a has two leaves, b one: a gets twice the angle
        assert 0 <= layout["a"][0] < layout["b"][0] <= 2 * math.pi


@pytest.fixture
def panel(qapp, tmp_path):
    from desktop_app.dxs_panel import DxsPanel, PanelHooks

    sent = []
    cfg = SimpleNamespace(db_path=str(tmp_path / "jarvis.db"), dxs_user_name="Davi",
                          dxs_clipboard_history=True, notch_hide_in_fullscreen=True,
                          llm_provider="ollama", llm_base_url="", llm_api_key="",
                          llm_chat_model="", fast_model="")
    hooks = PanelHooks(settings=lambda: cfg, submit=sent.append,
                       state=lambda: ("Pronto", "#22c55e"))
    widget = DxsPanel(hooks, data_dir=tmp_path, version="9.9.9")
    widget.sent = sent
    yield widget
    widget.shutdown()
    widget.hide()


class TestPanel:
    def test_every_page_opens(self, panel, qapp):
        panel.open_panel("home")
        for key in PAGE_KEYS:
            panel.show_page(key)
            qapp.processEvents()
            assert panel.stack.currentWidget() is panel.pages[key]
            assert panel.dock.current == key
        panel.wait_for_jobs()

    def test_typed_message_goes_to_jarvis_and_reply_comes_back(self, panel, tmp_path):
        from jarvis.utils.dxs_stores import ConversationLog

        panel.open_panel("chat")
        panel.pages["chat"].composer.input.setText("Oi Jarvis")
        panel.pages["chat"].composer.input.returnPressed.emit()
        assert panel.sent == ["Oi Jarvis"]
        assert panel.busy
        panel.submit("outra")  # still answering: not sent twice
        assert panel.sent == ["Oi Jarvis"]
        panel.receive_reply("Olá, Davi!")
        assert not panel.busy
        saved = [m["text"] for m in ConversationLog(tmp_path / "conversa_painel.json").recent()]
        assert saved == ["Oi Jarvis", "Olá, Davi!"]

    def test_voice_exchanges_show_in_the_conversation(self, panel):
        panel.log_exchange("que horas são", "São dez horas.")
        assert [m["role"] for m in panel.conversation] == ["user", "jarvis"]
        panel.clear_conversation()
        assert panel.conversation == []

    def test_tasks_page_adds_and_counts(self, panel):
        panel.open_panel("tasks")
        page = panel.pages["tasks"]
        page.input.setText("comprar pasta térmica")
        page._add()
        assert [t.text for t in panel.task_store.pending()] == ["comprar pasta térmica"]
        assert panel.dock.badges["tasks"] == 1

    def test_reminders_page_understands_plain_times(self, panel):
        panel.open_panel("reminders")
        page = panel.pages["reminders"]
        page.what.setText("tomar água")
        page.when.setText("10 min")
        page._add()
        pending = panel.reminder_store.pending()
        assert [r.text for r in pending] == ["tomar água"]
        assert pending[0].due_dt > datetime.now()
        page.what.setText("algo")
        page.when.setText("qualquer hora")
        page._add()
        assert not page.error.isHidden()
        assert len(panel.reminder_store.pending()) == 1

    def test_clipboard_row_copies_again(self, panel, qapp):
        panel.clip_store.add("texto antigo")
        panel.open_panel("clipboard")
        page = panel.pages["clipboard"]
        page._rebuild(force=True)
        rows = [page.list.itemAt(i).widget() for i in range(page.list.count())]
        row = next(w for w in rows if w is not None and hasattr(w, "clip"))
        page._copy(row)
        assert qapp.clipboard().text() == "texto antigo"

    def test_accent_change_reaches_the_widgets(self, panel):
        panel.set_accent("#22c55e")
        assert panel.dock.accent.name() == "#22c55e"
        assert panel.pages["home"].composer.accent.name() == "#22c55e"

    def test_toggle_closes_an_open_panel(self, panel):
        panel.open_panel()
        assert panel.isVisible()
        panel.toggle()
        assert panel._closing


def settle(panel, qapp, seconds=1.0):
    """Let the opening animation finish."""
    import time

    end = time.monotonic() + seconds
    while time.monotonic() < end and (panel._opened < 1.0 or panel.content.isHidden()):
        qapp.processEvents()
        time.sleep(0.005)


class TestLook:
    def test_it_grows_out_of_the_island_and_goes_back(self, panel, qapp):
        import time

        panel.open_panel("tasks")
        assert panel.content.isHidden() and panel._opened < 0.5
        settle(panel, qapp)
        assert panel._opened == pytest.approx(1.0) and not panel.content.isHidden()
        shown = []
        panel.visibility_changed.connect(shown.append)
        panel.close_panel()
        assert panel.content.isHidden()
        end = time.monotonic() + 1.0
        while panel.isVisible() and time.monotonic() < end:
            qapp.processEvents()
        assert not panel.isVisible() and shown == [False]

    def test_reopening_while_it_closes_brings_the_page_back(self, panel, qapp):
        panel.open_panel("home")
        settle(panel, qapp)
        panel.close_panel()
        panel.open_panel("home")
        settle(panel, qapp)
        assert panel.isVisible() and not panel._closing and not panel.content.isHidden()

    def test_the_dock_opens_the_page_under_the_mouse(self, panel, qapp):
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtTest import QTest

        panel.open_panel("home")
        settle(panel, qapp)
        dock = panel.dock
        for key in PAGE_KEYS:
            spot = QPoint(int(dock._tray().left() + dock._centre(key)), dock.height() // 2)
            QTest.mouseClick(dock, Qt.MouseButton.LeftButton, pos=spot)
            assert panel.current_key == key

    def test_header_tools_never_reach_the_window_buttons(self, panel, qapp):
        panel.open_panel("chat")
        panel.log_exchange("oi", "olá")
        settle(panel, qapp)
        panel.hooks.state = lambda: ("Processando o que você falou", "#22c55e")
        panel._refresh_status()
        qapp.processEvents()
        clear = panel.pages["chat"].clear_button
        right = clear.mapTo(panel.content, clear.rect().topRight()).x()
        assert right < panel.status.x() < panel.pin_button.x() < panel.close_button.x()

    @pytest.mark.parametrize("scene", ["clear", "rain", "storm", "snow", "fog", "cloudy", None])
    def test_every_page_paints_with_and_without_data(self, panel, qapp, scene):
        import time
        from PyQt6.QtGui import QColor, QPixmap
        from desktop_app.notch import MusicInfo

        cover = QPixmap(40, 40)
        cover.fill(QColor("#e11d48"))
        song = MusicInfo("Uma música com um nome bem comprido mesmo " * 3, "Artista", 1000, 200000, True,
                         fetched_at=time.monotonic())
        if scene is not None:
            panel.hooks.weather = lambda: {"temp": 20, "min": 10, "max": 30, "scene": scene, "is_day": scene != "snow",
                                           "city": "Ourinhos"}
            panel.hooks.music = lambda: (song, cover, QColor("#e11d48"))
            panel.task_store.add("uma tarefa " * 20)
            panel.reminder_store.add("um lembrete " * 20, datetime.now() + timedelta(minutes=3))
            panel.clip_store.add("semespaco" * 60)
            panel.log_exchange("pergunta " * 30, "resposta " * 90)
        panel.open_panel("home")
        settle(panel, qapp)
        for key in PAGE_KEYS:
            panel.show_page(key)
            qapp.processEvents()
            assert not panel.grab().isNull()
        panel.wait_for_jobs()

    def test_widgets_rest_when_there_is_nothing_to_move(self, panel, qapp):
        page = panel.pages["pc"]
        gauge = page.gauges["cpu"]
        gauge.resize(230, 232)
        gauge.set_value(40)
        assert gauge.live
        for _ in range(80):
            gauge.grab()
        assert not gauge.live and gauge._value == pytest.approx(40, abs=0.3)


class TestHomePage:
    def test_a_task_can_be_ticked_without_leaving(self, panel, qapp):
        import time
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest
        from desktop_app.dxs_panel import TaskRow

        panel.task_store.add("lavar o carro")
        panel.open_panel("home")
        settle(panel, qapp)
        row = panel.pages["home"].today.findChildren(TaskRow)[0]
        QTest.mouseClick(row, Qt.MouseButton.LeftButton)
        end = time.monotonic() + 1.5
        while panel.task_store.pending() and time.monotonic() < end:
            qapp.processEvents()
        assert panel.task_store.pending() == []
        assert panel.current_key == "home" and panel.dock.badges["tasks"] == 0

    def test_clicking_the_composer_types_and_the_card_opens_the_conversation(self, panel, qapp):
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtTest import QTest

        panel.open_panel("home")
        settle(panel, qapp)
        home = panel.pages["home"]
        QTest.mouseClick(home.composer, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
        assert panel.current_key == "home"
        QTest.mouseClick(home.jarvis, Qt.MouseButton.LeftButton, pos=QPoint(80, 60))
        assert panel.current_key == "chat"

    def test_shows_the_last_exchange(self, panel):
        panel.open_panel("home")
        panel.log_exchange("que horas são", "São dez horas.")
        card = panel.pages["home"].jarvis
        assert (card.heard, card.reply) == ("que horas são", "São dez horas.")

    def test_the_sky_opens_the_briefing(self, panel, qapp):
        started = []
        panel.hooks.briefing = lambda: started.append(True)
        panel.pages["home"].sky.clicked.emit()
        assert started == [True]


class TestOtherPages:
    def test_reminder_shortcuts_are_times_it_understands(self):
        from jarvis.utils.dxs_stores import parse_when_text
        from desktop_app.dxs_panel import RemindersPage

        now = datetime(2026, 12, 22, 11, 0)
        assert all(parse_when_text(now, text) > now for text in RemindersPage.WHEN)

    def test_copied_texts_are_told_apart(self):
        from desktop_app.dxs_panel import clip_kind

        assert clip_kind("https://github.com/Davizzxs11")[0] == "Link"
        assert clip_kind('Sub MarcaA()\n  Range("A1").Value = 1')[0] == "Código"
        assert clip_kind("Bom dia pessoal, segue o relatório")[0] == "Texto"


class TestIslandOpensPanel:
    def test_click_on_the_island_header_opens_the_panel(self, qapp):
        from PyQt6.QtCore import QPointF, Qt
        from PyQt6.QtGui import QMouseEvent
        from PyQt6.QtCore import QEvent
        from PyQt6.QtWidgets import QApplication
        from desktop_app.notch import NotchWindow

        island = NotchWindow()
        opened = []
        island.open_panel_fn = opened.append
        at = QPointF(island.width() / 2, 10)
        for kind, held in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton), (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
            QApplication.sendEvent(island, QMouseEvent(kind, at, at, Qt.MouseButton.LeftButton, held, Qt.KeyboardModifier.NoModifier))
        assert opened == [None]

    def test_island_stays_compact_while_the_panel_is_open(self, qapp):
        from desktop_app.notch import NotchWindow

        island = NotchWindow()
        island._hovered = True
        assert island._mode() == "panel"
        island.set_panel_open(True)
        island._hovered = True
        assert island._mode() == "bar"
        island.set_panel_open(False)
        island._hovered = True
        assert island._mode() == "panel"


class TestTaskTool:
    def test_voice_can_add_list_and_finish_tasks(self, tmp_path):
        from jarvis.tools.builtin.pc_control import TaskListTool
        from jarvis.utils.dxs_stores import TaskStore

        cfg = SimpleNamespace(db_path=str(tmp_path / "jarvis.db"))
        printed = []
        context = SimpleNamespace(cfg=cfg, user_print=printed.append)
        tool = TaskListTool()
        assert tool.run({"action": "add", "text": "lavar o carro"}, context).success
        listing = tool.run({"action": "list"}, context)
        assert "lavar o carro" in listing.reply_text
        assert tool.run({"action": "done", "text": "carro"}, context).success
        assert TaskStore(tmp_path / "tarefas.json").pending() == []
        assert not tool.run({"action": "remove", "text": "nada disso"}, context).success


class TestTrayMenu:
    def test_menu_has_header_panel_entry_and_tools(self, qapp, monkeypatch):
        from desktop_app.app import JarvisSystemTray
        from PyQt6.QtWidgets import QSystemTrayIcon

        tray = JarvisSystemTray.__new__(JarvisSystemTray)
        tray.tray_icon = QSystemTrayIcon()
        monkeypatch.setattr(tray, "_maybe_add_cuda_recovery_action", lambda: None)
        tray.create_menu()
        try:
            texts = [a.text() for a in tray.menu.actions()]
            assert "✨ Abrir painel DXS" in texts
            assert "🧰 Ferramentas" in texts
            assert "📝 Ver registros" in [a.text() for a in tray.tools_menu.actions()]
        finally:
            tray._voice_pause_timer.stop()
            tray.menu.deleteLater()
            tray.tray_icon.deleteLater()


class TestIslandBriefingPill:
    def test_meu_dia_pill_starts_the_briefing(self, qapp):
        from PyQt6.QtCore import QEvent, QPointF, Qt
        from PyQt6.QtGui import QMouseEvent
        from desktop_app.notch import NotchWindow

        island = NotchWindow()
        started = []
        island.briefing_fn = lambda: started.append(True)
        island._hovered = True
        island.snap()
        island.grab()  # paints the expanded island and lays out the pill
        centre = island._hot["briefing"].center()
        event = QMouseEvent(QEvent.Type.MouseButtonPress, centre, centre, Qt.MouseButton.LeftButton,
                            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        island.mousePressEvent(event)
        assert started == [True]


class TestVoiceAndMorningSettings:
    @pytest.fixture
    def saved(self, panel, monkeypatch):
        from desktop_app import dxs_panel

        written, voices = [], []
        monkeypatch.setattr(dxs_panel, "_write_config", lambda values: written.append(values) or True)
        panel.hooks.change_voice = lambda *args: voices.append(args) or True
        panel.open_panel("settings")
        return SimpleNamespace(page=panel.pages["settings"], written=written, voices=voices)

    def test_choosing_a_voice_saves_it_and_plays_a_sample(self, saved):
        saved.page.voice_buttons["pt_BR-cadu-medium"].click()
        assert saved.written[-1]["tts_piper_model_path"].endswith("pt_BR-cadu-medium.onnx")
        assert saved.voices[-1][0] == saved.written[-1]["tts_piper_model_path"]
        saved.page.voice_buttons["pt_BR-faber-medium"].click()
        assert saved.written[-1]["tts_piper_model_path"] is None

    def test_pace_keeps_the_chosen_voice(self, saved):
        saved.page.voice_buttons["pt_BR-jeff-medium"].click()
        saved.page.pace_buttons[1.02].click()
        assert saved.written[-1]["tts_piper_length_scale"] == 1.02
        assert "jeff" in saved.written[-1]["tts_piper_model_path"]
        assert [b.isChecked() for b in saved.page.pace_buttons.values()] == [True, False, False]

    def test_city_is_saved_once(self, saved):
        saved.page.city.setText(" Ourinhos, São Paulo ")
        saved.page.city.editingFinished.emit()
        assert saved.written[-1] == {"dxs_city": "Ourinhos, São Paulo"}


def test_interface_has_no_dots_or_long_dashes():
    """Separators the DXS edition does not use, in every text the panel can show."""
    import ast
    from pathlib import Path

    import desktop_app

    folder = Path(desktop_app.__file__).parent
    for name in ("app", "briefing_overlay", "chat_window", "dxs_key_dialog", "dxs_panel", "dxs_ui", "island_art", "notch",
                 "spotify_connect", "update_dialog"):
        tree = ast.parse((folder / f"{name}.py").read_text(encoding="utf-8"))
        docs = {id(node.body[0].value) for node in ast.walk(tree)
                if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                and node.body and isinstance(node.body[0], ast.Expr)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                assert not set(node.value) & set("\u2014\u2013\u00b7"), f"{name}.py:{node.lineno}"
    page = folder / "desktop_assets" / "briefing"
    assert not set((page / "briefing.js").read_text(encoding="utf-8")) & set("\u2014\u2013\u00b7")
