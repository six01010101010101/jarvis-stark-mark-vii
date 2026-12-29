"""Testes completos do Briefing Diário (agenda, janelas livres, pagamentos, ETC/Squad) e Ultron."""

from __future__ import annotations

import sqlite3
from datetime import date, datetime

import pytest

from jarvis.commands import Outcome, build_registry
from jarvis.commands.briefing_commands import briefing_commands
from jarvis.database.connection import DatabaseConnection
from jarvis.repositories.briefing_repository import AgendaEvent, BriefingRepository
from jarvis.repositories.memory_repository import MemoryRepository
from jarvis.services import briefing_parser as parser
from jarvis.services import cerebro_claude as cc
from jarvis.services import command_policy as cp
from jarvis.services import communication_flow as cf
from jarvis.services import ollama_routing as ort
from jarvis.services import persona
from jarvis.services.daily_briefing import DailyBriefingService, find_free_slots
from tests.fakes import make_context

FIXED_NOW = datetime(2026, 12, 28, 9, 0)


@pytest.fixture()
def memory_repo(tmp_path) -> MemoryRepository:
    db = DatabaseConnection(tmp_path / "briefing_test.db")
    return MemoryRepository(db)


def test_find_free_slots_detects_gaps_before_between_and_after_meetings() -> None:
    events = [
        AgendaEvent(1, "Daily", "2026-12-29", "10:00", "11:00", "", 2, True),
        AgendaEvent(2, "Revisão", "2026-12-29", "14:00", "15:30", "arquitetura", 1, True),
    ]
    slots = find_free_slots(events)
    assert slots == [("9h", "10h", 60), ("11h", "14h", 180), ("15h30", "18h", 150)]


def test_find_free_slots_empty_and_fully_booked() -> None:
    assert find_free_slots([]) == [("9h", "18h", 540)]
    full = [AgendaEvent(1, "Imersão", "2026-12-29", "09:00", "18:00")]
    assert find_free_slots(full) == []


def test_parser_handles_brazilian_dates_times_payments_and_etc() -> None:
    today = date(2026, 12, 28)
    assert parser.parse_target_date("agenda de amanhã", today) == date(2026, 12, 29)
    assert parser.parse_target_date("compromisso dia 30/12", today) == date(2026, 12, 30)
    assert parser.parse_time_range("das 10 às 11:30") == ("10:00", "11:30")
    assert parser.parse_time_range("às 14h") == ("14:00", "15:00")

    ev = parser.parse_event_details("agendar reunião importante com cliente amanhã das 10 às 11 foco em escopo", today)
    assert ev["event_date"] == "2026-12-29" and ev["start_time"] == "10:00" and ev["end_time"] == "11:00"
    assert ev["is_meeting"] is True and ev["priority"] == 1 and "escopo" in str(ev["focus_notes"])

    pay = parser.parse_payment_details("cadastrar pagamento aluguel 1500 reais vence amanhã", today)
    assert pay["due_date"] == "2026-12-29" and pay["amount_brl"] == 1500.0 and "aluguel" in str(pay["title"]).lower()

    proj = parser.parse_project_update("atualizar projeto Jarvis squad core escopo fechado tempo em dia custo zero demandas allowlist")
    assert proj["name"] == "Jarvis" and proj["squad"] == "core" and proj["scope_status"] == "fechado"
    assert proj["time_status"] == "em dia" and proj["cost_status"] == "zero" and "allowlist" in proj["active_demands"]


def test_voice_commands_agenda_tomorrow_free_slots_payments_and_etc(memory_repo: MemoryRepository) -> None:
    from jarvis.commands.registry import CommandRegistry

    ctx = make_context(memory=memory_repo)
    reg = CommandRegistry()
    reg.register(*briefing_commands(clock=lambda: FIXED_NOW))

    assert reg.dispatch(ctx, "agendar reunião com cliente amanhã das 10 às 11 foco em proposta comercial") is Outcome.CONTINUE
    assert "Anotado na agenda" in ctx.speaker.spoken[-1]  # type: ignore[attr-defined]

    # Pergunta exata sugerida no LinkedIn (Israel Evangelista):
    assert reg.dispatch(ctx, "resume minha agenda de amanhã e me diz o que está sem tempo reservado") is Outcome.CONTINUE
    agenda_reply = ctx.speaker.spoken[-1]  # type: ignore[attr-defined]
    assert "amanhã" in agenda_reply.lower()
    assert "proposta comercial" in agenda_reply.lower()
    assert "sem tempo reservado" in agenda_reply.lower()
    assert "das 9h às 10h" in agenda_reply and "das 11h às 18h" in agenda_reply

    # Pagamento prioritário vencendo hoje + marcar como pago (Janio Silva):
    assert reg.dispatch(ctx, "cadastrar pagamento servidor 120 reais vence hoje") is Outcome.CONTINUE
    assert reg.dispatch(ctx, "meus pagamentos vencendo") is Outcome.CONTINUE
    assert "servidor" in ctx.speaker.spoken[-1].lower() and "vence hoje" in ctx.speaker.spoken[-1].lower()  # type: ignore[attr-defined]

    assert reg.dispatch(ctx, "paguei o servidor") is Outcome.CONTINUE
    assert "pago" in ctx.speaker.spoken[-1].lower()  # type: ignore[attr-defined]

    # Projeto ETC e Squad (Janio Silva):
    assert reg.dispatch(ctx, "atualizar projeto Jarvis squad IA escopo ok tempo em dia custo zero demandas briefing") is Outcome.CONTINUE
    assert reg.dispatch(ctx, "status etc do projeto Jarvis") is Outcome.CONTINUE
    etc_reply = ctx.speaker.spoken[-1]  # type: ignore[attr-defined]
    assert "Jarvis" in etc_reply and "escopo ok" in etc_reply and "custo zero" in etc_reply and "briefing" in etc_reply


def test_startup_greeting_surfaces_today_event_and_due_payment(memory_repo: MemoryRepository) -> None:
    repo = BriefingRepository.from_memory(memory_repo)
    assert repo is not None
    today_iso = datetime.now().date().isoformat()
    repo.add_event("Alinhamento de Squad", today_iso, "15:00", "16:00", is_meeting=True)
    repo.add_payment("Energia", today_iso, 210.0)

    msg = cf.build_startup_greeting("Ken", 9, memory=memory_repo, estilo="amigo", tratamento="Chefe", choose=lambda xs: xs[0])
    assert "Bom dia, Chefe" in msg
    assert "Alinhamento de Squad" in msg
    assert "Energia" in msg and "vence hoje" in msg


def test_ultron_easter_egg_uses_configured_treatment(monkeypatch) -> None:
    monkeypatch.setitem(persona._ESTADO, "tratamento", "Chefe")
    ctx = make_context()
    reg = build_registry()
    assert reg.dispatch(ctx, "jarvis cuidado com um tal de ultron") is Outcome.CONTINUE
    reply = ctx.speaker.spoken[-1]  # type: ignore[attr-defined]
    assert "Chefe" in reply and "ultron" in reply.lower() and "allowlist" in reply.lower()


def test_allowlist_and_ollama_routing_recognize_briefing() -> None:
    dec = cp.evaluate_shell_command(f'"{cc.python_de_console()}" "{cc.CLI}" briefing "amanha"')
    assert dec.level == cp.SAFE
    tools = [{"type": "function", "function": {"name": "briefing_diario", "description": "Agenda e ETC."}}]
    picked = ort.select_tools_for_utterance("resume minha agenda de amanhã e pagamentos", tools)
    assert [t["function"]["name"] for t in picked] == ["briefing_diario"]
