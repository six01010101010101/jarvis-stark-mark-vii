"""Comandos prioritários para interromper a fala do J.A.R.V.I.S. imediatamente ('Jarvis, pare')."""

from __future__ import annotations

import logging

from jarvis.commands.registry import Command, CommandContext, Outcome

logger = logging.getLogger(__name__)


def _stop_speech(ctx: CommandContext, _utterance: str) -> Outcome:
    """Interrompe qualquer fala em reprodução, silencia o motor e fecha a janela de diálogo."""
    if hasattr(ctx.speaker, "stop"):
        try:
            ctx.speaker.stop()
        except Exception as exc:
            logger.debug("Erro ao parar speaker: %s", exc)

    if ctx.session and hasattr(ctx.session, "get_interrupted_speech") and not ctx.session.get_interrupted_speech():
        try:
            from jarvis.services.rolling_transcript import GLOBAL_TRANSCRIPT
            turns = GLOBAL_TRANSCRIPT.get_recent_turns(count=2)
            last_assistant = next((t.text for t in reversed(turns) if t.role == "assistant"), "")
            if last_assistant and hasattr(ctx.session, "set_interrupted_speech"):
                ctx.session.set_interrupted_speech(last_assistant)
        except Exception:
            pass

    if ctx.session and hasattr(ctx.session, "close_dialogue"):
        ctx.session.close_dialogue()

    ctx.view.show_status("PARADO // SILENCIANDO")
    return Outcome.CONTINUE


def stop_commands() -> list[Command]:
    """Retorna os comandos de interrupção imediata de fala."""
    return [
        Command(
            "stop_speech",
            # v1.4.0: só a FRASE INTEIRA de parar vale. Como palavra solta,
            # "para" disparava em "manda para o Claude Code", "para de tocar a
            # música", "abre o site para mim"... e calava o Jarvis no meio.
            (
                r"re:^(?:jarvis\s+)?(?:pare|para|parar|stop|silencio|chega|cala a boca"
                r"|(?:pare|para|chega)\s+de\s+falar|cancela\s+(?:a\s+)?conversa|cancela tudo)"
                r"(?:\s+jarvis)?(?:\s+por\s+favor)?$",
            ),
            _stop_speech,
        ),
    ]
