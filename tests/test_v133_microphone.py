"""Testes v1.3.3 (Frente A): microfone parando de reconectar.

Causa raiz (reproduzida com dublês antes da correção):

1. ``MeteredAudioStream.read`` e ``AdaptiveVadRecorder._read_chunk``
   engoliam TODA exceção de leitura e devolviam ``b""`` — o
   ``record_phrase`` girava para sempre em chunks vazios: nenhuma
   frase completava, nenhum erro aparecia no diagnóstico, nenhum
   "Reconectando" (captura morta silenciosa).
2. O ``except`` genérico do ``_capture_loop`` reabria com sleep fixo
   de 0,2s, sem backoff, sem contador e sem registrar em diagnostics
   (só logger, que some no pythonw): "Reconectando o microfone..."
   sem parar.
3. ``_note_zero_signal`` agia sobre 35 chunks de RMS zero sem checar
   se havia sinal real recentemente — um dropout isolado derrubava
   a captura com uma reabertura desnecessária.

Correção: transitório (overflow) some no chunk e segue; fatal
reabre NO MESMO dispositivo com backoff 0,2s → 0,5s → 1s → máx 2s
e contador visível; todo erro vai para diagnostics (tipo + mensagem
+ contagem + último horário) e para a linha "Microfone: OK / último
erro: ..." na tela; zero sinal só vale sem sinal recente.
"""

from __future__ import annotations

import re
import struct
import threading
import time
from unittest.mock import patch

import pytest

from jarvis import diagnostics
from jarvis.speech.audio_stream import CaptureStreamError
from jarvis.speech.listener import GoogleSpeechListener
from jarvis.speech.metered_stream import MeteredAudioStream
from tests.test_v130_microphone import (
    _FakePyAudio,
    _factory,
    _raw_dgm,
)
from tests.test_v132_microphone import _InfiniteStream


@pytest.fixture(autouse=True)
def _reset(monkeypatch: pytest.MonkeyPatch, tmp_path):
    _FakePyAudio.attempts = []
    diagnostics.reset_capture_errors()
    monkeypatch.setenv("JARVIS_LOG_DIR", str(tmp_path / "logs"))
    yield
    diagnostics.reset_capture_errors()


def _listener(**kwargs) -> GoogleSpeechListener:
    with patch("jarvis.speech.listener.list_input_devices", return_value=_raw_dgm()):
        return GoogleSpeechListener(language="pt-BR", **kwargs)


def _chunk(value: int, n: int = 1024) -> bytes:
    return struct.pack("<h", value) * n


# ---------------------------------------------------------------------------
# Dublês roteirizados: um fluxo por abertura, roteiro compartilhado
# ---------------------------------------------------------------------------

class _Scenario:
    """Amplitudes (ou marcadores de erro) consumidos na ordem, por read."""

    def __init__(self, items: list) -> None:
        self._items = list(items)
        self._pos = 0
        self._lock = threading.Lock()

    def next(self):
        with self._lock:
            item = self._items[min(self._pos, len(self._items) - 1)]
            self._pos += 1
            return item


class _ScriptedRawStream:
    """Fluxo PCM int16 que segue o roteiro (int = amplitude, str = erro)."""

    def __init__(self, scenario: _Scenario, channels: int) -> None:
        self._scenario = scenario
        self._channels = max(1, int(channels))

    def read(self, frames: int, exception_on_overflow: bool = False) -> bytes:
        item = self._scenario.next()
        if isinstance(item, str):
            raise OSError(item)
        return struct.pack(f"<{frames * self._channels}h",
                           *([int(item)] * frames * self._channels))

    def stop_stream(self) -> None:
        pass

    def close(self) -> None:
        pass


