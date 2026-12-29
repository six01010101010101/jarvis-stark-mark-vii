"""Testes do fluxo de comunicação de ponta a ponta (entrada, tratamento, conversa e despedida)."""

from __future__ import annotations

import types

from jarvis.services import communication_flow as cf
from jarvis.services import persona


def _first(opts: tuple[str, ...]) -> str:
    return opts[0]


def test_startup_greeting_includes_time_treatment_goals_and_service_alert() -> None:
    mem = types.SimpleNamespace(get_goals=lambda status=None, limit=5: [
        {"title": "Revisar funil de vendas"},
        {"title": "Publicar atualização do Jarvis"},
    ])
    services = types.SimpleNamespace(snapshot=lambda: [
        types.SimpleNamespace(key="ollama", label="Ollama", ok=False),
        types.SimpleNamespace(key="n8n", label="n8n", ok=True),
    ])
    msg = cf.build_startup_greeting(
        "Ken", 9, memory=mem, services=services, estilo="amigo", tratamento="Chefe", choose=_first,
    )
    assert "Bom dia, Chefe" in msg
    assert "2 metas abertas" in msg and "Revisar funil de vendas" in msg
    assert "Ollama está fora do ar" in msg
    assert "senhor" not in msg.lower()


def test_startup_greeting_without_goals_or_alerts_stays_concise() -> None:
    msg = cf.build_startup_greeting("Ken", 21, estilo="amigo", tratamento="Chefe", choose=_first)
    assert "Boa noite, Chefe" in msg
    assert len(msg.split(".")) <= 4


def test_adapt_treatment_replaces_senhor_ken_and_vocatives_with_chefe() -> None:
    assert cf.adapt_treatment("Entendido, senhor. Abrindo Spotify.", "Chefe") == "Entendido, Chefe. Abrindo Spotify."
    assert cf.adapt_treatment("Bom dia, senhor Ken!", "Chefe") == "Bom dia, Chefe!"
    assert cf.adapt_treatment("Qual meta o senhor gostaria de concluir?", "Chefe") == "Qual meta você gostaria de concluir?"
    assert cf.adapt_treatment("Sempre por aqui, meu amigo e senhor Ken.", "Chefe") == "Sempre por aqui, Chefe."
    assert cf.adapt_treatment("Entendido, senhor.", "Senhor") == "Entendido, senhor."


def test_farewell_and_shutdown_adapt_to_time_and_summary() -> None:
    day_bye = cf.build_farewell(14, estilo="amigo", tratamento="Chefe", choose=_first)
    night_bye = cf.build_farewell(22, estilo="amigo", tratamento="Chefe", choose=_first)
    assert "Chefe" in day_bye and "trabalho" in day_bye.lower()
    assert "Chefe" in night_bye and "descanso" in night_bye.lower()

    shut = cf.build_shutdown_farewell(23, estilo="amigo", tratamento="Chefe", saved_summary=True)
    assert "resumo" in shut.lower() and "Chefe" in shut and "descanso" in shut.lower()


def test_offline_fallback_never_breaks_immersion_with_robo() -> None:
    for _ in range(15):
        reply = cf.build_offline_fallback("organizar meus projetos", tratamento="Chefe")
        assert "robô" not in reply.lower() and "robo" not in reply.lower()
        assert "Chefe" in reply


def test_presence_replies_respect_treatment_without_senhor() -> None:
    for kind in ("presenca", "acorda", "dia", "tarde", "noite", "bem_estar", "ajuda"):
        msg = cf.build_presence_reply(kind, estilo="amigo", tratamento="Chefe", choose=_first)
        assert "Chefe" in msg and "senhor" not in msg.lower()
