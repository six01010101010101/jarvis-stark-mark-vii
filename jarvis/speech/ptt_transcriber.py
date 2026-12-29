"""Transcrição do "segure espaço para falar" da Esfera (v1.7.0).

1º Whisper na placa de vídeo, pela Agência (grátis, local, entende bem frase longa);
2º se a Agência estiver fechada: ffmpeg + limpeza de ruído + Google (o mesmo do Jarvis).
"""

from __future__ import annotations

import base64
import glob
import json
import logging
import os
import shutil
import subprocess
import time
import urllib.request

logger = logging.getLogger(__name__)
AGENCIA = "http://127.0.0.1:5680"
_ffmpeg: str | None = None


def achar_ffmpeg() -> str | None:
    global _ffmpeg
    if _ffmpeg and os.path.exists(_ffmpeg):
        return _ffmpeg
    achado = shutil.which("ffmpeg")
    if not achado:
        base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages")
        achados = glob.glob(os.path.join(base, "Gyan.FFmpeg*", "**", "ffmpeg.exe"), recursive=True)
        achado = achados[0] if achados else None
    _ffmpeg = achado
    return achado


def _pela_agencia(audio: bytes, tipo: str) -> str | None:
    corpo = json.dumps({"base64": base64.b64encode(audio).decode("ascii"), "mimetype": tipo, "rapido": True}).encode("utf-8")
    req = urllib.request.Request(f"{AGENCIA}/transcrever", data=corpo, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=12) as r:
        dados = json.loads(r.read().decode("utf-8"))
    return str(dados.get("texto") or "").strip() if dados.get("ok") else None


def _pelo_google(audio: bytes) -> str | None:
    import speech_recognition as sr

    from jarvis.speech import voice_tuning
    exe = achar_ffmpeg()
    if not exe:
        return None
    r = subprocess.run([exe, "-nostdin", "-v", "error", "-i", "pipe:0", "-f", "s16le", "-ac", "1", "-ar", "16000", "pipe:1"],
                       input=audio, capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0 or not r.stdout:
        return None
    dados = voice_tuning.limpar_audio(sr.AudioData(r.stdout, 16000, 2))
    try:
        return sr.Recognizer().recognize_google(dados, language="pt-BR")
    except sr.UnknownValueError:
        return ""


def transcrever(audio: bytes, tipo: str = "audio/webm") -> dict:
    inicio = time.monotonic()
    for nome, motor in (("whisper-gpu", lambda: _pela_agencia(audio, tipo)), ("google", lambda: _pelo_google(audio))):
        try:
            texto = motor()
        except Exception as exc:
            logger.info("Transcrição (%s) indisponível: %s", nome, type(exc).__name__)
            continue
        if texto is not None:
            return {"ok": True, "texto": texto, "motor": nome, "segundos": round(time.monotonic() - inicio, 2)}
    return {"ok": False, "texto": "", "motor": "", "segundos": round(time.monotonic() - inicio, 2)}
