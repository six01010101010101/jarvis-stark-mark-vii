"""Modo silencioso por voz: 'Jarvis Stop' pausa a escuta e 'Jarvis Open' reativa."""

from __future__ import annotations

import threading

from jarvis.text_utils import GREETING_PREFIXES, diagnose_wake, is_wake_word, normalize

SLEEP_CONFIRM_REPLY = "Pausado. Quando quiser que eu volte, diga Jarvis Open."
OPEN_CONFIRM_REPLY = "Voltei! Tô na escuta."

_FILLER_TOKENS: frozenset[str] = frozenset(GREETING_PREFIXES) | frozenset({"por", "favor", "agora", "ai", "aí"})

_SLEEP_SINGLE_TOKENS: frozenset[str] = frozenset({
    "stop", "estop", "istop", "estope", "istope", "stope",
})
_SLEEP_MULTI_PHRASES: frozenset[str] = frozenset({
    "parar de ouvir", "para de ouvir", "pare de ouvir", "modo silencio", "modo silencioso",
})

_OPEN_SINGLE_TOKENS: frozenset[str] = frozenset({
    "open", "opem", "oupen", "openi", "oupem", "opin",
})
_OPEN_MULTI_PHRASES: frozenset[str] = frozenset({
    "voltar a ouvir", "volta a ouvir", "volte a ouvir", "pode ouvir", "volta ouvir",
})


def _extract_command_after_wake(utterance: str, wake_word: str = "jarvis") -> str | None:
    """Retorna o trecho limpo restante se a frase tiver wake word; None caso contrário."""
    norm = normalize(utterance or "")
    if not norm:
        return None
    diag = diagnose_wake(norm, wake_word)
    if not diag.has_wake:
        return None
    tokens = [t for t in normalize(diag.command).split() if t not in _FILLER_TOKENS]
    while tokens and is_wake_word(tokens[0]):
        tokens.pop(0)
    return " ".join(tokens)


def is_sleep_command(utterance: str, wake_word: str = "jarvis") -> bool:
    """True apenas para comandos dedicados de pausa ('Jarvis Stop' e variações fonéticas)."""
    cmd = _extract_command_after_wake(utterance, wake_word)
    if not cmd:
        return False
    tokens = cmd.split()
    if len(tokens) == 1 and tokens[0] in _SLEEP_SINGLE_TOKENS:
        return True
    return cmd in _SLEEP_MULTI_PHRASES


def is_open_command(utterance: str, wake_word: str = "jarvis") -> bool:
    """True apenas para comandos dedicados de reativação ('Jarvis Open' e variações fonéticas)."""
    cmd = _extract_command_after_wake(utterance, wake_word)
    if not cmd:
        return False
    tokens = cmd.split()
    if len(tokens) == 1 and tokens[0] in _OPEN_SINGLE_TOKENS:
        return True
    return cmd in _OPEN_MULTI_PHRASES


class SleepModeController:
    """Controla o estado de pausa total de escuta com segurança entre threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sleeping = False

    @property
    def is_sleeping(self) -> bool:
        with self._lock:
            return self._sleeping

    def enter_sleep(self) -> bool:
        """Ativa o modo silencioso; retorna True se mudou de ativo para pausado."""
        with self._lock:
            if self._sleeping:
                return False
            self._sleeping = True
            return True

    def exit_sleep(self) -> bool:
        """Sai do modo silencioso; retorna True se estava pausado."""
        with self._lock:
            if not self._sleeping:
                return False
            self._sleeping = False
            return True
