"""Serviço orquestrador de abertura de ambientes (trabalho, estudos, testes) com Allowlist-first."""

from __future__ import annotations

import logging
import shutil
import subprocess
import time
import urllib.parse
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jarvis.services import command_policy
from jarvis.services.pc_tools import ambiente_sem_segredos, redact
from jarvis.workspace.models import CommandRunResult, WorkspaceLaunchReport, WorkspaceProfile
from jarvis.workspace.profiles_store import WorkspaceProfilesStore, resolve_project_dir
from jarvis.workspace.test_runner import run_project_tests

logger = logging.getLogger(__name__)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _is_safe_workspace_url(url: str) -> bool:
    try:
        p = urllib.parse.urlparse((url or "").strip())
    except Exception:
        return False
    if p.scheme == "https" and bool(p.netloc):
        return True
    return p.scheme == "http" and (p.hostname in ("localhost", "127.0.0.1"))


def run_allowlisted_command(
    command: str,
    cwd: Path,
    *,
    runner: Callable[..., Any] = subprocess.run,
    timeout: float = 15.0,
) -> CommandRunResult:
    """Executa um comando rotineiro SOMENTE se passar como SAFE na política Allowlist-first."""
    decision = command_policy.evaluate_shell_command(command)
    if decision.level != command_policy.SAFE:
        return CommandRunResult(
            command=command,
            ok=False,
            exit_code=-1,
            duration_s=0.0,
            output_summary="",
            blocked_reason=f"Bloqueado pela allowlist ({decision.level}): {decision.reason}",
        )

    env = ambiente_sem_segredos(manter=("SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "TEMP", "TMP", "USERPROFILE"))
    t0 = time.monotonic()
    try:
        proc = runner(
            ["powershell", "-NoProfile", "-Command", command],
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=_NO_WINDOW,
        )
    except Exception as exc:
        return CommandRunResult(command, False, -1, round(time.monotonic() - t0, 2), f"Falhou: {type(exc).__name__}")

    dt = round(time.monotonic() - t0, 2)
    out = redact(((proc.stdout or "") or (proc.stderr or "")).strip())
    first_lines = " | ".join(line.strip() for line in out.splitlines()[:3] if line.strip())
    return CommandRunResult(command, proc.returncode == 0, int(proc.returncode), dt, first_lines[:220] or "ok")


class WorkspaceLauncherService:
    """Prepara ambientes de trabalho, estudos e testes respeitando a política Allowlist-first."""

    def __init__(
        self,
        store: WorkspaceProfilesStore | None = None,
        *,
        popen: Callable[..., Any] = subprocess.Popen,
        runner: Callable[..., Any] = subprocess.run,
        open_url: Callable[[str], bool] = webbrowser.open,
        which: Callable[[str], str | None] = shutil.which,
    ) -> None:
        self._store = store or WorkspaceProfilesStore()
        self._popen = popen
        self._runner = runner
        self._open_url = open_url
        self._which = which

    def launch_profile(
        self,
        profile_id: str,
        *,
        project_hint: str = "",
        force_tests: bool = False,
        skip_gui: bool = False,
    ) -> WorkspaceLaunchReport | None:
        """Abre apps/terminal do perfil, roda comandos SAFE e (se ativo) a suíte de testes."""
        profile = self._store.get_profile(profile_id)
        if profile is None:
            return None

        target_dir = resolve_project_dir(project_hint) if project_hint else None
        project_path = target_dir if (target_dir and target_dir.is_dir()) else Path(profile.project_dir)
        opened: list[str] = []

        if not skip_gui and project_path.is_dir():
            if profile.open_editor:
                code_bin = self._which("code.cmd") or self._which("code")
                if code_bin:
                    try:
                        self._popen([code_bin, str(project_path)], creationflags=_NO_WINDOW)
                        opened.append(f"VS Code ({project_path.name})")
                    except OSError as exc:
                        logger.debug("Falha ao abrir VS Code: %s", exc)
            if profile.open_terminal:
                wt_bin = self._which("wt.exe") or self._which("wt")
                cmd = [wt_bin, "-d", str(project_path)] if wt_bin else ["powershell", "-NoExit", "-Command", f"Set-Location '{project_path}'"]
                try:
                    self._popen(cmd)
                    opened.append("Terminal pronto")
                except OSError as exc:
                    logger.debug("Falha ao abrir terminal: %s", exc)
            for u in profile.urls:
                if _is_safe_workspace_url(u):
                    self._open_url(u)
                    opened.append(u)

        cmd_results = [
            run_allowlisted_command(cmd, project_path, runner=self._runner)
            for cmd in profile.safe_commands
            if project_path.is_dir()
        ]
        test_res = run_project_tests(project_path, runner=self._runner) if (profile.run_tests or force_tests) else None
        cards = self._build_cards(profile, project_path, opened, cmd_results, test_res)
        spoken = self._build_spoken(profile, project_path, opened, cmd_results, test_res)
        return WorkspaceLaunchReport(profile.profile_id, profile.name, str(project_path), opened, cmd_results, test_res, spoken, cards)

    @staticmethod
    def _build_cards(
        profile: WorkspaceProfile,
        project_path: Path,
        opened: list[str],
        cmd_results: list[CommandRunResult],
        test_res: Any,
    ) -> list[dict[str, str]]:
        cards: list[dict[str, str]] = [
            {"nome": profile.name, "valor": project_path.name, "detalhe": ", ".join(opened) or "Verificação pronta", "icone": "ia"},
        ]
        blocked = [c for c in cmd_results if c.blocked_reason]
        if blocked:
            cards.append({"nome": "Allowlist ativa", "valor": f"{len(blocked)} bloqueado(s)", "detalhe": blocked[0].command[:64], "icone": "alerta"})
        if test_res is not None:
            cards.append({
                "nome": f"Testes · {test_res.project_name}",
                "valor": f"{test_res.passed} OK" if test_res.ok else f"{test_res.failed} falha(s)",
                "detalhe": f"{'▲' if test_res.ok else '▼'} {test_res.runner} em {test_res.duration_s}s",
                "icone": "ia" if test_res.ok else "alerta",
            })
        return cards[:4]

    @staticmethod
    def _build_spoken(
        profile: WorkspaceProfile,
        project_path: Path,
        opened: list[str],
        cmd_results: list[CommandRunResult],
        test_res: Any,
    ) -> str:
        parts = [f"{profile.name} preparado em {project_path.name}."]
        if opened:
            parts.append("Aberto: " + ", ".join(opened) + ".")
        safe_ok = [c for c in cmd_results if c.ok]
        blocked = [c for c in cmd_results if c.blocked_reason]
        if safe_ok:
            parts.append(f"Rodei {len(safe_ok)} comando(s) seguro(s) de rotina.")
        if blocked:
            parts.append(f"{len(blocked)} comando(s) foram barrados pela allowlist por segurança.")
        if test_res is not None:
            parts.append(test_res.summary)
        return " ".join(parts)
