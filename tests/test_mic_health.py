"""Regressões do bug "selecionei meu microfone e minha voz não é captada".

Cobre: (1) o dispositivo escolhido pelo usuário NUNCA é trocado em silêncio
por causa de RMS zero; (2) set_device só retorna True se o dispositivo pedido
realmente abriu, e a falha é avisada; (3) o aviso de saúde "sem sinal" dispara;
(4) o ganho automático (AGC) ligado ao VAD faz um microfone baixo cruzar o
limiar de detecção de voz.
"""

from __future__ import annotations

import struct
import threading
from unittest.mock import patch

import speech_recognition as sr

from jarvis.speech.audio_stream import AudioDeviceInfo
from jarvis.speech.listener import GoogleSpeechListener, MicHealthMonitor
from jarvis.speech.metered_stream import MeteredAudioStream
from jarvis.speech.vad_recorder import AdaptiveVadRecorder

import pytest

CHUNK = 1024
RATE = 16000


class _NoHardwarePyAudio:
    """v1.4.0: os testes rodavam contra os microfones REAIS do PC (no do Ken,
    o DGM abria e os testes "sem hardware" falhavam). Agora são herméticos."""

    def __init__(self, *args, **kwargs) -> None:
        raise OSError("sem hardware de áudio no teste")


@pytest.fixture(autouse=True)
def _sem_hardware_real(monkeypatch: pytest.MonkeyPatch) -> None:
    import jarvis.speech.audio_stream as audio_stream
    import jarvis.speech.listener as listener_mod

    monkeypatch.setattr(audio_stream.pyaudio, "PyAudio", _NoHardwarePyAudio)
    monkeypatch.setattr(listener_mod, "list_input_devices", lambda dedupe=True: [])


def _chunk(value: int, n: int = CHUNK) -> bytes:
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


def _quiet_voice_chunks() -> list[bytes]:
    # Ambiente baixo (RMS 10), voz bem baixa (RMS 25) e silêncio (RMS 2).
    return [_chunk(10)] * 6 + [_chunk(25)] * 30 + [_chunk(2)] * 40


# ---------------------------------------------------------------------------
# MicHealthMonitor: a política de silêncio
# ---------------------------------------------------------------------------

def test_health_monitor_warns_once_and_never_falls_back_for_user_device() -> None:
    monitor = MicHealthMonitor(warn_after_seconds=12.0, fallback_after_seconds=45.0)
    actions = [monitor.note_zero_window(2.24, user_selected=True) for _ in range(40)]
    assert actions.count("warn") == 1
    assert "fallback" not in actions  # 89,6s de zero: NUNCA troca o escolhido


def test_health_monitor_falls_back_once_for_non_selected_device() -> None:
    monitor = MicHealthMonitor(warn_after_seconds=12.0, fallback_after_seconds=45.0)
    actions = [monitor.note_zero_window(10.0, user_selected=False) for _ in range(8)]
    assert actions.count("warn") == 1
    assert actions.count("fallback") == 1
    assert actions.index("warn") < actions.index("fallback")


def test_health_monitor_signal_resets_and_reports_recovery() -> None:
    monitor = MicHealthMonitor(warn_after_seconds=5.0, fallback_after_seconds=45.0)
    assert monitor.note_zero_window(6.0, user_selected=True) == "warn"
    assert monitor.note_signal() is True
    assert monitor.zero_seconds == 0.0
    assert monitor.note_signal() is False  # nada a recuperar na segunda vez


# ---------------------------------------------------------------------------
# Listener: zero sinal não abandona o microfone do usuário
# ---------------------------------------------------------------------------

def _bare_listener(**overrides: object) -> GoogleSpeechListener:
    listener = GoogleSpeechListener(language="pt-BR")
    listener._on_status = overrides.get("on_status", lambda _t: None)  # type: ignore[assignment]
    return listener


def test_zero_signal_keeps_user_selected_device_and_warns() -> None:
    statuses: list[str] = []
    health: list[tuple[str, str]] = []
    listener = _bare_listener()
    listener._on_status = statuses.append
    listener._on_mic_health = lambda state, msg: health.append((state, msg))
    listener._requested_device_index = 5
    listener._user_selected = True
    listener.device_name = "Fone USB do Ken"

    results = [listener._note_zero_signal(2.24) for _ in range(30)]  # ~67s de zero

    assert results == [False] * 30  # nunca pede reabertura por fallback
    assert listener._requested_device_index == 5  # seleção do usuário intacta
    assert [s for s, _ in health] == ["sem_sinal"]
    assert any("sem sinal" in s.lower() for s in statuses)

    listener._note_signal()
    assert [s for s, _ in health] == ["sem_sinal", "sinal_ok"]
    listener.close()


