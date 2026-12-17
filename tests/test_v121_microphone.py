"""Testes v1.2.1: microfone certo ao abrir + medidor ao vivo.

Cenário do Ken: o microfone dele (um DGM, nome sem palavra-chave) perdia
para um Realtek/USB na heurística antiga. Agora manda: escolha salva por
nome -> padrão do Windows -> heurística. Tudo com dublês, sem hardware.
"""

from __future__ import annotations

import struct
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from jarvis.settings import JarvisSettings
from jarvis.speech.audio_stream import (
    AudioDeviceInfo,
    MicLevelMonitor,
    dedupe_input_devices,
    pick_default_device_index,
    resolve_startup_device,
)


def _devices() -> list[AudioDeviceInfo]:
    return [
        AudioDeviceInfo(0, "Microphone Array (Realtek(R) Audio)", 2, 48000),
        AudioDeviceInfo(1, "Microfone USB Genérico", 1, 44100),
        AudioDeviceInfo(2, "DGM", 1, 48000, host_api="Windows WASAPI", is_default=True),
    ]


def test_windows_default_beats_keyword_match() -> None:
    """O padrão do Windows (DGM) vence Realtek/USB da heurística antiga."""
    selection = resolve_startup_device(_devices(), windows_default_index=2)
    assert selection.source == "padrao_windows"
    assert selection.device is not None
    assert selection.device.display_name == "DGM"
    assert pick_default_device_index(_devices(), windows_default_index=2) == 2


def test_saved_dgm_restored_by_name_even_if_index_changed() -> None:
    devices = [
        AudioDeviceInfo(0, "Microphone Array (Realtek(R) Audio)", 2, 48000, is_default=True),
        AudioDeviceInfo(7, "DGM", 1, 48000),  # índice mudou após reiniciar
    ]
    selection = resolve_startup_device(
        devices, saved_name="DGM", saved_index=2, windows_default_index=0
    )
    assert selection.source == "salvo"
    assert selection.index == 7


def test_saved_mic_absent_falls_back_to_windows_default_with_notice() -> None:
    devices = [AudioDeviceInfo(0, "Microphone Array (Realtek(R) Audio)", 2, 48000, is_default=True)]
    selection = resolve_startup_device(devices, saved_name="DGM", windows_default_index=0)
    assert selection.source == "padrao_windows"
    assert selection.index == 0
    assert "DGM" in selection.notice
    assert "não foi encontrado" in selection.notice


def test_dedupe_collapses_host_apis_preferring_wasapi() -> None:
    devices = [
        AudioDeviceInfo(0, "DGM", 1, 44100, host_api="MME", is_default=True),
        AudioDeviceInfo(1, "DGM", 1, 48000, host_api="Windows DirectSound"),
        AudioDeviceInfo(2, "DGM", 1, 48000, host_api="Windows WASAPI"),
        AudioDeviceInfo(3, "Microphone Array (Realtek(R) Audio)", 2, 48000, host_api="Windows WASAPI"),
    ]
    deduped = dedupe_input_devices(devices)
    assert len(deduped) == 2
    dgm = next(d for d in deduped if d.display_name == "DGM")
    assert dgm.index == 2  # WASAPI
    assert dgm.is_default is True  # padrão preservado da entrada duplicada


def test_dedupe_merges_truncated_mme_name() -> None:
    long_name = "Microfone (DGM USB Audio Device Pro)"
    devices = [
        AudioDeviceInfo(0, long_name[:31], 1, 44100, host_api="MME"),
        AudioDeviceInfo(1, long_name, 1, 48000, host_api="Windows WASAPI"),
    ]
    deduped = dedupe_input_devices(devices)
    assert len(deduped) == 1
    assert deduped[0].index == 1


def test_selection_saved_by_name_on_switch(tmp_path: Path) -> None:
    """Trocar no seletor salva nome+índice na hora; reabrir restaura pelo nome."""
    from jarvis.app import JarvisApplication

    settings = JarvisSettings.load(tmp_path / "configuracoes.json")
    app = object.__new__(JarvisApplication)
    app._app_settings = settings
    app._mic_devices = _devices()
    app._selected_mic_index = 0
    app._selected_mic_name = ""
    app._thread = None
    app._listener = None
    window_calls: list[tuple] = []
    app._window = SimpleNamespace(
        set_mic_devices=lambda devices, idx: window_calls.append(("devices", idx)),
        set_mic_device=lambda name, idx: window_calls.append(("device", name, idx)),
    )
    monitor_started: list[bool] = []
    app._start_mic_monitor = lambda: monitor_started.append(True)  # type: ignore[method-assign]
    app._stop_mic_monitor = lambda: None  # type: ignore[method-assign]

    app._handle_device_change(2, "DGM")

    reloaded = JarvisSettings.load(tmp_path / "configuracoes.json")
    assert reloaded.get_str("audio_e_microfone.microfone_nome") == "DGM"
    assert reloaded.get("audio_e_microfone.microfone_indice") == 2
    assert monitor_started  # medidor trocou junto, sem esperar o assistente
    assert ("device", "DGM", 2) in window_calls


class _FakeStream:
    def __init__(self, amplitude: int) -> None:
        self._amplitude = amplitude
        self.closed = False

    def read(self, frames: int, exception_on_overflow: bool = False) -> bytes:
        time.sleep(0.01)
        return struct.pack(f"<{frames}h", *([self._amplitude] * frames))

    def stop_stream(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


def _wait_for(predicate, timeout: float = 2.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def test_meter_monitor_switches_device_and_reports_level() -> None:
    levels: list[tuple] = []
    opened: list[int | None] = []
    streams: dict[int | None, _FakeStream] = {}

    def factory(index: int | None) -> _FakeStream:
        opened.append(index)
        streams[index] = _FakeStream(6000 if index == 2 else 0)
        return streams[index]

    monitor = MicLevelMonitor(
        on_level=lambda *args: levels.append(args), stream_factory=factory
    )
    try:
        monitor.start(0, "Realtek")
        assert _wait_for(lambda: monitor.is_running and len(levels) >= 2)
        assert monitor.active_device_index == 0
        assert monitor.signal_seen is False  # silêncio absoluto

        monitor.switch(2, "DGM")
        assert _wait_for(lambda: monitor.active_device_index == 2 and monitor.signal_seen)
        assert monitor.active_device_name == "DGM"
        assert monitor.last_rms > 1000
        assert streams[0].closed  # fluxo anterior fechado, sem dois fluxos
        assert opened == [0, 2]
    finally:
        monitor.stop()
    assert not monitor.is_running


def test_meter_sensitivity_affects_threshold() -> None:
    thresholds: list[float] = []
    monitor = MicLevelMonitor(
        on_level=lambda level, rms, noise, threshold, voice: thresholds.append(threshold),
        sensitivity=1.0,
        stream_factory=lambda index: _FakeStream(300),
    )
    try:
        monitor.start(2, "DGM")
        assert _wait_for(lambda: len(thresholds) >= 2)
        low = thresholds[-1]
        monitor.set_sensitivity(6.0)
        assert _wait_for(lambda: thresholds and thresholds[-1] < low)
    finally:
        monitor.stop()


def test_monitor_stop_joins_thread() -> None:
    before = {t.name for t in threading.enumerate()}
    monitor = MicLevelMonitor(stream_factory=lambda index: _FakeStream(100))
    monitor.start(1, "DGM")
    assert _wait_for(lambda: monitor.is_running)
    monitor.stop()
    assert not monitor.is_running
    assert {t.name for t in threading.enumerate()} <= before | {"MainThread"}
