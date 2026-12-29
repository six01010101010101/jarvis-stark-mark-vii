"""Testes v1.3.2 (Workstream A): microfone — o Ken fala e a barrinha não sobe.

Três bugs, com dublês (sem hardware/rede):

1. O caminho legado ``sr.Microphone`` (mono/int16, que o WASAPI recusa)
   ainda existia como fallback em ``_open_verified``: a tela mostrava o
   nome certo com a captura quebrada. Agora só existe captura nativa.
2. Armadilha do piso de ruído: o piso nascia do primeiro chunk e era
   puxado para cima pela própria fala baixa, que nunca cruzava o limiar.
   O ``LevelTracker`` compartilhado nasce baixo e nunca sobe por fala.
3. O medidor morria no idle: o loop de captura lia e DESCARTAVA chunks
   sem publicar volume, e o VAD só publicava dentro do ``record_phrase``.

Mais o teste de fala (3 s) que prova que o Jarvis OUVE voz de verdade.
"""

from __future__ import annotations

import struct
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from jarvis.speech.audio_stream import AudioDeviceInfo, MicLevelMonitor
from jarvis.speech.level import LevelTracker, compute_level
from jarvis.speech.listener import GoogleSpeechListener
from jarvis.speech.metered_stream import MeteredAudioStream
from jarvis.speech.vad_recorder import AdaptiveVadRecorder
from tests.test_v130_microphone import _FakePyAudio, _factory, _raw_dgm


