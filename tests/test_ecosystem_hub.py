"""Testes TDD do EcosystemHub e do conector plug-and-play do Escritório Virtual."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jarvis.ecosystem.ecosystem_hub import EcosystemHub
from jarvis.ecosystem.escritorio_conector import OfficeConfig, load_office_config, save_office_example


class _FakeResp:
    def __init__(self, data: dict[str, Any], status: int = 200) -> None:
        self._raw = json.dumps(data).encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "_FakeResp":
        return self

    def __exit__(self, *a: object) -> None:
        return None


def test_office_connector_supports_standalone_disabled_mode(tmp_path: Path) -> None:
    ex = save_office_example(tmp_path / "config.escritorio.example.json")
    assert ex.exists()
    cfg = load_office_config(ex)
    assert cfg.enabled is False

    hub = EcosystemHub(config=cfg)
    res = hub.dispatch("muse", "criar arte", confirmed=True)
    assert res.ok is False and "desligado" in res.text.lower()


def test_ecosystem_hub_blocks_personal_whatsapp_and_evolution_always() -> None:
    hub = EcosystemHub(config=OfficeConfig(enabled=True))
    assert hub.dispatch("evolution", "reiniciar", confirmed=True).blocked is True
    assert hub.dispatch("whatsapp_comercial", "mandar no Perfil 01", confirmed=True).blocked is True
    assert hub.dispatch("whatsapp_comercial", "responder lead", confirmed=False).needs_confirmation is True


def test_ecosystem_hub_dispatches_hub_ia_and_muse_cleanly() -> None:
    calls: list[str] = []

    def fake_open(req: Any, timeout: float = 10.0) -> _FakeResp:
        calls.append(req.full_url)
        return _FakeResp({"ok": True, "resposta": "Resposta sincronizada do Hub de IA.", "id": "job-42"})

    hub = EcosystemHub(config=OfficeConfig(enabled=True), opener=fake_open)
    r_ia = hub.dispatch("gpt", "resumo de arquitetura")
    assert r_ia.ok is True and "Resposta sincronizada" in r_ia.text
    assert any("/webhook/hub-ia-v2" in u for u in calls)

    r_muse = hub.dispatch("muse", "banner curso design")
    assert r_muse.ok is True and "job-42" in r_muse.text
    assert any("/estudio/foto" in u for u in calls)