class _ScriptedPA:
    """PyAudio dublê: abre fluxos roteirizados; ``open_ok`` pode vetar."""

    opens: list = []

    def __init__(self, scenario: _Scenario, open_ok=None) -> None:
        self._scenario = scenario
        self._open_ok = open_ok
        self._devices = {d.index: d for d in _raw_dgm()}

    def get_device_count(self) -> int:
        return len(self._devices)

    def get_device_info_by_index(self, index: int) -> dict:
        dev = self._devices[index]
        return {"index": dev.index, "name": dev.name,
                "maxInputChannels": dev.channels,
                "defaultSampleRate": float(dev.sample_rate),
                "hostApi": ["MME", "Windows DirectSound", "Windows WASAPI"].index(dev.host_api)}

    def get_default_input_device_info(self) -> dict:
        return self.get_device_info_by_index(0)

    def get_host_api_info_by_index(self, index: int) -> dict:
        return {"name": ["MME", "Windows DirectSound", "Windows WASAPI"][index]}

    def open(self, format, channels, rate, input, input_device_index=None,
             frames_per_buffer=1024):
        type(self).opens.append(input_device_index)
        if self._open_ok is not None and not self._open_ok(input_device_index):
            raise OSError("Dispositivo indisponível (exclusivo/ocupado)")
        return _ScriptedRawStream(self._scenario, channels)

    def terminate(self) -> None:
        pass


def _run_capture_loop(listener: GoogleSpeechListener) -> threading.Thread:
    listener._listening.set()
    thread = threading.Thread(target=listener._capture_loop, daemon=True)
    thread.start()
    return thread


# ---------------------------------------------------------------------------
# (1) Transitório: overflow some no chunk, frase completa, sem "Reconectando"
# ---------------------------------------------------------------------------

def test_transient_overflow_does_not_reconnect_and_phrase_completes() -> None:
    scenario = _Scenario(
        [6000] + ["[Errno -9988] Input overflowed"] * 3
        + [6000] * 15 + [0] * 40
    )
    _ScriptedPA.opens = []
    statuses: list[str] = []
    listener = _listener(
        device_index=2,
        pa_factory=lambda: _ScriptedPA(scenario),
        on_status=statuses.append,
    )
    try:
        assert listener.mic_status_line == "Microfone: OK"
        thread = _run_capture_loop(listener)
        try:
            audio, _typed, dur, peak = listener._phrase_queue.get(timeout=6.0)
        finally:
            listener.close()
            thread.join(timeout=2.0)
        assert audio is not None
        assert dur > 0
        assert peak >= 1000
        assert not any("Reconectando" in s for s in statuses)
        assert listener.reopen_attempts == 0
        assert listener.requested_device_index == 2
        assert listener.active_device_index == 2
        # O transitório foi registrado (tipo + contagem), sem reabrir.
        line = listener.mic_status_line
        assert "overflow" in line.lower()
        assert "(3x" in line
    finally:
        listener.close()


# ---------------------------------------------------------------------------
# (2) Fatal na leitura: reabre o MESMO aparelho, com backoff, e recupera
# ---------------------------------------------------------------------------

def test_fatal_read_error_reopens_same_device_with_backoff_and_recovers() -> None:
    created = {"n": 0}

    def _stream_factory():
        created["n"] += 1
        if created["n"] == 2:
            # Fluxo da captura: 5 leituras boas e depois morre sempre.
            return _FailingAfterReads(_Scenario([6000] * 5), fail_after=5)
        # Reaberturas: voz e depois silêncio (frase completa).
        return _ScriptedRawStream(_Scenario([6000] * 10 + [0] * 40), 2)

    _ScriptedPA.opens = []
    statuses: list[tuple[float, str]] = []
    t0 = time.monotonic()
    listener = _listener(
        device_index=2,
        pa_factory=lambda: _ScriptedPAWithFactory(_stream_factory),
        on_status=lambda msg: statuses.append((time.monotonic() - t0, msg)),
    )
    try:
        thread = _run_capture_loop(listener)
        try:
            audio, _typed, dur, _peak = listener._phrase_queue.get(timeout=8.0)
        finally:
            listener.close()
            thread.join(timeout=2.0)
        assert audio is not None and dur > 0
        reconnects = [s for _, s in statuses if "Reconectando" in s]
        assert reconnects, "a falha fatal tem que mostrar Reconectando"
        assert all("(tentativa " in s for s in reconnects)
        assert any("(tentativa 1)" in s for s in reconnects)
        # Mesmo aparelho: DGM, nunca o Realtek (índice 3).
        assert listener.requested_device_index == 2
        assert listener.active_device_index in (0, 1, 2)
        assert listener.device_name == "DGM"
        assert 3 not in _ScriptedPA.opens
        # Recuperou: rajada zerada; o erro ficou registrado.
        time.sleep(0.2)
        assert listener.reopen_attempts == 0
        assert "falhou 10x" in listener.mic_status_line
        assert "Unanticipated" in diagnostics.diagnostic_text()
    finally:
        listener.close()


