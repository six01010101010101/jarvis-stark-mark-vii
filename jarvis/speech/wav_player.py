"""Reprodutor contínuo de WAV e PCM streaming em 48 kHz via PyAudio (0 cliques/cortes, parada < 20 ms)."""

from __future__ import annotations

import logging
import threading
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np

from jarvis.speech.voice_dsp import resample_pcm

logger = logging.getLogger(__name__)

OUTPUT_RATE = 48000
FRAME_MS = 20
CHUNK_SAMPLES = int(OUTPUT_RATE * FRAME_MS / 1000)
IDLE_CLOSE_S = 60.0


class SmoothWavPlayer:
    """Mantém fluxo PyAudio persistente para WAV local e streaming PCM GPU em tempo real."""

    def __init__(self, output_rate: int = OUTPUT_RATE) -> None:
        self._rate = int(output_rate)
        self._lock = threading.Lock()
        self._pa: Any = None
        self._stream: Any = None
        self._last_used = 0.0
        self._idle_timer: threading.Timer | None = None
        self._active_stop = threading.Event()

    def warm_up(self) -> bool:
        with self._lock:
            return self._ensure_stream() is not None

    def stop(self) -> None:
        self._active_stop.set()

    def close(self) -> None:
        with self._lock:
            self._close_locked()

    def _stopped(self, stop_event: threading.Event | None) -> bool:
        return self._active_stop.is_set() or (stop_event is not None and stop_event.is_set())

    def _ensure_stream(self) -> Any:
        if self._stream is not None:
            try:
                if self._stream.is_active():
                    self._last_used = time.monotonic()
                    return self._stream
            except Exception:
                self._close_locked()
        try:
            import pyaudio
            if self._pa is None:
                self._pa = pyaudio.PyAudio()
            self._stream = self._pa.open(
                format=pyaudio.paInt16, channels=1, rate=self._rate, output=True, frames_per_buffer=CHUNK_SAMPLES,
            )
            self._last_used = time.monotonic()
            self._schedule_idle_close()
            return self._stream
        except Exception as exc:
            logger.debug("SmoothWavPlayer indisponível (%s); usando fallback.", exc)
            self._close_locked()
            return None

    def _close_locked(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None
        stream, self._stream, pa, self._pa = self._stream, None, self._pa, None
        for obj, meths in ((stream, ("stop_stream", "close")), (pa, ("terminate",))):
            for m in (meths if obj is not None else ()):
                try:
                    getattr(obj, m)()
                except Exception:
                    pass

    def _schedule_idle_close(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()

        def _check() -> None:
            with self._lock:
                if self._stream is not None and time.monotonic() - self._last_used >= IDLE_CLOSE_S:
                    self._close_locked()
                elif self._stream is not None:
                    self._schedule_idle_close()

        self._idle_timer = threading.Timer(IDLE_CLOSE_S, _check)
        self._idle_timer.daemon = True
        self._idle_timer.start()

    def _write_pcm_frames(self, stream: Any, pcm_48k: bytes, stop_event: threading.Event | None) -> bool:
        step = CHUNK_SAMPLES * 2
        for pos in range(0, len(pcm_48k), step):
            chunk = pcm_48k[pos: pos + step]
            if self._stopped(stop_event):
                tail = np.frombuffer(chunk, dtype="<i2").astype(np.float32)
                if tail.size > 4:
                    ramp = np.linspace(1.0, 0.0, tail.size, dtype=np.float32)
                    stream.write(np.clip(tail * ramp, -32768.0, 32767.0).astype("<i2").tobytes())
                return False
            stream.write(chunk)
        return True

    def play_wav(self, wav_path: Path, stop_event: threading.Event | None = None) -> bool:
        try:
            with wave.open(str(wav_path), "rb") as w:
                channels, width, src_rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
                raw = w.readframes(w.getnframes())
        except Exception as exc:
            logger.debug("Falha ao ler WAV %s: %s", wav_path.name, exc)
            return False
        if not raw or width != 2:
            return False
        if channels > 1:
            raw = np.frombuffer(raw, dtype="<i2").reshape(-1, channels).mean(axis=1).astype("<i2").tobytes()
        pcm_48k = resample_pcm(raw, src_rate, self._rate) + b"\x00\x00" * int(self._rate * 0.04)
        with self._lock:
            self._active_stop.clear()
            stream = self._ensure_stream()
            if stream is None:
                return False
            try:
                self._write_pcm_frames(stream, pcm_48k, stop_event)
                self._last_used = time.monotonic()
                return True
            except Exception as exc:
                logger.debug("Falha PyAudio (%s); reabrindo na próxima.", exc)
                self._close_locked()
                return False

    def play_pcm_stream(
        self, chunk_iter: Any, *, src_rate: int = 24000,
        stop_event: threading.Event | None = None, on_first_audio: Any = None,
    ) -> bool:
        """Toca blocos PCM int16 em tempo real conforme chegam do streaming GPU."""
        with self._lock:
            self._active_stop.clear()
            stream = self._ensure_stream()
            if stream is None:
                return False
            tocou = False
            try:
                for raw in chunk_iter:
                    if self._stopped(stop_event):
                        break
                    if not raw:
                        continue
                    pcm_48k = resample_pcm(raw, src_rate, self._rate)
                    if not tocou:
                        tocou = True
                        if on_first_audio is not None:
                            try:
                                on_first_audio()
                            except Exception:
                                pass
                    if not self._write_pcm_frames(stream, pcm_48k, stop_event):
                        break
                if tocou and not self._stopped(stop_event):
                    stream.write(b"\x00\x00" * int(self._rate * 0.04))
                self._last_used = time.monotonic()
                return tocou
            except Exception as exc:
                logger.debug("Falha no streaming PyAudio (%s).", exc)
                self._close_locked()
                return False


_player: SmoothWavPlayer | None = None
_player_lock = threading.Lock()


def get_player() -> SmoothWavPlayer:
    global _player
    with _player_lock:
        if _player is None:
            _player = SmoothWavPlayer()
        return _player


def play_wav_smooth(wav_path: Path, stop_event: threading.Event | None = None) -> bool:
    return get_player().play_wav(wav_path, stop_event=stop_event)


def play_pcm_stream(chunk_iter: Any, *, src_rate: int = 24000, stop_event: threading.Event | None = None, on_first_audio: Any = None) -> bool:
    return get_player().play_pcm_stream(chunk_iter, src_rate=src_rate, stop_event=stop_event, on_first_audio=on_first_audio)


warm_up = lambda: get_player().warm_up()  # noqa: E731
stop_playback = lambda: get_player().stop()  # noqa: E731
