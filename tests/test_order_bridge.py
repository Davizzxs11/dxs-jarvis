"""The bridge to the work order system, its sheet in the island, and what stays on this PC."""

import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtWidgets import QLabel

from jarvis.utils.work_orders import SCRIPT_NAME, OrderRequest, install_site_script, newest_download, orders_enabled

SCRIPT = """// ==UserScript==
// @version __VERSAO__
// @updateURL __BASE__/sistema-os.user.js
// ==/UserScript==
// dxs-home: https://sistema.exemplo/lista
// dxs-versao: 2.3
// dxs-tipos: corretiva=7, preventiva=8
// dxs-servico: motivo=corretiva, causa=desgaste
// dxs-causas: vazamento, quebra
const BASE = '__BASE__';
"""
NOW = datetime(2026, 12, 23, 14, 5, 9)


@pytest.fixture
def data_dir(tmp_path):
    (tmp_path / SCRIPT_NAME).write_text(SCRIPT, encoding="utf-8")
    return tmp_path


@pytest.fixture
def bridge(qapp, data_dir):
    from desktop_app.order_bridge import OrderBridge

    made = OrderBridge(data_dir, port=0)
    assert made.start()
    yield made
    made.stop()


def ask(bridge, path, body=None, key=None, headers=None):
    url = f"http://127.0.0.1:{bridge.port}/{key or bridge.key}/{path}"
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(request, timeout=5) as answer:
        return answer.read().decode()


# ── server ──────────────────────────────────────────────────────────────
class TestServer:
    def test_serves_the_private_script_with_its_own_address(self, bridge):
        text = ask(bridge, SCRIPT_NAME)
        assert f"const BASE = '{bridge.base}'" in text and "@version 2.3" in text and "__" not in text

    @pytest.mark.parametrize("change", [
        {"key": "x" * 32}, {"headers": {"Origin": "https://pagina.ruim"}}, {"headers": {"Origin": "null"}},
        {"headers": {"Host": "pagina.ruim"}},
    ])
    def test_refuses_anyone_else(self, bridge, change):
        bridge.submit("consultar", {"numero": "1"})
        for path, body in ((SCRIPT_NAME, None), ("esperar", {}), ("pegar", {"id": "x"})):
            with pytest.raises(urllib.error.HTTPError) as refused:
                ask(bridge, path, body, **change)
            assert refused.value.code == 404

    def test_listens_on_this_pc_only(self, bridge):
        assert bridge._server.server_address[0] == "127.0.0.1"

    def test_reads_the_habits_of_the_script(self, bridge):
        assert bridge.known_types() == {"corretiva": "7", "preventiva": "8"}
        assert bridge.usual_service() == {"motivo": "corretiva", "causa": "desgaste"}
        assert bridge.known_causes() == ["vazamento", "quebra"]
        assert bridge.home_url == "https://sistema.exemplo/lista"

    def test_it_remembers_that_the_browser_has_the_script(self, bridge, data_dir):
        from desktop_app.order_bridge import OrderBridge

        assert not bridge.installed
        bridge._last_contact = bridge._now()
        bridge.check()
        assert bridge.installed and OrderBridge(data_dir, port=0).installed

    def test_the_key_is_kept(self, bridge, data_dir, qapp):
        from desktop_app.order_bridge import OrderBridge

        assert OrderBridge(data_dir, port=0).key == bridge.key

    def test_one_request_goes_through(self, bridge, qapp):
        answers = []
        bridge.finished.connect(lambda job, answer: answers.append((job, answer)))
        job = bridge.submit("consultar", {"numero": "12345"})
        assert json.loads(ask(bridge, "esperar", {})) == {"id": job}
        taken = json.loads(ask(bridge, "pegar", {"id": job}))
        assert taken == {"acao": "consultar", "dados": {"numero": "12345"}}
        assert json.loads(ask(bridge, "pegar", {"id": job})) == taken  # the page may reload meanwhile
        ask(bridge, "resposta", {"id": job, "r": {"ok": True, "dados": {}}})
        ask(bridge, "resposta", {"id": job, "r": {"ok": False}})  # a second answer changes nothing
        qapp.processEvents()
        assert answers == [(job, {"ok": True, "dados": {}})]

    def test_a_waiting_page_gets_the_request_at_once(self, bridge):
        got = []
        waiting = threading.Thread(target=lambda: got.append(json.loads(ask(bridge, "esperar", {}))))
        waiting.start()
        for _ in range(200):
            if bridge.connected:
                break
            threading.Event().wait(0.01)
        assert bridge.connected
        job = bridge.submit("listar", {})
        waiting.join(3)
        assert got == [{"id": job}]


    def test_a_request_belongs_to_one_tab(self, bridge):
        job = bridge.submit("abrir", {})
        assert bridge._take(job, "a")["acao"] == "abrir"
        assert bridge._take(job, "b") == {} and bridge._take(job, "a")["acao"] == "abrir"

    def test_a_closed_page_does_not_swallow_a_request(self, bridge):
        job = bridge.submit("consultar", {})
        assert bridge._wait(alive=lambda: False) == {}
        assert bridge._wait() == {"id": job}

    def test_the_system_is_shown_by_the_signed_in_page(self, bridge):
        assert not bridge.show_system()
        bridge._last_contact = bridge._now()
        assert bridge.show_system() and bridge._wait("2.3") == {"mostrar": True}


