"""Dispositivos de áudio do sistema, medidor de RMS e adaptador de fluxo 16000Hz."""

from __future__ import annotations

import array
import logging
import math
import os
import queue
import struct
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Iterable

import pyaudio

from jarvis.speech.level import LevelTracker

logger = logging.getLogger(__name__)


class CaptureStreamError(OSError):
    """O fluxo de captura morreu: leituras falhando em sequência.

    Subclasse de OSError (quem já trata erro de áudio continua
    tratando), levantada quando o fluxo entrega erro atrás de erro —
    é o sinal para o loop de captura reabrir o MESMO dispositivo,
    em vez de girar em silêncio sobre chunks vazios (v1.3.3).
    """


CHUNK_SIZE = 1024
SAMPLE_RATE = 16000
FORMAT = pyaudio.paInt16
CHANNELS = 1


@dataclass(frozen=True)
class AudioDeviceInfo:
    """Informações de um dispositivo de entrada de microfone.

    ``host_api``/``is_default`` foram acrescentados na v1.2.1 (com padrões,
    para não quebrar quem constrói o objeto com os 4 campos originais): o
    PyAudio enumera o MESMO microfone físico uma vez por host API
    (MME/DirectSound/WASAPI...), e é isso que permite deduplicar a lista e
    saber qual entrada é o padrão do Windows.
    """

    index: int
    name: str
    sample_rate: int
    channels: int
    host_api: str = ""
    is_default: bool = False

    @property
    def display_name(self) -> str:
        """Nome limpo para a tela (sem índice, sem host API)."""
        return " ".join(str(self.name).split()).strip() or f"Microfone {self.index}"


@dataclass(frozen=True)
class StartupDeviceSelection:
    """Resultado da resolução ÚNICA do microfone de abertura.

    ``source``: "salvo" (escolha lembrada do usuário), "padrao_windows",
    "heuristica" ou "nenhum". ``notice`` é um aviso em linguagem simples
    para a linha de saúde do microfone (ex.: o microfone salvo sumiu).
    """

    device: AudioDeviceInfo | None
    source: str
    notice: str = ""

    @property
    def index(self) -> int | None:
        return self.device.index if self.device is not None else None


