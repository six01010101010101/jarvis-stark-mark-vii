"""Entrada unificada para CLI (Claude Code) e pc_tools (Ollama/Gemini) dos Modos de Ambiente."""

from __future__ import annotations

import re

from jarvis.text_utils import normalize
from jarvis.workspace.launcher_service import WorkspaceLauncherService
from jarvis.workspace.profiles_store import WorkspaceProfilesStore


def extract_project_hint(utterance: str) -> str:
    """Extrai nome de projeto mencionado ('da agencia', 'do jarvis', 'no painel')."""
    norm = normalize(utterance)
    m = re.search(
        r"\b(?:do\s+projeto|da\s+pasta|no\s+projeto|na\s+pasta|do|da|no|na|em)\s+([a-z0-9][a-z0-9_-]{1,28})\b",
        norm,
    )
    if not m:
        return ""
    cand = m.group(1).strip()
    skip = {
        "trabalho", "estudos", "estudo", "testes", "teste", "suite", "ambiente", "dia",
        "rotina", "terminal", "codigo", "pc", "maquina", "jarvis" if "jarvis " in norm[:8] else "",
    }
    return "" if cand in skip else cand


def run_workspace_request(
    utterance: str,
    *,
    publish_esfera: bool = True,
    skip_gui: bool = False,
) -> tuple[str, list[dict[str, str]]]:
    """Despacha pedido de ambiente/testes/rotinas e devolve (resumo, cartões)."""
    norm = normalize(utterance)
    store = WorkspaceProfilesStore()
    if any(k in norm for k in ("listar ambientes", "quais ambientes", "perfis de ambiente")):
        profs = store.list_profiles()
        desc = "; ".join(f"{p.name} ({p.profile_id})" for p in profs.values())
        return f"Ambientes configurados: {desc}.", []

    if any(k in norm for k in ("teste", "testes", "suite", "pytest", "qa")):
        pid, force_tests = "testes", True
    elif any(k in norm for k in ("estudo", "estudos", "laboratorio")):
        pid, force_tests = "estudos", False
    else:
        pid, force_tests = "trabalho", False

    hint = extract_project_hint(utterance)
    svc = WorkspaceLauncherService(store)
    report = svc.launch_profile(pid, project_hint=hint, force_tests=force_tests, skip_gui=skip_gui)
    if report is None:
        return f"Não encontrei o perfil de ambiente '{pid}'.", []
    if publish_esfera and report.cards:
        try:
            from jarvis.services import esfera_bus

            esfera_bus.publicar("cartoes", origem="ambiente", itens=report.cards)
        except Exception:
            pass
    return report.spoken_summary, report.cards


def run_workspace_cli(utterance: str) -> str:
    """Wrapper seguro para ferramentas_cli.py (sem abrir GUI duplicada durante consulta CLI)."""
    return run_workspace_request(utterance or "testes", publish_esfera=False, skip_gui=True)[0]
