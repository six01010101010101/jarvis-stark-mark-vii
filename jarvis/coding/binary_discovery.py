"""Descoberta de binários e inventário de agentes/IDEs de código instalados no PC."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path

from jarvis.coding.models import AgentBinaryInfo


def _local_appdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", ""))


def find_agy_exe(which: Callable[[str], str | None] = shutil.which) -> str | None:
    """Localiza o binário oficial agy.exe (PATH ou %LOCALAPPDATA%\\agy\\bin\\agy.exe)."""
    found = which("agy") or which("agy.exe")
    if found:
        return found
    for cand in (_local_appdata() / "agy" / "bin" / "agy.exe", Path.home() / ".local" / "bin" / "agy.exe"):
        if cand.is_file():
            return str(cand)
    return None


def find_antigravity_ide() -> str | None:
    """Localiza o executável do Antigravity IDE ou Antigravity App."""
    for cand in (
        _local_appdata() / "Programs" / "Antigravity IDE" / "bin" / "antigravity-ide.cmd",
        _local_appdata() / "Programs" / "Antigravity IDE" / "Antigravity IDE.exe",
        _local_appdata() / "Programs" / "Antigravity" / "Antigravity.exe",
    ):
        if cand.is_file():
            return str(cand)
    return None


def find_claude_exe(which: Callable[[str], str | None] = shutil.which) -> str | None:
    """Localiza o executável oficial do Claude Code."""
    found = which("claude") or which("claude.exe")
    if found:
        return found
    local = Path.home() / ".local" / "bin" / "claude.exe"
    return str(local) if local.is_file() else None


def find_vscode_exe(which: Callable[[str], str | None] = shutil.which) -> str | None:
    return which("code.cmd") or which("code")


def find_wt_exe(which: Callable[[str], str | None] = shutil.which) -> str | None:
    return which("wt.exe") or which("wt")


def list_installed_agents(which: Callable[[str], str | None] = shutil.which) -> list[AgentBinaryInfo]:
    """Inventário real dos agentes e IDEs de código disponíveis neste PC."""
    agy = find_agy_exe(which)
    ag_ide = find_antigravity_ide()
    claude = find_claude_exe(which)
    vscode = find_vscode_exe(which)
    cursor, codex, gemini = which("cursor"), which("codex"), which("gemini")
    ag_detail = "CLI agy + IDE" if (agy and ag_ide) else ("CLI agy" if agy else ("IDE/App" if ag_ide else "não instalado"))
    return [
        AgentBinaryInfo("antigravity", "Antigravity", bool(agy or ag_ide), agy or ag_ide or "", ag_detail),
        AgentBinaryInfo("claude_code", "Claude Code", bool(claude), claude or "", "CLI + Bridge Pixel Agents" if claude else "não instalado"),
        AgentBinaryInfo("vscode_ollama", "VS Code + Ollama Local", bool(vscode), vscode or "", "qwen2.5-coder:7b na RTX 4060"),
        AgentBinaryInfo("cursor", "Cursor", bool(cursor), cursor or "", "instalado" if cursor else "não instalado"),
        AgentBinaryInfo("codex", "Codex CLI", bool(codex), codex or "", "instalado" if codex else "não instalado"),
        AgentBinaryInfo("gemini_cli", "Gemini CLI", bool(gemini), gemini or "", "instalado" if gemini else "não instalado"),
    ]
