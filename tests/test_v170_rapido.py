"""v1.7.0 — resposta rápida: 1ª frase do Claude sai na voz antes do resto, fila de respostas,
ordem garantida da fala, perguntas coladas e tempo de resposta."""

from __future__ import annotations

import io
import json
import threading
import time
from pathlib import Path

import pytest

from jarvis.services import cerebro_claude as cc
from jarvis.services import neural_speaker as ns
from jarvis.services import tempo_resposta
from tests.fakes import FakeSpeaker


# ------------------------------------------------------------- 1ª frase
def test_primeira_frase_so_sai_completa_e_com_tamanho_minimo():
    assert cc.primeira_frase("Senhor, o Brasil venceu") is None          # ainda chegando
    assert cc.primeira_frase("Senhor, o Brasil venceu.") is None         # falta o espaço depois do ponto
    assert cc.primeira_frase("Senhor, o Brasil venceu. Fo") == "Senhor, o Brasil venceu."
    assert cc.primeira_frase("Sim. Claro, Senhor, já vejo. E") == "Sim. Claro, Senhor, já vejo."
    assert cc.primeira_frase("O dólar está em R$ 5,76 hoje? Sim") == "O dólar está em R$ 5,76 hoje?"


class _Proc:
    """Processo do Claude de mentira: devolve as linhas de stream-json dadas."""

    def __init__(self, linhas):
        self.stdout = io.StringIO("".join(json.dumps(l) + "\n" for l in linhas))
        self.stderr = io.StringIO("")

    def poll(self):
        return None


def _delta(texto):
    return {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": texto}}}


def test_sessao_antecipa_a_primeira_frase_e_entrega_o_texto_inteiro():
    s = cc.SessaoClaude(claude="claude.exe")
    antecipadas, avisos = [], []
    turno = cc._Turno(ao_avisar=avisos.append, ao_antecipar=antecipadas.append)
    s.turno = turno
    linhas = [
        {"type": "stream_event", "event": {"type": "message_start"}},
        {"type": "stream_event", "event": {"type": "content_block_start", "content_block": {"type": "text"}}},
        _delta("Senhor, o Bra"), _delta("sil venceu a final. "), _delta("Foi dois a zero."),
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Senhor, o Brasil venceu a final. Foi dois a zero."}]}},
        {"type": "stream_event", "event": {"type": "message_delta", "delta": {"stop_reason": "end_turn"}}},
        {"type": "result", "result": "Senhor, o Brasil venceu a final. Foi dois a zero."},
    ]
    s._ler_saida(_Proc(linhas))
    assert antecipadas == ["Senhor, o Brasil venceu a final."]
    assert turno.fila.get_nowait()["result"] == "Senhor, o Brasil venceu a final. Foi dois a zero."
    turno.avisar()                       # o prazo estourou depois: não fala "um instante" por cima
    assert avisos == []


def test_texto_antes_da_ferramenta_vira_o_aviso_rapido_sem_repetir():
    s = cc.SessaoClaude(claude="claude.exe")
    antecipadas, avisos = [], []
    s.turno = turno = cc._Turno(ao_avisar=avisos.append, ao_antecipar=antecipadas.append)
    linhas = [
        {"type": "stream_event", "event": {"type": "message_start"}},
        _delta("Vou verificar os serviços, Senhor. "),
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Vou verificar os serviços, Senhor."},
                                                      {"type": "tool_use", "name": "PowerShell", "input": {"command": "x"}}]}},
    ]
    s._ler_saida(_Proc(linhas))
    time.sleep(cc.ESPERA_AVISO + 0.2)
    assert antecipadas == ["Vou verificar os serviços, Senhor."]
    assert avisos == []
    assert turno.antecipou