class _FailingAfterReads:
    """Entrega o roteiro e depois levanta OSError em toda leitura."""

    def __init__(self, scenario: _Scenario, fail_after: int) -> None:
        self._stream = _ScriptedRawStream(scenario, 2)
        self._fail_after = fail_after
        self._reads = 0

    def read(self, frames: int, exception_on_overflow: bool = False) -> bytes:
        self._reads += 1
        if self._reads > self._fail_after:
            raise OSError("[Errno -9999] Unanticipated host error")
        return self._stream.read(frames, exception_on_overflow)

    def stop_stream(self) -> None:
        pass

    def close(self) -> None:
        pass


class _ScriptedPAWithFactory(_ScriptedPA):
    """Como _ScriptedPA, mas cada abertura usa a fábrica de fluxos dada."""

    def __init__(self, stream_factory) -> None:
        self._stream_factory = stream_factory
        self._devices = {d.index: d for d in _raw_dgm()}

    def open(self, format, channels, rate, input, input_device_index=None,
             frames_per_buffer=1024):
        type(self).opens.append(input_device_index)
        return self._stream_factory()


# ---------------------------------------------------------------------------
# (3) Falha de abertura: backoff crescente, nunca cai para o padrão
# ---------------------------------------------------------------------------

def test_open_failure_backoff_grows_and_never_falls_back_to_default() -> None:
    _ScriptedPA.opens = []
    # Só a 1ª abertura (sonda do __init__) funciona; o resto recusa.
    allowed = {"n": 0}

    def _open_ok(index):
        allowed["n"] += 1
        return allowed["n"] == 1

    statuses: list[tuple[float, str]] = []
    t0 = time.monotonic()
    listener = _listener(
        device_index=2,
        pa_factory=lambda: _ScriptedPA(_Scenario([6000]), open_ok=_open_ok),
        on_status=lambda msg: statuses.append((time.monotonic() - t0, msg)),
    )
    try:
        assert listener.device_verified is True
        thread = _run_capture_loop(listener)
        time.sleep(2.4)
        listener.close()
        thread.join(timeout=2.0)
        reconnects = [(t, s) for t, s in statuses if "Reconectando" in s]
        assert len(reconnects) >= 3, f"esperava >=3, veio {reconnects}"
        attempts = [int(re.search(r"\(tentativa (\d+)\)", s).group(1))
                    for _, s in reconnects]
        assert attempts == sorted(attempts) and attempts[0] == 1
        assert len(set(attempts)) == len(attempts)  # contador cresce
        gaps = [b - a for (a, _), (b, _) in zip(reconnects, reconnects[1:])]
        assert len(gaps) >= 2 and gaps[1] > gaps[0], f"gaps sem backoff: {gaps}"
        assert gaps[0] >= 0.15  # 1º backoff é 0,2s (não o fixo de antes)
        # Nunca trocou sozinho: pedido intacto, só índices do DGM.
        assert listener.requested_device_index == 2
        assert listener.active_device_index == 2
        assert listener.device_name == "DGM"
        assert set(_ScriptedPA.opens) <= {0, 1, 2}
        assert 3 not in _ScriptedPA.opens
        assert listener.reopen_attempts >= 2
        assert "Dispositivo indisponível" in listener.mic_status_line
    finally:
        listener.close()


