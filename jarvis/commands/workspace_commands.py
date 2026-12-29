"""Comandos de voz dos Modos de Ambiente (trabalho, estudos, testes) e rotinas seguras."""

from __future__ import annotations

import threading
from typing import Callable

from jarvis.commands.registry import Command, CommandContext, Outcome
from jarvis.services import esfera_bus
from jarvis.workspace.cli_runner import extract_project_hint
from jarvis.workspace.launcher_service import WorkspaceLauncherService
from jarvis.workspace.profiles_store import WorkspaceProfilesStore


def workspace_commands(
    *,
    launcher_factory: Callable[[], WorkspaceLauncherService] | None = None,
    async_tests: bool = True,
) -> list[Command]:
    """Comandos de voz para abrir ambientes (trabalho/estudos/testes) e rodar suítes/rotinas."""

    def _svc() -> WorkspaceLauncherService:
        return launcher_factory() if launcher_factory else WorkspaceLauncherService(WorkspaceProfilesStore())

    def _run_mode(ctx: CommandContext, utterance: str, profile_id: str, *, force_tests: bool = False) -> Outcome:
        hint = extract_project_hint(utterance)
        svc = _svc()

        if (profile_id == "testes" or force_tests) and async_tests:
            alvo = hint or "Jarvis"
            ctx.reply(f"Abrindo o ambiente de testes de {alvo} e rodando a suíte inteira em segundo plano. Pode passar o café que eu aviso assim que terminar.")
            esfera_bus.publicar("ferramenta", rotulo=f"Rodando suíte de testes ({alvo})...")

            def _bg() -> None:
                rep = svc.launch_profile(profile_id, project_hint=hint, force_tests=True)
                if rep is None:
                    return
                if rep.cards:
                    esfera_bus.publicar("cartoes", origem="ambiente", itens=rep.cards)
                ctx.reply(rep.spoken_summary)

            threading.Thread(target=_bg, name="jarvis-test-suite", daemon=True).start()
            return Outcome.CONTINUE

        esfera_bus.publicar("ferramenta", rotulo=f"Preparando ambiente ({profile_id})...")
        rep = svc.launch_profile(profile_id, project_hint=hint, force_tests=force_tests)
        if rep is None:
            ctx.reply(f"Não encontrei o perfil '{profile_id}'.")
            return Outcome.CONTINUE
        if rep.cards:
            esfera_bus.publicar("cartoes", origem="ambiente", itens=rep.cards)
        ctx.reply(rep.spoken_summary)
        return Outcome.CONTINUE

    def work_cmd(ctx: CommandContext, utterance: str) -> Outcome:
        return _run_mode(ctx, utterance, "trabalho")

    def study_cmd(ctx: CommandContext, utterance: str) -> Outcome:
        return _run_mode(ctx, utterance, "estudos")

    def test_cmd(ctx: CommandContext, utterance: str) -> Outcome:
        return _run_mode(ctx, utterance, "testes", force_tests=True)

    def list_cmd(ctx: CommandContext, _utterance: str) -> Outcome:
        profs = WorkspaceProfilesStore().list_profiles()
        lista = "; ".join(f"{p.name}: {p.description}" for p in profs.values())
        ctx.reply(f"Você tem {len(profs)} modos de ambiente configurados com allowlist: {lista}")
        return Outcome.CONTINUE

    return [
        Command(
            "abrir_ambiente_testes",
            (
                "abrir ambiente de testes",
                "abre meu ambiente de testes",
                "abrir meu ambiente de testes",
                "modo testes",
                "rodar suite de testes",
                "rodar a suite inteira",
                "rodar testes do projeto",
                "rodar testes",
                "roda os testes",
                "rodar os testes",
                "executar suite de testes",
                "executar testes",
                "executar os testes",
            ),
            test_cmd,
        ),
        Command(
            "abrir_ambiente_estudos",
            (
                "abrir ambiente de estudos",
                "abre meu ambiente de estudos",
                "abrir meu ambiente de estudos",
                "modo estudos",
                "preparar ambiente de estudos",
                "deixar terminal pronto pra estudar",
            ),
            study_cmd,
        ),
        Command(
            "abrir_ambiente_trabalho",
            (
                "abrir ambiente de trabalho",
                "abre meu ambiente de trabalho",
                "abrir meu ambiente de trabalho",
                "modo trabalho",
                "preparar ambiente de trabalho",
                "deixar tudo pronto pra codar",
                "ambiente pra codar",
                "rodar comandos do dia",
                "minha rotina diaria",
            ),
            work_cmd,
        ),
        Command(
            "listar_ambientes",
            (
                "listar ambientes",
                "quais ambientes",
                "meus modos de ambiente",
                "perfis de ambiente",
            ),
            list_cmd,
        ),
    ]