def normalize_device_name(name: object) -> str:
    """Normaliza um nome de microfone para comparação (sem acento/caixa)."""
    text = unicodedata.normalize("NFKD", str(name or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = " ".join(text.lower().split())
    return text.strip(" -|")


_HOST_API_SCORE = (("wasapi", 100), ("directsound", 60), ("wdm", 40), ("mme", 10))


def _host_api_score(host_api: str) -> int:
    low = normalize_device_name(host_api)
    for key, score in _HOST_API_SCORE:
        if key in low:
            return score
    return 0


def _same_physical_device(a: AudioDeviceInfo, b: AudioDeviceInfo) -> bool:
    na, nb = normalize_device_name(a.name), normalize_device_name(b.name)
    if not na or not nb:
        return False
    if na == nb:
        return True
    # O MME trunca nomes em 31/32 caracteres: um nome pode ser o prefixo
    # truncado do mesmo aparelho visto pelo WASAPI.
    short, long = sorted((na, nb), key=len)
    return len(short) >= 20 and long.startswith(short)


def dedupe_input_devices(devices: list[AudioDeviceInfo]) -> list[AudioDeviceInfo]:
    """Colapsa as repetições do mesmo microfone físico (uma por host API).

    Mantém a entrada WASAPI quando disponível (menor latência no Windows);
    se qualquer repetição era o padrão do Windows, a entrada mantida herda
    ``is_default=True`` para a seleção continuar enxergando o padrão real.
    """
    kept: list[AudioDeviceInfo] = []
    for dev in devices:
        pos = next((i for i, k in enumerate(kept) if _same_physical_device(k, dev)), None)
        if pos is None:
            kept.append(dev)
            continue
        current = kept[pos]
        winner = dev if _host_api_score(dev.host_api) > _host_api_score(current.host_api) else current
        if (current.is_default or dev.is_default) and not winner.is_default:
            winner = AudioDeviceInfo(
                index=winner.index, name=winner.name, sample_rate=winner.sample_rate,
                channels=winner.channels, host_api=winner.host_api, is_default=True,
            )
        kept[pos] = winner
    return kept


def windows_default_input_index(pa: object | None = None) -> int | None:
    """Índice do microfone padrão de entrada do Windows (None se indisponível)."""
    own = pa is None
    try:
        audio = pa if pa is not None else pyaudio.PyAudio()
        try:
            idx = int(audio.get_default_input_device_info().get("index", -1))  # type: ignore[union-attr]
            return idx if idx >= 0 else None
        finally:
            if own:
                audio.terminate()  # type: ignore[union-attr]
    except Exception:
        return None


def find_device_by_name(devices: list[AudioDeviceInfo], saved_name: object) -> AudioDeviceInfo | None:
    """Acha um aparelho pelo nome salvo (exato normalizado, depois parcial)."""
    wanted = normalize_device_name(saved_name)
    if not wanted:
        return None
    for dev in devices:
        if normalize_device_name(dev.name) == wanted:
            return dev
    for dev in devices:
        name = normalize_device_name(dev.name)
        if name and (wanted in name or name in wanted):
            return dev
    return None


def compute_rms(data: bytes) -> int:
    """Calcula o valor RMS (Root Mean Square) da energia sonora do buffer PCM 16-bit."""
    count = len(data) // 2
    if count == 0:
        return 0
    try:
        import audioop
        return audioop.rms(data, 2)
    except ImportError:
        shorts = struct.unpack(f"<{count}h", data)
        return int(math.sqrt(sum(s * s for s in shorts) / count))


def apply_bandpass_85_3400(data: bytes, sample_rate: int = SAMPLE_RATE) -> bytes:
    """Filtro Passa-Banda (85Hz a 3400Hz) para cortar latidos/miados agudos e batidas graves."""
    if len(data) < 64:
        return data
    try:
        import numpy as np
        samples = np.frombuffer(data, dtype=np.int16).astype(np.float32)
        spec = np.fft.rfft(samples)
        freqs = np.fft.rfftfreq(len(samples), d=1.0 / float(max(sample_rate, 8000)))
        filtered = np.fft.irfft(spec * ((freqs >= 85.0) & (freqs <= 3400.0)), n=len(samples))
        return np.clip(filtered, -32768.0, 32767.0).astype(np.int16).tobytes()
    except Exception:
        return data


# ---------------------------------------------------------------------------
# Conversão para 16 kHz mono (v1.3.0 — correção definitiva do microfone)
#
# Causa raiz do "não foi ainda" na v1.2.1: a deduplicação passou a preferir
# a entrada WASAPI do aparelho, mas a captura (sr.Microphone) abria essa
# entrada forçando canais=1 e formato paInt16. Em modo compartilhado o
# WASAPI só aceita o formato de mixagem do aparelho (tipicamente
# 44,1/48 kHz, 2 canais, float32): pedir mono/int16 pode ser recusado
# (a abertura falha) ou entregar silêncio. Nas entradas MME/DirectSound o
# Windows converte sozinho, por isso "antes funcionava". A correção é
# abrir SEMPRE no formato nativo do aparelho (taxa e canais dele) e
# converter aqui, em Python puro, para os 16 kHz mono que o VAD/STT usa.
# ---------------------------------------------------------------------------

def _clamp_int16(value: float) -> int:
    if value > 32767.0:
        return 32767
    if value < -32768.0:
        return -32768
    return int(round(value))


def _downmix_int16(samples: array.array, channels: int) -> list[int]:
    """Mistura canais intercalados int16 para mono (média por quadro)."""
    channels = max(1, int(channels or 1))
    frames = len(samples) // channels
    if channels == 1:
        return list(samples[:frames])
    mono: list[int] = []
    for f in range(frames):
        base = f * channels
        mono.append(_clamp_int16(sum(samples[base:base + channels]) / channels))
    return mono


def resample_pcm16(data: bytes, src_rate: int, dst_rate: int = SAMPLE_RATE,
                   channels: int = 1) -> bytes:
    """Converte PCM int16 intercalado para mono em ``dst_rate`` (padrão 16 kHz).

    Downmix por média + reamostragem por interpolação linear, só com a
    biblioteca padrão (sem numpy). Tolera entrada vazia ou com número
    ímpar de bytes (o byte solto final é descartado).
    """
    if not data:
        return b""
    usable = len(data) - (len(data) % 2)
    if usable <= 0:
        return b""
    samples = array.array("h")
    samples.frombytes(bytes(data[:usable]))
    if struct.pack("=h", 1) != struct.pack("<h", 1):  # pragma: no cover - big-endian
        samples.byteswap()
    mono = _downmix_int16(samples, channels)
    if not mono:
        return b""
    src = int(src_rate or dst_rate)
    dst = int(dst_rate or SAMPLE_RATE)
    if src <= 0 or dst <= 0 or src == dst:
        out = array.array("h", mono)
    else:
        out_len = max(1, int(round(len(mono) * dst / src)))
        ratio = src / dst
        resampled: list[int] = []
        last = len(mono) - 1
        for i in range(out_len):
            pos = i * ratio
            j = int(pos)
            if j >= last:
                resampled.append(mono[last])
            else:
                frac = pos - j
                resampled.append(_clamp_int16(mono[j] * (1.0 - frac) + mono[j + 1] * frac))
        out = array.array("h", resampled)
    if struct.pack("=h", 1) != struct.pack("<h", 1):  # pragma: no cover - big-endian
        out.byteswap()
    return out.tobytes()


def float32_to_pcm16(data: bytes, channels: int = 1, src_rate: int = SAMPLE_RATE,
                     dst_rate: int = SAMPLE_RATE) -> bytes:
    """Converte PCM float32 intercalado (-1..1) para int16 mono.

    Se ``src_rate`` diferir de ``dst_rate``, reamostra junto (usado quando
    o aparelho só abre em float32 na taxa nativa).
    """
    if not data:
        return b""
    usable = len(data) - (len(data) % 4)
    if usable <= 0:
        return b""
    floats = array.array("f")
    floats.frombytes(bytes(data[:usable]))
    if struct.pack("=f", 1.0) != struct.pack("<f", 1.0):  # pragma: no cover - big-endian
        floats.byteswap()
    channels = max(1, int(channels or 1))
    frames = len(floats) // channels
    mono: list[int] = []
    for f in range(frames):
        base = f * channels
        value = sum(floats[base:base + channels]) / channels
        mono.append(_clamp_int16(max(-1.0, min(1.0, value)) * 32767.0))
    pcm = array.array("h", mono).tobytes()
    if int(src_rate or dst_rate) != int(dst_rate or SAMPLE_RATE):
        return resample_pcm16(pcm, int(src_rate), int(dst_rate), channels=1)
    return pcm


def _sanitize_rate_channels(rate: object, channels: object) -> tuple[int, int]:
    """Normaliza (taxa, canais) vindos de enumeração/dublês.

    Alguns dublês antigos montam ``AudioDeviceInfo`` com os campos
    trocados (taxa=1, canais=48000); dados reais nunca têm taxa < 8000
    nem milhares de canais, então a troca é segura de desfazer.
    """
    try:
        r = int(rate)  # type: ignore[arg-type]
    except Exception:
        r = 0
    try:
        c = int(channels)  # type: ignore[arg-type]
    except Exception:
        c = 0
    if r < 8000 and c >= 8000:
        r, c = c, r
    if r < 8000:
        r = 48000
    if c <= 0 or c > 64:
        c = 1
    return r, c


class _ConvertedStream:
    """Fluxo que entrega 16 kHz mono int16 a partir do fluxo nativo.

    ``read(n)`` devolve exatamente ``n`` quadros convertidos (2*n bytes)
    sempre que o aparelho entrega dados; o excedente convertido fica em
    buffer para a próxima leitura (nada se perde entre chunks).
    """

    def __init__(self, raw_stream: object, native_rate: int, native_channels: int,
                 sample_format: int) -> None:
        self._raw = raw_stream
        self._native_rate = int(native_rate)
        self._native_channels = max(1, int(native_channels))
        self._format = sample_format
        self._buffer = bytearray()
        self._closed = False

    def _convert(self, data: bytes) -> bytes:
        if self._format == getattr(pyaudio, "paFloat32", 1):
            return float32_to_pcm16(data, channels=self._native_channels,
                                    src_rate=self._native_rate, dst_rate=SAMPLE_RATE)
        return resample_pcm16(data, self._native_rate, SAMPLE_RATE,
                              channels=self._native_channels)

    def read(self, frames: int, exception_on_overflow: bool = False) -> bytes:
        want = max(0, int(frames)) * 2
        if want == 0:
            return b""
        while len(self._buffer) < want and not self._closed:
            missing_frames = (want - len(self._buffer)) // 2
            raw_frames = max(256, int(math.ceil(missing_frames * self._native_rate / SAMPLE_RATE)))
            try:
                data = self._raw.read(raw_frames, exception_on_overflow=exception_on_overflow)  # type: ignore[union-attr]
            except TypeError:
                data = self._raw.read(raw_frames)  # type: ignore[union-attr]
            if not data:
                break
            self._buffer.extend(self._convert(bytes(data)))
        out = bytes(self._buffer[:want])
        del self._buffer[:want]
        return out

    def stop_stream(self) -> None:
        try:
            self._raw.stop_stream()  # type: ignore[union-attr]
        except Exception:
            pass

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._raw.close()  # type: ignore[union-attr]
        except Exception:
            pass

    def __getattr__(self, name: str) -> object:
        return getattr(self._raw, name)


class NativeMicrophone:
    """Microfone aberto no formato NATIVO do aparelho, entregue em 16 kHz mono.

    Substituto do ``sr.Microphone`` com a mesma interface que o listener
    usa (context manager, ``stream.read(n, exception_on_overflow=False)``,
    ``SAMPLE_RATE``/``SAMPLE_WIDTH``/``CHUNK``), mas sem forçar mono/int16
    numa entrada WASAPI — ver o comentário da causa raiz acima.

    Ordem de tentativas de abertura (todas na taxa nativa, exceto a
    última): int16 nos canais nativos (até 2) → int16 mono → float32 nos
    canais nativos → float32 mono → int16 mono a 16 kHz (último recurso,
    para entradas MME que convertem qualquer formato).

    ``pa_factory``: callable que devolve um objeto tipo ``pyaudio.PyAudio``
    (injeção para testes). ``raw_devices``: lista bruta de
    ``AudioDeviceInfo`` já enumerada (evita reenumerar e informa nome/
    host API/taxa sem consultar o PyAudio de novo).
    """

    SAMPLE_RATE = SAMPLE_RATE
    SAMPLE_WIDTH = 2
    CHUNK = CHUNK_SIZE

    def __init__(self, device_index: int | None = None, pa_factory: Callable[[], object] | None = None,
                 raw_devices: list[AudioDeviceInfo] | None = None, chunk_size: int = CHUNK_SIZE) -> None:
        self.device_index = device_index
        self.CHUNK = int(chunk_size) or CHUNK_SIZE
        self._pa_factory = pa_factory
        self._raw_devices = list(raw_devices) if raw_devices is not None else None
        self.stream: _ConvertedStream | None = None
        self.device_name = ""
        self.host_api = ""
        self.native_rate = SAMPLE_RATE
        self.native_channels = 1
        self.sample_format = FORMAT
        self._audio: object | None = None

    # -- abertura ---------------------------------------------------------
    def _device_facts(self, audio: object) -> tuple[str, str, int, int]:
        """(nome, host_api, taxa_nativa, canais_nativos) do aparelho alvo."""
        if self._raw_devices is not None and self.device_index is not None:
            for dev in self._raw_devices:
                if dev.index == self.device_index:
                    rate, channels = _sanitize_rate_channels(dev.sample_rate, dev.channels)
                    return dev.name, dev.host_api or "", rate, channels
        info: dict = {}
        if self.device_index is not None:
            info = dict(audio.get_device_info_by_index(self.device_index))  # type: ignore[union-attr]
        else:
            info = dict(audio.get_default_input_device_info())  # type: ignore[union-attr]
            try:
                self.device_index = int(info.get("index", -1))
                if self.device_index is not None and self.device_index < 0:
                    self.device_index = None
            except Exception:
                pass
        rate, channels = _sanitize_rate_channels(
            info.get("defaultSampleRate", 48000), info.get("maxInputChannels", 1))
        host_api = ""
        try:
            host_info = audio.get_host_api_info_by_index(int(info.get("hostApi", -1)))  # type: ignore[union-attr]
            host_api = str(host_info.get("name", ""))
        except Exception:
            host_api = ""
        return str(info.get("name", "")), host_api, rate, channels

    def __enter__(self) -> "NativeMicrophone":
        if self.stream is not None:
            raise RuntimeError("Este microfone já está aberto.")
        audio = self._pa_factory() if self._pa_factory is not None else pyaudio.PyAudio()
        self._audio = audio
        try:
            name, host_api, native_rate, native_channels = self._device_facts(audio)
            self.device_name = " ".join(str(name).split()) or self.device_name
            self.host_api = host_api
            capped = min(max(native_channels, 1), 2)
            pa_float32 = getattr(pyaudio, "paFloat32", 1)
            attempts: list[tuple[int, int, int]] = []
            for fmt, chans, rate in (
                (FORMAT, capped, native_rate),
                (FORMAT, 1, native_rate),
                (pa_float32, capped, native_rate),
                (pa_float32, 1, native_rate),
                (FORMAT, 1, SAMPLE_RATE),
            ):
                if (fmt, chans, rate) not in attempts:
                    attempts.append((fmt, chans, rate))
            last_error: Exception | None = None
            for fmt, chans, rate in attempts:
                try:
                    raw = audio.open(  # type: ignore[union-attr]
                        format=fmt, channels=chans, rate=rate, input=True,
                        input_device_index=self.device_index, frames_per_buffer=self.CHUNK,
                    )
                except Exception as exc:
                    last_error = exc
                    logger.debug("Abertura nativa falhou (fmt=%s canais=%s taxa=%s): %s",
                                 fmt, chans, rate, exc)
                    continue
                self.native_rate = int(rate)
                self.native_channels = int(chans)
                self.sample_format = fmt
                self.stream = _ConvertedStream(raw, rate, chans, fmt)
                return self
            raise last_error or OSError("Não consegui abrir o microfone em nenhum formato.")
        except Exception:
            self._terminate_audio()
            self.stream = None
            raise

    def _terminate_audio(self) -> None:
        audio, self._audio = self._audio, None
        if audio is not None:
            try:
                audio.terminate()  # type: ignore[union-attr]
            except Exception:
                pass

    def close(self) -> None:
        stream, self.stream = self.stream, None
        if stream is not None:
            stream.stop_stream()
            stream.close()
        self._terminate_audio()

    # Compatível com o uso como "audio" no MicLevelMonitor.
    def terminate(self) -> None:
        self.close()

    def __exit__(self, *args: object) -> bool:
        self.close()
        return False


def host_api_alternatives(device_index: int | None,
                          raw_devices: list[AudioDeviceInfo] | None = None) -> list[AudioDeviceInfo]:
    """Outras entradas (host APIs) do MESMO microfone físico, melhores primeiro.

    Ordem: WASAPI > DirectSound > WDM > MME. É o que permite, se a
    entrada WASAPI do DGM recusar a abertura ou entregar silêncio,
    abrir o mesmo aparelho via MME sem trocar de microfone.
    """
    if device_index is None:
        return []
    raw = raw_devices
    if raw is None:
        try:
            raw = list_input_devices(dedupe=False)
        except Exception:
            return []
    target = next((d for d in raw if d.index == device_index), None)
    if target is None:
        return []
    alternatives = [
        d for d in raw
        if d.index != device_index and _same_physical_device(target, d)
    ]
    alternatives.sort(key=lambda d: _host_api_score(d.host_api), reverse=True)
    return alternatives


def candidate_entries(device_index: int | None,
                      raw_devices: list[AudioDeviceInfo] | None = None) -> list[AudioDeviceInfo]:
    """Entradas a tentar, em ordem: a pedida primeiro, depois as alternativas."""
    if device_index is None:
        return []
    raw = raw_devices
    if raw is None:
        try:
            raw = list_input_devices(dedupe=False)
        except Exception:
            return []
    target = next((d for d in raw if d.index == device_index), None)
    if target is None:
        return []
    return [target, *host_api_alternatives(device_index, raw)]


def list_input_devices(dedupe: bool = True) -> list[AudioDeviceInfo]:
    """Varre os microfones disponíveis, já sem repetições por host API."""
    p = pyaudio.PyAudio()
    devices: list[AudioDeviceInfo] = []
    try:
        default_idx = windows_default_input_index(p)
        for idx in range(p.get_device_count()):
            try:
                info = p.get_device_info_by_index(idx)
                max_in = int(info.get("maxInputChannels", 0))
                if max_in <= 0:
                    continue
                name = " ".join(str(info.get("name", f"Microfone {idx}")).split())
                rate = int(info.get("defaultSampleRate", 48000))
                host_api = ""
                try:
                    host_info = p.get_host_api_info_by_index(int(info.get("hostApi", -1)))
                    host_api = str(host_info.get("name", ""))
                except Exception:
                    host_api = ""
                devices.append(AudioDeviceInfo(
                    index=idx, name=name, sample_rate=rate, channels=max_in,
                    host_api=host_api, is_default=(idx == default_idx),
                ))
            except Exception:
                continue
    finally:
        p.terminate()
    return dedupe_input_devices(devices) if dedupe else devices


def test_device_connectivity(device_index: int,
                             pa_factory: Callable[[], object] | None = None,
                             raw_devices: list[AudioDeviceInfo] | None = None) -> bool:
    """Verifica se o microfone abre (formato nativo) e entrega áudio de verdade.

    Antes abria mono na taxa nativa — o mesmo formato que a entrada
    WASAPI pode recusar; agora usa o mesmo caminho da captura real
    (``NativeMicrophone``), então o teste prova o que a captura vai fazer.
    """
    try:
        with NativeMicrophone(device_index, pa_factory=pa_factory,
                              raw_devices=raw_devices) as mic:
            if mic.stream is None:
                return False
            data = mic.stream.read(256, exception_on_overflow=False)
            return len(data) > 0
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Assistente de detecção: "fale agora" -> acha o microfone com sinal real
# ---------------------------------------------------------------------------

_BLACKLIST_WORDS = ("mixagem", "stereo mix", "virtual", "cable", "steam", "mapeador")


@dataclass(frozen=True)
class MicProbeResult:
    """Resultado da sondagem de um candidato na detecção de microfone."""

    device: AudioDeviceInfo
    peak_rms: int
    mean_rms: int
    score: float
    error: str = ""

    @property
    def noise_rms(self) -> int:
        return self.mean_rms


@dataclass(frozen=True)
class MicDetectionResult:
    """Resultado do assistente de detecção de microfone.

    ``device`` é o microfone com sinal real mais forte (ou ``None`` se
    nenhum captou nada); ``message`` é o texto pronto para a tela, em
    português simples; ``results`` traz a sondagem de cada candidato.
    """

    device: AudioDeviceInfo | None
    peak_rms: int = 0
    noise_rms: int = 0
    score: float = 0.0
    message: str = ""
    results: list[MicProbeResult] = field(default_factory=list)


def probe_device_signal(device: AudioDeviceInfo | int, seconds: float = 1.2,
                        pa_factory: Callable[[], object] | None = None,
                        stream_factory: Callable[[int | None], object] | None = None,
                        raw_devices: list[AudioDeviceInfo] | None = None) -> tuple[int, int]:
    """Escuta um aparelho por ``seconds`` e devolve (pico RMS, RMS médio).

    Sequencial e protegido: qualquer falha de abertura/leitura devolve
    ``(0, 0)`` em vez de levantar. ``stream_factory`` (testes) recebe o
    índice e devolve um fluxo já em 16 kHz mono com ``read(n)``.
    """
    index = device.index if isinstance(device, AudioDeviceInfo) else device
    total_frames = max(CHUNK_SIZE, int(float(seconds) * SAMPLE_RATE))
    peak = 0
    total_rms = 0
    chunks = 0
    try:
        if stream_factory is not None:
            stream = stream_factory(index)
            try:
                read = stream.read  # type: ignore[union-attr]
                remaining = total_frames
                while remaining > 0:
                    data = read(min(CHUNK_SIZE, remaining), exception_on_overflow=False)
                    if not data:
                        break
                    rms = compute_rms(bytes(data))
                    peak = max(peak, rms)
                    total_rms += rms
                    chunks += 1
                    remaining -= len(data) // 2
            finally:
                for closer in ("stop_stream", "close"):
                    try:
                        getattr(stream, closer)()
                    except Exception:
                        pass
        else:
            with NativeMicrophone(index, pa_factory=pa_factory,
                                  raw_devices=raw_devices) as mic:
                if mic.stream is None:
                    return (0, 0)
                remaining = total_frames
                while remaining > 0:
                    data = mic.stream.read(min(CHUNK_SIZE, remaining),
                                           exception_on_overflow=False)
                    if not data:
                        break
                    rms = compute_rms(data)
                    peak = max(peak, rms)
                    total_rms += rms
                    chunks += 1
                    remaining -= len(data) // 2
    except Exception:
        return (0, 0)
    return (peak, int(total_rms / chunks) if chunks else 0)


def detect_microphone(devices: list[AudioDeviceInfo],
                      probe: Callable[[AudioDeviceInfo], tuple[int, int]] | None = None,
                      seconds_per_device: float = 1.2,
                      on_progress: Callable[..., None] | None = None) -> MicDetectionResult:
    """Sonda cada candidato e escolhe o microfone com sinal real mais forte.

    Pensado para o botão "Detectar microfone": o usuário fala enquanto
    cada aparelho é escutado por ``seconds_per_device`` (sequencial —
    nunca dois fluxos ao mesmo tempo). Aparelhos virtuais/de mixagem são
    pulados, a menos que só existam eles. ``probe`` é injetável para
    testes: ``probe(device) -> (pico_rms, rms_medio)``.
    """
    candidates = dedupe_input_devices(list(devices or []))
    real = [d for d in candidates
            if not any(word in normalize_device_name(d.name) for word in _BLACKLIST_WORDS)]
    if real:
        candidates = real
    if not candidates:
        return MicDetectionResult(
            device=None,
            message="Nenhum microfone foi encontrado neste computador. "
                    "Conecte o fone/microfone e tente detectar de novo.",
        )
    check = probe or (lambda d: probe_device_signal(d, seconds=seconds_per_device))
    results: list[MicProbeResult] = []
    for pos, dev in enumerate(candidates):
        if on_progress is not None:
            try:
                on_progress(dev, pos, len(candidates))
            except TypeError:
                try:
                    on_progress(dev)
                except Exception:
                    pass
            except Exception:
                pass
        try:
            peak, mean = check(dev)
            peak, mean = int(peak), int(mean)
            error = ""
        except Exception as exc:
            peak, mean, error = 0, 0, str(exc)
        # Pontuação: o quanto o pico se destaca do nível médio/ruído.
        score = float(max(0, peak - mean))
        results.append(MicProbeResult(device=dev, peak_rms=peak, mean_rms=mean,
                                      score=score, error=error))
    best = max(results, key=lambda r: (r.score, r.peak_rms))
    has_signal = best.peak_rms >= 250 and best.score >= 120
    if not has_signal:
        return MicDetectionResult(
            device=None,
            peak_rms=best.peak_rms, noise_rms=best.mean_rms, score=best.score,
            message=(
                "Não detectei sinal em nenhum microfone. Fale perto do microfone "
                "durante a detecção, confira se ele não está no mudo e se o Windows "
                "liberou o microfone para aplicativos (Configurações > Privacidade "
                "e segurança > Microfone)."
            ),
            results=results,
        )
    strength = "sinal forte" if best.peak_rms >= 1500 else "sinal detectado"
    return MicDetectionResult(
        device=best.device,
        peak_rms=best.peak_rms, noise_rms=best.mean_rms, score=best.score,
        message=f"Microfone detectado: {best.device.display_name} — {strength} "
                f"(pico RMS {best.peak_rms})",
        results=results,
    )


def _heuristic_pick(devices: list[AudioDeviceInfo], probe: Callable[[int], bool] | None) -> AudioDeviceInfo | None:
    """Último recurso: palavras-chave + conectividade (nunca vence o padrão)."""
    env_idx = os.getenv("JARVIS_MIC_INDEX") or os.getenv("JARVIS_MICROPHONE_INDEX")
    if env_idx and env_idx.strip().isdigit():
        target = int(env_idx.strip())
        for d in devices:
            if d.index == target:
                return d
    check = probe or test_device_connectivity
    blacklist = ("mixagem", "stereo mix", "virtual", "cable", "steam", "mapeador")
    priority = ("microfone", "microphone", "mic", "headset", "realtek", "array", "fone", "usb")
    first_priority: AudioDeviceInfo | None = None
    for d in devices:
        low = d.name.lower()
        if any(b in low for b in blacklist):
            continue
        if any(word in low for word in priority):
            if first_priority is None:
                first_priority = d
            try:
                if check(d.index):
                    return d
            except Exception:
                continue
    if first_priority is not None:
        return first_priority
    for d in devices:
        try:
            if check(d.index):
                return d
        except Exception:
            continue
    return devices[0] if devices else None


DEFAULT_PREFERRED_MIC_KEYWORDS: tuple[str, ...] = ("dgm",)


def is_virtual_or_mix_device(device: AudioDeviceInfo) -> bool:
    """Mixagem estéreo, cabos virtuais, Steam, mapeador: nunca é a voz do Ken."""
    low = normalize_device_name(device.name)
    return any(word in low for word in _BLACKLIST_WORDS)


def find_preferred_device(
    devices: list[AudioDeviceInfo], keywords: Iterable[str] | str | None,
) -> AudioDeviceInfo | None:
    """Primeiro aparelho cujo nome contém uma das palavras preferidas (ex.: "DGM")."""
    if isinstance(keywords, str):
        keywords = [k for k in keywords.replace(";", ",").split(",")]
    wanted = [normalize_device_name(k) for k in (keywords or ()) if str(k or "").strip()]
    for word in wanted:
        for dev in devices:
            if word and word in normalize_device_name(dev.name) and not is_virtual_or_mix_device(dev):
                return dev
    return None


def resolve_startup_device(
    devices: list[AudioDeviceInfo],
    *,
    saved_name: object = "",
    saved_index: int | None = None,
    windows_default_index: int | None = None,
    probe: Callable[[int], bool] | None = None,
    preferred: Iterable[str] | str | None = DEFAULT_PREFERRED_MIC_KEYWORDS,
) -> StartupDeviceSelection:
    """Resolve, UMA vez, qual microfone o Jarvis usa ao abrir.

    Ordem (correção do relato do Ken — o seletor abria em outro microfone):
    1) o microfone que o usuário escolheu da última vez, restaurado pelo
       NOME salvo (índice muda entre reinicializações; nome, não);
    2) o microfone padrão de entrada do Windows (o que está ligado e
       definido como padrão no sistema — ex.: o DGM do Ken);
    3) só então a heurística antiga de palavras-chave/conectividade.

    Se o microfone salvo não estiver presente, cai para o padrão do
    Windows COM aviso — nunca fingindo que a escolha foi aplicada.
    """
    devices = dedupe_input_devices(list(devices))
    if not devices:
        return StartupDeviceSelection(None, "nenhum", "Nenhum microfone encontrado neste computador.")

    notice = ""
    saved_label = str(saved_name or "").strip()
    if saved_label:
        found = find_device_by_name(devices, saved_label)
        if found is not None:
            return StartupDeviceSelection(found, "salvo")
        notice = (
            f"O microfone salvo '{saved_label}' não foi encontrado agora; "
            "usando o microfone padrão do Windows."
        )
    elif isinstance(saved_index, int):
        # Compatibilidade: configurações antigas só guardavam o índice.
        for dev in devices:
            if dev.index == saved_index:
                return StartupDeviceSelection(dev, "salvo")

    # v1.4.0: microfone preferido pelo nome (o DGM do Ken), mesmo quando o
    # padrão do Windows é outro (fone Bluetooth, webcam...). Configurável em
    # audio_e_microfone.microfone_preferido; vazio desliga.
    preferred_dev = find_preferred_device(devices, preferred)
    if preferred_dev is not None and not (
        preferred_dev.is_default or preferred_dev.index == windows_default_index
    ):
        return StartupDeviceSelection(preferred_dev, "preferido", notice)

    default_dev: AudioDeviceInfo | None = None
    if windows_default_index is not None:
        # O índice padrão pode ser o de uma repetição deduplicada: casa pelo
        # aparelho marcado is_default ou pelo índice exato.
        default_dev = next((d for d in devices if d.index == windows_default_index), None)
        if default_dev is None:
            default_dev = next((d for d in devices if d.is_default), None)
    else:
        default_dev = next((d for d in devices if d.is_default), None)
        if default_dev is None:
            # Lista montada à mão (testes/legado): pergunta ao sistema.
            sys_idx = windows_default_input_index()
            if sys_idx is not None:
                default_dev = next((d for d in devices if d.index == sys_idx), None)
    if default_dev is not None and not is_virtual_or_mix_device(default_dev):
        # v1.4.0: um "Mixagem estéreo"/virtual como padrão do Windows nunca
        # vence: ele não capta voz, e o Jarvis ficaria surdo.
        return StartupDeviceSelection(default_dev, "padrao_windows", notice)

    picked = _heuristic_pick(devices, probe)
    if picked is not None:
        return StartupDeviceSelection(picked, "heuristica", notice)
    return StartupDeviceSelection(None, "nenhum", notice)


def pick_default_device_index(
    devices: list[AudioDeviceInfo],
    *,
    saved_name: object = "",
    saved_index: int | None = None,
    windows_default_index: int | None = None,
    probe: Callable[[int], bool] | None = None,
    preferred: Iterable[str] | str | None = DEFAULT_PREFERRED_MIC_KEYWORDS,
) -> int | None:
    """Índice do microfone de abertura (ver resolve_startup_device)."""
    return resolve_startup_device(
        devices, saved_name=saved_name, saved_index=saved_index,
        windows_default_index=windows_default_index, probe=probe, preferred=preferred,
    ).index


class MicLevelMonitor:
    """Medidor de nível AO VIVO de um microfone, fora da captura do assistente.

    Existe para a tela mostrar sensibilidade/nível assim que abre e ao
    trocar o seletor, antes de "Iniciar Assistente". Quem coordena (app.py)
    garante que ele NUNCA roda ao mesmo tempo que o listener captura — é um
    fluxo PyAudio por vez no aparelho. Trocar de aparelho fecha o fluxo
    antigo antes de abrir o novo; ``stop()`` encerra a thread sem vazamento.
    """

    def __init__(
        self,
        on_level: Callable[..., None] | None = None,
        *,
        sensitivity: float = 3.0,
        stream_factory: Callable[[int | None], object] | None = None,
        chunk_size: int = CHUNK_SIZE,
        pa_factory: Callable[[], object] | None = None,
    ) -> None:
        self._on_level = on_level
        self._sensitivity = max(1.0, min(6.0, float(sensitivity)))
        self._stream_factory = stream_factory
        self._pa_factory = pa_factory
        self._chunk_size = int(chunk_size)
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._device_index: int | None = None
        self._device_name = ""
        self._last_rms = 0
        self._last_level = 0.0
        self._signal_seen = False
        self._tracker = LevelTracker(sensitivity=self._sensitivity)
        self._error = ""

    @property
    def error(self) -> str:
        return self._error

    @property
    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._stop_event.is_set())

    @property
    def active_device_index(self) -> int | None:
        return self._device_index

    @property
    def active_device_name(self) -> str:
        return self._device_name

    @property
    def last_rms(self) -> int:
        return self._last_rms

    @property
    def last_level(self) -> float:
        return self._last_level

    @property
    def signal_seen(self) -> bool:
        return self._signal_seen

    def set_sensitivity(self, value: float) -> None:
        self._sensitivity = max(1.0, min(6.0, float(value)))
        self._tracker.set_sensitivity(self._sensitivity)

    def start(self, device_index: int | None, device_name: str = "") -> bool:
        """Começa a medir o aparelho indicado (fecha o anterior, se houver)."""
        with self._lock:
            self._stop_locked()
            self._device_index = device_index
            self._device_name = device_name or "Microfone Padrão"
            self._last_rms = 0
            self._last_level = 0.0
            self._signal_seen = False
            self._tracker.reset()
            self._error = ""
            self._stop_event = threading.Event()
            stop_event = self._stop_event
            self._thread = threading.Thread(
                target=self._run, args=(device_index, stop_event),
                name="jarvis-mic-level-monitor", daemon=True,
            )
            self._thread.start()
            return True

    def switch(self, device_index: int | None, device_name: str = "") -> bool:
        """Troca o aparelho medido imediatamente (usado ao mudar o seletor)."""
        return self.start(device_index, device_name)

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()

    def _stop_locked(self) -> None:
        self._stop_event.set()
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)

    def _open_stream(self, device_index: int | None) -> tuple[object, object | None]:
        if self._stream_factory is not None:
            return self._stream_factory(device_index), None
        # Abertura NATIVA (taxa/canais do aparelho) com conversão para
        # 16 kHz mono: o medidor mede exatamente o que a captura ouve,
        # inclusive em entrada WASAPI estéreo. Se a entrada pedida
        # recusar, tenta o mesmo aparelho físico via outra host API.
        raw: list[AudioDeviceInfo] | None = None
        entries: list[int | None] = [device_index]
        if device_index is not None and self._pa_factory is None:
            try:
                raw = list_input_devices(dedupe=False)
                entries = [d.index for d in candidate_entries(device_index, raw)] or entries
            except Exception:
                raw = None
        last_error: Exception | None = None
        for entry in entries:
            mic = NativeMicrophone(entry, pa_factory=self._pa_factory,
                                   raw_devices=raw, chunk_size=self._chunk_size)
            try:
                mic.__enter__()
            except Exception as exc:
                last_error = exc
                continue
            if mic.stream is None:
                mic.close()
                continue
            if entry != device_index:
                # Mesmo microfone físico, outra host API: o medidor passa
                # a apontar para a entrada que realmente abriu.
                self._device_index = entry
                if mic.device_name:
                    self._device_name = mic.device_name
                logger.warning(
                    "Medidor abriu o microfone via host API alternativa "
                    "(índice %s, %s).", entry, mic.host_api or "?",
                )
            return mic.stream, mic
        raise last_error or OSError("Não consegui abrir o microfone para o medidor.")

    def _run(self, device_index: int | None, stop_event: threading.Event) -> None:
        stream: object | None = None
        audio: object | None = None
        try:
            stream, audio = self._open_stream(device_index)
            while not stop_event.is_set():
                try:
                    data = stream.read(self._chunk_size, exception_on_overflow=False)  # type: ignore[union-attr]
                except TypeError:
                    data = stream.read(self._chunk_size)  # type: ignore[union-attr]
                if not data:
                    time.sleep(0.02)
                    continue
                self._publish(compute_rms(bytes(data)))
        except Exception as exc:
            self._error = str(exc)
            logger.warning("Monitor de nível do microfone indisponível: %s", exc)
            self._publish(0)
        finally:
            for closer in (
                lambda: stream.stop_stream(),  # type: ignore[union-attr]
                lambda: stream.close(),  # type: ignore[union-attr]
                lambda: audio.terminate(),  # type: ignore[union-attr]
            ):
                try:
                    if stream is not None or audio is not None:
                        closer()
                except Exception:
                    pass

    def _publish(self, raw_rms: int) -> None:
        # Piso/limiar/nível compartilhados (level.py): o tracker escala o
        # rms pela sensibilidade; fala baixa não empurra o limiar para cima
        # de si mesma, e som baixo mas presente chega a 0.45 no medidor.
        level, is_voice = self._tracker.update(raw_rms)
        rms = self._tracker.last_scaled_rms
        threshold = self._tracker.threshold
        if is_voice:
            self._signal_seen = True
        self._last_rms = rms
        self._last_level = level
        if self._on_level:
            try:
                self._on_level(level, rms, int(self._tracker.noise_floor), threshold, is_voice)
            except TypeError:
                try:
                    self._on_level(level)
                except Exception:
                    pass
            except Exception:
                pass


class ContinuousAudioStream:
    """Adaptador de fluxo contínuo de áudio para compatibilidade e monitoramento."""

    def __init__(self, device_index: int | None = None, on_volume: Callable[[float], None] | None = None) -> None:
        self._device_index, self._on_volume = device_index, on_volume
        self._queue: queue.Queue[tuple[bytes, int]] = queue.Queue(maxsize=60)
        self._stop_event = threading.Event()

    @property
    def sample_rate(self) -> int:
        return SAMPLE_RATE

    @property
    def device_index(self) -> int | None:
        return self._device_index

    def start(self, device_index: int | None = None) -> bool:
        if device_index is not None:
            self._device_index = device_index
        self._stop_event.clear()
        return True

    def read_chunk(self, timeout: float = 0.1) -> tuple[bytes, int]:
        try:
            return self._queue.get(timeout=timeout)
        except queue.Empty:
            return b"", 0

    def put_chunk(self, data: bytes, rms: int) -> None:
        if not self._queue.full():
            self._queue.put_nowait((data, rms))
        if self._on_volume:
            self._on_volume(min(rms / 800.0, 1.0))

    def stop(self) -> None:
        self._stop_event.set()
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except Exception:
                break
