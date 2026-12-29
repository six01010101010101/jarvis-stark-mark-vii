"""Testes TDD para Modos de Ambiente (trabalho, estudos, testes), suíte de testes e Allowlist-first."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from jarvis import ferramentas_cli
from jarvis.commands.registry import CommandContext, Outcome
from jarvis.commands.workspace_commands import workspace_commands
from jarvis.services import command_policy, ollama_routing
from jarvis.workspace.cli_runner import extract_project_hint
from jarvis.workspace.launcher_service import WorkspaceLauncherService, run_allowlisted_command
from jarvis.workspace.models import WorkspaceProfile
from jarvis.workspace.profiles_store import WorkspaceProfilesStore, resolve_project_dir
from jarvis.workspace.test_runner import detect_test_command, parse_test_counts, run_project_tests


def _fake_proc(rc: int = 0, stdout: str = "", stderr: str = "") -> SimpleNamespace:
    return SimpleNamespace(returncode=rc, stdout=stdout, stderr=stderr)


def test_profiles_store_defaults_custom_and_project_resolver(tmp_path: Path) -> None:
    (tmp_path / "Jarvis").mkdir()
    (tmp_path / "Agencia").mkdir()
    (tmp_path / "Central-Ken" / "agencia").mkdir(parents=True)
    store = WorkspaceProfilesStore(tmp_path / "ambientes.json", root=tmp_path)
    profs = store.list_profiles()
    assert {"trabalho", "estudos", "testes"} <= set(profs)
    assert resolve_project_dir("Agencia", root=tmp_path) == tmp_path / "Agencia"
    assert extract_project_hint("rodar testes da agencia") == "agencia"
    assert extract_project_hint("abrir ambiente de trabalho") == ""

    custom = WorkspaceProfile(
        profile_id="foco_qa",
        name="Foco QA",
        description="Perfil personalizado",
        project_dir=str(tmp_path / "Agencia"),
        open_editor=True,
        open_terminal=False,
        safe_commands=("git status -sb",),
        run_tests=True,
    )
    store.save_profile(custom)
    loaded = store.get_profile("foco_qa")
    assert loaded is not None and loaded.name == "Foco QA" and loaded.run_tests is True


def test_allowlist_blocks_dangerous_and_secret_routine_commands(tmp_path: Path) -> None:
    called: list[list[str]] = []

    def spy_runner(cmd, **_kw):
        called.append(cmd)
        return _fake_proc(0, "## main")

    ok_res = run_allowlisted_command("git status -sb", tmp_path, runner=spy_runner)
    assert ok_res.ok is True and ok_res.blocked_reason == "" and len(called) == 1

    forbidden = [
        "Remove-Item -Recurse -Force C:\\temp",
        "type .env",
        "docker stop evolution",
        "git push --force origin main",
        "Get-ChildItem env:",
    ]
    for bad_cmd in forbidden:
        res = run_allowlisted_command(bad_cmd, tmp_path, runner=spy_runner)
        assert res.ok is False and res.blocked_reason != ""
    assert len(called) == 1  # nenhum comando perigoso/secreto chegou ao subprocesso


def test_test_runner_detection_parsing_and_secret_stripping(tmp_path: Path, monkeypatch) -> None:
    py_proj = tmp_path / "pyproj"
    (py_proj / "tests").mkdir(parents=True)
    det = detect_test_command(py_proj)
    assert det is not None and det[0] == "pytest"

    empty_proj = tmp_path / "vazio"
    empty_proj.mkdir()
    assert detect_test_command(empty_proj) is None
    res_empty = run_project_tests(empty_proj)
    assert res_empty.ok is False and res_empty.runner == "nenhum"

    assert parse_test_counts("158 passed, 2 skipped in 4.10s", 0) == (158, 0, 2)
    assert parse_test_counts("12 passed, 3 failed in 2.50s", 1) == (12, 3, 0)

    monkeypatch.setenv("FAKE_API_KEY", "super-secret-value")
    captured_env: dict[str, str] = {}

    def fake_run(cmd, **kw):
        captured_env.update(kw.get("env") or {})
        return _fake_proc(0, "42 passed in 1.23s")

    res = run_project_tests(py_proj, runner=fake_run)
    assert res.ok is True and res.passed == 42 and res.failed == 0
    assert "FAKE_API_KEY" not in captured_env


def test_launcher_service_and_voice_commands(tmp_path: Path) -> None:
    proj = tmp_path / "Jarvis"
    (proj / "tests").mkdir(parents=True)
    store = WorkspaceProfilesStore(tmp_path / "amb.json", root=tmp_path)
    store.save_profile(
        WorkspaceProfile(
            profile_id="trabalho",
            name="Ambiente de Trabalho",
            description="Dev",
            project_dir=str(proj),
            open_editor=True,
            open_terminal=True,
            urls=("http://localhost:3100", "javascript:alert(1)"),
            safe_commands=("git status -sb", "Remove-Item x.txt"),
            run_tests=False,
        )
    )
    opened_procs: list[list[str]] = []
    opened_urls: list[str] = []
    svc = WorkspaceLauncherService(
        store,
        popen=lambda cmd, **_kw: opened_procs.append(cmd),
        runner=lambda cmd, **_kw: _fake_proc(0, "10 passed in 0.5s" if "pytest" in " ".join(cmd) else "## main"),
        open_url=lambda u: opened_urls.append(u) or True,
        which=lambda name: f"C:/bin/{name}",
    )

    rep = svc.launch_profile("trabalho")
    assert rep is not None
    assert len(opened_procs) == 2  # VS Code + Terminal
    assert opened_urls == ["http://localhost:3100"]  # javascript: ignorado
    assert any(c.ok for c in rep.command_results)
    assert any(c.blocked_reason for c in rep.command_results)

    rep_qa = svc.launch_profile("testes", skip_gui=True)
    assert rep_qa is not None and rep_qa.test_result is not None and rep_qa.test_result.ok is True and rep_qa.test_result.passed == 10

    # Comandos de voz + policy SAFE + Ollama routing
    cli_path = str(Path(ferramentas_cli.__file__).resolve())
    assert command_policy.evaluate_shell_command(f'python "{cli_path}" ambiente "testes jarvis"').level == command_policy.SAFE
    tools = [{"type": "function", "function": {"name": "ambiente_dev", "description": "Ambientes"}}]
    sel = ollama_routing.select_tools_for_utterance("abrir meu ambiente de testes e rodar a suite de testes", tools)
    assert [t["function"]["name"] for t in sel] == ["ambiente_dev"]

    replies: list[str] = []
    ctx = CommandContext(
        speaker=MagicMock(), listener=MagicMock(), view=MagicMock(), answers=MagicMock(),
        messages=MagicMock(), launcher=MagicMock(), processes=MagicMock(),
    )
    with patch.object(CommandContext, "reply", side_effect=lambda txt, **_k: replies.append(txt)):
        cmds = {c.name: c for c in workspace_commands(launcher_factory=lambda: svc, async_tests=False)}
        assert cmds["abrir_ambiente_testes"].handler(ctx, "abrir meu ambiente de testes") == Outcome.CONTINUE
        assert any("10 teste(s) passaram" in r for r in replies)
        assert cmds["listar_ambientes"].handler(ctx, "listar ambientes") == Outcome.CONTINUE
        assert any("allowlist" in r.lower() for r in replies)
