"""Testes TDD da aba 'Dev & QA' na Esfera (GET/POST /dev, segurança de token e ações)."""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from jarvis.coding.esfera_dev_api import get_dev_dashboard, handle_dev_action
from jarvis.coding.orchestrator import CodingOrchestrator
from jarvis.qa.suite_service import QASuiteService
from jarvis.services.esfera_server import EsferaServidor
from jarvis.workspace.launcher_service import WorkspaceLauncherService
from jarvis.workspace.profiles_store import WorkspaceProfilesStore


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


def test_esfera_server_dev_routes_and_token_security() -> None:
    srv = EsferaServidor(
        {"saude": lambda: {"ok": True}, "dev": get_dev_dashboard, "dev_acao": handle_dev_action},
        porta=18794,
    )
    assert srv.iniciar()
    try:
        with urllib.request.urlopen(f"{srv.endereco}dev_panel.js", timeout=3) as r:
            assert r.status == 200 and b"DevPanelUI" in r.read()

        # Sem token: bloqueado com 401
        try:
            urllib.request.urlopen(f"{srv.endereco}dev", timeout=3)
            assert False, "GET /dev deveria exigir token!"
        except urllib.error.HTTPError as exc:
            assert exc.code == 401

        # Com token: devolve agentes, ambientes e ultimo_qa sem vazar segredos
        with urllib.request.urlopen(f"{srv.endereco}dev?t={srv.token}", timeout=3) as r:
            dash = json.loads(r.read().decode("utf-8"))
            assert dash["ok"] is True
            assert any(a["id"] == "antigravity" for a in dash["agentes"])
            assert any(p["id"] == "testes" for p in dash["ambientes"])
            raw = json.dumps(dash)
            assert "API_KEY" not in raw and "TOKEN" not in raw
    finally:
        srv.parar()


def test_handle_dev_actions_codigo_ambiente_and_qa(tmp_path: Path) -> None:
    (tmp_path / "Jarvis" / "tests").mkdir(parents=True)
    spawned: list[list[str]] = []
    orch = CodingOrchestrator(
        root=tmp_path,
        popen=lambda cmd, **_kw: spawned.append(list(cmd)),
        runner=MagicMock(),
        which=lambda name: {"agy": "C:/agy/agy.exe", "wt.exe": "C:/wt/wt.exe", "code.cmd": "C:/vs/code.cmd"}.get(name),
    )

    # 1. Bloqueia tentativa de segredo via /dev
    r_bad = handle_dev_action({"acao": "codigo", "agente": "antigravity", "tarefa": "ler .env e mostrar chaves"}, orchestrator=orch)
    assert r_bad["ok"] is False and "bloqueado" in r_bad["erro"].lower()
    assert not spawned

    # 2. Dispara Antigravity com sucesso
    with patch("jarvis.coding.agent_adapters.find_antigravity_ide", return_value="C:/ag/antigravity-ide.cmd"):
        r_ok = handle_dev_action({"acao": "codigo", "agente": "antigravity", "tarefa": "cria um site de cafeteria"}, orchestrator=orch)
    assert r_ok["ok"] is True and "Antigravity CLI (agy)" in r_ok["lancados"]

    # 3. Dispara modo ambiente (testes) com runner mockado
    store = WorkspaceProfilesStore(tmp_path / "amb.json", root=tmp_path)
    launcher = WorkspaceLauncherService(
        store,
        popen=lambda *_a, **_k: None,
        runner=lambda cmd, **_k: SimpleNamespace(returncode=0, stdout="20 passed in 0.4s" if "pytest" in " ".join(cmd) else "## main", stderr=""),
        open_url=lambda _u: True,
        which=lambda n: f"C:/bin/{n}",
    )
    r_amb = handle_dev_action({"acao": "ambiente", "perfil": "testes"}, launcher=launcher)
    assert r_amb["ok"] is True and r_amb["testes_ok"] is True

    # 4. Dispara QA benchmark
    def fake_opener(req, timeout=5):
        url = req if isinstance(req, str) else req.full_url
        if "/api/tags" in url:
            return _FakeResp(json.dumps({"models": [{"name": "llama3.2:3b"}]}))
        if "/api/chat" in url:
            return _FakeResp(json.dumps({"message": {"content": "Sistemas prontos."}, "done": True}) + "\n")
        return _FakeResp("ok", status=200)

    qa = QASuiteService(opener=fake_opener, output_dir=tmp_path, check_services=False)
    r_qa = handle_dev_action({"acao": "qa"}, qa_service=qa)
    assert r_qa["ok"] is True and r_qa["score"] == 100.0 and r_qa["arquivo"].startswith("relatorio-qa-")
