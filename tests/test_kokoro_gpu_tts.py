"""Testes TDD da voz neural GPU Kokoro-82M (cliente, cache, bloco único e fallback Piper)."""

from __future__ import annotations

import base64
import io
import json
import wave
from pathlib import Path

from jarvis.services import neural_speaker as ns
from jarvis.speech import kokoro_gpu_tts as kk
from jarvis.speech import voz_local
from tests.fakes import FakeSpeaker


def _valid_wav_b64() -> str:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x01" * 2400)
    return base64.b64encode(buf.getvalue()).decode("ascii")


class _FakeResp:
    def __init__(self, payload: dict) -> None:
        self._raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def test_kokoro_voice_catalog_speed_and_circuit_breaker(tmp_path: Path) -> None:
    kk.reset_breaker()
    assert kk.is_kokoro_voice("kokoro:pm_jarvis") is True
    assert kk.is_kokoro_voice("kokoro:pm_alex") is True
    assert kk.is_kokoro_voice("pt_BR-cadu-medium") is False
    assert 0.95 <= kk.velocidade_para_speed(168) <= 1.08

    # Sucesso grava WAV atômico válido
    out = tmp_path / "fala.wav"
    payload = {"ok": True, "wav_base64": _valid_wav_b64(), "taxa": 24000}
    assert kk.sintetizar("Oi Chefe!", out, voz="kokoro:pm_jarvis", opener=lambda _r, timeout=8: _FakeResp(payload))
    assert out.exists() and out.stat().st_size > 100

    # Falha de rede dispara circuit-breaker (próxima chamada não tenta rede)
    calls = 0

    def offline(_r, timeout=8):
        nonlocal calls
        calls += 1
        raise OSError("agencia offline")

    assert kk.sintetizar("Teste", tmp_path / "off.wav", opener=offline) is False
    assert not kk.is_available()
    assert kk.sintetizar("Teste", tmp_path / "off2.wav", opener=offline) is False
    assert calls == 1
    kk.reset_breaker()


def test_neural_speaker_prefers_kokoro_single_block_and_falls_back_to_piper(monkeypatch, tmp_path: Path) -> None:
    kk.reset_breaker()
    played: list[Path] = []
    kokoro_calls: list[str] = []
    piper_calls: list[str] = []

    sp = ns.NeuralSpeaker(fallback=FakeSpeaker(), on_start=lambda: None, on_end=lambda: None)
    monkeypatch.setattr(ns, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(ns, "play_mp3_native", lambda arq, stop_event=None, max_wait=16.0: played.append(arq) or True)
    monkeypatch.setattr(ns.voice_tuning, "CONFIG", {
        **ns.voice_tuning.CONFIG,
        "provedor": "local",
        "voz_local": "kokoro:pm_jarvis",
        "fala_por_frases": True,
    })
    monkeypatch.setattr(voz_local, "disponivel", lambda voz=None: True)

    def fake_kk(texto, destino, **k):
        kokoro_calls.append(texto)
        Path(destino).write_bytes(b"RIFF" + b"\x00" * 80)
        return True

    def fake_piper(texto, destino, **k):
        piper_calls.append(texto)
        Path(destino).write_bytes(b"RIFF" + b"\x00" * 80)
        return True

    monkeypatch.setattr(kk, "sintetizar", fake_kk)
    monkeypatch.setattr(voz_local, "sintetizar", fake_piper)

    assert "RTX 4060" in sp.get_voice()
    # Resposta curta de 2 frases sai num único bloco contínuo no Kokoro GPU (zero costura!)
    sp.say("Boa tarde, Chefe! Tudo tranquilo por aqui.")
    assert len(kokoro_calls) == 1 and piper_calls == []
    assert played and played[0].name.startswith("tts_kk_")

    # Se o Kokoro falhar, cai limpo pro Piper CPU sem quebrar
    monkeypatch.setattr(kk, "sintetizar", lambda *a, **k: False)
    sp.say("Fallback para o Piper.")
    assert len(piper_calls) == 1
    assert played[-1].name.startswith("tts_lc_")