class _SessaoAnotada:
    modelo, esforco, modelo_real = "sonnet", "low", "claude-sonnet-5-5"

    def __init__(self):
        self.kwargs = {}

    def disponivel(self):
        return True

    def perguntar(self, texto, **k):
        self.kwargs = k
        k["ao_antecipar"]("**Senhor**, tudo em ordem.")
        return {"result": "Senhor, tudo em ordem. E por aí?"}


def test_agente_passa_prazo_de_um_e_dois_segundos_e_limpa_a_frase_antecipada(monkeypatch):
    monkeypatch.setattr(cc, "prebusca", lambda texto, prazo=8.0: "")
    falas = []
    sessao = _SessaoAnotada()
    a = cc.AgenteClaude(sessao, None, ao_antecipar=falas.append)
    assert a.handle("tudo bem?") == "Senhor, tudo em ordem. E por aí?"
    assert falas == ["Senhor, tudo em ordem."]
    assert 0.2 <= sessao.kwargs["aviso_apos"] <= cc.PRAZO_PRIMEIRA_FALA


# ------------------------------------------------------------- voz
class _Voz:
    """NeuralSpeaker com a síntese e o player de mentira (registra o que tocou)."""

    def __init__(self, monkeypatch, demora_sintese=0.0, demora_toque=0.05):
        self.tocou: list[str] = []
        self.inicios = 0
        self.sp = ns.NeuralSpeaker(fallback=FakeSpeaker(), on_start=self._inicio, on_end=lambda: None)

        def preparar(pedaco):
            time.sleep(demora_sintese)
            return Path(pedaco)

        def tocar(arquivo, stop_event=None, max_wait=16.0):
            fim = time.monotonic() + demora_toque
            while time.monotonic() < fim:
                if stop_event is not None and stop_event.is_set():
                    return True
                time.sleep(0.005)
            self.tocou.append(str(arquivo))
            return True

        monkeypatch.setattr(self.sp, "_preparar", preparar)
        monkeypatch.setattr(ns, "play_mp3_native", tocar)
        monkeypatch.setattr(ns.voice_tuning, "CONFIG", {**ns.voice_tuning.CONFIG, "fala_por_frases": False})

    def _inicio(self):
        self.inicios += 1


def test_resposta_inteira_nao_repete_o_comeco_ja_falado(monkeypatch):
    v = _Voz(monkeypatch)
    v.sp.antecipar("Senhor, o Brasil venceu a final.")
    v.sp.say("Senhor, o Brasil venceu a final. Foi dois a zero, com gols do Ronaldo.")
    assert v.tocou == ["Senhor, o Brasil venceu a final.", "Foi dois a zero, com gols do Ronaldo."]


def test_resposta_de_uma_frase_so_toca_uma_vez(monkeypatch):
    v = _Voz(monkeypatch)
    v.sp.antecipar("Tudo em ordem, Senhor.")
    v.sp.say("Tudo em ordem, Senhor.")
    time.sleep(0.15)
    assert v.tocou == ["Tudo em ordem, Senhor."]


def test_parar_no_meio_corta_tambem_o_resto(monkeypatch):
    v = _Voz(monkeypatch, demora_toque=0.4)
    v.sp.antecipar("Senhor, vou contar uma história longa.")
    final = threading.Thread(target=v.sp.say, args=("Senhor, vou contar uma história longa. Era uma vez um robô.",))
    final.start()
    time.sleep(0.1)
    v.sp.stop()                           # espaço / "Jarvis, pare"
    final.join(2)
    assert "Era uma vez um robô." not in v.tocou


def test_aviso_pedido_antes_toca_antes_da_resposta(monkeypatch):
    v = _Voz(monkeypatch, demora_sintese=0.05)
    v.sp.dizer_sem_esperar("Um instante, Senhor.")
    v.sp.say("O n8n está no ar, Senhor.")
    time.sleep(0.2)
    # 16/12: o "Senhor" já saiu no aviso; a resposta logo depois vem sem ele (como uma pessoa fala)
    assert v.tocou == ["Um instante, Senhor.", "O n8n está no ar."]


