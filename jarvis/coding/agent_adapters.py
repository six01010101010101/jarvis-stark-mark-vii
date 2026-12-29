"""Adaptadores de execução por agente/IDE (Antigravity, Claude Code, VS Code + Ollama, Cursor/Codex/Gemini)."""

from __future__ import annotations

import logging
import shutil
import subprocess
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jarvis.coding.binary_discovery import (
    find_agy_exe, find_antigravity_ide, find_claude_exe, find_vscode_exe, find_wt_exe, list_installed_agents,
)
from jarvis.coding.models import CodingExecutionReport, CodingRequest
from jarvis.coding.project_scaffolder import copy_to_clipboard, generate_local_website_with_ollama
from jarvis.services.pc_tools import ambiente_sem_segredos

logger = logging.getLogger(__name__)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
__all__ = [
    "find_agy_exe", "find_antigravity_ide", "find_claude_exe", "find_vscode_exe", "find_wt_exe",
    "launch_antigravity", "launch_claude_code", "launch_generic_cli", "launch_vscode_local", "list_installed_agents",
]


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _spawn_in_terminal(
    project_dir: Path,
    ps_command: str,
    *,
    popen: Callable[..., Any] = subprocess.Popen,
    which: Callable[[str], str | None] = shutil.which,
    env: dict[str, str] | None = None,
) -> bool:
    """Abre Windows Terminal (ou PowerShell) direto na pasta executando o comando seguro."""
    wt = find_wt_exe(which)
    if wt:
        cmd = [wt, "-d", str(project_dir), "powershell.exe", "-NoProfile", "-NoExit", "-Command", ps_command]
    else:
        cmd = ["powershell.exe", "-NoProfile", "-NoExit", "-Command", f"Set-Location {_ps_quote(str(project_dir))}; {ps_command}"]
    try:
        popen(cmd, env=env)
        return True
    except OSError as exc:
        logger.warning("Falha ao abrir terminal para agente: %s", exc)
        return False


def launch_antigravity(
    req: CodingRequest,
    project_dir: Path,
    brief_path: Path,
    *,
    popen: Callable[..., Any] = subprocess.Popen,
    runner: Callable[..., Any] = subprocess.run,
    which: Callable[[str], str | None] = shutil.which,
) -> CodingExecutionReport:
    """Abre o Antigravity IDE no projeto e dispara o prompt via agy CLI (-i --mode accept-edits)."""
    agy, ide = find_agy_exe(which), find_antigravity_ide()
    launched: list[str] = []
    copy_to_clipboard(req.task, runner=runner)

    if ide:
        try:
            args = [ide, str(project_dir), str(brief_path)] if ide.lower().endswith(".cmd") else [ide, str(project_dir)]
            popen(args, creationflags=_NO_WINDOW)
            launched.append("Antigravity IDE")
        except OSError as exc:
            logger.debug("Antigravity IDE não abriu: %s", exc)

    if agy:
        ps_cmd = f"$p = Get-Content -Raw -Encoding UTF8 {_ps_quote(str(brief_path))}; & {_ps_quote(agy)} -i $p --mode accept-edits"
        if _spawn_in_terminal(project_dir, ps_cmd, popen=popen, which=which):
            launched.append("Antigravity CLI (agy)")

    if not launched:
        return CodingExecutionReport("antigravity", "Antigravity", str(project_dir), str(brief_path), False, [], spoken_summary="Não encontrei o Antigravity instalado neste PC.")

    spoken = (
        f"Abri o Antigravity na pasta {project_dir.name} e já disparei o comando no agy CLI: {req.task}. "
        "Se for o primeiro uso do agy, confirme o login Google na janela que abriu."
        if agy
        else f"Abri o Antigravity na pasta {project_dir.name} com TAREFA-JARVIS.md e copiei o comando para o Ctrl+V."
    )
    return CodingExecutionReport("antigravity", "Antigravity", str(project_dir), str(brief_path), True, launched, background=True, spoken_summary=spoken)