class TestStuckRequests:
    @pytest.fixture
    def timed(self, qapp, data_dir):
        from desktop_app.order_bridge import OrderBridge

        clock = [100.0]
        made = OrderBridge(data_dir, port=0, clock=lambda: clock[0])
        made.answers = []
        made.finished.connect(lambda job, answer: made.answers.append(answer))
        return made, clock

    def test_an_old_script_gets_no_work(self, timed):
        bridge, clock = timed
        job = bridge.submit("consultar", {})

        def alive():
            clock[0] += 30
            return True

        assert bridge._wait("2.2", alive) == {} and bridge.outdated and not bridge.connected
        assert bridge._wait("2.3") == {"id": job}

    def test_a_tab_that_never_opened_is_asked_for_again(self, timed):
        bridge, clock = timed
        job = bridge.submit("encerrar", {})
        assert bridge._wait() == {"id": job}
        clock[0] += 30
        bridge.check()
        assert bridge._wait() == {"id": job}

    def test_a_write_that_started_is_never_repeated(self, timed):
        bridge, clock = timed
        job = bridge.submit("encerrar", {})
        bridge._wait()
        bridge._take(job)
        clock[0] += 60
        bridge.check()
        assert bridge.answers == []
        clock[0] += 100
        bridge.check()
        assert bridge.answers[0]["ok"] is False and bridge.answers[0]["incerto"] is True
        assert bridge._jobs == {}

    def test_a_running_request_cannot_be_cancelled(self, timed):
        bridge, _ = timed
        first, second = bridge.submit("encerrar", {}), bridge.submit("consultar", {})
        bridge._take(first)
        assert not bridge.cancel(first) and bridge.cancel(second)


# ── installing ──────────────────────────────────────────────────────────
def test_the_newest_download_is_installed(tmp_path):
    import os

    downloads, data = tmp_path / "Downloads", tmp_path / "dados"
    downloads.mkdir()
    old, new = downloads / "sistema-os.user.js", downloads / "sistema-os.user (1).js"
    assert newest_download(downloads) is None
    old.write_text("velho")
    os.utime(old, (1, 1))
    second = downloads / "sistema-os (1).user.js"
    second.write_text(SCRIPT)
    assert newest_download(downloads) == second
    assert not orders_enabled(data)
    install_site_script(second, data)
    assert orders_enabled(data)
    os.utime(second, (2, 2))
    new.write_text(SCRIPT)
    assert newest_download(downloads) == new


