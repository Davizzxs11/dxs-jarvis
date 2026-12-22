"""Spoken Portuguese and plain punctuation."""

import pytest

from jarvis.output.speech_pt import number_words, speakable_pt
from jarvis.utils.plain_text import plain_separators


@pytest.mark.parametrize("value, feminine, words", [
    (0, False, "zero"), (2, True, "duas"), (21, True, "vinte e uma"), (100, False, "cem"),
    (101, False, "cento e um"), (250, True, "duzentas e cinquenta"), (1000, False, "mil"),
    (1234, False, "mil duzentos e trinta e quatro"), (2026, False, "dois mil e vinte e seis"),
    (3060, False, "três mil e sessenta"), (1100, False, "mil e cem"), (2_000_000, False, "dois milhões"),
])
def test_number_words(value, feminine, words):
    assert number_words(value, feminine) == words


@pytest.mark.parametrize("written, spoken", [
    ("Tomar água às 08:00.", "Tomar água às oito horas."),
    ("Reunião às 13:30", "Reunião às treze e meia"),
    ("às 12:00 e às 00:15", "ao meio-dia e à meia-noite e quinze"),
    ("às 1h", "à uma hora"),
    ("Você tem 2 tarefas e 2 lembretes", "Você tem duas tarefas e dois lembretes"),
    ("faltam 2 dias", "faltam dois dias"),
    ("o dólar está em R$ 5,67", "o dólar está em cinco reais e sessenta e sete centavos"),
    ("R$ 2,5 bilhões", "dois vírgula cinco bilhões de reais"),
    ("subiu 0,4%", "subiu zero vírgula quatro por cento"),
    ("faz 25° agora", "faz vinte e cinco graus agora"),
    ("mínima de -2°", "mínima de menos dois graus"),
    ("CPU em 12%", "cê pê u em doze por cento"),
    ("a RTX 3060", "a érre tê xis três mil e sessenta"),
    ("ele ia sair, ai ai", "ele ia sair, ai ai"),
    ("nova IA do Google", "nova i á do gúgou"),
    ("Tudo certo 🎉 (por enquanto)", "Tudo certo, por enquanto,"),
])
def test_written_to_spoken(written, spoken):
    assert speakable_pt(written) == spoken


@pytest.mark.parametrize("before, after", [
    ("Clima — sol e calor", "Clima, sol e calor"),
    ("25° · Ourinhos · sol", "25°, Ourinhos, sol"),
    ("Pronto! — disse ele", "Pronto! disse ele"),
    ("das 10–12 horas", "das 10-12 horas"),
    ("— Oi\n• um\n• dois", "- Oi\n- um\n- dois"),
    ("veja `a — b` em https://x.com/a—b", "veja `a — b` em https://x.com/a—b"),
    ("guarda-chuva", "guarda-chuva"),
])
def test_plain_separators(before, after):
    assert plain_separators(before) == after
