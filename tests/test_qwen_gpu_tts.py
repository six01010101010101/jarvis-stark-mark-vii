"""Testes TDD da voz humana HD Qwen3-TTS (streaming PCM em tempo real, cache e fallback Piper)."""

from __future__ import annotations

import io
import threading
from pathlib import Path

from jarvis.services import neural_speaker as ns
from jarvis.speech import qwen_gpu_tts as qw
from jarvis.speech import voz_local, wav_player
from tests.fakes import FakeSpeaker


class _FakeStreamResp:
    def __init__(self, pcm_bytes: bytes, rate: int = 24000) -> None:
        self._buf = io.BytesIO(pcm_bytes)
        self.headers = {"X-Audio-Rate": str(rate)}

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def close(self) -> None:
        self._buf.close()


def test_qwen_streaming_plays_realtime_triggers_first_audio_and_caches(monkeypatch, tmp_path: Path) -> None:
    qw.reset_breaker()
    assert qw.is_qwen_voice("qwen:jarvis") is True
    assert qw.is_qwen_voice("pt_BR-faber-medium") is False

    written: list[bytes] = []
    started: list[bool] = []

    class _FakeAudioStream:
        def is_active(self) -> bool:
            return True

        def write(self, data: bytes) -> None:
            written.append(data)

        def stop_stream(self) -> None:
            pass

        def close(self) -> None:
            pass

    player = wav_player.SmoothWavPlayer(output_rate=48000)
    player._stream = _FakeAudioStream()
    monkeypatch.setattr(wav_player, "get_player", lambda: player)

    pcm_24k = b"\x00\x02" * 4800  # 200 ms @ 24 kHz
    cache_out = tmp_path / "tts_qw_test.wav"
    ok = qw.falar_streaming(
        "Boa tarde, Chefe!",
        cache_out,
        on_first_audio=lambda: started.append(True),
        opener=lambda _r, timeout=14: _FakeStreamResp(pcm_24k, rate=24000),
    )
    assert ok is True
    assert started == [True]
    assert written
    assert cache_out.exists() and cache_out.stat().st_size > len(pcm_24k)


def test_qwen_breaker_and_neural_speaker_fallback_to_piper(monkeypatch, tmp_path: Path) -> None:
    qw.reset_breaker()
    played: list[Path] = []
    piper_calls: list[str] = []

    sp = ns.NeuralSpeaker(fallback=FakeSpeaker(), on_start=lambda: None, on_end=lambda: None)
    monkeypatch.setattr(ns, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(ns, "play_mp3_native", lambda arq, stop_event=None, max_wait=16.0: played.append(arq) or True)
    monkeypatch.setattr(ns.voice_tuning, "CONFIG", {
        **ns.voice_tuning.CONFIG,
        "provedor": "local",
        "voz_local": "qwen:jarvis",
    })
    monkeypatch.setattr(voz_local, "disponivel", lambda voz=None: True)

    def fake_piper(texto, destino, **k):
        piper_calls.append(texto)
        Path(destino).write_bytes(b"RIFF" + b"\x00" * 80)
        return True

    monkeypatch.setattr(voz_local, "sintetizar", fake_piper)
    assert "Qwen3-TTS" in sp.get_voice()

    # Se o streaming Qwen falhar (ex.: GPU ocupada), cai limpo para Piper CPU sem quebrar
    monkeypatch.setattr(qw, "falar_streaming", lambda *a, **k: False)
    monkeypatch.setattr(qw, "sintetizar", lambda *a, **k: False)
    sp.say("Reserva imediata funcionando.")
    assert piper_calls == ["Reserva imediata funcionando."]
    assert played and played[-1].name.startswith("tts_lc_")
    qw.reset_breaker()
