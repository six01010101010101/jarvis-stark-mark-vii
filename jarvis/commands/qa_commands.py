"""Comandos de voz da Suíte QA & Benchmark do J.A.R.V.I.S. (latência, fallback e gates)."""

from __future__ import annotations

import threading
from typing import Callable

from jarvis.commands.registry import Command, CommandContext, Outcome
from jarvis.qa.suite_service import QASuiteService
from jarvis.services import esfera_bus


def qa_commands(
    *,
    service_factory: Callable[[], QASuiteService] | None = None,
    async_run: bool = True,
) -> list[Command]:
    """Retorna comandos de voz para benchmark de latência, fallback e auditoria de travas."""

    def _svc() -> QASuiteService:
        return service_factory() if service_factory else QASuiteService()

    def run_qa_cmd(ctx: CommandContext, _utterance: str) -> Outcome:
        svc = _svc()
        if async_run:
            ctx.reply("Rodando a auditoria QA completa do Jarvis: latência local, fallback de modelos e gates de segurança. Já te dou o resultado.")
            esfera_bus.publicar("ferramenta", rotulo="Rodando benchmark QA e auditoria de travas...")

            def _bg() -> None:
                rep = svc.run_all()
                if rep.cards:
                    esfera_bus.publicar("cartoes", origem="qa", itens=rep.cards)
                ctx.reply(rep.spoken_summary)

            threading.Thread(target=_bg, name="jarvis-qa-benchmark", daemon=True).start()
            return Outcome.CONTINUE

        rep = svc.run_all()
        if rep.cards:
            esfera_bus.publicar("cartoes", origem="qa", itens=rep.cards)
        ctx.reply(rep.spoken_summary)
        return Outcome.CONTINUE

    return [
        Command(
            "auditoria_qa_jarvis",
            (
                "rodar benchmark qa",
                "rodar auditoria qa",
                "auditoria qa do jarvis",
                "benchmark de latencia do jarvis",
                "benchmark do jarvis",
                "auditar travas de seguranca",
                "auditar allowlist",
                "testar fallback e travas",
                "relatorio qa do jarvis",
                "rodar qa do jarvis",
            ),
            run_qa_cmd,
        ),
    ]
