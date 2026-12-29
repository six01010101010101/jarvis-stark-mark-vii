"""v1.7.0 (16/12) — Jarvis mais humano: o "chefe" sai só quando faz sentido, como uma pessoa fala.

O Ken: "sempre que ele responde mais de 3 perguntas, a cada pergunta ele me chama de chefe; quero que ele me
chame de chefe quando necessário". Antes, toda resposta começava com "Senhor, …"."""

from __future__ import annotations

import pytest

from jarvis.services import cerebro_claude, persona
from jarvis.services import neural_speaker as ns
from tests.fakes import FakeSpeaker


@pytest.fixture()
def chefe(monkeypatch):
    monkeypatch.setitem(persona._ESTADO, "tratamento", "Chefe")
    persona.zerar_tratamento()
    yield
    persona.zerar_tratamento()


def test_tira_o_vocativo_e_arruma_a_frase(chefe):
    assert persona.tirar_tratamento("Chefe, o dólar tá em cinco e setenta.") == "O dólar tá em cinco e setenta."
    assert persona.tirar_tratamento("Feito, chefe.") == "Feito."
    assert persona.tirar_tratamento("Pois não, Chefe?") == "Pois não?"
    assert persona.tirar_tratamento("Tudo ótimo, Senhor, obrigado.") == "Tudo ótimo, obrigado."   # frase antiga
    assert persona.tirar_tratamento("O chefe de cozinha chegou.") == "O chefe de cozinha chegou."  # não é vocativo
    assert persona.tirar_tratamento("E o senhor, como está?") == "E o senhor, como está?"          # pronome fica
    dois = "Chefe, o dólar tá em cinco. Chefe, em São Paulo faz vinte graus."
    assert persona.tirar_tratamento(dois, manter_primeiro=True) == "Chefe, o dólar tá em cinco. Em São Paulo faz vinte graus."
    assert persona.tirar_tratamento("Abrindo agora, senhor.", manter_primeiro=True) == "Abrindo agora, Chefe."


def test_chama_no_maximo_uma_vez_a_cada_tres_minutos(chefe):
    assert persona.dosar_fala("Chefe, o dólar subiu.", agora=0) == "Chefe, o dólar subiu."
    assert persona.dosar_fala("Sim, chefe.", agora=30) == "Sim."
    assert persona.dosar_fala("Chefe, em São Paulo faz sol.", agora=170) == "Em São Paulo faz sol."
    assert persona.dosar_fala("Chefe, chegou um lead.", agora=181) == "Chefe, chegou um lead."
    assert persona.dosar_fala("O euro caiu.", agora=200) == "O euro caiu."


def test_tres_respostas_seguidas_so_a_primeira_chama_de_chefe(chefe, monkeypatch):
    sp = ns.NeuralSpeaker(fallback=FakeSpeaker(), on_start=lambda: None, on_end=lambda: None)
    falado = []
    monkeypatch.setattr(ns, "play_mp3_native", lambda arquivo, stop_event=None, max_wait=16.0: True)
    monkeypatch.setattr(ns.voice_tuning, "CONFIG", {**ns.voice_tuning.CONFIG, "fala_por_frases": False})
    monkeypatch.setattr(sp, "_preparar", lambda pedaco: falado.append(pedaco) or None)
    for resposta in ("Chefe, o dólar tá em cinco e setenta e oito.", "Chefe, são duas e quarenta.",
                     "Chefe, em São Paulo faz vinte e dois graus."):
        sp.say(resposta)
    assert falado == ["Chefe, o dólar tá em cinco e setenta e oito.", "São duas e quarenta.",
                      "Em São Paulo faz vinte e dois graus."]


def test_falas_prontas_tem_a_versao_sem_o_tratamento(chefe):
    prontas = persona.frases_prontas()
    assert "Pois não, Chefe?" in prontas and "Pois não?" in prontas
    assert "Boa tarde, Chefe." in prontas and "Boa tarde." in prontas
    assert not any("Chefe" in f for f in persona._ESPERA + persona._PENSANDO)


def test_cerebro_nao_manda_chamar_de_chefe_em_toda_resposta():
    lembrete = cerebro_claude.lembrete("Chefe")
    assert "Trate-o por" not in lembrete and "só se for natural" in lembrete and "no máximo uma vez" in lembrete
    regras = persona.REGRAS_JARVIS
    assert "Nunca em toda resposta" in regras and "não repita" in regras and "Fale como uma pessoa de verdade" in regras


def test_cerebro_sabe_a_hora_sem_rodar_comando():
    from datetime import datetime
    assert cerebro_claude.agora_por_extenso(datetime(2026, 12, 16, 14, 58)) == "quarta-feira, 16 de dezembro de 2026, 14:58"
    assert "[agora: " in cerebro_claude.lembrete("Chefe")
    assert "não rode comando para isso" in cerebro_claude.FERRAMENTAS


def test_pergunta_de_clima_ja_vai_com_os_dados(monkeypatch, chefe):
    from jarvis.services import weather_service
    monkeypatch.setattr(weather_service.WeatherService, "get_current_weather",
                        lambda self, city=None: f"Chefe, faz 22 graus em {city or 'São Paulo'} agora, parcialmente nublado.")
    monkeypatch.setattr(weather_service.WeatherService, "get_forecast", lambda self, city=None: "Chefe, amanhã chove.")
    dados = cerebro_claude.prebusca("qual o valor do dólar, que horas são e quantos graus faz em Curitiba agora?")
    assert "clima: Faz 22 graus em Curitiba agora, parcialmente nublado." in dados
    assert "clima: Amanhã chove." in cerebro_claude.prebusca("vai chover amanhã?")
    assert "clima" not in cerebro_claude.prebusca("quanto tempo falta pro almoço?")


def test_dois_pontos_nao_corta_a_fala_no_meio(monkeypatch):
    monkeypatch.setattr(ns.voice_tuning, "CONFIG", {**ns.voice_tuning.CONFIG, "fala_por_frases": True})
    texto = ("Um buraco negro prende até a luz. A borda dele se chama horizonte de eventos: passou dali, não tem volta. "
             "O resto é mistério.")
    assert ns.NeuralSpeaker._pedacos(texto) == ["Um buraco negro prende até a luz.",
                                                "A borda dele se chama horizonte de eventos: passou dali, não tem volta. O resto é mistério."]


def test_prebusca_respeita_o_prazo(monkeypatch):
    import time

    def lenta(_t):
        time.sleep(1.5)
        return "chegou tarde"
    monkeypatch.setattr(cerebro_claude, "_gatilhos", lambda: [
        ("clima", frozenset({"graus"}), lenta),
        ("mercado", frozenset({"dolar"}), lambda _t: "O dólar está em cinco reais."),
    ])
    inicio = time.monotonic()
    dados = cerebro_claude.prebusca("dólar e graus agora", prazo=0.3)
    assert time.monotonic() - inicio < 0.8               # antes: esperava a lenta (1,5 s)
    assert "mercado: O dólar está em cinco reais." in dados and "chegou tarde" not in dados
