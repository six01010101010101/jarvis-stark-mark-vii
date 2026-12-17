"""Testes v1.3.0: correção definitiva do microfone (Workstream A).

Causa raiz reproduzida com dublês: a entrada WASAPI do aparelho (a que a
deduplicação da v1.2.1 prefere) recusa abertura mono/int16/16 kHz — só
aceita o formato nativo (48 kHz, 2 canais). A captura antiga forçava
mono; a nova abre nativo, converte para 16 kHz mono e, se uma entrada
recusar ou entregar silêncio, usa o mesmo aparelho físico via outra
host API, avisando.
"""

from __future__ import annotations

import math
import struct
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pyaudio
import pytest

from jarvis import diagnostics
from jarvis.speech.audio_stream import (
    AudioDeviceInfo,
    MicLevelMonitor,
    NativeMicrophone,
    candidate_entries,
    compute_rms,
    detect_microphone,
    float32_to_pcm16,
    host_api_alternatives,
    probe_device_signal,
    resample_pcm16,
    test_device_connectivity as check_connectivity,
)
from jarvis.speech.listener import GoogleSpeechListener

PA_INT16 = pyaudio.paInt16
PA_FLOAT32 = pyaudio.paFloat32

HOST_APIS = ["MME", "Windows DirectSound", "Windows WASAPI"]


def _raw_dgm() -> list[AudioDeviceInfo]:
    """O mesmo DGM físico em três host APIs (como o Windows enumera)."""
    return [
        AudioDeviceInfo(0, "DGM", 44100, 1, host_api="MME", is_default=True),
        AudioDeviceInfo(1, "DGM", 48000, 2, host_api="Windows DirectSound"),
        AudioDeviceInfo(2, "DGM", 48000, 2, host_api="Windows WASAPI"),
        AudioDeviceInfo(3, "Microphone Array (Realtek(R) Audio)", 48000, 2,
                        host_api="Windows WASAPI"),
    ]