def launch_claude_code(
    req: CodingRequest,
    project_dir: Path,
    brief_path: Path,
    *,
    popen: Callable[..., Any] = subprocess.Popen,
    which: Callable[[str], str | None] = shutil.which,
    claude_service: Any | None = None,
) -> CodingExecutionReport:
    """Modo híbrido Claude Code: terminal interativo ('abre') ou bridge Pixel Agents ('manda/delega')."""
    launched: list[str] = []
    vscode = find_vscode_exe(which)

    if req.execution_mode == "delegate":
        from jarvis.services.claude_code_service import ClaudeCodeService, maybe_open_office

        svc = claude_service or ClaudeCodeService()
        if svc.diagnose() is None:
            if vscode:
                try:
                    popen([vscode, str(project_dir)], creationflags=_NO_WINDOW)
                    launched.append("VS Code")
                except OSError:
                    pass
            maybe_open_office()
            launched.append("Claude Code (Pixel Agents)")
            return CodingExecutionReport(
                "claude_code", "Claude Code", str(project_dir), str(brief_path), True, launched, background=True,
                spoken_summary=f"Mandei pro Claude Code no projeto {project_dir.name}: {req.task}. Acompanhe no escritório virtual.",
            )

    claude = find_claude_exe(which)
    if not claude:
        return CodingExecutionReport("claude_code", "Claude Code", str(project_dir), str(brief_path), False, [], spoken_summary="O executável do Claude Code não foi encontrado neste PC.")

    clean_env = ambiente_sem_segredos(manter=("SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH"))
    ps_cmd = f"$p = Get-Content -Raw -Encoding UTF8 {_ps_quote(str(brief_path))}; & {_ps_quote(claude)} $p"
    if _spawn_in_terminal(project_dir, ps_cmd, popen=popen, which=which, env=clean_env):
        launched.append("Claude Code (Terminal)")
    if vscode:
        try:
            popen([vscode, str(project_dir)], creationflags=_NO_WINDOW)
            launched.append("VS Code")
        except OSError:
            pass
    spoken = f"Abri o Claude Code direto na pasta {project_dir.name} executando: {req.task}."
    return CodingExecutionReport("claude_code", "Claude Code", str(project_dir), str(brief_path), bool(launched), launched, background=True, spoken_summary=spoken)


def launch_vscode_local(
    req: CodingRequest,
    project_dir: Path,
    brief_path: Path,
    *,
    popen: Callable[..., Any] = subprocess.Popen,
    which: Callable[[str], str | None] = shutil.which,
    open_browser: Callable[[str], bool] = webbrowser.open,
    use_ollama: bool = True,
) -> CodingExecutionReport:
    """Gera site/código localmente com Ollama (qwen2.5-coder:7b), abre no VS Code e exibe preview."""
    launched: list[str] = []
    preview_url, model_used = "", "local"

    if req.is_website or use_ollama:
        index_path, model_used = generate_local_website_with_ollama(req.task, project_dir) if use_ollama else (project_dir / "index.html", "manual")
        if index_path.is_file():
            preview_url = index_path.resolve().as_uri()
            open_browser(preview_url)
            launched.append(f"Site gerado ({model_used})")

    vscode = find_vscode_exe(which)
    if vscode:
        try:
            popen([vscode, str(project_dir), str(brief_path)], creationflags=_NO_WINDOW)
            launched.append("VS Code")
        except OSError:
            pass
    spoken = f"Criei o projeto {project_dir.name} localmente com {model_used}, abri no VS Code" + (" e abri o preview do site no navegador." if preview_url else ".")
    return CodingExecutionReport("vscode_ollama", "VS Code + Ollama Local", str(project_dir), str(brief_path), True, launched, preview_url=preview_url, spoken_summary=spoken)


def launch_generic_cli(
    req: CodingRequest,
    project_dir: Path,
    brief_path: Path,
    *,
    popen: Callable[..., Any] = subprocess.Popen,
    which: Callable[[str], str | None] = shutil.which,
) -> CodingExecutionReport:
    """Adaptador extensível para Cursor, Codex CLI ou Gemini CLI quando instalados."""
    mapping = {"cursor": ("Cursor", "cursor"), "codex": ("Codex CLI", "codex"), "gemini_cli": ("Gemini CLI", "gemini")}
    label, binary = mapping.get(req.agent_target, (req.agent_target, req.agent_target))
    exe = which(binary)
    if not exe:
        return CodingExecutionReport(req.agent_target, label, str(project_dir), str(brief_path), False, [], spoken_summary=f"O {label} não está instalado neste PC. Use Antigravity, Claude Code ou VS Code local.")
    if req.agent_target == "cursor":
        popen([exe, str(project_dir), str(brief_path)], creationflags=_NO_WINDOW)
    else:
        ps_cmd = f"$p = Get-Content -Raw -Encoding UTF8 {_ps_quote(str(brief_path))}; & {_ps_quote(exe)} $p"
        _spawn_in_terminal(project_dir, ps_cmd, popen=popen, which=which)
    return CodingExecutionReport(req.agent_target, label, str(project_dir), str(brief_path), True, [label], background=True, spoken_summary=f"Abri o {label} na pasta {project_dir.name} com a tarefa: {req.task}.")
