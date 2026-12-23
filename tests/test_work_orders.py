"""Requests about work orders are understood on this PC, without a model."""

from datetime import datetime

import pytest

from jarvis.utils.work_orders import OrderRequest, is_clear_request, mentions_order, parse_order

NOW = datetime(2026, 12, 23, 14, 5, 9)


@pytest.mark.parametrize("text,action,number", [
    ("Jarvis, encerra a O.S. 12345", "encerrar", "12345"),
    ("encerra a os 12.345 por favor", "encerrar", "12345"),
    ("fecha a ordem de serviço 12345", "encerrar", "12345"),
    ("finaliza OS 12345", "encerrar", "12345"),
    ("consulta a O.S. 12345", "consultar", "12345"),
    ("como tá a os 12345?", "consultar", "12345"),
    ("Ei Jarvis, abre a OS 12345", "consultar", "12345"),
    ("o.s. número 12345", "consultar", "12345"),
    ("executa os serviços pendentes da O.S. 12345", "executar", "12345"),
    ("marca os serviços da os 12345 como executados", "executar", "12345"),
])
def test_requests_with_a_number(text, action, number):
    request = parse_order(text, NOW)
    assert (request.action, request.number) == (action, number)


def test_the_year_can_be_said():
    assert parse_order("consulta a O.S. 2025/1234", NOW) == OrderRequest("consultar", "1234", "2025")
    assert parse_order("consulta a O.S. 1234/2025", NOW) == OrderRequest("consultar", "1234", "2025")


@pytest.mark.parametrize("text,when", [
    ("encerra a os 12345 às 13:30", "23/12/2026 13:30:00"),
    ("encerra a os 12345 às 9h", "23/12/2026 09:00:00"),
    ("encerra a os 12345 ontem às 17h", "22/12/2026 17:00:00"),
    ("encerra a os 12345 dia 20/12 às 8h15", "20/12/2026 08:15:00"),
])
def test_closing_time(text, when):
    request = parse_order(text, NOW)
    assert request.number == "12345" and request.fields["data"] == when


def test_no_closing_time_is_invented():
    assert "data" not in parse_order("encerra a os 12345", NOW).fields


def test_reason_keeps_the_users_spelling():
    request = parse_order("encerra a O.S. 12345 justificativa: Serviço não será feito, peça em falta", NOW)
    assert request.number == "12345"
    assert request.fields["justificativa"] == "Serviço não será feito, peça em falta"


def test_opening_takes_every_code_said():
    request = parse_order("abre uma O.S. corretiva pro 6000, condutor 10000, box 5, km 150.200, no campo", NOW)
    assert request.action == "abrir" and request.number == ""
    assert request.fields == {"equipamento": "6000", "condutor": "10000", "box": "5", "km": "150200",
                              "local": "Campo", "tipo_nome": "corretiva"}


@pytest.mark.parametrize("text", ["abre uma os pro 6000", "abrir O.S. para o caminhão 6000", "nova ordem de serviço do 6000",
                                  "cria uma OS no equipamento 6000"])
def test_opening_finds_the_equipment(text):
    request = parse_order(text, NOW)
    assert request.action == "abrir" and request.fields["equipamento"] == "6000"


def test_opening_without_details_still_opens_the_form():
    assert parse_order("abre uma O.S.", NOW) == OrderRequest("abrir")


@pytest.mark.parametrize("text", ["tem O.S. aberta do 6000?", "quais as OS pendentes do equipamento 6000",
                                  "O.S. do caminhão 6000"])
def test_orders_of_an_equipment(text):
    assert parse_order(text, NOW) == OrderRequest("listar", fields={"equipamento": "6000"})


@pytest.mark.parametrize("text", ["encerra a O.S.", "executa os serviços da O.S.", "O.S."])
def test_unclear_requests_ask_instead_of_guessing(text):
    assert parse_order(text, NOW).action == "ajuda"


@pytest.mark.parametrize("text", [
    "abre os vídeos do canal", "fecha os programas", "pausa", "toca os paralamas do sucesso", "abre o youtube",
    "me lembra de pagar os 300 reais", "executa os testes", "quem são os jogadores de hoje", "marca os pendentes",
    "encerra a aba", "qual a ordem dos planetas", "os 3 porquinhos", "",
])
def test_ordinary_sentences_are_left_alone(text):
    assert not mentions_order(text) and parse_order(text, NOW) is None


@pytest.mark.parametrize("text,fields", [
    ("coloca o serviço 122 na O.S. 12345", {"servico": "122"}),
    ("adiciona o serviço trocar óleo do motor na OS 12345", {"servico": "trocar oleo do motor"}),
    ("na O.S. 12345 lança o serviço consertar pneu, motivo corretiva, causa vazamento, destino borracharia",
     {"servico": "consertar pneu", "motivo": "corretiva", "causa": "vazamento", "destino": "borracharia"}),
    ("lança serviço na O.S. 12345", {}),
    ("coloca o serviço trocar mangueira na O.S. 12345 corretiva vazamento", {"servico": "trocar mangueira", "motivo": "corretiva", "causa": "vazamento"}),
    ("coloca o serviço 122 corretiva por quebra na O.S. 12345", {"servico": "122", "motivo": "corretiva", "causa": "quebra"}),
    ("coloca o serviço 122 corretiva na O.S. 12345", {"servico": "122", "motivo": "corretiva"}),
    ("coloca o serviço 122 corretiva emergência na O.S. 12345", {"servico": "122", "motivo": "corretiva emergencia"}),
    ("coloca o serviço trocar mangueira por vazamento na O.S. 12345", {"servico": "trocar mangueira", "causa": "vazamento"}),
    ("coloca o serviço trocar mangueira na O.S. 12345, foi vazamento", {"servico": "trocar mangueira", "causa": "vazamento"}),
    ("coloca o serviço trocar mangueira na O.S. 12345 por favor", {"servico": "trocar mangueira"}),
])
def test_adding_a_requested_service(text, fields):
    assert parse_order(text, NOW) == OrderRequest("servico", "12345", fields=fields)


