"""API local autenticada para a aba 'Viagens' na Esfera (GET /viagens e POST /viagens)."""

from __future__ import annotations

import logging
import os
from typing import Any

from jarvis.services import esfera_bus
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


def _repo() -> TravelRepository | None:
    try:
        from jarvis.database.connection import DatabaseConnection

        return TravelRepository(DatabaseConnection().get_connection())
    except Exception as exc:
        logger.debug("TravelRepository indisponível na Esfera: %s", exc)
        return None


def _resolve_pair(pedido: str, repo: TravelRepository | None):
    def_orig = repo.get_default_origin() if repo else "São Paulo"
    query = parse_travel_query(pedido, default_origin=def_orig)
    dest_txt = query.destination_text or pedido.strip()
    origin = resolve_location(query.origin_text) or default_origin()
    dest = resolve_location(dest_txt)
    return query, origin, dest


def get_travel_dashboard() -> dict[str, Any]:
    """Retorna estado da aba Viagens (origem padrão, planos recentes e provedores ativos — sem segredos)."""
    repo = _repo()
    origem = repo.get_default_origin() if repo else "São Paulo"
    planos = []
    for p in (repo.recent_plans(limit=6) if repo else []):
        planos.append({
            "id": p.id,
            "origem": p.origin_name,
            "destino": p.destination_name,
            "data": p.departure_date,
            "modo": p.mode,
            "preco": p.best_price_brl,
            "companhia": p.carrier,
            "site": p.best_site,
            "url": p.best_url if is_safe_https_url(p.best_url) else "",
        })
    return {
        "ok": True,
        "origem_padrao": origem,
        "planos": planos,
        "provedores": {
            "open_meteo": True,
            "osrm": True,
            "fast_flights": True,
            "serpapi": bool(os.getenv("SERPAPI_API_KEY", "").strip()),
            "amadeus": bool(os.getenv("AMADEUS_CLIENT_ID", "").strip() and os.getenv("AMADEUS_CLIENT_SECRET", "").strip()),
        },
    }


def handle_travel_action(body: dict[str, Any]) -> dict[str, Any]:
    """Executa uma ação da aba Viagens (buscar, melhor_data, checklist, roteiro ou origem)."""
    acao = str(body.get("acao") or "buscar").strip().lower()
    pedido = str(body.get("pedido") or "").strip()[:300]
    repo = _repo()

    if acao == "origem":
        cidade = str(body.get("cidade") or pedido).strip()
        loc = resolve_location(cidade) if cidade else None
        if loc is None or repo is None:
            return {"ok": False, "erro": "Cidade não reconhecida. Tente ex.: São Paulo, Campinas ou Curitiba."}
        repo.set_default_origin(loc.name)
        return {"ok": True, "origem_padrao": loc.name, "mensagem": f"Origem atualizada para {loc.display_name} ({loc.iata})."}

    if not pedido:
        return {"ok": False, "erro": "Informe o destino (ex.: Rio de Janeiro dia 05/01 ou Lisboa)."}

    if acao == "buscar":
        svc = TravelPlannerService(repository=repo, use_local_ollama=True)
        plan = svc.plan_trip(pedido if ("para " in pedido.lower() or "pra " in pedido.lower()) else f"passagem para {pedido}")
        if plan is None:
            return {"ok": False, "erro": "Não encontrei esse destino. Tente o nome da cidade, estado ou país."}
        if plan.cards:
            esfera_bus.publicar("cartoes", origem="viagem", itens=plan.cards)
        return {
            "ok": True,
            "titulo": f"{plan.origin.display_name} → {plan.destination.display_name} ({plan.query.departure_date})",
            "resumo": plan.spoken_summary,
            "links": [{"site": lk.site, "url": lk.url, "badge": lk.badge} for lk in plan.links if is_safe_https_url(lk.url)],
        }

    query, origin, dest = _resolve_pair(pedido if ("para " in pedido.lower() or "pra " in pedido.lower()) else f"para {pedido}", repo)
    if dest is None:
        return {"ok": False, "erro": "Destino não reconhecido."}

    if acao == "melhor_data":
        comp = compare_best_dates(origin, dest, anchor_iso=query.departure_date if query.date_explicit else "", mode=query.mode)
        if comp.cards:
            esfera_bus.publicar("cartoes", origem="viagem", itens=list(comp.cards))
        links = [{"site": f"#{i + 1} {c.label}", "url": c.booking_url, "badge": c.reason[:80]} for i, c in enumerate(comp.candidates[:4]) if is_safe_https_url(c.booking_url)]
        return {"ok": True, "titulo": f"Melhores datas · {dest.display_name}", "resumo": comp.spoken_summary, "links": links}

    if acao == "checklist":
        weather = fetch_travel_weather(dest, query.departure_date)
        chk = build_travel_checklist(dest, mode=query.mode, weather=weather)
        esfera_bus.publicar("cartoes", origem="viagem", itens=list(chk.cards))
        detalhes = (
            "Documentos:\n- " + "\n- ".join(chk.documents)
            + "\n\nBagagem:\n- " + "\n- ".join(chk.baggage)
            + "\n\nEmbarque:\n- " + "\n- ".join(chk.boarding)
            + "\n\nMala (clima):\n- " + "\n- ".join(chk.packing)
        )
        return {"ok": True, "titulo": f"Checklist · {dest.display_name}", "resumo": detalhes, "links": []}

    if acao == "roteiro":
        it = build_day_by_day_itinerary(origin, dest, query, use_local_ollama=True)
        esfera_bus.publicar("cartoes", origem="viagem", itens=list(it.cards))
        links = [{"site": "Ver passagens no Google Flights", "url": it.booking_url, "badge": f"{it.days} dias"}] if is_safe_https_url(it.booking_url) else []
        return {"ok": True, "titulo": f"Roteiro ({it.days} dias · {it.model_used})", "resumo": it.markdown, "links": links, "arquivo": it.saved_file}

    return {"ok": False, "erro": "Ação de viagem desconhecida."}
