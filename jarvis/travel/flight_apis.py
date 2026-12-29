"""Conectores oficiais opcionais de voos ao vivo (SerpApi Google Flights e Amadeus GDS)."""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from jarvis.travel.models import FlightOption, LocationPoint, TravelQuery


def _parse_iso_duration(iso: str) -> int | None:
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?", iso or "")
    if not m:
        return None
    return int(m.group(1) or 0) * 60 + int(m.group(2) or 0)


def fetch_serpapi_flights(
    origin: LocationPoint,
    dest: LocationPoint,
    query: TravelQuery,
    api_key: str,
    *,
    opener: Callable[..., Any] = urllib.request.urlopen,
    timeout: float = 10.0,
) -> tuple[bool | None, list[FlightOption], str]:
    """Consulta tarifas reais no Google Flights via SerpApi (requer SERPAPI_API_KEY no .env)."""
    params: dict[str, Any] = {
        "engine": "google_flights",
        "departure_id": origin.iata,
        "arrival_id": dest.iata,
        "outbound_date": query.departure_date,
        "currency": "BRL",
        "hl": "pt-br",
        "adults": max(1, query.passengers),
        "type": "1" if query.return_date else "2",
        "api_key": api_key,
    }
    if query.return_date:
        params["return_date"] = query.return_date
    url = "https://serpapi.com/search.json?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "JarvisTravel/1.0"})
    with opener(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8") or "{}")
    if data.get("error"):
        return None, [], f"SerpApi retornou erro: {str(data['error'])[:80]}"
    raw_groups = list(data.get("best_flights") or []) + list(data.get("other_flights") or [])
    if not raw_groups:
        return False, [], "Nenhum voo disponível encontrado para essa data exata."
    g_url = str((data.get("search_metadata") or {}).get("google_flights_url") or "")
    options: list[FlightOption] = []
    for item in raw_groups[:5]:
        legs = item.get("flights") or []
        if not legs:
            continue
        airlines = sorted({str(leg.get("airline") or "") for leg in legs if leg.get("airline")})
        dep_t = str((legs[0].get("departure_airport") or {}).get("time") or "")
        arr_t = str((legs[-1].get("arrival_airport") or {}).get("time") or "")
        price = item.get("price")
        options.append(
            FlightOption(
                airline=" / ".join(airlines) or "Companhia aérea",
                price_brl=float(price) if isinstance(price, (int, float)) else None,
                currency="BRL",
                duration_minutes=int(item["total_duration"]) if item.get("total_duration") else None,
                stops=max(0, len(legs) - 1),
                departure_time=dep_t[-5:] if len(dep_t) >= 5 else dep_t,
                arrival_time=arr_t[-5:] if len(arr_t) >= 5 else arr_t,
                origin_iata=origin.iata,
                destination_iata=dest.iata,
                aircraft=str(legs[0].get("airplane") or ""),
                booking_url=g_url,
                source="serpapi_google_flights",
            )
        )
    return True, options, ""


def fetch_amadeus_flights(
    origin: LocationPoint,
    dest: LocationPoint,
    query: TravelQuery,
    client_id: str,
    client_secret: str,
    *,
    opener: Callable[..., Any] = urllib.request.urlopen,
    timeout: float = 10.0,
) -> tuple[bool | None, list[FlightOption], str]:
    """Consulta ofertas reais no GDS Amadeus (requer AMADEUS_CLIENT_ID e SECRET no .env)."""
    base = os.getenv("AMADEUS_BASE_URL", "https://test.api.amadeus.com").rstrip("/")
    tok_body = urllib.parse.urlencode(
        {"grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret}
    ).encode("utf-8")
    tok_req = urllib.request.Request(f"{base}/v1/security/oauth2/token", data=tok_body, method="POST")
    with opener(tok_req, timeout=timeout) as resp:
        token = json.loads(resp.read().decode("utf-8") or "{}").get("access_token", "")
    if not token:
        return None, [], "Amadeus não retornou token de acesso."
    params: dict[str, Any] = {
        "originLocationCode": origin.iata,
        "destinationLocationCode": dest.iata,
        "departureDate": query.departure_date,
        "adults": max(1, query.passengers),
        "currencyCode": "BRL",
        "max": 5,
    }
    if query.return_date:
        params["returnDate"] = query.return_date
    req = urllib.request.Request(
        f"{base}/v2/shopping/flight-offers?" + urllib.parse.urlencode(params),
        headers={"Authorization": f"Bearer {token}"},
    )
    with opener(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8") or "{}")
    carriers = (payload.get("dictionaries") or {}).get("carriers") or {}
    offers = payload.get("data") or []
    if not offers:
        return False, [], "Nenhum voo disponível encontrado no Amadeus para essa data."
    options: list[FlightOption] = []
    for off in offers[:5]:
        itin = (off.get("itineraries") or [{}])[0]
        segs = itin.get("segments") or []
        if not segs:
            continue
        codes = sorted({str(s.get("carrierCode") or "") for s in segs if s.get("carrierCode")})
        names = [str(carriers.get(c, c)).title() for c in codes]
        price_raw = (off.get("price") or {}).get("grandTotal")
        dep_at = str((segs[0].get("departure") or {}).get("at") or "")
        arr_at = str((segs[-1].get("arrival") or {}).get("at") or "")
        options.append(
            FlightOption(
                airline=" / ".join(names) or "Companhia aérea",
                price_brl=float(price_raw) if price_raw else None,
                currency=str((off.get("price") or {}).get("currency") or "BRL"),
                duration_minutes=_parse_iso_duration(str(itin.get("duration") or "")),
                stops=max(0, len(segs) - 1),
                departure_time=dep_at[11:16] if len(dep_at) >= 16 else "",
                arrival_time=arr_at[11:16] if len(arr_at) >= 16 else "",
                origin_iata=origin.iata,
                destination_iata=dest.iata,
                source="amadeus_gds",
            )
        )
    return True, options, ""
