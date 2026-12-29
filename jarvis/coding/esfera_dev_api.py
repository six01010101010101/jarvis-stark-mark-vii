"""API local autenticada para a aba 'Dev & QA' na Esfera (GET /dev e POST /dev)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from jarvis.coding.binary_discovery import list_installed_agents
from jarvis.coding.models import CodingRequest
from jarvis.coding.orchestrator import CodingOrchestrator
from jarvis.paths import JARVIS_DIR
from jarvis.qa.suite_service import QASuiteService
from jarvis.services import esfera_bus
from jarvis.workspace.launcher_service import WorkspaceLauncherService
from jarvis.workspace.profiles_store import WorkspaceProfilesStore

logger = logging.getLogger(__name__)


def _latest_qa_file() -> dict[str, str]:
    pasta = JARVIS_DIR / "cerebro" / "arquivos"
    if not pasta.is_dir():
        return {}
    reports = sorted(pasta.glob("relatorio-qa-*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not reports:
        return {}
    return {"arquivo": reports[0].name}


def get_dev_dashboard() -> dict[str, Any]:
    """Retorna agentes instalados, modos de ambiente e último relatório QA (sem segredos)."""
    agentes = [
        {"id": a.agent_id, "nome": a.label, "instalado": a.installed, "detalhe": a.detail}
        for a in list_installed_agents()
    ]
    ambientes = [
        {"id": p.profile_id, "nome": p.name, "descricao": p.description, "testes": p.run_tests}
        for p in WorkspaceProfilesStore().list_profiles().values()
    ]
    return {"ok": True, "agentes": agentes, "ambientes": ambientes, "ultimo_qa": _latest_qa_file()}


def handle_dev_action(
    body: dict[str, Any],
    *,
    orchestrator: CodingOrchestrator | None = None,
    launcher: WorkspaceLauncherService | None = None,
    qa_service: QASuiteService | None = None,
) -> dict[str, Any]:
    """Executa uma ação da aba Dev & QA (codigo, ambiente ou qa)."""
    acao = str(body.get("acao") or "").strip().lower()

    if acao == "codigo":
        agente = str(body.get("agente") or "antigravity").strip().lower()
        tarefa = str(body.get("tarefa") or "").strip()[:600]
        projeto = str(body.get("projeto") or "").strip()[:60]
        if not tarefa:
            return {"ok": False, "erro": "Descreva o que o agente deve codar ou criar."}
        is_web = any(k in tarefa.lower() for k in ("site", "landing", "página", "pagina", "html", "portfólio", "portfolio", "loja"))
        mode = "delegate" if str(body.get("modo") or "").strip().lower() == "delegate" else "open_and_run"
        req = CodingRequest(
            raw_text=tarefa,
            agent_target=agente,
            task=tarefa,
            project_hint=projeto,
            execution_mode=mode,
            is_website=is_web,
        )
        orch = orchestrator or CodingOrchestrator()
        rep = orch.execute_request(req)
        if rep.cards:
            esfera_bus.publicar("cartoes", origem="codigo", itens=rep.cards)
        return {
            "ok": rep.ok,
            "titulo": f"{rep.agent_label} · {Path(rep.project_dir).name if rep.project_dir else 'segurança'}",
            "resumo": rep.spoken_summary,
            "erro": "" if rep.ok else rep.spoken_summary,
            "lancados": rep.launched,
        }

    if acao == "ambiente":
        perfil = str(body.get("perfil") or "trabalho").strip().lower()
        projeto = str(body.get("projeto") or "").strip()[:60]
        svc = launcher or WorkspaceLauncherService(WorkspaceProfilesStore())
        rep = svc.launch_profile(perfil, project_hint=projeto, force_tests=(perfil == "testes"))
        if rep is None:
            return {"ok": False, "erro": f"Perfil '{perfil}' não encontrado."}
        if rep.cards:
            esfera_bus.publicar("cartoes", origem="ambiente", itens=rep.cards)
        return {
            "ok": True,
            "titulo": f"{rep.profile_name} · {Path(rep.project_dir).name}",
            "resumo": rep.spoken_summary,
            "testes_ok": rep.test_result.ok if rep.test_result else None,
        }

    if acao == "qa":
        qa = qa_service or QASuiteService()
        rep = qa.run_all()
        if rep.cards:
            esfera_bus.publicar("cartoes", origem="qa", itens=rep.cards)
        linhas = [rep.spoken_summary, ""]
        linhas.append("Latências:")
        for s in rep.latency_samples:
            val = f"{s.ttft_ms:.0f} ms" if s.ttft_ms is not None else "offline"
            linhas.append(f"- {s.target}: {val} ({'OK' if s.ok else 'ALERTA'} · {s.detail})")
        return {
            "ok": True,
            "titulo": f"QA Benchmark · {rep.total_passed}/{rep.total_checks} ({rep.pass_rate_pct:.0f}%)",
            "resumo": "\n".join(linhas),
            "arquivo": Path(rep.saved_report_path).name if rep.saved_report_path else "",
            "score": rep.pass_rate_pct,
        }

    return {"ok": False, "erro": "Ação Dev desconhecida. Use codigo, ambiente ou qa."}