def test_an_old_download_does_not_replace_a_newer_script(tmp_path):
    old, new = tmp_path / "velho.js", tmp_path / "novo.js"
    old.write_text(SCRIPT.replace("dxs-versao: 2.3", "dxs-versao: 1.9"))
    new.write_text(SCRIPT.replace("dxs-versao: 2.3", "dxs-versao: 1.10"))
    data = tmp_path / "dados"
    for source in (old, new, old):
        target = install_site_script(source, data)
    assert "1.10" in target.read_text()


def test_another_file_is_refused(tmp_path):
    other = tmp_path / "outro.user.js"
    other.write_text("alert(1)")
    with pytest.raises(ValueError):
        install_site_script(other, tmp_path / "dados")
    assert not orders_enabled(tmp_path / "dados")


# ── the conversation ────────────────────────────────────────────────────
ORDER = {"numero": "12345", "ano": "2026", "status": "Em Execução", "equipamento": "6000 - CAMINHAO", "tipo": "Corretiva",
         "abertura": "23/12/2026 01:26:14", "encerramento": ""}
PENDING = {"nome": "122 - PNEU", "situacao": "Não executado", "executado": False}
DONE = {"nome": "9 - OLEO", "situacao": "Executado", "executado": True}


class FakeBridge:
    def __new__(cls):
        from PyQt6.QtCore import QObject, pyqtSignal

        class Bridge(QObject):
            finished = pyqtSignal(str, dict)
            connection_changed = pyqtSignal(bool)
            connected, installed, outdated = True, True, False
            home_url, install_url = "https://sistema.exemplo/lista", "http://127.0.0.1:1/chave/sistema-os.user.js"

            def __init__(self):
                super().__init__()
                self.sent, self.cancelled = [], []

            def show_system(self):
                return self.connected

            def submit(self, action, data):
                self.sent.append((action, data))
                return str(len(self.sent))

            def cancel(self, job):
                self.cancelled.append(job)
                return True

            def known_types(self):
                return {"corretiva": "7"}

            def usual_service(self):
                return {"motivo": "corretiva", "causa": "desgaste"}

            def known_causes(self):
                return ["vazamento", "quebra"]

            def fail(self, text):
                self.finished.emit(str(len(self.sent)), {"ok": False, "erro": text})

            def answer(self, **data):
                self.finished.emit(str(len(self.sent)), {"ok": True, "dados": data})

        return Bridge()


@pytest.fixture
def desk(qapp, tmp_path):
    from desktop_app.order_sheet import OrderDesk, OrderSheet

    made = OrderDesk(FakeBridge(), OrderSheet(), tmp_path, open_url=lambda url: made.urls.append(url), now=lambda: NOW)
    made.urls = []
    return made


def actions(desk):
    return [action for action, _ in desk.bridge.sent]