def _wait_for(condition, timeout: float = 2.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return bool(condition())


def _chunk(value: int, n: int = 1024) -> bytes:
    return struct.pack("<h", value) * n


class _FakeStream:
    """Entrega os chunks combinados e encerra via stop_event ao esgotar."""

    def __init__(self, chunks: list[bytes], stop_event: threading.Event) -> None:
        self._chunks = list(chunks)
        self._stop_event = stop_event

    def read(self, size: int, exception_on_overflow: bool = False) -> bytes:
        if self._chunks:
            return self._chunks.pop(0)
        self._stop_event.set()
        return b""


class _InfiniteStream:
    """Entrega sempre o mesmo nível (medidor ao vivo)."""

    def __init__(self, amplitude: int) -> None:
        self._amplitude = amplitude
        self.closed = False

    def read(self, frames: int, exception_on_overflow: bool = False) -> bytes:
        return struct.pack(f"<{frames}h", *([self._amplitude] * frames))

    def stop_stream(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


def _listener(**kwargs) -> GoogleSpeechListener:
    with patch("jarvis.speech.listener.list_input_devices", return_value=_raw_dgm()):
        return GoogleSpeechListener(language="pt-BR", **kwargs)


# ---------------------------------------------------------------------------
# (a) Sem caminho legado: NativeMicrophone é o ÚNICO caminho de captura
# ---------------------------------------------------------------------------

def test_no_legacy_microphone_call_in_listener_source() -> None:
    source = (Path(__file__).resolve().parent.parent
              / "jarvis" / "speech" / "listener.py").read_text(encoding="utf-8")
    assert "sr.Microphone(" not in source


def test_open_verified_returns_none_when_native_open_fails_everywhere(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """O sr.Microphone levantaria AssertionError se fosse chamado."""
    import speech_recognition as sr

    def _boom(*args, **kwargs):
        raise AssertionError("caminho legado sr.Microphone não pode ser usado")

    monkeypatch.setattr(sr, "Microphone", _boom)
    health: list[tuple[str, str]] = []
    rules = {i: lambda *a: False for i in (0, 1, 2, 3)}  # nada abre, nem MME
    listener = _listener(
        device_index=2,
        pa_factory=_factory(rules),
        on_mic_health=lambda state, msg: health.append((state, msg)),
    )
    try:
        assert listener._mic is None
        assert listener.device_verified is False
        assert any(state == "dispositivo_falhou" for state, _ in health)
        # Direto também: nenhuma entrada nativa abre -> None, sem legado.
        assert listener._open_verified(2) is None
    finally:
        listener.close()


# ---------------------------------------------------------------------------
# (b) LevelTracker: fala baixa é voz, silêncio é zero, o piso não persegue
# ---------------------------------------------------------------------------

def test_level_tracker_quiet_speech_is_voice_and_level_rises() -> None:
    tracker = LevelTracker(sensitivity=3.0)
    levels: list[float] = []
    voices: list[bool] = []
    for _ in range(50):
        level, is_voice = tracker.update(40)  # fala baixa sustentada
        levels.append(level)
        voices.append(is_voice)
    assert all(voices)  # rms 40 cruza o limiar desde o primeiro chunk
    assert max(levels) > 0.3
    assert levels[-1] >= levels[0]


def test_level_tracker_silence_level_is_zero() -> None:
    tracker = LevelTracker(sensitivity=3.0)
    for _ in range(20):
        level, is_voice = tracker.update(0)
        assert is_voice is False
    assert tracker.level == pytest.approx(0.0)


def test_level_tracker_noise_floor_does_not_chase_quiet_speech() -> None:
    tracker = LevelTracker(sensitivity=3.0)
    # O primeiro chunk é FALA ALTA: no bug antigo o piso nascia nela.
    tracker.update(300)
    assert tracker.noise_floor < 40  # o piso não nasce do primeiro chunk
    thresholds: list[int] = []
    voices: list[bool] = []
    for _ in range(100):
        level, is_voice = tracker.update(40)  # fala baixa, muitos chunks
        thresholds.append(tracker.threshold)
        voices.append(is_voice)
    assert all(threshold < 40 for threshold in thresholds)
    assert all(voices)
    assert tracker.noise_floor < 40


def test_level_tracker_threshold_falls_with_sensitivity() -> None:
    low = LevelTracker(sensitivity=1.0)
    high = LevelTracker(sensitivity=6.0)
    assert high.threshold < low.threshold
    assert low.threshold >= 20 and high.threshold >= 20


def test_level_mapping_quiet_non_voice_is_visible() -> None:
    # Sem voz mas com som presente: o nível chega a 0.45 (antes, 0.20).
    assert compute_level(0, 4.0, 20, False) == pytest.approx(0.0)
    assert compute_level(15, 4.0, 20, False) > 0.20
    assert compute_level(15, 4.0, 20, False) <= 0.45
    # Voz: no mínimo 0.32.
    assert compute_level(60, 4.0, 20, True) >= 0.32


def test_vad_quiet_speech_starts_phrase_despite_low_first_chunk() -> None:
    """Fim a fim no VAD: fala baixa (RMS 40) vira frase; sem AGC."""
    stop = threading.Event()
    stream = _FakeStream([_chunk(40)] * 30 + [_chunk(2)] * 40, stop)
    vad = AdaptiveVadRecorder()
    vad.set_sensitivity(3.0)
    audio, _typed, dur, peak = vad.record_phrase(
        stream=stream, sample_rate=16000, sample_width=2, chunk_size=1024,
        stop_event=stop,
    )
    assert audio is not None
    assert dur > 0
    assert peak >= 40


def test_vad_loud_first_chunk_does_not_poison_noise_floor() -> None:
    """O primeiro chunk com fala alta não pode virar o piso de ruído."""
    stop = threading.Event()
    stream = _FakeStream(
        [_chunk(2000)] + [_chunk(40)] * 30 + [_chunk(2)] * 40, stop)
    vad = AdaptiveVadRecorder()
    vad.set_sensitivity(3.0)
    audio, _typed, dur, _peak = vad.record_phrase(
        stream=stream, sample_rate=16000, sample_width=2, chunk_size=1024,
        stop_event=stop,
    )
    assert audio is not None  # no bug antigo o piso nascia em 350 e nada cruzava
    assert dur > 0


# ---------------------------------------------------------------------------
# (c) Medidor: fala sobe, silêncio zera (MicLevelMonitor + MeteredStream)
# ---------------------------------------------------------------------------

def test_meter_rises_with_speech_and_falls_to_zero_in_silence() -> None:
    levels: list[tuple] = []
    calls: list[int] = []

    def factory(index: int | None) -> _InfiniteStream:
        calls.append(index if index is not None else -1)
        # Primeira abertura: fala; ao trocar o seletor: silêncio.
        return _InfiniteStream(300 if len(calls) == 1 else 0)

    monitor = MicLevelMonitor(on_level=lambda *a: levels.append(a),
                              stream_factory=factory)
    try:
        monitor.start(2, "DGM")
        assert _wait_for(lambda: monitor.signal_seen and monitor.last_level > 0.3)
        assert monitor.last_rms > 100
        monitor.switch(2, "DGM")
        assert _wait_for(lambda: len(calls) >= 2 and monitor.last_level == pytest.approx(0.0))
        assert monitor.last_rms == 0
    finally:
        monitor.stop()


def test_meter_silence_stream_reports_zero() -> None:
    levels: list[tuple] = []
    monitor = MicLevelMonitor(
        on_level=lambda *a: levels.append(a),
        stream_factory=lambda index: _InfiniteStream(0),
    )
    try:
        monitor.start(2, "DGM")
        assert _wait_for(lambda: len(levels) >= 3)
        assert monitor.signal_seen is False
        assert monitor.last_level == pytest.approx(0.0)
        assert monitor.last_rms == 0
    finally:
        monitor.stop()


def test_metered_stream_publishes_rising_levels_for_speech() -> None:
    volumes: list[float] = []
    raw = _InfiniteStream(600)
    metered = MeteredAudioStream(raw, on_volume=volumes.append, verbose=False)
    for _ in range(5):
        metered.read(1024)
    assert volumes and max(volumes) > 0.3
    volumes.clear()
    silent = MeteredAudioStream(_InfiniteStream(0), on_volume=volumes.append,
                                verbose=False)
    for _ in range(5):
        silent.read(1024)
    assert volumes and max(volumes) == pytest.approx(0.0)


def test_metered_stream_callback_exception_never_kills_capture() -> None:
    def _boom(_level: float) -> None:
        raise RuntimeError("callback quebrado")

    metered = MeteredAudioStream(_InfiniteStream(600), on_volume=_boom,
                                 verbose=False)
    data = metered.read(1024)
    assert len(data) == 2048  # a leitura sobrevive ao callback


# ---------------------------------------------------------------------------
# (d) Loop de captura publica volume no idle (sem estar ouvindo)
# ---------------------------------------------------------------------------

def test_capture_loop_publishes_volume_while_idle() -> None:
    volumes: list[float] = []
    listener = _listener(
        pa_factory=_factory(amplitude=6000),
        on_volume=lambda level, *a: volumes.append(level),
    )
    try:
        assert not listener._listening.is_set()  # idle: não está ouvindo
        thread = threading.Thread(target=listener._capture_loop, daemon=True)
        thread.start()
        assert _wait_for(lambda: any(v > 0.3 for v in volumes), timeout=3.0)
    finally:
        listener.close()
        thread.join(timeout=2.0)


def test_capture_loop_survives_volume_callback_exception() -> None:
    def _boom(*args) -> None:
        raise RuntimeError("callback quebrado")

    listener = _listener(pa_factory=_factory(amplitude=6000), on_volume=_boom)
    try:
        thread = threading.Thread(target=listener._capture_loop, daemon=True)
        thread.start()
        time.sleep(0.5)
        assert thread.is_alive()  # a captura não morreu com o callback
    finally:
        listener.close()
        thread.join(timeout=2.0)


# ---------------------------------------------------------------------------
# (e) Teste de fala: ouve voz de verdade, não só conectividade
# ---------------------------------------------------------------------------

def test_mic_speech_test_hears_speech_fixture() -> None:
    volumes: list[float] = []
    listener = _listener(
        device_index=2,
        pa_factory=_factory(amplitude=6000),
        on_volume=lambda level, *a: volumes.append(level),
    )
    try:
        heard, peak_rms, verdict = listener.mic_speech_test(seconds=0.5)
        assert heard is True
        assert peak_rms > 1000
        assert verdict.startswith("Ouvindo você")
        assert "DGM" in verdict
        assert str(peak_rms) in verdict
        assert volumes and max(volumes) > 0.3  # publicou nível ao vivo
    finally:
        listener.close()


def test_mic_speech_test_silence_fixture_reports_no_voice() -> None:
    listener = _listener(device_index=2, pa_factory=_factory(amplitude=0))
    try:
        heard, peak_rms, verdict = listener.mic_speech_test(seconds=0.5)
        assert heard is False
        assert peak_rms == 0
        assert verdict.startswith("Sem sinal de voz em 0.5 s")
        assert "DGM" in verdict
        assert "diagnóstico" in verdict
    finally:
        listener.close()


def test_mic_speech_test_open_failure_reports_failure() -> None:
    rules = {i: lambda *a: False for i in (0, 1, 2, 3)}
    listener = _listener(device_index=2, pa_factory=_factory(rules))
    try:
        heard, peak_rms, verdict = listener.mic_speech_test(seconds=0.5)
        assert heard is False
        assert peak_rms == 0
        assert "Não consegui abrir" in verdict
    finally:
        listener.close()


def test_remote_diagnostic_command_returns_pc_diagnostic_text(monkeypatch) -> None:
    """Comando remoto 'copiar_diagnostico' devolve o texto de diagnóstico do PC."""
    from jarvis.app import JarvisApplication
    from jarvis import diagnostics

    app = object.__new__(JarvisApplication)
    app._assistant = None
    resultado = JarvisApplication._handle_remote_command(app, "copiar_diagnostico")
    assert "Jarvis versão" in resultado
    assert len(resultado) <= 4000


def test_panel_has_pc_diagnostic_button() -> None:
    # v1.4.0: o painel vive dentro do projeto (painel-admin/); o caminho
    # antigo (~/workspace/jarvis/painel-admin) continua aceito.
    project = Path(__file__).resolve().parents[1]
    painel = next(
        (p for p in (project / "painel-admin" / "index.html",
                     Path.home() / "workspace" / "jarvis" / "painel-admin" / "index.html") if p.exists()),
        project / "painel-admin" / "index.html",
    )
    assert painel.exists()
    assert 'data-comando="copiar_diagnostico"' in painel.read_text(encoding="utf-8")
