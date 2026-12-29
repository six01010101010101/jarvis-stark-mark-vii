"""Orquestrador principal do subprojeto de Viagens & Aviação do J.A.R.V.I.S."""

from __future__ import annotations

import logging
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from typing import Any

from jarvis.travel.bus_provider import search_bus
from jarvis.travel.flight_provider import search_flights
from jarvis.travel.links_ranker import rank_trusted_links
from jarvis.travel.local_advisor import (
    build_deterministic_summary,
    build_facts_block,
    format_brl,
    synthesize_with_local_ollama,
)
from jarvis.travel.location_resolver import default_origin, format_duration, resolve_location
from jarvis.travel.models import BusSearchResult, FlightSearchResult, LocationPoint, TravelPlan, TravelWeather, TrustedLink
from jarvis.travel.query_parser import parse_travel_query
from jarvis.travel.repository import TravelRepository

logger = logging.getLogger(__name__)


def _build_cards(
    origin: LocationPoint,
    dest: LocationPoint,
    dep_iso: str,
    flights: FlightSearchResult | None,
    bus: BusSearchResult | None,
    weather: TravelWeather | None,
    links: list[TrustedLink],
    best_link: TrustedLink | None,
) -> list[dict[str, str]]:
    """Monta até 4 cartões ricos para a Esfera com links clicáveis seguros (https://)."""
    dep_br = f"{dep_iso[8:10]}/{dep_iso[5:7]}"
    cards: list[dict[str, str]] = []

    if flights is not None:
        f_link = next((lk.url for lk in links if lk.mode == "aviao"), flights.query_url)
        if flights.available is True and flights.cheapest is not None:
            ch = flights.cheapest
            val = format_brl(ch.price_brl) if ch.price_brl else format_duration(ch.duration_minutes)
            det = f"{ch.airline} · {format_duration(ch.duration_minutes)} · {dep_br}"
        elif flights.available is False:
            val = "Sem voos"
            det = f"{origin.iata} → {dest.iata} em {dep_br}"
        else:
            val = format_duration(flights.estimated_duration_min)
            cias = "/".join(flights.typical_airlines[:3])
            det = f"{origin.iata}→{dest.iata} · {cias} · conferir {dep_br}"
        cards.append({"nome": f"Voo {origin.iata} → {dest.iata}", "valor": val, "detalhe": det, "icone": "aviao", "url": f_link, "cta": "Ver voos"})

    if bus is not None and bus.available_by_road:
        b_link = bus.booking_links[0].url if bus.booking_links else ""
        ops = "/".join(bus.operators[:2]) or "Rodoviária"
        cards.append({"nome": f"Ônibus · {dest.name}", "valor": format_duration(bus.estimated_duration_min), "detalhe": f"{bus.distance_km:.0f} km · {ops} · {dep_br}", "icone": "onibus", "url": b_link, "cta": "Ver poltronas"})

    if weather is not None and weather.temp_max_c is not None and weather.temp_min_c is not None:
        tag = "Previsão" if weather.source == "forecast" else "Média histórica"
        rain = f" · chuva {weather.rain_prob_pct}%" if weather.rain_prob_pct is not None else ""
        cards.append({"nome": f"Clima {dest.name} ({dep_br})", "valor": f"{weather.temp_min_c:.0f}°–{weather.temp_max_c:.0f}°C", "detalhe": f"{weather.condition.capitalize()}{rain} ({tag})", "icone": "clima"})

    if best_link is not None:
        cards.append({"nome": f"Melhor site ({best_link.badge or 'Confiável'})", "valor": best_link.site, "detalhe": best_link.reason[:64], "icone": "viagem", "url": best_link.url, "cta": f"Abrir {best_link.site}"})
    return cards[:4]


