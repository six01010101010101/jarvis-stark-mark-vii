"""Cliente local de voz neural de estúdio (Kokoro-82M na RTX 4060 via Agência).

Envia texto para http://127.0.0.1:5680/falar-local (~250 ms em GPU, 24 kHz) e grava
o WAV no cache do Jarvis. Se a Agência estiver fora, ativa circuit-breaker de 30 s
para cair instantaneamente no Piper CPU sem atraso.
"""

from __future__ import annotations

import base64
import json
import logging
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

KOKORO_ENDPOINT = "http://127.0.0.1:5680/falar-local"
REQUEST_TIMEOUT_S = 8.0
WARMUP_TIMEOUT_S = 35.0
BREAKER_COOLDOWN_S = 30.0
VOZ_PADRAO = "kokoro:pm_jarvis"

VOZES_KOKORO: dict[str, str] = {
    "kokoro:pm_jarvis": "Jarvis Neural (RTX 4060)",
    "kokoro:pm_alex": "Alex Neural (RTX 4060)",
    "kokoro:pm_santa": "Santa Neural (RTX 4060)",
    "kokoro:pf_dora": "Dora Neural (RTX 4060)",
}

_lock = threading.Lock()
_offline_until = 0.0
_aquecidas: set[str] = set()


def is_kokoro_voice(voz: str | None) -> bool:
    """True quando a voz selecionada pertence ao motor neural Kokoro GPU."""
    return str(voz or "").strip() in VOZES_KOKORO


def velocidade_para_speed(velocidade_ppm: float) -> float:
    """Converte velocidade da engrenagem (168 ppm padrão) para speed do Kokoro (0.80–1.30)."""
    try:
        ppm = max(110.0, min(260.0, float(velocidade_ppm)))
    except (TypeError, ValueError):
        ppm = 168.0
    return round(max(0.80, min(1.30, (ppm / 168.0) * 1.02)), 3)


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


def aquecida(voz: str | None = None) -> bool:
    alvo = voz if is_kokoro_voice(voz) else VOZ_PADRAO
    return alvo in _aquecidas


def aquecer(
    voz: str | None = None,
    *,
    endpoint: str = KOKORO_ENDPOINT,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> bool:
    """Carrega o Kokoro-82M na RTX 4060 antecipadamente para a 1ª resposta sair em ~250 ms."""
    alvo = voz if is_kokoro_voice(voz) else VOZ_PADRAO
    if alvo in _aquecidas:
        return True
    if not is_available():
        return False
    payload = json.dumps({"aquecer": True, "voz": alvo}).encode("utf-8")
    req = urllib.request.Request(endpoint, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with opener(req, timeout=WARMUP_TIMEOUT_S) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore") or "{}")
        if data.get("ok"):
            _aquecidas.add(alvo)
            logger.info("Voz neural %s aquecida (%s) em %ss.", alvo, data.get("dispositivo", "gpu"), data.get("segundos", "?"))
            return True
    except Exception as exc:
        _trip_breaker()
        logger.debug("Aquecimento Kokoro GPU indisponível (%s).", type(exc).__name__)
    return False


def sintetizar(
    texto: str,
    destino: Path,
    *,
    voz: str | None = None,
    velocidade: float = 168.0,
    volume: float = 1.0,
    endpoint: str = KOKORO_ENDPOINT,
    timeout: float = REQUEST_TIMEOUT_S,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> bool:
    """Sintetiza WAV 24 kHz via Kokoro GPU e grava atomicamente em destino."""
    texto = (texto or "").strip()
    if not texto or not is_available():
        return False
    alvo = voz if is_kokoro_voice(voz) else VOZ_PADRAO
    payload = json.dumps({
        "texto": texto,
        "voz": alvo,
        "velocidade": velocidade_para_speed(velocidade),
        "volume": max(0.1, min(1.0, float(volume))),
    }, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(endpoint, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with opener(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore") or "{}")
    except Exception as exc:
        _trip_breaker()
        logger.debug("Kokoro GPU indisponível (%s); usando Piper CPU.", type(exc).__name__)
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
        _aquecidas.add(alvo)
        return True
    except Exception as exc:
        logger.debug("Falha ao salvar WAV Kokoro: %s", exc)
        return False