def test_zero_signal_fallback_only_for_default_device_and_with_notice() -> None:
    health: list[tuple[str, str]] = []
    listener = _bare_listener()
    listener._on_mic_health = lambda state, msg: health.append((state, msg))
    listener._requested_device_index = None
    listener._user_selected = False
    reopened: list[bool] = []
    listener._init_microphone = lambda: reopened.append(True) or True  # type: ignore[method-assign]

    results = [listener._note_zero_signal(10.0) for _ in range(5)]  # 50s de zero

    assert results == [False, False, False, False, True]
    assert [s for s, _ in health] == ["sem_sinal", "fallback"]
    assert reopened == [True]
    listener.close()


# ---------------------------------------------------------------------------
# set_device: sucesso de verdade ou falha avisada
# ---------------------------------------------------------------------------

_FAKE_DEVICES = [AudioDeviceInfo(index=7, name="Fone USB", sample_rate=48000, channels=1)]


def test_set_device_reports_failure_and_uses_default_with_notice() -> None:
    health: list[tuple[str, str]] = []
    listener = _bare_listener()
    listener._on_mic_health = lambda state, msg: health.append((state, msg))
    listener._open_verified = lambda idx: object() if idx is None else None  # type: ignore[method-assign]

    with patch("jarvis.speech.listener.list_input_devices", return_value=_FAKE_DEVICES):
        applied = listener.set_device(7)

    assert applied is False  # NÃO finge que a seleção funcionou
    assert listener.active_device_index is None  # caiu para o padrão do Windows
    assert listener._requested_applied is False
    assert [s for s, _ in health] == ["dispositivo_falhou"]
    listener.close()


def test_set_device_success_when_requested_device_opens() -> None:
    listener = _bare_listener()
    listener._open_verified = lambda idx: object()  # type: ignore[method-assign]

    with patch("jarvis.speech.listener.list_input_devices", return_value=_FAKE_DEVICES):
        applied = listener.set_device(7)

    assert applied is True
    assert listener.active_device_index == 7
    assert listener.device_name == "Fone USB"
    listener.close()


def test_open_verified_uses_injected_probe() -> None:
    """A sonda continua valendo — e o microfone legado NÃO resgata mais nada.

    v1.3.2: sem o fallback ``sr.Microphone``, abrir depende só do caminho
    nativo. Sem hardware nativo neste ambiente, ``set_device(2)`` é False
    mesmo com a sonda permitindo; com a sonda rejeitando (idx 9) também
    é False — nada de fingir que a seleção foi aplicada. O ``sr.Microphone``
    é tampado com uma armadilha: se algum caminho legado restar, o teste
    explode em vez de passar calado.
    """
    listener = GoogleSpeechListener(language="pt-BR", device_probe=lambda idx: idx == 2)

    def _boom(*args, **kwargs):
        raise AssertionError("caminho legado sr.Microphone não pode ser usado")

    with patch("jarvis.speech.listener.sr.Microphone", _boom):
        assert listener.set_device(2) is False  # sem abertura nativa, sem resgate
        assert listener.set_device(9) is False  # a sonda rejeita: nada de fingir
    listener.close()


def test_self_test_reports_connectivity() -> None:
    listener = _bare_listener()
    listener._active_device_index = 7
    listener.device_name = "Fone USB"
    with patch("jarvis.speech.listener.test_device_connectivity", return_value=True):
        ok, message = listener.self_test()
    assert ok is True
    assert "respondendo" in message

    listener._mic = None
    with patch("jarvis.speech.listener.test_device_connectivity", return_value=False):
        ok, message = listener.self_test()
    assert ok is False
    assert "Privacidade" in message  # orientação acionável, não erro cru
    listener.close()


# ---------------------------------------------------------------------------
# AGC ligado ao VAD: microfone baixo cruza o limiar
# ---------------------------------------------------------------------------

def test_agc_metered_stream_helps_quiet_voice_cross_vad_threshold() -> None:
    stop = threading.Event()
    raw = _FakeStream(_quiet_voice_chunks(), stop)
    metered = MeteredAudioStream(raw, on_volume=None, verbose=False)
    vad = AdaptiveVadRecorder()
    vad.set_sensitivity(1.0)  # pior caso: sensibilidade mínima

    audio, _typed, dur, _peak = vad.record_phrase(
        stream=metered, sample_rate=RATE, sample_width=2, chunk_size=CHUNK,
        stop_event=stop,
    )
    assert isinstance(audio, sr.AudioData)
    assert dur > 0


def test_without_agc_same_quiet_voice_never_starts() -> None:
    stop = threading.Event()
    raw = _FakeStream(_quiet_voice_chunks(), stop)
    vad = AdaptiveVadRecorder()
    vad.set_sensitivity(1.0)

    audio, _typed, _dur, _peak = vad.record_phrase(
        stream=raw, sample_rate=RATE, sample_width=2, chunk_size=CHUNK,
        stop_event=stop,
    )
    assert audio is None  # era o bug: sem ganho, a voz baixa não passava do limiar