def _build_chat_summary(spoken: str, links: list[TrustedLink], best_link: TrustedLink | None) -> str:
    """Adiciona os links clicáveis no histórico do chat sem poluir a versão falada."""
    lines = [spoken]
    if best_link is not None:
        lines.append(f"Melhor site confiável ({best_link.site}): {best_link.url}")
    extras = [lk for lk in links if best_link is None or lk.url != best_link.url][:2]
    for lk in extras:
        lines.append(f"Alternativa ({lk.site}): {lk.url}")
    return "\n".join(lines)


class TravelPlannerService:
    """Planejador completo de viagens/aviação com execução paralela e inteligência local."""

    def __init__(
        self,
        *,
        repository: TravelRepository | None = None,
        clock: Callable[[], date] = date.today,
        opener: Callable[..., Any] = urllib.request.urlopen,
        use_local_ollama: bool = True,
        enable_fast_flights: bool = True,
    ) -> None:
        self._repo = repository
        self._clock = clock
        self._opener = opener
        self._use_local_ollama = use_local_ollama
        self._enable_fast_flights = enable_fast_flights

    def plan_trip(self, utterance: str) -> TravelPlan | None:
        """Executa planejamento completo (voo, ônibus, clima, links, análise local e persistência)."""
        today = self._clock()
        def_orig = self._repo.get_default_origin() if self._repo else "São Paulo"
        query = parse_travel_query(utterance, default_origin=def_orig, today=today)
        if not query.destination_text:
            return None

        origin = resolve_location(query.origin_text, opener=self._opener) or default_origin()
        dest = resolve_location(query.destination_text, opener=self._opener)
        if dest is None:
            return None

        from jarvis.travel.weather_provider import fetch_travel_weather

        flights: FlightSearchResult | None = None
        bus: BusSearchResult | None = None
        weather: TravelWeather | None = None

        with ThreadPoolExecutor(max_workers=3, thread_name_prefix="jarvis-travel") as pool:
            f_fut = (
                pool.submit(
                    search_flights,
                    origin,
                    dest,
                    query,
                    opener=self._opener,
                    enable_fast_flights=self._enable_fast_flights,
                )
                if query.mode in ("aviao", "ambos")
                else None
            )
            b_fut = (
                pool.submit(search_bus, origin, dest, query, opener=self._opener)
                if query.mode in ("onibus", "ambos")
                else None
            )
            w_fut = pool.submit(fetch_travel_weather, dest, query.departure_date, today=today, opener=self._opener)

            if f_fut is not None:
                flights = f_fut.result()
            if b_fut is not None:
                bus = b_fut.result()
            weather = w_fut.result()

        bus_links = list(bus.booking_links) if bus else []
        links, best_link = rank_trusted_links(origin, dest, query, flights, bus_links)

        facts = build_facts_block(query, origin, dest, flights, bus, weather, best_link)
        det_summary = build_deterministic_summary(query, origin, dest, flights, bus, weather, best_link)

        low_raw = query.raw_text.lower()
        prefer_reasoning = any(k in low_raw for k in ("compar", "vale a pena", "roteiro", "estrateg"))
        if self._use_local_ollama:
            spoken, model_used = synthesize_with_local_ollama(
                query, facts, det_summary, prefer_reasoning=prefer_reasoning, opener=self._opener
            )
        else:
            spoken, model_used = det_summary, "deterministico"

        cards = _build_cards(origin, dest, query.departure_date, flights, bus, weather, links, best_link)
        chat_summary = _build_chat_summary(spoken, links, best_link)
        plan = TravelPlan(
            query=query,
            origin=origin,
            destination=dest,
            flights=flights,
            bus=bus,
            weather=weather,
            links=links,
            best_link=best_link,
            local_analysis=f"[{model_used}] {facts}",
            spoken_summary=spoken,
            chat_summary=chat_summary,
            cards=cards,
            created_at=datetime.now().isoformat(timespec="seconds"),
        )
        if self._repo is not None:
            try:
                self._repo.save_plan(plan)
            except Exception as exc:
                logger.debug("Falha ao salvar plano de viagem: %s", exc)
        return plan