class _FakeRawStream:
    def __init__(self, amplitude: int, channels: int, sample_format: int) -> None:
        self._amplitude = amplitude
        self._channels = channels
        self._format = sample_format
        self.closed = False

    def read(self, frames: int, exception_on_overflow: bool = False) -> bytes:
        if self._format == PA_FLOAT32:
            value = self._amplitude / 32767.0
            return struct.pack(f"<{frames * self._channels}f",
                               *([value] * frames * self._channels))
        return struct.pack(f"<{frames * self._channels}h",
                           *([self._amplitude] * frames * self._channels))

    def stop_stream(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


class _FakePyAudio:
    """PyAudio dublê com regras de abertura por índice de aparelho.

    ``rules[index](format, channels, rate) -> bool`` decide se a abertura
    é aceita; sem regra, aceita tudo. Registra todas as tentativas.
    """

    attempts: list[tuple[int | None, int, int, int]] = []

    def __init__(self, rules: dict | None = None, amplitude: int = 6000) -> None:
        self._rules = rules or {}
        self._amplitude = amplitude
        self.terminated = False
        self._devices = {
            d.index: d for d in _raw_dgm()
        }

    def get_device_count(self) -> int:
        return len(self._devices)

    def get_device_info_by_index(self, index: int) -> dict:
        dev = self._devices[index]
        return {
            "index": dev.index, "name": dev.name,
            "maxInputChannels": dev.channels,
            "defaultSampleRate": float(dev.sample_rate),
            "hostApi": HOST_APIS.index(dev.host_api) if dev.host_api in HOST_APIS else 0,
        }

    def get_default_input_device_info(self) -> dict:
        return self.get_device_info_by_index(0)

    def get_host_api_info_by_index(self, index: int) -> dict:
        return {"name": HOST_APIS[index]}

    def open(self, format: int, channels: int, rate: int, input: bool,
             input_device_index: int | None = None,
             frames_per_buffer: int = 1024) -> _FakeRawStream:
        type(self).attempts.append((input_device_index, format, channels, rate))
        rule = self._rules.get(input_device_index)
        if rule is not None and not rule(format, channels, rate):
            raise OSError(
                f"formato não suportado (fmt={format} canais={channels} taxa={rate})")
        return _FakeRawStream(self._amplitude, channels, format)

    def terminate(self) -> None:
        self.terminated = True


@pytest.fixture(autouse=True)
def _reset_attempts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    _FakePyAudio.attempts = []
    monkeypatch.setenv("JARVIS_LOG_DIR", str(tmp_path / "logs"))
    yield


def _factory(rules: dict | None = None, amplitude: int = 6000):
    return lambda: _FakePyAudio(rules=rules, amplitude=amplitude)


# ---------------------------------------------------------------------------
# Conversão PCM
# ---------------------------------------------------------------------------

def test_resample_48k_sine_to_16k_length_and_rms() -> None:
    rate, seconds, amplitude = 48000, 0.1, 10000
    samples = [int(amplitude * math.sin(2 * math.pi * 440 * i / rate))
               for i in range(int(rate * seconds))]
    data = struct.pack(f"<{len(samples)}h", *samples)
    out = resample_pcm16(data, 48000, 16000)
    assert len(out) == 1600 * 2  # 0,1s a 16 kHz
    assert compute_rms(out) == pytest.approx(amplitude / math.sqrt(2), rel=0.05)


def test_resample_stereo_downmix_and_odd_and_empty() -> None:
    stereo = struct.pack("<4h", 10000, 0, 10000, 0)  # L=10000, R=0
    out = resample_pcm16(stereo, 48000, 48000, channels=2)
    assert struct.unpack("<2h", out) == (5000, 5000)
    assert resample_pcm16(b"", 48000) == b""
    assert resample_pcm16(b"\x01", 48000) == b""  # byte solto descartado
    assert len(resample_pcm16(struct.pack("<h", 7) + b"\x00", 16000)) == 2


def test_float32_to_pcm16_stereo_and_clamp() -> None:
    data = struct.pack("<4f", 0.5, -0.5, 2.0, 2.0)  # média 0; depois clamp
    out = float32_to_pcm16(data, channels=2)
    assert struct.unpack("<2h", out) == (0, 32767)
    assert float32_to_pcm16(b"") == b""


# ---------------------------------------------------------------------------
# NativeMicrophone: a causa raiz
# ---------------------------------------------------------------------------

def test_native_microphone_opens_wasapi_at_native_rate_and_channels() -> None:
    """WASAPI recusa mono/16 kHz (o bug); nativo 48 kHz/2ch abre e converte."""
    def wasapi_rule(fmt: int, channels: int, rate: int) -> bool:
        return rate == 48000 and channels == 2  # só o formato de mixagem

    mic = NativeMicrophone(2, pa_factory=_factory({2: wasapi_rule}),
                           raw_devices=_raw_dgm())
    with mic as source:
        assert source.SAMPLE_RATE == 16000
        assert source.SAMPLE_WIDTH == 2
        assert source.native_rate == 48000
        assert source.native_channels == 2
        assert source.host_api == "Windows WASAPI"
        assert source.device_name == "DGM"
        data = source.stream.read(1024, exception_on_overflow=False)
        assert len(data) == 2048  # exatamente 1024 quadros a 16 kHz mono
        assert compute_rms(data) == pytest.approx(6000, abs=2)
        data2 = source.stream.read(512, exception_on_overflow=False)
        assert len(data2) == 1024
    # A PRIMEIRA tentativa já é nativa — nada de forçar mono/16 kHz.
    assert _FakePyAudio.attempts[0] == (2, PA_INT16, 2, 48000)


def test_native_microphone_falls_back_to_float32() -> None:
    def float_only(fmt: int, channels: int, rate: int) -> bool:
        return fmt == PA_FLOAT32 and rate == 48000

    with NativeMicrophone(2, pa_factory=_factory({2: float_only}),
                          raw_devices=_raw_dgm()) as mic:
        assert mic.sample_format == PA_FLOAT32
        data = mic.stream.read(256, exception_on_overflow=False)
        assert len(data) == 512
        assert compute_rms(data) == pytest.approx(6000, rel=0.02)


def test_native_microphone_raises_when_nothing_opens() -> None:
    with pytest.raises(OSError):
        with NativeMicrophone(2, pa_factory=_factory({2: lambda *a: False}),
                              raw_devices=_raw_dgm()):
            pass


def test_host_api_alternatives_and_candidate_order() -> None:
    raw = _raw_dgm()
    alternatives = host_api_alternatives(2, raw)
    assert [d.index for d in alternatives] == [1, 0]  # DirectSound > MME
    assert [d.index for d in candidate_entries(2, raw)] == [2, 1, 0]
    assert host_api_alternatives(None, raw) == []
    assert host_api_alternatives(99, raw) == []
    # Nome truncado do MME casa com o nome completo do WASAPI.
    long_name = "Microfone (DGM USB Audio Device Pro)"
    truncated = [
        AudioDeviceInfo(0, long_name[:31], 44100, 1, host_api="MME"),
        AudioDeviceInfo(1, long_name, 48000, 2, host_api="Windows WASAPI"),
    ]
    assert [d.index for d in host_api_alternatives(1, truncated)] == [0]


def test_connectivity_and_meter_use_native_opening() -> None:
    def wasapi_rule(fmt: int, channels: int, rate: int) -> bool:
        return rate == 48000 and channels == 2

    assert check_connectivity(
        2, pa_factory=_factory({2: wasapi_rule}), raw_devices=_raw_dgm()) is True
    assert check_connectivity(
        2, pa_factory=_factory({2: lambda *a: False}), raw_devices=_raw_dgm()) is False

    levels: list[tuple] = []
    monitor = MicLevelMonitor(on_level=lambda *a: levels.append(a),
                              pa_factory=_factory({2: wasapi_rule}))
    try:
        monitor.start(2, "DGM")
        deadline = time.time() + 2.0
        while time.time() < deadline and not monitor.signal_seen:
            time.sleep(0.02)
        assert monitor.signal_seen  # medidor enxerga o sinal WASAPI estéreo
        assert monitor.last_rms > 1000
    finally:
        monitor.stop()


# ---------------------------------------------------------------------------
# Listener: fallback de host API na abertura e no silêncio absoluto
# ---------------------------------------------------------------------------

def _listener(**kwargs) -> GoogleSpeechListener:
    with patch("jarvis.speech.listener.list_input_devices", return_value=_raw_dgm()):
        return GoogleSpeechListener(language="pt-BR", **kwargs)


def test_listener_open_failure_uses_same_mic_via_mme_and_notifies() -> None:
    health: list[tuple[str, str]] = []
    statuses: list[str] = []
    applied: list[tuple] = []
    # WASAPI e DirectSound recusam tudo; MME (mesmo DGM) abre.
    rules = {2: lambda *a: False, 1: lambda *a: False}
    listener = _listener(
        pa_factory=_factory(rules),
        on_mic_health=lambda state, msg: health.append((state, msg)),
        on_status=statuses.append,
        on_device_applied=lambda *a: applied.append(a),
    )
    try:
        with patch("jarvis.speech.listener.list_input_devices",
                   return_value=_raw_dgm()):
            assert listener.set_device(2) is True  # mesmo aparelho = aplicado
        assert listener.active_device_index == 0  # entrada MME do DGM
        assert listener.requested_device_index == 2
        assert listener.device_name == "DGM"
        assert listener.host_api == "MME"
        assert listener.native_rate == 44100
        assert listener.sample_rate == 16000  # captura convertida
        assert any(state == "host_api_alternativo" for state, _ in health)
        assert any("mesmo microfone via MME" in msg for _, msg in health)
        assert applied and applied[-1][0] == 0 and applied[-1][2] == "MME"
    finally:
        listener.close()


def test_listener_zero_signal_tries_alternative_host_api_once() -> None:
    health: list[tuple[str, str]] = []
    rules = {1: lambda *a: False}  # DirectSound recusa; MME abre
    listener = _listener(
        pa_factory=_factory(rules),
        on_mic_health=lambda state, msg: health.append((state, msg)),
    )
    try:
        listener._requested_device_index = 2
        listener._user_selected = True
        listener._active_device_index = 2
        listener.device_name = "DGM"
        listener.host_api = "Windows WASAPI"
        with patch("jarvis.speech.listener.list_input_devices",
                   return_value=_raw_dgm()):
            assert listener._note_zero_signal(2.24) is True  # reabre via MME
            assert listener.active_device_index == 0
            assert listener.requested_device_index == 2  # escolha intacta
            # Segunda janela de zero: não tenta de novo (uma vez por aparelho).
            assert listener._note_zero_signal(2.24) is False
        assert [s for s, _ in health].count("host_api_alternativo") == 1
    finally:
        listener.close()


# ---------------------------------------------------------------------------
# Assistente de detecção
# ---------------------------------------------------------------------------

def test_detect_microphone_picks_strongest_real_signal() -> None:
    devices = [
        AudioDeviceInfo(3, "Microphone Array (Realtek(R) Audio)", 48000, 2),
        AudioDeviceInfo(2, "DGM", 48000, 2, host_api="Windows WASAPI"),
        AudioDeviceInfo(4, "Mixagem estéreo (Realtek)", 48000, 2),
    ]
    signals = {3: (120, 90), 2: (5200, 700), 4: (9000, 8000)}  # mixagem é pulada
    progress: list[int] = []
    result = detect_microphone(
        devices, probe=lambda d: signals[d.index],
        on_progress=lambda dev, pos, total: progress.append(dev.index))
    assert result.device is not None and result.device.index == 2
    assert result.peak_rms == 5200
    assert "Microfone detectado: DGM" in result.message
    assert "sinal forte" in result.message
    assert progress == [3, 2]  # sequencial, sem a mixagem
    assert len(result.results) == 2


def test_detect_microphone_none_signal_guides_user() -> None:
    devices = [AudioDeviceInfo(2, "DGM", 48000, 2)]
    result = detect_microphone(devices, probe=lambda d: (0, 0))
    assert result.device is None
    assert "Não detectei sinal" in result.message
    assert "Privacidade" in result.message
    empty = detect_microphone([], probe=lambda d: (0, 0))
    assert empty.device is None and "Nenhum microfone" in empty.message


def test_probe_device_signal_with_fake_stream() -> None:
    class _Stream:
        def read(self, frames: int, exception_on_overflow: bool = False) -> bytes:
            return struct.pack(f"<{frames}h", *([4000] * frames))

        def stop_stream(self) -> None:
            pass

        def close(self) -> None:
            pass

    peak, mean = probe_device_signal(
        AudioDeviceInfo(2, "DGM", 48000, 2), seconds=0.2,
        stream_factory=lambda index: _Stream())
    assert peak == 4000 and mean == 4000
    peak, mean = probe_device_signal(
        2, seconds=0.2, stream_factory=lambda index: (_ for _ in ()).throw(OSError()))
    assert (peak, mean) == (0, 0)  # protegido, nunca levanta


# ---------------------------------------------------------------------------
# Diagnóstico
# ---------------------------------------------------------------------------

def test_diagnostics_log_written_via_env_dir(tmp_path: Path) -> None:
    path = diagnostics.log_path()
    assert path == tmp_path / "logs" / "diagnostico-jarvis.txt"
    diagnostics.diag_log("teste de diagnóstico")
    diagnostics.log_device_enumeration(
        _raw_dgm(), _raw_dgm()[:2], selection_source="usuario",
        chosen=_raw_dgm()[2])
    text = path.read_text(encoding="utf-8")
    assert "teste de diagnóstico" in text
    assert "índice=2" in text and "Windows WASAPI" in text
    assert "padrão_windows=sim" in text
    assert "Motivo da escolha: usuario" in text
    full = diagnostics.diagnostic_text()
    assert "Jarvis versão" in full and "teste de diagnóstico" in full


def test_diagnostics_excepthook_logs_and_calls_back(tmp_path: Path) -> None:
    seen: list[BaseException] = []
    original = sys.excepthook
    try:
        diagnostics.install_excepthook(on_error=seen.append)
        error = ValueError("boom de teste")
        sys.excepthook(ValueError, error, None)
    finally:
        sys.excepthook = original
    assert seen and str(seen[0]) == "boom de teste"
    text = diagnostics.log_path().read_text(encoding="utf-8")
    assert "ERRO NÃO TRATADO" in text and "boom de teste" in text