def test_fila_toca_na_ordem_e_ja_gera_a_proxima(monkeypatch):
    v = _Voz(monkeypatch, demora_sintese=0.1, demora_toque=0.1)
    v.sp.iniciar_fila()
    inicio = time.monotonic()
    v.sp.falar_em_fila("São dez e trinta, Senhor.")
    v.sp.falar_em_fila("O dólar está em cinco reais, Senhor.")
    v.sp.antecipar("Em São Paulo faz vinte graus.")
    v.sp.falar_em_fila("Em São Paulo faz vinte graus. Com chuva fraca, Senhor.")
    assert time.monotonic() - inicio < 0.05          # falar_em_fila não espera a voz
    v.sp.terminar_fila()
    # 16/12: o tratamento sai só na 1ª resposta (no máximo a cada 3 min)
    assert v.tocou == ["São dez e trinta, Senhor.", "O dólar está em cinco reais.",
                       "Em São Paulo faz vinte graus.", "Com chuva fraca."]


def test_tirar_prefixo_compara_palavra_por_palavra():
    assert ns.tirar_prefixo("Senhor, o dólar está em 5 reais. E o euro em 6.", "Senhor, o dólar está em 5 reais.") == "E o euro em 6."
    assert ns.tirar_prefixo("Outra coisa, Senhor.", "Senhor, o dólar.") is None
    assert ns.tirar_prefixo("Tudo certo.", "Tudo certo.") == ""


# ------------------------------------------------------------- tempo
def test_tempo_de_resposta_soma_pausa_transcricao_e_voz():
    tempo_resposta.esquecer()
    tempo_resposta.frase_fechada(0.9, agora=100.0)
    tempo_resposta.transcricao(100.0, fim=100.8)
    assert tempo_resposta.voz_comecou(agora=102.0) == pytest.approx(0.9 + 0.8 + 1.2)
    assert tempo_resposta.voz_comecou(agora=103.0) is None       # só mede a 1ª voz do pedido


# ------------------------------------------------------------- perguntas e clima
def test_perguntas_coladas_sem_ligacao_sao_separadas():
    from jarvis.commands import build_registry
    from jarvis.services.perguntas import dividir
    r = build_registry()
    pedidos = dividir("Que horas são qual é o valor do dólar e quantos graus está em São Paulo", r.find)
    assert [r.find(p).name for p in pedidos] == ["hora", "mercado", "clima_atual"]
    assert dividir("quanto custa o que você falou", r.find) == ["quanto custa o que você falou"]
    assert len(dividir("qual é o valor do dólar quanto está o euro", r.find)) == 1


def test_como_vai_o_tempo_e_previsao_nao_papo():
    from jarvis.commands import build_registry
    r = build_registry()
    assert r.find("como vai o tempo amanhã").name == "previsao_tempo"
    assert r.find("como vai você").name == "como_vai"


def test_clima_curto_no_estilo_jarvis(monkeypatch):
    from jarvis.services import persona, weather_service as ws
    monkeypatch.setitem(persona._ESTADO, "estilo", "jarvis")
    dados = {"current_condition": [{"temp_C": "25", "FeelsLikeC": "27", "humidity": "79", "lang_pt": [{"value": "Chuva fraca"}]}],
             "weather": [{}, {"maxtempC": "24", "mintempC": "20", "hourly": [{}, {}, {}, {}, {"lang_pt": [{"value": "Nublado"}]}]}]}
    monkeypatch.setattr(ws, "_dados", lambda cidade: dados)
    w = ws.WeatherService()
    assert w.get_current_weather("São Paulo") == "Senhor, faz 25 graus em São Paulo agora, chuva fraca."
    assert w.get_forecast("São Paulo") == "Senhor, amanhã em São Paulo a máxima é 24 e a mínima 20 graus, nublado."


