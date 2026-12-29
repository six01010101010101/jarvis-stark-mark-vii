"""Testes TDD do ritmo inteligente de respostas (< 1 s rápido / 'Só um instante' <= 5 s complexo)."""

from __future__ import annotations

from jarvis.services.response_pacing import classify_turn_pace


def test_short_obvious_questions_route_to_fast_subsecond_tier() -> None:
    for q in (
        "Oi Jarvis, tudo certo?",
        "Qual a capital do Japão?",
        "Quem escreveu Dom Casmurro?",
        "Que horas são?",
        "Quanto é 15% de 800?",
    ):
        pace = classify_turn_pace(q)
        assert pace.tier == "fast", f"Deveria ser fast: {q}"
        assert pace.announce_wait is False
        assert pace.grounding_timeout_s == 0.0
        assert pace.total_budget_s <= 1.0


def test_complex_questions_route_to_deep_tier_with_instant_filler_and_5s_budget() -> None:
    for q in (
        "Me explica as diferenças práticas entre SQL e NoSQL e quando usar cada um",
        "Qual a melhor estratégia para escalar campanhas com quinhentos reais de orçamento?",
        "Compara Python e TypeScript para construir agentes de inteligência artificial",
        "Conta a história da Grécia antiga e como surgiu a democracia",
    ):
        pace = classify_turn_pace(q)
        assert pace.tier == "deep", f"Deveria ser deep: {q}"
        assert pace.announce_wait is True
        assert pace.total_budget_s <= 5.0
        assert pace.grounding_timeout_s <= 1.5
        assert pace.num_predict >= 180
