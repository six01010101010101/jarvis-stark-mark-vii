"""Modelos de dados tipados para orquestração de agentes de código (Antigravity, Claude Code, VS Code/Ollama)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CodingRequest:
    """Pedido estruturado extraído da voz ou texto do usuário."""

    raw_text: str
    agent_target: str  # antigravity | claude_code | vscode_ollama | cursor | codex | gemini_cli
    task: str
    project_hint: str = ""
    execution_mode: str = "open_and_run"  # open_and_run | delegate
    is_website: bool = False


@dataclass(frozen=True)
class AgentBinaryInfo:
    """Estado de instalação de um agente/IDE de código no PC."""

    agent_id: str
    label: str
    installed: bool
    binary_path: str = ""
    detail: str = ""


@dataclass
class CodingExecutionReport:
    """Resultado consolidado da abertura e disparo do comando no agente escolhido."""

    agent_id: str
    agent_label: str
    project_dir: str
    brief_file: str
    ok: bool
    launched: list[str] = field(default_factory=list)
    background: bool = False
    preview_url: str = ""
    spoken_summary: str = ""
    cards: list[dict[str, str]] = field(default_factory=list)