# ------------------------------------------------------------- meta dos 3 s
def test_primeira_frase_corta_no_dois_pontos_quando_ja_tem_corpo():
    assert cc.primeira_frase("Senhor, em Vênus um dia dura mais que um ano: o planeta") == \
        "Senhor, em Vênus um dia dura mais que um ano:"
    assert cc.primeira_frase("Senhor, o Brasil: venceu") is None              # curto demais para cortar
    assert cc.primeira_frase("Tudo ótimo, Senhor — e o senhor? Eu") == "Tudo ótimo, Senhor — e o senhor?"


def test_prazo_da_primeira_voz_desconta_pausa_e_transcricao():
    tempo_resposta.esquecer()
    assert tempo_resposta.prazo_primeira_voz() is None                       # sem pedido falado
    tempo_resposta.frase_fechada(0.9, agora=100.0)
    tempo_resposta.transcricao(100.0, fim=100.8)
    assert tempo_resposta.prazo_primeira_voz() == pytest.approx(100.8 + 3.0 - 1.7 - tempo_resposta.FOLGA_S)
    tempo_resposta.esquecer()


def _fala_curta_no_cache(v, monkeypatch, tmp_path):
    from jarvis.services import persona
    arquivo = tmp_path / "vejamos.mp3"
    arquivo.write_bytes(b"mp3")
    monkeypatch.setattr(persona, "frase_pensando", lambda: "Vejamos.")
    monkeypatch.setattr(v.sp, "_get_cache_path", lambda texto: arquivo)
    return str(arquivo)


def test_voz_lenta_toca_a_fala_curta_no_prazo_dos_3_segundos(monkeypatch, tmp_path):
    v = _Voz(monkeypatch, demora_sintese=0.6)
    curta = _fala_curta_no_cache(v, monkeypatch, tmp_path)
    tempo_resposta.esquecer()
    agora = time.monotonic()
    tempo_resposta.frase_fechada(2.0, agora=agora - 1.0)                     # o prazo vence em ~0,1 s
    tempo_resposta.transcricao(agora - 0.95, fim=agora)
    v.sp.say("Senhor, a RAM é a memória rápida.")
    assert v.tocou == [curta, "Senhor, a RAM é a memória rápida."]
    assert v.inicios == 1                                                   # a esfera vira "falando" uma vez só


def test_voz_rapida_nao_toca_a_fala_curta(monkeypatch, tmp_path):
    v = _Voz(monkeypatch, demora_sintese=0.02)
    _fala_curta_no_cache(v, monkeypatch, tmp_path)
    tempo_resposta.esquecer()
    agora = time.monotonic()
    tempo_resposta.frase_fechada(0.9, agora=agora - 0.8)
    tempo_resposta.transcricao(agora - 0.8, fim=agora)
    v.sp.say("Senhor, a RAM é a memória rápida.")
    assert v.tocou == ["Senhor, a RAM é a memória rápida."]


def test_voz_rapida_falha_e_cai_no_edge_tts_normal(monkeypatch, tmp_path):
    from jarvis.speech import edge_rapido
    rapido = edge_rapido.EdgeRapido()
    rapido.desligado = True                                                  # sem laço = devolve None
    assert rapido.sintetizar("Senhor, teste.", "pt-BR-AntonioNeural", "+0%", "+0%", "+0Hz") is None


def test_fala_pedida_depois_do_prazo_e_ja_no_cache_nao_ganha_fala_curta(monkeypatch, tmp_path):
    v = _Voz(monkeypatch, demora_sintese=0.02)
    _fala_curta_no_cache(v, monkeypatch, tmp_path)
    tempo_resposta.esquecer()
    agora = time.monotonic()
    tempo_resposta.frase_fechada(2.5, agora=agora - 3.0)                     # o prazo venceu há ~2 s
    tempo_resposta.transcricao(agora - 2.9, fim=agora - 2.0)
    v.sp.say("Vejamos.")
    assert v.tocou == ["Vejamos."]
    tempo_resposta.esquecer()