def test_reopen_same_device_keeps_request_when_open_fails() -> None:
    """Unitário: _reopen_same_device falha sem tocar na escolha."""
    _ScriptedPA.opens = []
    listener = _listener(
        device_index=2,
        pa_factory=lambda: _ScriptedPA(_Scenario([6000]),
                                       open_ok=lambda idx: False),
    )
    try:
        # __init__ falhou (nada abre) — força um mic "antigo" aplicado.
        assert listener._mic is None
        listener._requested_device_index = 2
        listener._user_selected = True
        assert listener._reopen_same_device() is False
        assert listener.requested_device_index == 2
        assert listener._mic is None  # nada foi aplicado por engano
        assert 3 not in _ScriptedPA.opens
    finally:
        listener.close()


# ---------------------------------------------------------------------------
# (4) Zero sinal: com sinal recente, NÃO troca nem reabre
# ---------------------------------------------------------------------------

def test_zero_signal_guard_blocks_switch_when_signal_recent() -> None:
    health: list[tuple[str, str]] = []
    listener = _listener(
        device_index=2,
        pa_factory=_factory({1: lambda *a: False}),
        on_mic_health=lambda state, msg: health.append((state, msg)),
    )
    try:
        assert listener.active_device_index == 2
        _FakePyAudio.attempts = []
        # O medidor acabou de ver sinal real (RMS 600).
        metered = MeteredAudioStream(_InfiniteStream(600), verbose=False)
        for _ in range(3):
            metered.read(1024)
        assert metered.last_signal_at is not None
        with patch("jarvis.speech.listener.list_input_devices",
                   return_value=_raw_dgm()):
            assert listener._note_zero_signal(2.24, vad_stream=metered) is False
        assert listener.active_device_index == 2
        assert listener.requested_device_index == 2
        assert _FakePyAudio.attempts == []  # nem tentou outra entrada
        assert not any(s == "host_api_alternativo" for s, _ in health)
        # Sem sinal recente: aí sim tenta o mesmo aparelho via MME.
        silent = MeteredAudioStream(_InfiniteStream(0), verbose=False)
        for _ in range(3):
            silent.read(1024)
        assert silent.last_signal_at is None
        with patch("jarvis.speech.listener.list_input_devices",
                   return_value=_raw_dgm()):
            assert listener._note_zero_signal(2.24, vad_stream=silent) is True
        assert listener.active_device_index == 0  # MME do MESMO DGM
        assert listener.requested_device_index == 2  # escolha intacta
        assert [s for s, _ in health].count("host_api_alternativo") == 1
    finally:
        listener.close()


def test_zero_signal_guard_in_capture_loop() -> None:
    """Fim a fim: som baixo (não-voz) + zeros não derruba a captura."""
    scenario = _Scenario([5] * 25 + [0] * 200)
    _ScriptedPA.opens = []
    health: list[tuple[str, str]] = []
    listener = _listener(
        device_index=2,
        pa_factory=lambda: _ScriptedPA(scenario),
        on_mic_health=lambda state, msg: health.append((state, msg)),
    )
    try:
        thread = _run_capture_loop(listener)
        time.sleep(4.0)  # janelas -2.0 seguidas, todas com sinal há <5s
        listener.close()
        thread.join(timeout=2.0)
        # Nenhuma reabertura: a sonda + a captura, só.
        assert _ScriptedPA.opens == [2, 2], f"aberturas: {_ScriptedPA.opens}"
        assert listener.active_device_index == 2
        assert listener.requested_device_index == 2
        assert not any(s == "host_api_alternativo" for s, _ in health)
    finally:
        listener.close()


# ---------------------------------------------------------------------------
# (5) MeteredAudioStream: transitório some, fatal levanta
# ---------------------------------------------------------------------------

def test_metered_stream_transient_overflow_skipped_and_signal_tracked() -> None:
    class _Flaky:
        def __init__(self):
            self.calls = 0

        def read(self, frames, exception_on_overflow=False):
            self.calls += 1
            if self.calls <= 3:
                raise OSError("[Errno -9988] Input overflowed")
            return struct.pack(f"<{frames}h", *([600] * frames))

        def stop_stream(self):
            pass

        def close(self):
            pass

    metered = MeteredAudioStream(_Flaky(), verbose=False)
    for _ in range(3):
        assert metered.read(1024) == b""
    assert metered.transient_read_errors == 3
    assert metered.consecutive_read_errors == 0
    data = metered.read(1024)
    assert len(data) == 2048
    assert metered.last_rms == 600
    assert metered.last_signal_at is not None


