"""Testes TDD do pipeline sub-1s (Whisper GPU local, VAD/wake, Piper 2T, winsound, agentes e Espaço)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import MagicMock

import speech_recognition as sr

from jarvis.services import cerebro_claude as cc
from jarvis.services import persona
from jarvis.services.model_router import ModelRouter
from jarvis.services.pc_agent import OpenAICompatBackend, PCAgent
from jarvis.services.pc_tools import PCToolbox
from jarvis.speech import local_whisper_stt as lws
from jarvis.speech import transcriber as tr
from jarvis.speech import vad_recorder as vr
from jarvis.speech.listener import is_truncated_utterance


class _FakeResp:
    def __init__(self, payload: dict) -> None:
        self._raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def _audio(seconds: float = 0.5) -> sr.AudioData:
    return sr.AudioData(b"\x01\x02" * int(16000 * seconds), 16000, 2)


def test_local_whisper_stt_success_hallucination_and_breaker() -> None:
    lws.reset_breaker()
    captured: list[dict] = []

    def ok_opener(req, timeout=2.0):
        captured.append(json.loads(req.data.decode("utf-8")))
        return _FakeResp({"ok": True, "texto": "Jarvis que horas são"})

    text, engine = lws.transcribe_audio(_audio(), opener=ok_opener)
    assert (text, engine) == ("Jarvis que horas são", "Whisper-GPU")
    assert captured[0]["mimetype"] == "audio/wav" and captured[0]["rapido"] is True

    # Alucinação clássica de legenda em silêncio é descartada:
    hall_text, _ = lws.transcribe_audio(
        _audio(),
        opener=lambda _r, timeout=2.0: _FakeResp({"ok": True, "texto": "Legendas pela comunidade Amara.org"}),
    )
    assert hall_text is None

    # Falha de conexão ativa circuit-breaker (próxima chamada não trava nem tenta rede):
    calls = 0

    def broken(_r, timeout=2.0):
        nonlocal calls
        calls += 1
        raise OSError("agencia offline")

    assert lws.transcribe_audio(_audio(), opener=broken) == (None, "")
    assert not lws.is_available()
    assert lws.transcribe_audio(_audio(), opener=broken) == (None, "")
    assert calls == 1
    lws.reset_breaker()


def test_transcriber_uses_local_whisper_first_when_enabled(monkeypatch) -> None:
    t = tr.MultiEngineTranscriber(sr.Recognizer(), prefer_local_whisper=True)
    google_calls: list[int] = []
    monkeypatch.setattr(t, "_transcribe_https_l16", lambda _a: google_calls.append(1) or "google")
    monkeypatch.setattr(t, "_transcribe_google_https", lambda _a: google_calls.append(2) or "google2")
    from jarvis.speech import voice_tuning

    monkeypatch.setattr(voice_tuning, "limpar_audio", lambda a: a)
    monkeypatch.setattr(lws, "transcribe_audio", lambda _a: ("Jarvis abre o spotify", "Whisper-GPU"))

    assert t.transcribe(_audio()) == ("Jarvis abre o spotify", "Whisper-GPU")
    assert google_calls == []

    # Se o Whisper local voltar vazio, cai limpo pro Google:
    monkeypatch.setattr(lws, "transcribe_audio", lambda _a: (None, ""))
    assert t.transcribe(_audio()) == ("google", "Google-HTTPS-Direct")
    assert google_calls == [1]


def test_vad_leve_and_wake_word_variants_never_dropped() -> None:
    min_s, min_peak = vr.FILTROS_DE_AMBIENTE["leve"]
    assert min_s <= 0.10 and min_peak <= 1.4
    # Variações fonéticas soltas de "Jarvis" NÃO são descartadas como truncadas:
    for wake_variant in ("Jarvis", "Javis", "Jarves", "Jarviz", "Chaves", "Jarbas"):
        assert is_truncated_utterance(wake_variant) is False
    assert is_truncated_utterance("computador") is True


def test_agent_and_claude_first_speech_under_one_second() -> None:
    assert cc.PRAZO_PRIMEIRA_FALA <= 0.65

    # PCAgent dispara on_espera em < 1s se o backend demorar:
    cues: list[float] = []
    t0 = time.monotonic()

    class _SlowBackend:
        name = "Slow"
        label = "Slow (test)"
        model = "test"
        timeout = 10.0

        def alive(self) -> bool:
            return True

        def chat(self, _msgs, _tools):
            time.sleep(0.85)
            return {"content": "Resposta pronta."}

    agent = PCAgent(
        None,
        PCToolbox(),
        ModelRouter(),
        backends=[_SlowBackend()],
        on_espera=lambda: cues.append(time.monotonic() - t0),
        local_first=True,
    )
    ans = agent.handle("me explica um conceito novo")
    assert ans == "Resposta pronta."
    assert cues and cues[0] < 0.85


def test_persona_caches_friend_wake_phrases_and_space_app_js_wakes() -> None:
    from jarvis.services import stark_personality as sp

    cached = set(persona.frases_prontas())
    assert sp.FIRST_WAKE_RESPONSE in cached
    assert any(p in cached for p in sp.SUBSEQUENT_WAKE_RESPONSES)

    app_js = (Path(__file__).resolve().parents[1] / "jarvis" / "web_esfera" / "app.js").read_text(encoding="utf-8")
    assert "ativarPorToque" in app_js
    assert "post('/texto', { texto: 'jarvis' })" in app_js
    assert "120000" in app_js
