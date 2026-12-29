"""v1.7.0 — Claude no limite do plano: a reserva responde com prazo (sem os 90 s de silêncio de
16/12, quando o Gemini sobrecarregado segurava 45 s por modelo) e o Senhor fica sabendo até quando."""

from __future__ import annotations

import time
from datetime import datetime

from jarvis.services import cerebro_claude as cc
from jarvis.services import pc_agent as pa
from jarvis.services import tempo_resposta
from jarvis.services.model_router import ModelRouter, classify_failure
from jarvis.services.pc_agent import PCAgent
from jarvis.services.pc_tools import PCToolbox

LIMITE = "You've hit your 5-hour limit · resets 1:40pm (America/Sao_Paulo)"


# ------------------------------------------------------------- hora em que o limite zera
def test_le_a_hora_em_que_o_limite_do_plano_volta():
    agora = datetime(2026, 12, 16, 12, 31, 24)
    assert cc.segundos_ate_voltar(LIMITE, agora) == (13 * 3600 + 40 * 60) - (12 * 3600 + 31 * 60 + 24)
    assert cc.segundos_ate_voltar("resets 12am", agora) == (24 * 3600) - (12 * 3600 + 31 * 60 + 24)
    assert cc.segundos_ate_voltar("resets 9 AM", agora) > 20 * 3600            # amanhã
    assert cc.segundos_ate_voltar("Claude usage limit reached", agora) is None
    assert cc.segundos_ate_voltar("resets 25:00", agora) is None
    # a hora acabou de passar e o Claude ainda diz "limite": tenta de novo logo, não amanhã
    assert cc.segundos_ate_voltar(LIMITE, datetime(2026, 12, 16, 13, 41, 0)) == 300


def test_504_e_estouro_de_prazo_contam_como_sobrecarga():
    assert classify_failure("504 DEADLINE_EXCEEDED. Deadline expired before operation could complete.") == "busy"
    assert classify_failure("The read operation timed out") == "busy"


# ------------------------------------------------------------- reserva com prazo
class _Backend:
    name, model, label = "Ollama", "llama3.2:3b", "Ollama (llama3.2:3b)"

    def __init__(self, resposta="Senhor, resposta do PC."):
        self.resposta = resposta
        self.timeout = 120.0
        self.timeouts_usados = []
        self.aquecido = False

    def alive(self):
        return True

    def warm_up(self):
        self.aquecido = True

    def chat(self, messages, tools):
        self.timeouts_usados.append(self.timeout)
        return {"content": self.resposta}


class _GeminiSobrecarregado:
    def __init__(self, demora=0.0):
        self.models = self
        self.demora = demora
        self.chamadas = []

    def generate_content(self, model, contents, config):
        self.chamadas.append((model, config.http_options.timeout))
        time.sleep(self.demora)
        raise RuntimeError("504 DEADLINE_EXCEEDED. Deadline expired before operation could complete.")


def test_pedido_falado_limita_cada_modelo_do_gemini_e_cai_na_reserva_do_pc():
    gemini, pc = _GeminiSobrecarregado(), _Backend()
    agente = PCAgent(gemini, PCToolbox(), ModelRouter("rapido", ("forte1", "forte2", "forte3")), backends=[pc])
    assert agente.handle("me explique o que é memória RAM", prazo_s=14.0) == "Senhor, resposta do PC."
    assert gemini.chamadas and all(ms <= pa.GEMINI_POR_TENTATIVA_S * 1000 for _, ms in gemini.chamadas)
    assert pc.timeouts_usados[0] <= 14.0 and pc.timeout == 120.0              # prazo só no 1º pedido


def test_prazo_estourado_para_de_trocar_de_modelo(monkeypatch):
    monkeypatch.setattr(pa, "SOBRA_LOCAL_S", 0.3)
    monkeypatch.setattr(pa, "FOLGA_MINIMA_S", 0.05)
    monkeypatch.setattr(pa, "GEMINI_TENTATIVA_MIN_S", 0.1)
    gemini, pc = _GeminiSobrecarregado(demora=0.25), _Backend()
    agente = PCAgent(gemini, PCToolbox(), ModelRouter("rapido", ("forte1", "forte2", "forte3")), backends=[pc])
    inicio = time.monotonic()
    assert agente.handle("me explique o que é memória RAM", prazo_s=0.8) == "Senhor, resposta do PC."
    assert len(gemini.chamadas) < 4                                           # não tentou os 4 modelos
    assert time.monotonic() - inicio < 1.2


