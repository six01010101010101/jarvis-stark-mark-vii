"""Cliente de streaming em tempo real para Qwen3-TTS-0.6B (voz humana HD na RTX 4060).

Reproduz cada bloco PCM 24 kHz assim que sai da GPU pelo SmoothWavPlayer 48 kHz
e grava o WAV completo no cache local para respostas repetidas em 0 ms.
"""

from __future__ import annotations

import base64
import json
import logging
import threading
import time
import urllib.request
import wave
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

QWEN_JSON_ENDPOINT = "http://127.0.0.1:5680/falar-qwen"
QWEN_STREAM_ENDPOINT = "http://127.0.0.1:5680/falar-stream"
STREAM_TIMEOUT_S = 14.0
WARMUP_TIMEOUT_S = 60.0
BREAKER_COOLDOWN_S = 45.0
VOZ_PADRAO = "qwen:jarvis"
VOZES_QWEN: dict[str, str] = {"qwen:jarvis": "Jarvis Humano HD (RTX 4060)"}

_lock = threading.Lock()
_offline_until = 0.0
_aquecida = False


def is_qwen_voice(voz: str | None) -> bool:
    return str(voz or "").strip() in VOZES_QWEN


def is_available(now: float | None = None) -> bool:
    t = time.monotonic() if now is None else now
    with _lock:
        return t >= _offline_until


def reset_breaker() -> None:
    global _offline_until
    with _lock:
        _offline_until = 0.0


def _trip_breaker(now: float | None = None) -> None:
    global _offline_until
    t = time.monotonic() if now is None else now
    with _lock:
        _offline_until = t + BREAKER_COOLDOWN_S


def aquecida() -> bool:
    return _aquecida


def _post_json(endpoint: str, payload: dict[str, Any]) -> urllib.request.Request:
    return urllib.request.Request(
        endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )


def aquecer(
    *,
    endpoint: str = QWEN_JSON_ENDPOINT,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> bool:
    """Pré-carrega Qwen3-TTS 0.6B e captura CUDA Graphs na RTX 4060."""
    global _aquecida
    if _aquecida:
        return True
    if not is_available():
        return False
    try:
        with opener(_post_json(endpoint, {"aquecer": True}), timeout=WARMUP_TIMEOUT_S) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore") or "{}")
        if data.get("ok"):
            _aquecida = True
            logger.info("Voz Qwen3-TTS HD aquecida na RTX 4060 em %ss.", data.get("segundos", "?"))
            return True
    except Exception as exc:
        _trip_breaker()
        logger.debug("Aquecimento Qwen3-TTS indisponível (%s).", type(exc).__name__)
    return False


def _salvar_wav_atomico(destino: Path, pcm: bytes, rate: int = 24000) -> None:
    if len(pcm) < 480:
        return
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(f".{threading.get_ident()}.tmp")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm)
    tmp.replace(destino)


def sintetizar(
    texto: str,
    destino: Path,
    *,
    volume: float = 1.0,
    idioma: str = "pt",
    endpoint: str = QWEN_JSON_ENDPOINT,
    timeout: float = 20.0,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> bool:
    """Gera WAV completo (usado para pré-aquecer as falas curtas no cache)."""
    global _aquecida
    texto = (texto or "").strip()
    if not texto or not is_available():
        return False
    req = _post_json(endpoint, {"texto": texto, "volume": max(0.1, min(1.0, float(volume))), "idioma": idioma})
    try:
        with opener(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore") or "{}")
    except Exception as exc:
        _trip_breaker()
        logger.debug("Qwen3-TTS indisponível (%s); usando reserva local.", type(exc).__name__)
        return False
    if not data.get("ok") or not data.get("wav_base64"):
        return False
    try:
        wav_bytes = base64.b64decode(data["wav_base64"])
        if len(wav_bytes) < 44:
            return False
        destino.parent.mkdir(parents=True, exist_ok=True)
        tmp = destino.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_bytes(wav_bytes)
        tmp.replace(destino)
        _aquecida = True
        return True
    except Exception:
        return False


def falar_streaming(
    texto: str,
    destino_cache: Path | None = None,
    *,
    volume: float = 1.0,
    idioma: str = "pt",
    stop_event: threading.Event | None = None,
    on_first_audio: Callable[[], None] | None = None,
    endpoint: str = QWEN_STREAM_ENDPOINT,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> bool:
    """Reproduz PCM 24 kHz em tempo real conforme chega da GPU e salva no cache ao concluir."""
    global _aquecida
    texto = (texto or "").strip()
    if not texto or not is_available() or (stop_event and stop_event.is_set()):
        return False
    req = _post_json(endpoint, {"texto": texto, "volume": max(0.1, min(1.0, float(volume))), "idioma": idioma})
    try:
        resp = opener(req, timeout=STREAM_TIMEOUT_S)
    except Exception as exc:
        _trip_breaker()
        logger.debug("Streaming Qwen3-TTS indisponível (%s).", type(exc).__name__)
        return False
    try:
        rate = int(getattr(resp, "headers", {}).get("X-Audio-Rate", 24000) or 24000)
        capturado = bytearray()

        def _iter_pcm():
            sobra = b""
            while not (stop_event and stop_event.is_set()):
                bloco = resp.read(4800)
                if not bloco:
                    break
                dados = sobra + bloco
                sobra, dados = (dados[-1:], dados[:-1]) if len(dados) % 2 else (b"", dados)
                if dados:
                    capturado.extend(dados)
                    yield dados

        from jarvis.speech.wav_player import play_pcm_stream

        ok = play_pcm_stream(_iter_pcm(), src_rate=rate, stop_event=stop_event, on_first_audio=on_first_audio)
        if ok:
            _aquecida = True
            if destino_cache is not None and not (stop_event and stop_event.is_set()) and capturado:
                try:
                    _salvar_wav_atomico(destino_cache, bytes(capturado), rate=rate)
                except Exception:
                    pass
        return ok
    except Exception as exc:
        logger.debug("Erro no streaming Qwen3-TTS: %s", exc)
        return False
    finally:
        try:
            resp.close()
        except Exception:
            pass
