"""Comandos de voz para abrir e executar tarefas em agentes de código (Antigravity, Claude Code, VS Code/Ollama)."""

from __future__ import annotations

import threading
from typing import Callable

from jarvis.coding.intent_parser import parse_coding_request
from jarvis.coding.orchestrator import CodingOrchestrator
from jarvis.commands.registry import Command, CommandContext, Outcome
from jarvis.services import esfera_bus

_AG = r"(?:anti\s*gravity(?:\s+ide)?|antigravidade|agy)"
_CC = r"(?:claude|cloud|clode|claud|claudio)\s+(?:code|codi|cod|cold|coud)"
_VS = r"(?:vs\s*code|vscode|visual\s+studio\s+code|ollama|qwen|cursor|codex|gemini\s+cli)"
_ANY_AGENT = rf"(?:{_AG}|{_CC}|{_VS})"
_CODE_VERB = r"(?:codar|codifica\w*|programar|programe|criar|cria|crie|desenvolver|desenvolva|fazer|faz|faca|montar|monta|construir|refator\w*|corrig\w*|site|landing\s*page|api|app|sistema)"


def coding_commands(
    *,
    orchestrator_factory: Callable[[], CodingOrchestrator] | None = None,
    async_local_gen: bool = True,
) -> list[Command]:
    """Retorna comandos de voz para abrir e executar código/sites no agente citado."""

    def _orch() -> CodingOrchestrator:
        return orchestrator_factory() if orchestrator_factory else CodingOrchestrator()

    def run_coding_agent_cmd(ctx: CommandContext, utterance: str) -> Outcome:
        req = parse_coding_request(utterance)
        if req is None:
            ctx.reply("Qual agente você quer usar e o que devo mandar criar ou codar? Ex.: 'abre o Antigravity e cria um site de barbearia'.")
            return Outcome.CONTINUE

        orch = _orch()
        blocked = orch.check_task_safety(req.task)
        if blocked:
            ctx.reply(blocked)
            return Outcome.CONTINUE

        if async_local_gen:
            agent_names = {
                "antigravity": "o Antigravity",
                "claude_code": "o Claude Code",
                "vscode_ollama": "o VS Code com Ollama local",
                "cursor": "o Cursor",
                "codex": "o Codex CLI",
                "gemini_cli": "o Gemini CLI",
            }
            alvo = agent_names.get(req.agent_target, req.agent_target.replace("_", " "))
            rotulo = "Gerando código localmente (Ollama)..." if req.agent_target == "vscode_ollama" else f"Abrindo {alvo}..."
            esfera_bus.publicar("ferramenta", rotulo=rotulo)
            ctx.reply(f"Beleza! Já estou abrindo {alvo} para executar isso agora.")

            def _bg() -> None:
                rep = orch.execute_request(req, on_delegate_done=lambda msg: ctx.reply(msg))
                if rep.cards:
                    esfera_bus.publicar("cartoes", origem="codigo", itens=rep.cards)
                if not rep.ok or req.agent_target == "vscode_ollama":
                    ctx.reply(rep.spoken_summary)

            threading.Thread(target=_bg, name="jarvis-coding-launcher", daemon=True).start()
            return Outcome.CONTINUE

        esfera_bus.publicar("ferramenta", rotulo=f"Abrindo {req.agent_target.replace('_', ' ')}...")
        rep = orch.execute_request(req, on_delegate_done=lambda msg: ctx.reply(msg))
        if rep.cards:
            esfera_bus.publicar("cartoes", origem="codigo", itens=rep.cards)
        ctx.reply(rep.spoken_summary)
        return Outcome.CONTINUE

    def list_agents_cmd(ctx: CommandContext, _utterance: str) -> Outcome:
        ctx.reply(_orch().summarize_installed())
        return Outcome.CONTINUE

    return [
        Command(
            "listar_agentes_codigo",
            (
                "quais agentes de codigo",
                "agentes de codigo instalados",
                "agentes de codigo prontos",
                "quais editores de codigo",
            ),
            list_agents_cmd,
        ),
        Command(
            "executar_agente_codigo",
            (
                rf"re:\b{_AG}\b.*\b{_CODE_VERB}\b",
                rf"re:\b{_CODE_VERB}\b.*\b{_AG}\b",
                rf"re:\b(?:abre|abra|abrir|inicia|iniciar|usa|usar|use|roda|rodar|executa|executar)\s+(?:o\s+|no\s+)?{_CC}\b.*\b{_CODE_VERB}\b",
                rf"re:\b{_CODE_VERB}\b.*\b(?:no|com\s+o|pelo|usando\s+o|via)\s+{_CC}\b",
                rf"re:\b{_VS}\b.*\b{_CODE_VERB}\b",
                rf"re:\b{_CODE_VERB}\b.*\b(?:no|com\s+o|pelo|usando\s+o|via)\s+{_VS}\b",
                r"re:\b(?:cria|criar|crie|faz|fazer|faca|monta|montar|desenvolve\w*)\s+(?:um\s+|uma\s+)?(?:site|landing\s*page|pagina\s+web|portfolio|loja\s+virtual)\b",
                rf"re:\b(?:abre|abra|abrir)\s+(?:o\s+)?{_ANY_AGENT}\s+e\s+",
            ),
            run_coding_agent_cmd,
        ),
    ]
