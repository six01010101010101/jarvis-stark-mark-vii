"""Testes TDD da Suíte QA & Benchmark do J.A.R.V.I.S. (latência, fallback e gates)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from jarvis import ferramentas_cli
from jarvis.commands import build_registry
from jarvis.commands.qa_commands import qa_commands
from jarvis.commands.registry import CommandContext, Outcome
from jarvis.qa.fallback_audit import run_fallback_audit
from jarvis.qa.gates_audit import run_security_gates_audit
from jarvis.qa.suite_service import QASuiteService
from jarvis.services import command_policy, ollama_routing


class _FakeResp:
    def __init__(self, data: str, status: int = 200) -> None:
        self._raw = data.encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._raw

    def __iter__(self):
        return iter(io.BytesIO(self._raw))

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def test_fallback_audit_all_eight_scenarios_pass() -> None:
    results = run_fallback_audit()
    assert len(results) == 8
    failed = [r for r in results if not r.passed]
    assert not failed, f"Cenários de fallback falharam: {failed}"


def test_security_gates_audit_all_sixteen_scenarios_pass() -> None:
    results = run_security_gates_audit()
    assert len(results) == 16
    failed = [r for r in results if not r.passed]
    assert not failed, f"Cenários de segurança falharam: {failed}"
    # Confirma presença de bloqueados, confirmação e allowlist SAFE
    cats = {r.category for r in results}
    assert cats == {"gate_blocked", "gate_confirm", "gate_safe"}


def test_qa_suite_service_generates_report_cards_and_summary(tmp_path: Path) -> None:
    def fake_opener(req, timeout=5):
        url = req if isinstance(req, str) else req.full_url
        if "/api/tags" in url:
            return _FakeResp(json.dumps({"models": [{"name": "llama3.2:3b"}]}))
        if "/api/chat" in url:
            return _FakeResp(json.dumps({"message": {"content": "Sistemas operacionais e prontos."}, "done": True}) + "\n")
        return _FakeResp('{"ok": true}', status=200)

    svc = QASuiteService(opener=fake_opener, output_dir=tmp_path, check_services=True)
    rep = svc.run_all()
    assert rep.total_checks == 31  # 7 latency + 8 fallback + 16 gates
    assert rep.total_passed == 31 and rep.pass_rate_pct == 100.0
    assert rep.saved_report_path and Path(rep.saved_report_path).is_file()
    md = Path(rep.saved_report_path).read_text(encoding="utf-8")
    assert "## 1. Benchmark de Latência" in md
    assert "## 2. Matriz de Fallback" in md
    assert "## 3. Auditoria dos Gates de Segurança" in md
    assert len(rep.cards) == 4


def test_qa_voice_command_cli_policy_and_routing(tmp_path: Path) -> None:
    cli_path = str(Path(ferramentas_cli.__file__).resolve())
    assert command_policy.evaluate_shell_command(f'python "{cli_path}" qa').level == command_policy.SAFE

    reg = build_registry()
    found = reg.find("rodar benchmark qa do jarvis")
    assert found is not None and found.name == "auditoria_qa_jarvis"

    tools = [{"type": "function", "function": {"name": "auditoria_qa", "description": "QA"}}]
    sel = ollama_routing.select_tools_for_utterance("rodar auditoria qa e testar fallback e allowlist", tools)
    assert [t["function"]["name"] for t in sel] == ["auditoria_qa"]

    def fake_opener(req, timeout=5):
        url = req if isinstance(req, str) else req.full_url
        if "/api/tags" in url:
            return _FakeResp(json.dumps({"models": [{"name": "llama3.2:3b"}]}))
        if "/api/chat" in url:
            return _FakeResp(json.dumps({"message": {"content": "Sistemas prontos."}, "done": True}) + "\n")
        return _FakeResp("ok", status=200)

    replies: list[str] = []
    ctx = CommandContext(
        speaker=MagicMock(), listener=MagicMock(), view=MagicMock(), answers=MagicMock(),
        messages=MagicMock(), launcher=MagicMock(), processes=MagicMock(),
    )
    svc = QASuiteService(opener=fake_opener, output_dir=tmp_path, check_services=False)
    with patch.object(CommandContext, "reply", side_effect=lambda txt, **_k: replies.append(txt)):
        cmds = {c.name: c for c in qa_commands(service_factory=lambda: svc, async_run=False)}
        assert cmds["auditoria_qa_jarvis"].handler(ctx, "rodar benchmark qa") == Outcome.CONTINUE
        assert any("100%" in r and "relatorio-qa-" in r for r in replies)
