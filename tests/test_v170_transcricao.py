"""v1.7.0 (16/12) — transcrição: a 2ª camada do Google entra na disputa quando a 1ª demora.

Nas falas do Ken a transcrição levou 2,0 s na mediana e 6,8 s no pior caso: a 2ª camada só começava depois de
a 1ª desistir (2,8 s). Agora ela começa junto quando a 1ª passa de ~1 s, e vale a que responder primeiro."""

from __future__ import annotations

import time

import speech_recognition as sr

from jarvis.speech import transcriber as tr


def _audio(segundos: float = 1.0) -> sr.AudioData:
    return sr.AudioData(b"\x00\x01" * int(16000 * segundos), 16000, 2)


def _transcritor(monkeypatch, camada1, camada2):
    t = tr.MultiEngineTranscriber(sr.Recognizer(), gemini=None)
    chamadas = []
    monkeypatch.setattr(t, "_transcribe_https_l16", lambda a: chamadas.append(1) or camada1())
    monkeypatch.setattr(t, "_transcribe_google_https", lambda a: chamadas.append(2) or camada2())
    from jarvis.speech import voice_tuning
    monkeypatch.setattr(voice_tuning, "limpar_audio", lambda a: a)
    return t, chamadas


def test_primeira_camada_rapida_nao_chama_a_segunda(monkeypatch):
    t, chamadas = _transcritor(monkeypatch, lambda: "jarvis que horas são", lambda: "outra")
    assert t.transcribe(_audio()) == ("jarvis que horas são", "Google-HTTPS-Direct")
    assert chamadas == [1]


def test_primeira_camada_lenta_a_segunda_responde_antes(monkeypatch):
    def lenta():
        time.sleep(2.5)
        return "atrasada"
    t, chamadas = _transcritor(monkeypatch, lenta, lambda: "jarvis qual o dólar")
    inicio = time.monotonic()
    texto, motor = t.transcribe(_audio(1.0))
    gasto = time.monotonic() - inicio
    assert (texto, motor) == ("jarvis qual o dólar", "Google-STT")
    assert gasto < 1.6, gasto                          # antes: 2,5 s da 1ª + a 2ª depois
    assert sorted(chamadas) == [1, 2]


def test_primeira_volta_vazia_tenta_a_segunda_na_hora(monkeypatch):
    t, chamadas = _transcritor(monkeypatch, lambda: None, lambda: "jarvis bom dia")
    inicio = time.monotonic()
    assert t.transcribe(_audio()) == ("jarvis bom dia", "Google-STT")
    assert time.monotonic() - inicio < 0.5 and chamadas == [1, 2]


def test_ruido_sem_palavra_continua_vazio(monkeypatch):
    t, _ = _transcritor(monkeypatch, lambda: None, lambda: None)
    assert t.transcribe(_audio()) == (None, "None")
    assert t.last_failure_kind == "vazio"


def test_frase_longa_espera_um_pouco_mais_antes_da_segunda(monkeypatch):
    def um_segundo_e_meio():
        time.sleep(1.5)
        return "frase longa entendida"
    t, chamadas = _transcritor(monkeypatch, um_segundo_e_meio, lambda: "não devia ser usada")
    assert t.transcribe(_audio(8.0)) == ("frase longa entendida", "Google-HTTPS-Direct")   # 1 + 0,12 x 8 = 1,96 s
    assert chamadas == [1]