class TestDesk:
    def test_the_first_time_it_leads_to_the_installation(self, desk):
        desk.bridge.connected = desk.bridge.installed = False
        desk.handle(OrderRequest("consultar", "12345"))
        assert "Tampermonkey" in desk.sheet.header.text
        desk.sheet.second_button.click()
        assert desk.urls == [desk.bridge.install_url]
        desk.bridge.installed = True
        desk.bridge.connection_changed.emit(False)
        desk.sheet.second_button.click()
        assert desk.urls[-1] == desk.bridge.home_url

    def test_closing_reads_first_and_writes_only_after_the_button(self, desk):
        desk.handle(OrderRequest("encerrar", "12345"))
        assert actions(desk) == ["consultar"]
        desk.bridge.answer(os=ORDER, servicos=[DONE])
        assert actions(desk) == ["consultar"] and "Encerrar a O.S. 12345/2026" in desk.sheet.header.title
        desk.sheet.confirm_button.click()
        assert desk.bridge.sent[1] == ("encerrar", {"numero": "12345", "ano": "2026", "data": "23/12/2026 14:05:09", "justificativa": ""})
        desk.bridge.answer(gravou=True, os={**ORDER, "status": "Encerrada", "encerramento": "23/12/2026 14:05:09"})
        assert "encerrada" in desk.sheet.header.title
        log = (desk.data_dir / "ordens_jarvis.jsonl").read_text(encoding="utf-8")
        assert json.loads(log)["os"] == "2026/12345"

    def test_a_closed_order_is_not_closed_again(self, desk):
        desk.handle(OrderRequest("encerrar", "12345"))
        desk.bridge.answer(os={**ORDER, "status": "Encerrada"}, servicos=[DONE])
        assert "já está encerrada" in desk.sheet.header.text and desk.sheet.confirm_button is None

    @pytest.mark.parametrize("typed", ["amanhã", "24/12/2026 10:00", "22/12/2026 10:00", ""])
    def test_impossible_closing_times_are_refused(self, desk, typed):
        desk.handle(OrderRequest("encerrar", "12345"))
        desk.bridge.answer(os=ORDER, servicos=[])
        desk.sheet.fields["data"].setText(typed)
        desk.sheet.confirm_button.click()
        assert actions(desk) == ["consultar"] and not desk.sheet._error.isHidden()

    def test_the_system_may_ask_for_a_reason(self, desk):
        desk.handle(OrderRequest("encerrar", "12345"))
        desk.bridge.answer(os=ORDER, servicos=[PENDING])
        desk.sheet.confirm_button.click()
        desk.bridge.answer(precisa_justificativa=True)
        desk.sheet.confirm_button.click()
        assert len(desk.bridge.sent) == 2  # empty reason
        desk.sheet.fields["justificativa"].setText("Falta peça")
        desk.sheet.confirm_button.click()
        assert desk.bridge.sent[2][1]["justificativa"] == "Falta peça"

    def test_services_only_run_in_closed_orders(self, desk):
        desk.handle(OrderRequest("executar", "12345"))
        desk.bridge.answer(os=ORDER, servicos=[PENDING])
        assert "encerrada" in desk.sheet.header.text
        assert desk.sheet.confirm_button is None or desk.sheet.confirm_button.text() == "Encerrar"
        desk.handle(OrderRequest("executar", "12345"))
        desk.bridge.answer(os={**ORDER, "status": "Encerrada"}, servicos=[PENDING, DONE])
        assert desk.sheet.confirm_button.text() == "Marcar 1 serviço"
        desk.sheet.confirm_button.click()
        assert desk.bridge.sent[-1] == ("executar", {"numero": "12345", "ano": "2026"})

    def test_opening_rehearses_then_expects_the_same_names(self, desk):
        desk.handle(OrderRequest("abrir", fields={"equipamento": "6000", "tipo_nome": "corretiva", "servico": "trocar oleo"}))
        assert desk.sheet.fields["tipo"].text() == "7"
        desk.sheet.confirm_button.click()
        assert actions(desk) == [] and "condutor" in desk.sheet._error.text()
        desk.sheet.fields["condutor"].setText("10000")
        desk.sheet.fields["box"].setText("5")
        desk.sheet.confirm_button.click()
        assert actions(desk) == ["ensaiar"]
        names = {"equipamento": "CAMINHAO", "condutor": "Fulano", "box": "Borracharia", "tipo": "Corretiva"}
        desk.bridge.answer(nova={**names, "km": "150.200", "local": "Oficina", "data": "23/12/2026 14:05:09", "aviso": ""})
        assert actions(desk) == ["ensaiar"]
        desk.sheet.confirm_button.click()
        assert desk.bridge.sent[1][0] == "abrir" and desk.bridge.sent[1][1]["esperado"] == {**names, "km_zerado": False}
        desk.bridge.answer(gravou=True, numero="12399", ano="2026", nova=names)
        assert desk.sheet.header.title == "O.S. 12399/2026 aberta"

    def test_equipment_without_a_meter_goes_with_zero_and_says_so(self, desk):
        desk.handle(OrderRequest("abrir", fields={"equipamento": "6000", "condutor": "1", "box": "5", "tipo": "7", "servico": "trocar oleo"}))
        desk.sheet.confirm_button.click()
        names = {"equipamento": "GRADE", "condutor": "Fulano", "box": "Borracharia", "tipo": "Corretiva"}
        desk.bridge.answer(nova={**names, "codigos": {}, "km": "0", "km_zerado": True})
        assert any("km" in label.text() and "0" in label.text() for label in desk.sheet.findChildren(QLabel))
        desk.sheet.confirm_button.click()
        assert desk.bridge.sent[1][1]["esperado"]["km_zerado"] is True

    def test_a_usual_type_can_be_written_by_name(self, desk):
        desk.handle(OrderRequest("abrir", fields={"equipamento": "6000", "condutor": "1", "box": "5", "servico": "trocar oleo"}))
        desk.sheet.fields["tipo"].setText("Corretiva")
        desk.sheet.confirm_button.click()
        assert desk.bridge.sent[0][1]["tipo"] == "7"

    def opened(self, desk, **said):
        desk.handle(OrderRequest("abrir", fields={"equipamento": "6000", "condutor": "1", "box": "5", "tipo": "7", "servico": "trocar oleo", **said}))
        desk.sheet.confirm_button.click()
        names = {"equipamento": "CAMINHAO", "condutor": "Fulano", "box": "Borracharia", "tipo": "Corretiva"}
        desk.bridge.answer(nova={**names, "codigos": {}})
        desk.sheet.confirm_button.click()
        desk.bridge.answer(gravou=True, numero="12399", ano="2026", nova=names, aviso="Existe programação: PREVENTIVA")

    def shown(self, desk):
        return " ".join(label.text() for label in desk.sheet.findChildren(QLabel))

    def test_the_note_is_written_before_the_service(self, desk):
        self.opened(desk, prognostico="óleo queimado")
        assert desk.bridge.sent[2] == ("anotar", {"numero": "12399", "ano": "2026", "texto": "ÓLEO QUEIMADO"})
        desk.bridge.answer(gravou=True, observacao="ÓLEO QUEIMADO")
        assert actions(desk) == ["ensaiar", "abrir", "anotar", "ensaiar_servico"]
        desk.bridge.answer(os=ORDER, codigos={"servico": "46"}, nomes={"servico": "46 - TROCAR OLEO"}, repetido=False)
        assert "PREVENTIVA" in self.shown(desk)  # the warning of the system is not lost

    def test_the_service_is_the_note_when_none_was_said(self, desk):
        self.opened(desk)
        assert desk.bridge.sent[2][1]["texto"] == "TROCAR OLEO"

    def test_a_note_that_failed_does_not_hide_the_new_order(self, desk):
        self.opened(desk)
        desk.bridge.fail("Sem permissão.")
        assert actions(desk)[-1] == "ensaiar_servico"
        desk.bridge.answer(os=ORDER, codigos={"servico": "46"}, nomes={"servico": "46 - TROCAR OLEO"}, repetido=False)
        assert "12399" in desk.sheet.header.title and "Sem permissão." in self.shown(desk)

    def test_a_service_that_failed_does_not_say_that_nothing_was_written(self, desk):
        self.opened(desk)
        desk.bridge.answer(gravou=True, observacao="TROCAR OLEO")
        desk.bridge.fail("Não existe.")
        assert "12399/2026 aberta" in desk.sheet.header.title and "Nada" not in desk.sheet.header.text

    def test_service_and_note_are_needed(self, desk):
        desk.handle(OrderRequest("abrir", fields={"equipamento": "6000", "condutor": "1", "box": "5", "tipo": "7"}))
        desk.sheet.confirm_button.click()
        assert actions(desk) == [] and "o serviço, o prognóstico" in desk.sheet._error.text()

    def test_a_note_on_an_open_order_waits_for_the_click(self, desk):
        desk.handle(OrderRequest("anotar", "12345", fields={"prognostico": "Motor falhando"}))
        assert actions(desk) == []
        desk.sheet.confirm_button.click()
        assert desk.bridge.sent[0][0] == "anotar" and desk.bridge.sent[0][1]["texto"] == "MOTOR FALHANDO"
        desk.bridge.answer(gravou=True, observacao="MOTOR FALHANDO")
        assert desk.sheet.header.title == "Prognóstico gravado"

    def test_a_name_with_several_matches_is_never_guessed(self, desk):
        desk.handle(OrderRequest("abrir", fields={"equipamento": "6000", "condutor": "silva", "box": "5", "tipo": "7", "servico": "trocar oleo"}))
        desk.sheet.confirm_button.click()
        desk.bridge.answer(escolher={"campo": "condutor", "total": 2, "opcoes": [{"codigo": "11", "nome": "A Silva"}, {"codigo": "12", "nome": "B Silva"}]})
        assert actions(desk) == ["ensaiar"] and desk.sheet.confirm_button is None
        desk.sheet.picked.emit(1)
        assert desk.bridge.sent[1][0] == "ensaiar" and desk.bridge.sent[1][1]["condutor"] == "12"

    def test_the_service_said_at_the_opening_is_confirmed_after_it(self, desk):
        desk.handle(OrderRequest("abrir", fields={"equipamento": "6000", "condutor": "1", "box": "5", "tipo": "7", "servico": "trocar oleo", "motivo": "9", "causa": "7"}))
        desk.sheet.confirm_button.click()
        names = {"equipamento": "CAMINHAO", "condutor": "Fulano", "box": "Borracharia", "tipo": "Corretiva"}
        desk.bridge.answer(nova={**names, "codigos": {}})
        desk.sheet.confirm_button.click()
        assert "servico" not in desk.bridge.sent[1][1]
        desk.bridge.answer(gravou=True, numero="12399", ano="2026", nova=names)
        desk.bridge.answer(gravou=True, observacao="TROCAR OLEO")
        assert actions(desk) == ["ensaiar", "abrir", "anotar", "ensaiar_servico"]
        assert desk.bridge.sent[3][1]["servico"] == "trocar oleo" and desk.bridge.sent[3][1]["numero"] == "12399"
        seen = {"servico": "46 - TROCAR OLEO", "motivo": "9 - CORRETIVA"}
        desk.bridge.answer(os=ORDER, codigos={"servico": "46", "motivo": "9"}, nomes=seen, repetido=False)
        assert actions(desk)[-1] == "ensaiar_servico" and "12399/2026 aberta" in desk.sheet.header.title
        desk.sheet.confirm_button.click()
        action, sent = desk.bridge.sent[4]
        assert action == "lancar" and sent["servico"] == "46" and sent["esperado"] == seen
        desk.bridge.answer(gravou=True, servicos=[PENDING])
        assert desk.sheet.header.title == "Serviço lançado"

    def test_adding_a_service_asks_for_what_is_missing(self, desk):
        desk.handle(OrderRequest("servico", "12345"))
        desk.sheet.confirm_button.click()
        assert actions(desk) == [] and not desk.sheet._error.isHidden()
        desk.sheet.fields["servico"].setText("122")
        desk.sheet.confirm_button.click()
        assert actions(desk) == ["ensaiar_servico"]

    @pytest.mark.parametrize("said,sent", [
        ({}, ("corretiva", "desgaste")), ({"causa": "vazamento"}, ("corretiva", "vazamento")),
        ({"motivo": "corretiva"}, ("corretiva", "desgaste")), ({"motivo": "preventiva", "causa": "rotina"}, ("preventiva", "rotina")),
    ])
    def test_the_usual_reason_and_cause(self, desk, said, sent):
        desk.handle(OrderRequest("servico", "12345", fields={"servico": "122", **said}))
        data = desk.bridge.sent[0][1]
        assert (data["motivo"], data["causa"]) == sent

    def test_the_service_can_name_its_cause(self, desk):
        desk.handle(OrderRequest("servico", "12345", fields={"servico": "verificar vazamento"}))
        assert desk.bridge.sent[0][1]["causa"] == "vazamento"

    def test_another_reason_does_not_borrow_the_usual_cause(self, desk):
        desk.handle(OrderRequest("servico", "12345", fields={"servico": "122", "motivo": "preventiva"}))
        assert actions(desk) == [] and desk.sheet.fields["causa"].text() == ""

    def test_an_unconfirmed_write_says_so_and_is_not_repeated(self, desk):
        desk.handle(OrderRequest("encerrar", "12345"))
        desk.bridge.answer(os=ORDER, servicos=[])
        desk.sheet.confirm_button.click()
        desk.bridge.finished.emit("2", {"ok": False, "incerto": True})
        assert "Confere no sistema" in desk.sheet.header.title and desk.sheet.confirm_button is None
        assert not (desk.data_dir / "ordens_jarvis.jsonl").exists()

    def test_nothing_interrupts_a_write(self, desk):
        closed = []
        desk.closed.connect(lambda: closed.append(True))
        desk.handle(OrderRequest("encerrar", "12345"))
        desk.bridge.answer(os=ORDER, servicos=[])
        desk.sheet.confirm_button.click()
        desk.dismiss()
        desk.handle(OrderRequest("consultar", "1"))
        assert actions(desk) == ["consultar", "encerrar"] and closed == []

    def test_dismissing_a_search_drops_it(self, desk):
        desk.handle(OrderRequest("consultar", "12345"))
        desk.dismiss()
        assert desk.bridge.cancelled == ["1"]
        desk.bridge.finished.emit("1", {"ok": True, "dados": {"os": ORDER, "servicos": []}})
        assert desk.sheet.confirm_button is None

    def test_waits_for_the_system_to_be_open(self, desk):
        desk.bridge.connected = False
        desk.handle(OrderRequest("consultar", "12345"))
        desk.sheet.second_button.click()
        assert desk.urls == ["https://sistema.exemplo/lista"]
        desk.bridge.connection_changed.emit(True)
        assert desk.sheet.second_button is None and desk.sheet.header.busy

    def test_open_orders_of_an_equipment_lead_to_one(self, desk):
        desk.handle(OrderRequest("listar", fields={"equipamento": "6000"}))
        desk.bridge.answer(equipamento="6000 - CAMINHAO", abertas=[ORDER])
        desk.sheet.picked.emit(0)
        assert desk.bridge.sent[-1] == ("consultar", {"numero": "12345", "ano": "2026"})


