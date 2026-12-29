"""Testes TDD da integração AdsPower (principal) e Dolphin Anty (fallback) no Jarvis."""

from __future__ import annotations

import io
import json
from typing import Any

from jarvis.browsers.profiles_client import (
    BrowserProfilesClient,
    format_profiles_summary,
    format_status_summary,
)
from jarvis.services.pc_tools import PCToolbox


class _FakeResp:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "_FakeResp":
        return self

    def __exit__(self, *a: object) -> None:
        return None


def test_profiles_client_lists_and_formats_fallback() -> None:
    payload = {
        "ok": True,
        "total": 1,
        "usou_fallback": True,
        "perfis": [{"id": "d2", "nome": "Trafego Loja 1", "grupo": "Meta", "provedor": "dolphin"}],
        "avisos": {"adspower": "aplicativo fechado"},
    }
    cli = BrowserProfilesClient(opener=lambda _r, timeout=8: _FakeResp(payload))
    data = cli.list_profiles()
    fala, cartoes = format_profiles_summary(data)
    assert "fallback" in fala.lower()
    assert "Trafego Loja 1" in fala
    assert len(cartoes) == 1


def test_status_summary_reports_principal_and_fallback() -> None:
    st = {
        "ok": True,
        "fallback_em_uso": True,
        "provedores": {
            "adspower": {"instalado": True, "online": False},
            "dolphin": {"instalado": True, "online": True},
        },
    }
    txt = format_status_summary(st)
    assert "AdsPower principal está instalado e fechado" in txt
    assert "Dolphin Anty reserva está online" in txt
    assert "fallback automático" in txt


def test_pctoolbox_navegadores_confirms_stop_and_workflow_only(monkeypatch) -> None:
    tb = PCToolbox()

    # Encerrar perfil e rodar workflow completo exigem confirmacao (decisao A2 do Ken)
    r_stop = tb.call("navegadores_perfis", {"acao": "parar_perfil", "perfil": "Conta 01"}, confirmed=False)
    assert r_stop.needs_confirmation is True

    r_wf = tb.call("navegadores_perfis", {"acao": "workflow", "tema": "design", "perfil": "Conta 01"}, confirmed=False)
    assert r_wf.needs_confirmation is True

    # Status e listar perfis rodam direto sem confirmacao
    monkeypatch.setattr(
        BrowserProfilesClient,
        "status",
        lambda self: {"ok": True, "fallback_em_uso": False, "provedores": {"adspower": {"instalado": True, "online": False}, "dolphin": {"instalado": True, "online": False}}},
    )
    r_st = tb.call("navegadores_perfis", {"acao": "status"}, confirmed=False)
    assert r_st.ok is True and "AdsPower principal" in r_st.text
