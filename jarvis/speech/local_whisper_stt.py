"""Camada 0 de transcrição ultrarrápida via Whisper GPU local da Agência (RTX 4060).

Envia WAV 16 kHz mono em memória para http://127.0.0.1:5680/transcrever (~40-80 ms),
com circuit-breaker de 30 s caso a Agência esteja offline e filtro de alucinações
conhecidas do Whisper em trechos de ruído/silêncio.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import threading
import time
import urllib.request
from typing import Any, Callable

import speech_recognition as sr

logger = logging.getLogger(__name__)

WHISPER_ENDPOINT = "http://127.0.0.1:5680/transcrever"
REQUEST_TIMEOUT_S = 3.0
BREAKER_COOLDOWN_S = 30.0

# Frases-fantasma clássicas que o Whisper gera quando recebe silêncio ou ruído de fundo.
_HALLUCINATIONS = frozenset({
    "legendas pela comunidade amara org",
    "legendas pela comunidade amara",
    "amara org",
    "obrigado por assistir",
    "obrigada por assistir",
    "inscreva se no canal",
    "se inscreva no canal",
    "deixe seu like",
    "musica",
    "aplausos",
    "silencio",
})
_NON_WORD_RE = re.compile(r"[^\w\s]", re.UNICODE)

_lock = threading.Lock()
_offline_until = 0.0


def _clean_check(text: str) -> str:
    import unicodedata

    raw = unicodedata.normalize("NFKD", (text or "").lower())
    raw = "".join(ch for ch in raw if not unicodedata.combining(ch))
    raw = _NON_WORD_RE.sub(" ", raw)
    return " ".join(raw.split())


def is_whisper_hallucination(text: str) -> bool:
    """True quando o texto é pontuação vazia ou legenda-fantasma típica de silêncio."""
    cleaned = _clean_check(text)
    if not cleaned:
        return True
    return cleaned in _HALLUCINATIONS


def is_available(now: float | None = None) -> bool:
    """False durante o cooldown do circuit-breaker após falha de conexão."""
    t = time.monotonic() if now is None else now
    with _lock:
        return t >= _offline_until


def reset_breaker() -> None:
    """Zera o circuit-breaker (usado em testes e ao religar a Agência)."""
    global _offline_until
    with _lock:
        _offline_until = 0.0


def _trip_breaker(now: float | None = None) -> None:
    global _offline_until
    t = time.monotonic() if now is None else now
    with _lock:
        _offline_until = t + BREAKER_COOLDOWN_S


def transcribe_audio(
    audio: sr.AudioData,
    *,
    endpoint: str = WHISPER_ENDPOINT,
    timeout: float = REQUEST_TIMEOUT_S,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> tuple[str | None, str]:
    """Transcreve AudioData localmente via Whisper GPU. Retorna (texto, 'Whisper-GPU') ou (None, '')."""
    if not is_available():
        return None, ""
    try:
        wav_bytes = audio.get_wav_data(convert_rate=16000, convert_width=2)
        if not wav_bytes:
            return None, ""
        payload = json.dumps({
            "base64": base64.b64encode(wav_bytes).decode("ascii"),
            "mimetype": "audio/wav",
            "rapido": True,
        }).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore") or "{}")
    except Exception as exc:
        _trip_breaker()
        logger.debug("Whisper GPU local indisponível (%s); circuit-breaker ativo por %.0fs.", type(exc).__name__, BREAKER_COOLDOWN_S)
        return None, ""

    if not data.get("ok"):
        return None, ""
    text = str(data.get("texto") or "").strip()
    if not text or is_whisper_hallucination(text):
        return None, ""
    return text, "Whisper-GPU"
