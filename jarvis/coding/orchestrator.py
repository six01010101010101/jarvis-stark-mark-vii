"""Orquestrador central de execução de agentes de código com guarda de segurança do Ken."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jarvis.coding.agent_adapters import (
    launch_antigravity,
    launch_claude_code,
    launch_generic_cli,
    launch_vscode_local,
    list_installed_agents,
)
from jarvis.coding.intent_parser import parse_coding_request
from jarvis.coding.models import CodingExecutionReport, CodingRequest
from jarvis.coding.project_scaffolder import prepare_project_workspace, write_task_brief
from jarvis.services import command_policy

logger = logging.getLogger(__name__)

_FORBIDDEN_TASK_RE = re.compile(
    r"(\.env\b|senha|password|api[_\s-]?key|token|segredo|credencia|"
    r"\bevolution\b|perfil\s*0?1|whatsapp\s+pessoal|"
    r"c:\\windows|system32|formatar\s+disco|desligar\s+antivirus|desativar\s+firewall)",
    re.I,
)

_AGENT_LABELS = {
    "antigravity": "Antigravity",
    "claude_code": "Claude Code",
    "vscode_ollama": "VS Code + Ollama Local",
    "cursor": "Cursor",
    "codex": "Codex CLI",
    "gemini_cli": "Gemini CLI",
}


class CodingOrchestrator:
    """Coordena validação de segurança, criação de projeto, abertura e disparo do agente."""

    def __init__(
        self,
        *,
        root: Path | None = None,
        popen: Callable[..., Any] = subprocess.Popen,
        runner: Callable[..., Any] = subprocess.run,
        which: Callable[[str], str | None] = shutil.which,
        open_browser: Callable[[str], bool] = webbrowser.open,
        claude_service: Any | None = None,
        use_ollama: bool = True,
    ) -> None:
        self._root = root
        self._popen = popen
        self._runner = runner
        self._which = which
        self._open_browser = open_browser
        self._claude_service = claude_service
        self._use_ollama = use_ollama

    @staticmethod
    def check_task_safety(task: str) -> str | None:
        """Retorna motivo de bloqueio se a tarefa violar regras inegociáveis do Ken."""
        if _FORBIDDEN_TASK_RE.search(task or "") or command_policy.is_secret_reference(task or ""):
            return "Bloqueado pelas regras de segurança do Ken (segredos, .env, WhatsApp/evolution ou sistema crítico)."
        return None

    def execute_utterance(
        self,
        utterance: str,
        *,
        on_delegate_done: Callable[[str], None] | None = None,
    ) -> CodingExecutionReport | None:
        """Interpreta a fala/texto e dispara o agente de código escolhido."""
        req = parse_coding_request(utterance)
        if req is None:
            return None
        return self.execute_request(req, on_delegate_done=on_delegate_done)

    def execute_request(
        self,
        req: CodingRequest,
        *,
        on_delegate_done: Callable[[str], None] | None = None,
    ) -> CodingExecutionReport:
        """Valida segurança, cria/resolve workspace, grava briefing e executa no agente."""
        label = _AGENT_LABELS.get(req.agent_target, req.agent_target)
        blocked = self.check_task_safety(req.task)
        if blocked:
            return CodingExecutionReport(req.agent_target, label, "", "", False, [], spoken_summary=blocked)

        project_dir, _created = prepare_project_workspace(
            req.task,
            project_hint=req.project_hint,
            is_website=req.is_website,
            root=self._root,
        )
        brief_path = write_task_brief(project_dir, req.task, label)

        if req.agent_target == "antigravity":
            rep = launch_antigravity(req, project_dir, brief_path, popen=self._popen, runner=self._runner, which=self._which)
        elif req.agent_target == "claude_code":
            rep = launch_claude_code(req, project_dir, brief_path, popen=self._popen, which=self._which, claude_service=self._claude_service)
            if rep.ok and req.execution_mode == "delegate" and "Claude Code (Pixel Agents)" in rep.launched:
                self._run_claude_delegate_bg(req.task, project_dir.name, on_delegate_done)
        elif req.agent_target == "vscode_ollama":
            rep = launch_vscode_local(
                req, project_dir, brief_path, popen=self._popen, which=self._which,
                open_browser=self._open_browser, use_ollama=self._use_ollama,
            )
        else:
            rep = launch_generic_cli(req, project_dir, brief_path, popen=self._popen, which=self._which)

        rep.cards = self._build_cards(req, rep, project_dir)
        return rep

    def _run_claude_delegate_bg(
        self,
        task: str,
        project_name: str,
        on_done: Callable[[str], None] | None,
    ) -> None:
        from jarvis.services.claude_code_service import ClaudeCodeService

        svc = self._claude_service or ClaudeCodeService()

        def _worker() -> None:
            result = svc.delegar(task, projeto=f"projetos/{project_name}")
            if on_done:
                on_done(result)

        threading.Thread(target=_worker, name="jarvis-coding-claude-bg", daemon=True).start()

    @staticmethod
    def _build_cards(req: CodingRequest, rep: CodingExecutionReport, project_dir: Path) -> list[dict[str, str]]:
        cards: list[dict[str, str]] = [
            {
                "nome": f"Agente · {rep.agent_label}",
                "valor": project_dir.name,
                "detalhe": ", ".join(rep.launched) or ("Bloqueado" if not rep.ok else "Executando"),
                "icone": "ia" if rep.ok else "alerta",
            },
            {
                "nome": "Tarefa disparada",
                "valor": "Site Web" if req.is_website else "Código",
                "detalhe": req.task[:72],
                "icone": "ia",
            },
        ]
        return cards

    def summarize_installed(self) -> str:
        """Lista quais agentes de código estão prontos neste PC."""
        agents = list_installed_agents(self._which)
        ready = [f"{a.label} ({a.detail})" for a in agents if a.installed]
        missing = [a.label for a in agents if not a.installed]
        msg = f"Agentes de código prontos no PC: {', '.join(ready)}."
        if missing:
            msg += f" Não instalados: {', '.join(missing)}."
        return msg
