"""Voz ElevenLabs (opcional, v1.7.0) — desligada até o Ken decidir.

Só é usada quando TUDO isto vale:
- voz_do_jarvis.provedor = "elevenlabs";
- ELEVENLABS_API_KEY está no .env (a chave nunca passa pelas configurações, logs ou tela);
- voz_do_jarvis.elevenlabs.voz_id preenchido;
- o teto mensal de caracteres (voz_do_jarvis.elevenlabs.teto_caracteres_mes) ainda não acabou.
Qualquer falha devolve False e o Jarvis fala com a voz grátis da Microsoft (Edge).
"""

from __future__ import annotations

import json
import logging
import os
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from jarvis.speech import voice_tuning

logger = logging.getLogger(__name__)
VARIAVEL = "ELEVENLABS_API_KEY"
USO = Path(__file__).resolve().parent.parent.parent / "jarvis_sounds" / "elevenlabs_uso.json"
_trava = threading.Lock()


def _mes() -> str:
    return datetime.now().strftime("%Y-%m")


def uso_do_mes() -> int:
    try:
        dados = json.loads(USO.read_text(encoding="utf-8"))
        return int(dados.get(_mes(), 0))
    except (OSError, ValueError):
        return 0


def _somar_uso(caracteres: int) -> None:
    with _trava:
        try:
            dados = json.loads(USO.read_text(encoding="utf-8")) if USO.exists() else {}
        except (OSError, ValueError):
            dados = {}
        dados[_mes()] = int(dados.get(_mes(), 0)) + caracteres
        USO.parent.mkdir(parents=True, exist_ok=True)
        USO.write_text(json.dumps(dados), encoding="utf-8")


def disponivel(caracteres: int = 0) -> bool:
    c = voice_tuning.CONFIG
    teto = int(c.get("elevenlabs_teto_caracteres_mes") or 0)
    return (c.get("provedor") == "elevenlabs" and bool(os.environ.get(VARIAVEL)) and bool(c.get("elevenlabs_voz_id"))
            and teto > 0 and uso_do_mes() + caracteres <= teto)


def estado() -> dict:
    """Resumo sem segredos (para diagnóstico e Painel)."""
    c = voice_tuning.CONFIG
    return {"provedor": c.get("provedor"), "chave_no_env": bool(os.environ.get(VARIAVEL)),
            "voz_definida": bool(c.get("elevenlabs_voz_id")), "teto_mes": int(c.get("elevenlabs_teto_caracteres_mes") or 0),
            "usado_mes": uso_do_mes(), "ativo": disponivel()}


def sintetizar(texto: str, destino: Path) -> bool:
    if not disponivel(len(texto)):
        return False
    c = voice_tuning.CONFIG
    velocidade = max(0.7, min(1.2, float(c.get("velocidade", 175)) / 175.0))
    corpo = json.dumps({
        "text": texto, "model_id": c.get("elevenlabs_modelo") or "eleven_flash_v2_5",
        "voice_settings": {"stability": 0.5, "similarity_boost": 0.75, "speed": round(velocidade, 2)},
    }).encode("utf-8")
    voz = urllib.parse.quote(str(c["elevenlabs_voz_id"]), safe="")
    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voz}?output_format=mp3_44100_64", data=corpo,
        headers={"xi-api-key": os.environ.get(VARIAVEL, ""), "Content-Type": "application/json", "Accept": "audio/mpeg"},
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            audio = r.read()
    except urllib.error.HTTPError as exc:  # só o código vai para o log, nunca a chave
        logger.warning("ElevenLabs recusou (HTTP %s); usando a voz grátis.", exc.code)
        return False
    except (OSError, ValueError) as exc:
        logger.info("ElevenLabs indisponível (%s); usando a voz grátis.", type(exc).__name__)
        return False
    if len(audio) < 200:
        return False
    destino.write_bytes(audio)
    _somar_uso(len(texto))
    return True