def test_opening_with_names_and_a_service():
    request = parse_order("abre uma O.S. pro 6000, condutor João da Silva, box borracharia, serviço 122, motivo 9", NOW)
    assert request.action == "abrir"
    assert request.fields == {"equipamento": "6000", "condutor": "joao da silva", "box": "borracharia", "servico": "122", "motivo": "9"}


def test_travels_as_one_line():
    request = parse_order("encerra a O.S. 12345 às 13:30 justificativa peça em falta", NOW)
    line = request.to_line()
    assert "\n" not in line and OrderRequest.from_line(line) == request
    assert OrderRequest.from_line("__DXS_ORDER__:{\"action\": \"apagar\"}") is None
    assert OrderRequest.from_line("__DXS_ORDER__:lixo") is None


@pytest.mark.parametrize("text,fields", [
    ("ABRA UMA O.S PARA O EQUIPAMENTO 6000 VERIFICAR VAZAMENTO PARA O SETOR DE CAMINHÕES",
     {"equipamento": "6000", "servico": "verificar vazamento", "box": "caminhoes"}),
    ("abre uma O.S pro 6000 trocar mangueira por vazamento no setor de máquinas pesadas condutor 1234",
     {"equipamento": "6000", "servico": "trocar mangueira", "causa": "vazamento", "box": "maquinas pesadas", "condutor": "1234"}),
    ("abre uma os de trocar pneu pro 6000", {"equipamento": "6000", "servico": "trocar pneu"}),
    ("abre uma os pro 6000 às 13h trocar óleo", {"equipamento": "6000", "servico": "trocar oleo", "data": "23/12/2026 13:00:00"}),
    ("abre uma os pro 6000 na oficina de tratores consertar pneu",
     {"equipamento": "6000", "servico": "consertar pneu", "box": "tratores", "local": "Oficina"}),
    ("abre uma os pro 6000 setor de pintura agora", {"equipamento": "6000", "box": "pintura"}),
    ("abre uma os pro 6000 setor 1", {"equipamento": "6000", "box": "1"}),
    ("abre uma os pro 6000 por favor", {"equipamento": "6000"}),
    ("abra o.s para o equipamento 6000 verificar vazamento, para o setor de caminhões coloque o serviço solicitado",
     {"equipamento": "6000", "servico": "verificar vazamento", "box": "caminhoes"}),
    ("abra o.s para a  6000 verificar vazamento, para o setor de caminhões coloque o serviço solicitado",
     {"equipamento": "6000", "servico": "verificar vazamento", "box": "caminhoes"}),
    ("abra a o.s para 6000 verificar vazamento, para o setor de caminhões, coloque para o setor de caminhões",
     {"equipamento": "6000", "servico": "verificar vazamento", "box": "caminhoes"}),
    ("abra uma o.s pra 6000 no setor de pintura e coloque o serviço trocar porta", {"equipamento": "6000", "servico": "trocar porta", "box": "pintura"}),
])
def test_an_opening_said_in_one_breath(text, fields):
    assert parse_order(text, NOW) == OrderRequest("abrir", fields=fields)


@pytest.mark.parametrize("text", [
    "abrir O.S", "abrir OS", "abrir os", "abre os pro 6000", "abre uma ordem pro 6000", "abre o s pro 6000", "abre uma ó.s.", "abre uma o/s pro 6000",
    "abra um os para o 6000", "consegue abrir os?", "nova os", "abre uma oes",
])
def test_every_way_of_asking_for_a_new_order(text):
    assert is_clear_request(text) and parse_order(text, NOW).action == "abrir"


@pytest.mark.parametrize("text", ["abre os documentos de 2025", "abre os jogos do 2025", "coloca as músicas em ordem"])
def test_the_article_is_not_an_order(text):
    assert not mentions_order(text)


def test_a_service_on_an_order_that_is_opened_to_see_it():
    request = parse_order("abre a O.S. 12345 e coloca o serviço trocar pneu", NOW)
    assert (request.action, request.number, request.fields) == ("servico", "12345", {"servico": "trocar pneu"})


@pytest.mark.parametrize("text,action,note", [
    ("abre os pro 6000 trocar pneu e coloca nas observações pneu dianteiro furado", "abrir", "pneu dianteiro furado"),
    ("abra uma O.S. pro 6000, serviço trocar pneu, setor de pintura, prognóstico vazamento de óleo no cárter, condutor 1234", "abrir", "vazamento de óleo no cárter"),
    ("coloca nas observações da O.S. 12345 vazamento no cárter", "anotar", "vazamento no cárter"),
    ("coloca o prognóstico revisão geral na O.S. 12345", "anotar", "revisão geral"),
    ("prognóstico da os 12345: trocar mangueira por outra", "anotar", "trocar mangueira por outra"),
    ("coloca o serviço trocar pneu na O.S. 12345, prognóstico pneu furado", "servico", "pneu furado"),
])
def test_the_note_keeps_the_users_words(text, action, note):
    request = parse_order(text, NOW)
    assert request.action == action and request.fields["prognostico"] == note
    assert request.number == ("" if action == "abrir" else "12345")
    if action != "anotar":
        assert request.fields["servico"] == "trocar pneu"