def test_the_island_hosts_the_sheet(qapp, desk):
    from desktop_app.notch import NotchWindow

    island = NotchWindow()
    desk.handle(OrderRequest("consultar", "12345"))
    desk.bridge.answer(os=ORDER, servicos=[PENDING, DONE])
    island.open_sheet(desk.sheet)
    island.snap()
    island.advance(0.0)
    assert island._mode() == "order" and not desk.sheet.isHidden()
    assert island.shape_size() == (desk.sheet.width(), desk.sheet.height())
    assert desk.sheet.geometry().bottom() < island.height()
    island.set_panel_open(True)
    assert island._mode() == "order"
    island.close_sheet()
    assert island._mode() == "bar" and desk.sheet.isHidden()


# ── nothing leaves this PC ──────────────────────────────────────────────
class TestPrivacy:
    @pytest.fixture(autouse=True)
    def installed(self, data_dir, monkeypatch):
        monkeypatch.setattr("jarvis.utils.work_orders.site_script_path", lambda _d=None: data_dir / SCRIPT_NAME)

    def test_typed_orders_skip_the_model_and_the_memory(self, capsys):
        from jarvis.reply.engine import run_reply_engine

        memory = MagicMock()
        db, cfg = MagicMock(), MagicMock()
        reply = run_reply_engine(db, cfg, None, "encerra a O.S. 12345", memory, quiet=True)
        lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("__DXS_ORDER__:")]
        assert OrderRequest.from_line(lines[0]).number == "12345"
        assert "12345" not in reply and memory.mock_calls == [] and db.mock_calls == []

    @pytest.mark.parametrize("text", ["encerra a O.S. 12345", "abra uma O.S para o equipamento 6000", "abre uma os pro 6000", "abrir OS", "abrir os"])
    def test_without_the_script_it_says_how_to_connect(self, data_dir, capsys, text):
        from jarvis.reply.engine import run_reply_engine

        (data_dir / SCRIPT_NAME).unlink()
        memory, db = MagicMock(), MagicMock()
        reply = run_reply_engine(db, MagicMock(), None, text, memory, quiet=True)
        assert "Ligar agora" in reply and "__DXS_ORDER__:" in capsys.readouterr().out
        assert memory.mock_calls == [] and db.mock_calls == []

    @pytest.mark.parametrize("text", ["qual OS é melhor, Windows ou Linux?", "abre as os do windows"])
    def test_without_the_script_other_meanings_go_on(self, data_dir, text):
        from jarvis.dxs import is_private_order

        (data_dir / SCRIPT_NAME).unlink()
        assert not is_private_order(text)

    @pytest.mark.parametrize("text,handled", [("jarvis encerra a O.S. 12345", True), ("vou fechar a O.S. 12345 agora", False)])
    def test_speech_never_reaches_the_intent_judge(self, capsys, text, handled):
        with patch("jarvis.listening.listener.WhisperModel"), patch("jarvis.listening.listener.webrtcvad", None):
            from jarvis.listening.listener import VoiceListener
            from jarvis.listening.transcript_buffer import TranscriptBuffer

            cfg = MagicMock(wake_word="jarvis", wake_aliases=[], wake_fuzzy_ratio=0.78, sample_rate=16000, vad_enabled=False,
                            echo_tolerance=0.3, echo_energy_threshold=2.0, hot_window_seconds=3.0, voice_collect_seconds=2.0,
                            voice_max_collect_seconds=60.0, tune_enabled=False, tts_rate=200, stop_commands=[], voice_debug=False)
            tts = MagicMock(enabled=False)
            tts.is_speaking.return_value = False
            listener = VoiceListener(MagicMock(), cfg, tts, MagicMock())
        listener._intent_judge = MagicMock(available=True)
        now = time.time()
        listener._transcript_buffer = TranscriptBuffer(120.0)
        listener._transcript_buffer.add(text="bom dia", start_time=now - 9, end_time=now - 8)
        listener._transcript_buffer.add(text=text, start_time=now - 3, end_time=now - 1)
        generation = getattr(listener, "_capture_generation", 0)
        with patch.object(listener, "_transcription_is_current", return_value=True):
            listener._process_transcript(text, 0.1, now - 3, now - 1, language="pt", generation=generation,
                                         captured_during_tts=False, captured_tts_start_time=listener.echo_detector._tts_start_time)
        listener._intent_judge.judge.assert_not_called()
        assert [s.text for s in listener._transcript_buffer.get_all()] == ["bom dia"]
        assert ("__DXS_ORDER__" in capsys.readouterr().out) is handled
        assert not listener.state_manager.is_collecting()


def test_the_longest_form_fits_the_island_window(qapp, desk):
    from desktop_app.notch import NotchWindow

    island = NotchWindow()
    desk.handle(OrderRequest("abrir", fields={"equipamento": "6000"}))
    island.open_sheet(desk.sheet)
    island.snap()
    island.advance(0)
    main, _drop = island._rects()
    assert main.bottom() < island.height()
    island.close()
