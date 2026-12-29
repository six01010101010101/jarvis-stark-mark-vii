"""Comandos informativos: hora, data, matemática e controle do assistente."""

from __future__ import annotations

from datetime import datetime
from typing import Callable

from jarvis.commands.registry import Command, CommandContext, Outcome
from jarvis.services.world_intelligence import WorldIntelligence

Clock = Callable[[], datetime]


def info_commands(clock: Clock = datetime.now) -> list[Command]:
    """Retorna comandos informativos, cálculos aritméticos e desligamento."""

    def tell_time(ctx: CommandContext, _utterance: str) -> Outcome:
        intel = WorldIntelligence(ctx.answers, clock)
        ctx.reply(intel.get_time_report())
        return Outcome.CONTINUE

    def tell_date(ctx: CommandContext, _utterance: str) -> Outcome:
        intel = WorldIntelligence(ctx.answers, clock)
        ctx.reply(intel.get_date_report())
        return Outcome.CONTINUE

    def calculate(ctx: CommandContext, utterance: str) -> Outcome:
        intel = WorldIntelligence(ctx.answers, clock)
        res = intel.evaluate_math(utterance)
        if res:
            ctx.reply(res)
        else:
            ans = intel.answer_direct(utterance)
            ctx.reply(ans)
        return Outcome.CONTINUE

    def shutdown(ctx: CommandContext, _utterance: str) -> Outcome:
        from jarvis.services import communication_flow

        saved = False
        if ctx.memory is not None and ctx.session is not None and hasattr(ctx.memory, "save_conversation_summary"):
            try:
                hist = ctx.session.recent_history(limit=6) if hasattr(ctx.session, "recent_history") else []
                if hist:
                    lines = [t["content"][:80] for t in hist if t.get("role") == "user"][-3:]
                    resumo = f"Conversa com {len(hist)} trocas." + (f" Assuntos: {'; '.join(lines)}." if lines else "")
                    ctx.memory.save_conversation_summary(resumo)
                    saved = True
            except Exception:
                saved = False
        despedida = communication_flow.build_shutdown_farewell(clock().hour, saved_summary=saved)
        ctx.speaker.say(despedida)
        ctx.view.show_status("Assistente Desligado.")
        return Outcome.SHUTDOWN

    return [
        Command("hora", ("que horas", "horario", "horas sao", "que hora e", "me diz a hora", "fala a hora", "hora exata",
                         "hora certa", "qual a hora", "qual e a hora", "me diz as horas", "fala as horas"), tell_time),
        Command("data", ("que dia e hoje", "qual e a data", "dia de hoje", "data de hoje", "qual a data", "que dia e hj"), tell_date),
        Command("matematica", (r"re:\bquanto e\s+\d", "calcule", "calcula", "qual o resultado", r"re:(?<![\w.\\/])\d+\s*(?:vezes|x|mais|menos)\s*\d+(?![\w.\\/])", "dividido por"), calculate),
        Command("desligar", ("desligar sistema", "encerrar jarvis"), shutdown),
    ]