def test_sem_prazo_o_agente_segue_como_antes():
    gemini, pc = _GeminiSobrecarregado(), _Backend()
    agente = PCAgent(gemini, PCToolbox(), ModelRouter("rapido", ()), backends=[pc])
    assert agente.handle("oi") == "Senhor, resposta do PC."
    assert gemini.chamadas[0][1] == pa.REQUEST_TIMEOUT_MS and pc.timeouts_usados == [120.0]


# ------------------------------------------------------------- Claude no limite
class _Sessao:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.modelo, self.modelo_real, self.esforco = "sonnet", "", "low"

    def disponivel(self):
        return True

    def vivo(self):
        return True

    def perguntar(self, texto, **_k):
        return self.respostas.pop(0)


class _ReservaComPrazo:
    enabled = True
    last_model = "gemini-3.5-flash-lite"

    def __init__(self, resposta="Resposta da reserva.", demora=0.0):
        self.resposta, self.demora = resposta, demora
        self.prazos = []
        self.aquecida = False
        self.avisada = False

    def handle(self, u, force_deep=False, prazo_s=None):
        self.prazos.append(prazo_s)
        time.sleep(self.demora)
        return self.resposta

    def aquecer_reservas(self):
        self.aquecida = True

    def avisou(self):
        self.avisada = True

    def has_pending(self):
        return False


def test_limite_do_plano_pausa_ate_a_hora_avisa_uma_vez_e_usa_a_reserva_com_prazo():
    falas, reserva = [], _ReservaComPrazo()
    relogio = [1000.0]
    a = cc.AgenteClaude(_Sessao([{"is_error": True, "result": LIMITE}]), reserva,
                        ao_avisar=falas.append, relogio=lambda: relogio[0])
    assert a.handle("tudo bem?") == "Resposta da reserva."
    assert reserva.prazos == [cc.PRAZO_RESERVA_S] and reserva.aquecida
    assert len(falas) == 1 and "limite" in falas[0] and "Sigo pela reserva" in falas[0]
    assert not a.cerebro_ok() and "limite do plano até" in a.status_text()
    assert a.handle("e agora?") == "Resposta da reserva." and len(falas) == 1   # não tenta o Claude de novo
    relogio[0] += 25 * 3600
    assert a.cerebro_ok()                                                        # passou da hora: volta ao Claude


def test_nenhuma_ia_no_prazo_avisa_em_vez_de_cair_no_caminho_antigo():
    a = cc.AgenteClaude(_Sessao([{"is_error": True, "result": "Claude usage limit reached"}]),
                        _ReservaComPrazo(resposta=None))
    resposta = a.handle("me explique o chá de cravo")
    assert resposta.startswith("Perdão, Senhor") and "congestionadas" in resposta


def test_reserva_lenta_ganha_a_fala_curta_aos_3_segundos(monkeypatch):
    from jarvis.services import persona
    monkeypatch.setattr(persona, "frase_pensando", lambda: "Vejamos.")
    tempo_resposta.esquecer()
    agora = time.monotonic()
    tempo_resposta.frase_fechada(2.0, agora=agora - 1.0)                       # o prazo vence em ~0,15 s
    tempo_resposta.transcricao(agora - 0.95, fim=agora)
    falas, reserva = [], _ReservaComPrazo(demora=0.5)
    a = cc.AgenteClaude(_Sessao([{"is_error": True, "result": "Claude usage limit reached"}]), reserva,
                        ao_avisar=falas.append)
    try:
        assert a.handle("me explique o chá de cravo") == "Resposta da reserva."
        assert falas == ["Vejamos."] and reserva.avisada
    finally:
        tempo_resposta.esquecer()


def test_reserva_rapida_nao_ganha_fala_curta(monkeypatch):
    tempo_resposta.esquecer()
    agora = time.monotonic()
    tempo_resposta.frase_fechada(0.9, agora=agora)
    tempo_resposta.transcricao(agora, fim=agora)                                # prazo em ~2 s
    falas = []
    a = cc.AgenteClaude(_Sessao([{"is_error": True, "result": "Claude usage limit reached"}]),
                        _ReservaComPrazo(), ao_avisar=falas.append)
    try:
        assert a.handle("oi") == "Resposta da reserva."
        time.sleep(0.05)
        assert falas == []
    finally:
        tempo_resposta.esquecer()
