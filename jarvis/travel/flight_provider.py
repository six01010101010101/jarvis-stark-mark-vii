"""Orquestrador de consulta aérea: APIs oficiais no .env + fast-flights sem chave.

Regra de honestidade absoluta:
- Nunca inventa preço, horário ou disponibilidade.
- Nunca tenta burlar CAPTCHA ou verificação humana ("Verifying...").
"""

from __future__ import annotations

import logging
import os
import re
import urllib.request
from collections.abc import Callable
from typing import Any

from jarvis.travel.flight_apis import fetch_amadeus_flights, fetch_serpapi_flights
from jarvis.travel.links_ranker import build_google_flights_url
from jarvis.travel.location_resolver import estimate_flight_minutes, haversine_km, typical_airlines
from jarvis.travel.models import FlightOption, FlightSearchResult, LocationPoint, TravelQuery

logger = logging.getLogger(__name__)

_HUMAN_GATE_RE = re.compile(r"<title>\s*(?:verifying|just a moment|attention required)|unusual traffic|captcha", re.I)


def _fetch_fast_flights(
    origin: LocationPoint,
    dest: LocationPoint,
    query: TravelQuery,
) -> tuple[bool | None, list[FlightOption], str, str]:
    import fast_flights as ff

    legs = [ff.FlightQuery(date=query.departure_date, from_airport=origin.iata, to_airport=dest.iata)]
    trip = "one-way"
    if query.return_date:
        legs.append(ff.FlightQuery(date=query.return_date, from_airport=dest.iata, to_airport=origin.iata))
        trip = "round-trip"
    seat = query.seat_class if query.seat_class in ("economy", "premium-economy", "business", "first") else "economy"
    q = ff.create_query(
        flights=legs,
        seat=seat,
        trip=trip,
        passengers=ff.Passengers(adults=max(1, query.passengers)),
        language="pt-BR",
        currency="BRL",
    )
    q_url = str(q.url())
    html = ff.fetch_flights_html(q)
    if _HUMAN_GATE_RE.search(html or "") or "ds:1" not in (html or ""):
        return (
            None,
            [],
            "O Google Flights pediu verificação humana na consulta sem chave; gerei o link exato da data para você conferir direto (ou adicione SERPAPI_API_KEY grátis no .env para preço automático).",
            q_url,
        )
    try:
        res = ff.parser.parse(html)
    except ff.FlightsNotFound:
        return False, [], "Nenhum voo disponível encontrado no Google Flights para essa data exata.", q_url
    if not res:
        return False, [], "Nenhum voo disponível encontrado no Google Flights para essa data.", q_url
    airline_map = {a.code: a.name for a in getattr(getattr(res, "metadata", None), "airlines", ())}
    options: list[FlightOption] = []
    for item in list(res)[:5]:
        segs = list(getattr(item, "flights", ()))
        if not segs:
            continue
        names = [airline_map.get(code, code) for code in (getattr(item, "airlines", ()) or ())]
        total_min = sum(int(getattr(s, "duration", 0) or 0) for s in segs) or None
        dep_t = getattr(segs[0].departure, "time", (0, 0))
        arr_t = getattr(segs[-1].arrival, "time", (0, 0))
        price_val = getattr(item, "price", None)
        options.append(
            FlightOption(
                airline=" / ".join(names) or "Companhia aérea",
                price_brl=float(price_val) if isinstance(price_val, (int, float)) and price_val > 0 else None,
                currency="BRL",
                duration_minutes=total_min,
                stops=max(0, len(segs) - 1),
                departure_time=f"{dep_t[0]:02d}:{dep_t[1]:02d}",
                arrival_time=f"{arr_t[0]:02d}:{arr_t[1]:02d}",
                origin_iata=origin.iata,
                destination_iata=dest.iata,
                aircraft=str(getattr(segs[0], "plane_type", "") or ""),
                booking_url=q_url,
                source="fast_flights",
            )
        )
    return True, options, "", q_url


def search_flights(
    origin: LocationPoint,
    dest: LocationPoint,
    query: TravelQuery,
    *,
    opener: Callable[..., Any] = urllib.request.urlopen,
    timeout: float = 10.0,
    enable_fast_flights: bool = True,
) -> FlightSearchResult:
    """Consulta voos reais priorizando SerpApi/Amadeus (se configurados) e fast-flights."""
    dist = haversine_km(origin.lat, origin.lon, dest.lat, dest.lon)
    est_min = estimate_flight_minutes(dist)
    airlines = typical_airlines(origin, dest)
    q_url = build_google_flights_url(origin, dest, query)

    if origin.iata == dest.iata:
        return FlightSearchResult(False, (), 0, dist, airlines, "same_airport", "Origem e destino usam o mesmo aeroporto.", q_url)

    serp_key = os.getenv("SERPAPI_API_KEY", "").strip()
    if serp_key:
        try:
            avail, opts, note = fetch_serpapi_flights(origin, dest, query, serp_key, opener=opener, timeout=timeout)
            if avail is not None:
                return FlightSearchResult(avail, tuple(opts), est_min, dist, airlines, "serpapi_google_flights", note, q_url)
        except Exception as exc:
            logger.debug("SerpApi falhou: %s", exc)

    am_id, am_sec = os.getenv("AMADEUS_CLIENT_ID", "").strip(), os.getenv("AMADEUS_CLIENT_SECRET", "").strip()
    if am_id and am_sec:
        try:
            avail, opts, note = fetch_amadeus_flights(origin, dest, query, am_id, am_sec, opener=opener, timeout=timeout)
            if avail is not None:
                return FlightSearchResult(avail, tuple(opts), est_min, dist, airlines, "amadeus_gds", note, q_url)
        except Exception as exc:
            logger.debug("Amadeus falhou: %s", exc)

    note = "Tarifa ao vivo indisponível agora; use o link exato da data para confirmar preço e assentos."
    if enable_fast_flights:
        try:
            avail, opts, ff_note, ff_url = _fetch_fast_flights(origin, dest, query)
            q_url = ff_url or q_url
            if avail is not None:
                return FlightSearchResult(avail, tuple(opts), est_min, dist, airlines, "fast_flights", ff_note, q_url)
            if ff_note:
                note = ff_note
        except Exception as exc:
            logger.debug("fast-flights falhou: %s", exc)

    return FlightSearchResult(None, (), est_min, dist, airlines, "link_only", note, q_url)
