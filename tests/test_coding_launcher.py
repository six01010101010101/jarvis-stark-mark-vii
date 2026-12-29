"""Testes TDD para abertura e execução de tarefas em Antigravity, Claude Code e VS Code/Ollama."""

from __future__ import annotations

import io
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from jarvis.coding.binary_discovery import list_installed_agents
from jarvis.coding.intent_parser import parse_coding_request
from jarvis.coding.orchestrator import CodingOrchestrator
from jarvis.coding.project_scaffolder import generate_local_website_with_ollama, prepare_project_workspace
from jarvis.commands import build_registry
from jarvis.commands.coding_commands import coding_commands
from jarvis.commands.registry import CommandContext, Outcome
from jarvis.services import ollama_routing


class _FakeResp:
    def __init__(self, data: str) -> None:
        self._raw = data.encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __iter__(self):
        return iter(io.BytesIO(self._raw))

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def test_parse_coding_request_all_agents_and_stt_variants() -> None:
    r1 = parse_coding_request("abre o Antigravity e cria um site de barbearia")
    assert r1 is not None and r1.agent_target == "antigravity" and r1.is_website is True and r1.execution_mode == "open_and_run"
    assert "barbearia" in r1.task.lower()

    r2 = parse_coding_request("usa o antigravidade pra codar uma API no projeto Jarvis")
    assert r2 is not None and r2.agent_target == "antigravity" and r2.project_hint == "jarvis"

    r3 = parse_coding_request("abre o Claude Code e cria um dashboard de vendas")
    assert r3 is not None and r3.agent_target == "claude_code" and r3.execution_mode == "open_and_run"

    r4 = parse_coding_request("manda pro cloud code refatorar o login")
    assert r4 is not None and r4.agent_target == "claude_code" and r4.execution_mode == "delegate"

    r5 = parse_coding_request("cria uma landing page de academia no VS Code")
    assert r5 is not None and r5.agent_target == "vscode_ollama" and r5.is_website is True

    r6 = parse_coding_request("cria um site de pizzaria")
    assert r6 is not None and r6.agent_target == "vscode_ollama" and r6.is_website is True

    assert parse_coding_request("abre o antigravity") is None


def test_scaffolder_and_security_blocks(tmp_path: Path) -> None:
    (tmp_path / "Jarvis").mkdir()
    proj_existing, created1 = prepare_project_workspace("ajustar algo", project_hint="Jarvis", root=tmp_path)
    assert proj_existing == tmp_path / "Jarvis" and created1 is False

    proj_new, created2 = prepare_project_workspace("cria um site de barbearia", is_website=True, root=tmp_path)
    assert created2 is True and proj_new.parent == tmp_path / "Central-Ken" / "projetos" and proj_new.name.startswith("site-")

    orch = CodingOrchestrator(root=tmp_path, popen=MagicMock(), runner=MagicMock())
    for bad in (
        "abre o Antigravity e cria um script pra ler o .env",
        "abre o Claude Code e para o container evolution",
        "abre o Antigravity e manda mensagem no whatsapp pessoal",
    ):
        rep = orch.execute_utterance(bad)
        assert rep is not None and rep.ok is False and "bloqueado" in rep.spoken_summary.lower()
    assert orch._popen.call_count == 0


def test_antigravity_and_claude_adapters_safe_launch(tmp_path: Path, monkeypatch) -> None:
    spawned: list[tuple[list[str], dict | None]] = []

    def fake_popen(cmd, **kw):
        spawned.append((list(cmd), kw.get("env")))

    def fake_which(name: str):
        return {
            "agy": "C:/agy/agy.exe",
            "claude": "C:/claude/claude.exe",
            "code.cmd": "C:/vscode/code.cmd",
            "wt.exe": "C:/wt/wt.exe",
        }.get(name)

    monkeypatch.setenv("ANTHROPIC_API_KEY", "should-never-leak")
    orch = CodingOrchestrator(root=tmp_path, popen=fake_popen, runner=MagicMock(), which=fake_which)

    # 1. Antigravity com aspas/ponto-e-vírgula na tarefa -> lê do arquivo TAREFA-JARVIS.md (zero injection!)
    with patch("jarvis.coding.agent_adapters.find_antigravity_ide", return_value="C:/ag/antigravity-ide.cmd"):
        rep_ag = orch.execute_utterance("abre o Antigravity e cria um site 'Premium'; com formulário")
    assert rep_ag is not None and rep_ag.ok is True
    assert "Antigravity IDE" in rep_ag.launched and "Antigravity CLI (agy)" in rep_ag.launched
    assert Path(rep_ag.brief_file).is_file()
    assert any("-i" in " ".join(c) and "TAREFA-JARVIS.md" in " ".join(c) for c, _ in spawned)

    # 2. Claude Code interativo no Terminal -> sem ANTHROPIC_API_KEY no ambiente
    spawned.clear()
    rep_cc = orch.execute_utterance("abre o Claude Code e cria uma API em Python")
    assert rep_cc is not None and rep_cc.ok is True
    assert "Claude Code (Terminal)" in rep_cc.launched
    term_envs = [env for cmd, env in spawned if env is not None]
    assert term_envs and "ANTHROPIC_API_KEY" not in term_envs[0]


def test_local_ollama_website_generation_and_registry(tmp_path: Path) -> None:
    def fake_opener(req, timeout=5):
        url = req if isinstance(req, str) else req.full_url
        if "/api/tags" in url:
            return _FakeResp(json.dumps({"models": [{"name": "qwen2.5-coder:7b"}]}))
        html = "```html\n<!doctype html><html><body><h1>Barbearia Prime</h1></body></html>\n```"
        return _FakeResp(json.dumps({"message": {"content": html}, "done": True}) + "\n")

    idx, model = generate_local_website_with_ollama("cria um site de barbearia", tmp_path, opener=fake_opener)
    assert idx.is_file() and model == "qwen2.5-coder:7b" and "Barbearia Prime" in idx.read_text(encoding="utf-8")

    # Compatibilidade do CommandRegistry: "manda pro claude code" continua no claude_commands!
    reg = build_registry()
    m_legacy = reg.find("manda pro claude code criar um arquivo teste jarvis txt")
    assert m_legacy is not None and m_legacy.name == "delegar_claude_code"

    m_ag = reg.find("abre o antigravity e cria um site de barbearia")
    assert m_ag is not None and m_ag.name == "executar_agente_codigo"

    m_cc_open = reg.find("abre o claude code e cria uma api em python")
    assert m_cc_open is not None and m_cc_open.name == "executar_agente_codigo"

    # Roteamento local Ollama + inventário
    tools = [{"type": "function", "function": {"name": "executar_agente_codigo", "description": "Código"}}]
    sel = ollama_routing.select_tools_for_utterance("abre o antigravity e cria um site", tools)
    assert [t["function"]["name"] for t in sel] == ["executar_agente_codigo"]
    assert any(a.agent_id == "antigravity" for a in list_installed_agents())

    # Comando de voz listar_agentes_codigo
    replies: list[str] = []
    ctx = CommandContext(
        speaker=MagicMock(), listener=MagicMock(), view=MagicMock(), answers=MagicMock(),
        messages=MagicMock(), launcher=MagicMock(), processes=MagicMock(),
    )
    with patch.object(CommandContext, "reply", side_effect=lambda txt, **_k: replies.append(txt)):
        cmds = {c.name: c for c in coding_commands(async_local_gen=False)}
        assert cmds["listar_agentes_codigo"].handler(ctx, "quais agentes de codigo") == Outcome.CONTINUE
        assert any("Antigravity" in r and "Claude Code" in r for r in replies)
