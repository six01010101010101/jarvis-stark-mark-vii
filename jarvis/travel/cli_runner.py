"""Ponto de entrada unificado para CLI (Claude Code), pc_tools (Ollama/Gemini) e pré-busca."""

from __future__ import annotations

import logging
import os

from jarvis.text_utils import normalize
from jarvis.travel.aviation_checklist import build_travel_checklist
from jarvis.travel.date_comparator import compare_best_dates
from jarvis.travel.itinerary_builder import build_day_by_day_itinerary
from jarvis.travel.links_ranker import is_safe_https_url
from jarvis.travel.location_resolver import default_origin, resolve_location
from jarvis.travel.planner_service import TravelPlannerService
from jarvis.travel.query_parser import parse_travel_query
from jarvis.travel.repository import TravelRepository
from jarvis.travel.weather_provider import fetch_travel_weather

logger = logging.getLogger(__name__)


def _build_repo() -> TravelRepository | None:
    try:
        from jarvis.database.connection import DatabaseConnection

        return TravelRepository(DatabaseConnection().get_connection())
    except Exception as exc:
        logger.debug("Banco indisponível para viagem CLI: %s", exc)
        return None


def _publish(cards: list[dict[str, str]], label: str = "", url: str = "") -> None:
    try:
        from jarvis.services import esfera_bus

        if cards:
            esfera_bus.publicar("cartoes", origem="viagem", itens=cards)
        if url and is_safe_https_url(url) and label:
            esfera_bus.publicar("ferramenta", rotulo=f"{label}: {url}")
    except Exception:
        pass


def run_travel_query(
    utterance: str,
    *,
    publish_esfera: bool = True,
    use_local_ollama: bool = True,
) -> tuple[str, list[dict[str, str]], str]:
    """Despacha consulta de viagem (plano completo, melhor data, checklist ou roteiro)."""
    if not (utterance or "").strip():
        return "Diga o destino e, se quiser, a data e se prefere avião ou ônibus.", [], ""

    repo = _build_repo()
    norm = normalize(utterance)
    def_orig = repo.get_default_origin() if repo else "São Paulo"
    query = parse_travel_query(utterance, default_origin=def_orig)
    origin = resolve_location(query.origin_text) or default_origin()
    dest = resolve_location(query.destination_text) if query.destination_text else None

    if dest is not None and any(k in norm for k in ("checklist", "visto", "passaporte", "bagagem", "o que levar")):
        chk = build_travel_checklist(dest, mode=query.mode, weather=fetch_travel_weather(dest, query.departure_date))
        if publish_esfera:
            _publish(list(chk.cards))
        return chk.spoken_summary, list(chk.cards), ""

    if dest is not None and any(k in norm for k in ("melhor data", "melhor dia", "mais barato", "comparar datas")):
        comp = compare_best_dates(origin, dest, anchor_iso=query.departure_date if query.date_explicit else "", mode=query.mode)
        best_url = comp.best.booking_url if comp.best and is_safe_https_url(comp.best.booking_url) else ""
        if publish_esfera:
            _publish(list(comp.cards), f"Melhor data ({comp.best.label})" if comp.best else "", best_url)
        return comp.spoken_summary + (f"\nLink: {best_url}" if best_url else ""), list(comp.cards), best_url

    if dest is not None and "roteiro" in norm:
        it = build_day_by_day_itinerary(origin, dest, query, use_local_ollama=use_local_ollama)
        if publish_esfera:
            _publish(list(it.cards), f"Passagens ({dest.name})", it.booking_url)
        return f"{it.spoken_summary}\n{it.booking_url}", list(it.cards), it.booking_url

    svc = TravelPlannerService(repository=repo, use_local_ollama=use_local_ollama)
    plan = svc.plan_trip(utterance)
    if plan is None:
        return (
            "Não consegui identificar o destino da viagem. Tente algo como: "
            "'quanto tá a passagem para o Rio de Janeiro amanhã' ou 'roteiro de 3 dias em Lisboa'.",
            [],
            "",
        )

    best_url = plan.best_link.url if plan.best_link and is_safe_https_url(plan.best_link.url) else ""
    if publish_esfera:
        _publish(plan.cards, f"Melhor site ({plan.best_link.site})" if plan.best_link else "", best_url)
    return plan.chat_summary, plan.cards, best_url


def run_travel_cli(utterance: str) -> str:
    """Wrapper para ferramentas_cli.py."""
    use_ollama = os.getenv("JARVIS_TRAVEL_CLI_OLLAMA", "0").strip() == "1"
    text, _, _ = run_travel_query(utterance, publish_esfera=False, use_local_ollama=use_ollama)
    return text
