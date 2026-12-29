"""Testes TDD da humanização de voz (DSP, respiração entre frases, reamostragem 48 kHz e player)."""

from __future__ import annotations

import threading
import time
import wave
from pathlib import Path

import numpy as np
import pytest

from jarvis.speech import voice_dsp as dsp
from jarvis.speech import voice_tuning, voz_local
from jarvis.speech.wav_player import SmoothWavPlayer


def _sine_int16(freq: float, seconds: float, rate: int = 22050, amp: float = 0.6) -> np.ndarray:
    t = np.arange(int(rate * seconds), dtype=np.float32) / float(rate)
    return (np.sin(2.0 * np.pi * freq * t) * amp * 32767.0).astype("<i2")


def test_join_speech_chunks_inserts_pause_fades_and_keeps_bounds() -> None:
    c1 = _sine_int16(220.0, 0.30, 22050)
    c2 = _sine_int16(330.0, 0.30, 22050)
    t0 = time.monotonic()
    out = dsp.join_speech_chunks([c1, c2], 22050, pause_ms=170.0)
    elapsed_ms = (time.monotonic() - t0) * 1000.0
    assert elapsed_ms < 50.0
    assert out.dtype == np.dtype("<i2")
    # Duração final inclui os dois blocos + ~170 ms de respiração natural
    assert out.size > c1.size + c2.size + int(22050 * 0.14)
    # Bordas suavizadas (fade-in e fade-out próximos de 0, sem clique)
    assert abs(int(out[0])) < 300 and abs(int(out[-1])) < 300


def test_resample_pcm_converts_nonstandard_rate_to_48khz() -> None:
    raw = _sine_int16(200.0, 0.50, rate=20286).tobytes()
    out = dsp.resample_pcm(raw, src_rate=20286, dst_rate=48000)
    n_samples = len(out) // 2
    assert abs(n_samples - 24000) <= 5


def test_texto_para_fala_turns_dashes_into_natural_commas() -> None:
    assert " — " not in voice_tuning.texto_para_fala("Tudo certo — pode mandar")
    assert ", pode mandar" in voice_tuning.texto_para_fala("Tudo certo — pode mandar")


def test_smooth_wav_player_streams_resampled_chunks_and_stops_fast(tmp_path: Path) -> None:
    wav_file = tmp_path / "sample.wav"
    pcm = _sine_int16(240.0, 0.40, rate=20286)
    with wave.open(str(wav_file), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(20286)
        w.writeframes(pcm.tobytes())

    written: list[bytes] = []

    class _FakeStream:
        def is_active(self) -> bool:
            return True

        def write(self, data: bytes) -> None:
            written.append(data)

        def stop_stream(self) -> None:
            pass

        def close(self) -> None:
            pass

    player = SmoothWavPlayer(output_rate=48000)
    player._stream = _FakeStream()
    assert player.play_wav(wav_file) is True
    total_samples = sum(len(b) // 2 for b in written)
    # 0.40s @ 48 kHz = 19200 + 40 ms cauda (1920)
    assert total_samples >= 20500

    # Stop imediato interrompe no primeiro chunk com fade-out
    written.clear()
    stop_ev = threading.Event()
    stop_ev.set()
    assert player.play_wav(wav_file, stop_event=stop_ev) is True
    assert len(written) <= 1


@pytest.mark.skipif(not voz_local.disponivel(), reason="modelo local não instalado")
def test_humanized_piper_synthesis_stays_fast_and_valid(tmp_path: Path) -> None:
    voz_local.aquecer("pt_BR-cadu-medium")
    out = tmp_path / "humanized.wav"
    t0 = time.monotonic()
    ok = voz_local.sintetizar("Oi Chefe! Tudo certo por aqui. Como posso ajudar?", out, tom_hz=-6, velocidade=168)
    elapsed_ms = (time.monotonic() - t0) * 1000.0
    assert ok and out.exists() and out.stat().st_size > 10000
    assert elapsed_ms < 850.0, f"síntese demorou {elapsed_ms:.0f} ms"
