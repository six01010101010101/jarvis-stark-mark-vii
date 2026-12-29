"""Modelos de dados tipados para Modos de Ambiente e Suíte de Testes do J.A.R.V.I.S."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class WorkspaceProfile:
    """Define um ambiente configurável (trabalho, estudos, testes ou personalizado)."""

    profile_id: str
    name: str
    description: str
    project_dir: str
    open_editor: bool = True
    open_terminal: bool = True
    urls: tuple[str, ...] = ()
    safe_commands: tuple[str, ...] = ()
    run_tests: bool = False


@dataclass(frozen=True)
class CommandRunResult:
    """Resultado de um comando rotineiro avaliado pela política Allowlist-first."""

    command: str
    ok: bool
    exit_code: int
    duration_s: float
    output_summary: str
    blocked_reason: str = ""


@dataclass(frozen=True)
class TestSuiteResult:
    """Resultado estruturado da execução de uma suíte de testes local."""

    project_name: str
    runner: str
    passed: int
    failed: int
    skipped: int
    duration_s: float
    ok: bool
    summary: str
    raw_tail: str = ""


@dataclass
class WorkspaceLaunchReport:
    """Relatório consolidado ao abrir um ambiente ou rodar rotinas/testes."""

    profile_id: str
    profile_name: str
    project_dir: str
    opened_items: list[str] = field(default_factory=list)
    command_results: list[CommandRunResult] = field(default_factory=list)
    test_result: TestSuiteResult | None = None
    spoken_summary: str = ""
    cards: list[dict[str, str]] = field(default_factory=list)
