"""Sinalização falada clara ao abrir, fechar ou alterar apps, janelas, sites e arquivos."""

from __future__ import annotations

import logging
from typing import Callable

logger = logging.getLogger(__name__)

_announcer: Callable[[str], None] | None = None


def set_action_announcer(callback: Callable[[str], None] | None) -> None:
    """Registra o callback de voz (ex.: speaker.dizer_sem_esperar) para sinalizar ações."""
    global _announcer
    _announcer = callback


def announce_action(verb: str, target: str) -> str:
    """Anuncia em voz clara o que o Jarvis está abrindo, fechando ou executando agora."""
    clean_verb = (verb or "Executando").strip()
    clean_target = " ".join((target or "").split()).strip()
    msg = f"{clean_verb} {clean_target} agora." if clean_target else f"{clean_verb} agora."
    cb = _announcer
    if callable(cb):
        try:
            cb(msg)
        except Exception as exc:
            logger.debug("Sinalização de ação ignorada: %s", exc)
    return msg


def format_open_notice(target: str) -> str:
    low = (target or "").strip().lower()
    if low.startswith(("http://", "https://", "www.")):
        return f"Abrindo o site {target} no navegador agora."
    return f"Abrindo {target} agora."


def format_close_notice(target: str) -> str:
    return f"Fechando {target} agora."