def test_metered_stream_raises_after_repeated_read_errors() -> None:
    class _Dead:
        def read(self, frames, exception_on_overflow=False):
            raise OSError("[Errno -9999] Unanticipated host error")

        def stop_stream(self):
            pass

        def close(self):
            pass

    metered = MeteredAudioStream(_Dead(), verbose=False)
    for _ in range(9):
        assert metered.read(1024) == b""
    with pytest.raises(CaptureStreamError, match="10x seguidas"):
        metered.read(1024)
    assert "Unanticipated" in metered.last_read_error


def test_metered_stream_closed_stream_is_fatal_immediately() -> None:
    class _Closed:
        def read(self, frames, exception_on_overflow=False):
            raise OSError("Stream closed")

        def stop_stream(self):
            pass

        def close(self):
            pass

    metered = MeteredAudioStream(_Closed(), verbose=False)
    with pytest.raises(CaptureStreamError, match="encerrado"):
        metered.read(1024)


# ---------------------------------------------------------------------------
# (6) Diagnostics: toda exceção registrada + linha de status na tela
# ---------------------------------------------------------------------------

def test_capture_errors_recorded_with_count_and_last_time() -> None:
    assert diagnostics.mic_status_line() == "Microfone: OK"
    diagnostics.record_capture_error(OSError("boom de teste"))
    diagnostics.record_capture_error(OSError("boom de teste"))
    diagnostics.record_capture_error(ValueError("outro erro"))
    entries = diagnostics.capture_error_entries()
    assert len(entries) == 2
    boom = next(e for e in entries if e["message"] == "boom de teste")
    assert boom["type"] == "OSError"
    assert boom["count"] == 2
    assert boom["last"]  # último horário registrado
    line = diagnostics.mic_status_line()
    assert line.startswith("Microfone: último erro: ValueError: outro erro (1x, ")
    assert re.search(r"\(\d+x, \d{2}:\d{2}:\d{2}\)$", line)
    text = diagnostics.diagnostic_text()
    assert "Erros de captura do microfone:" in text
    assert "OSError: boom de teste — 2x, último às" in text
    assert "ValueError: outro erro — 1x, último às" in text


def test_listener_mic_status_line_ok_initially() -> None:
    listener = _listener(device_index=2, pa_factory=_factory(amplitude=6000))
    try:
        assert listener.mic_status_line == "Microfone: OK"
        assert listener.reopen_attempts == 0
    finally:
        listener.close()


def test_v170_trava_de_ruido_do_microfone_nunca_troca_de_entrada() -> None:
    """v1.7.0: o DGM20 manda silêncio digital quando a sala fica quieta (trava de ruído do aparelho).
    Se o fluxo JÁ entregou som real, mesmo que há muito tempo, isso não é microfone morto: trocar
    para o DirectSound deixava o Jarvis surdo ("Jarvis" virava "Chácara Paraná")."""
    health: list[tuple[str, str]] = []
    listener = _listener(
        device_index=2,
        pa_factory=_factory({1: lambda *a: False}),
        on_mic_health=lambda state, msg: health.append((state, msg)),
    )
    try:
        _FakePyAudio.attempts = []
        metered = MeteredAudioStream(_InfiniteStream(600), verbose=False)
        metered.read(1024)
        metered.last_signal_at -= 600.0          # o último som real foi há 10 minutos
        with patch("jarvis.speech.listener.list_input_devices", return_value=_raw_dgm()):
            for _ in range(40):                  # ~90 s de silêncio digital
                assert listener._note_zero_signal(2.24, vad_stream=metered) is False
        assert listener.active_device_index == 2
        assert _FakePyAudio.attempts == []
        assert not any(s in ("host_api_alternativo", "fallback", "sem_sinal") for s, _ in health)
    finally:
        listener.close()
