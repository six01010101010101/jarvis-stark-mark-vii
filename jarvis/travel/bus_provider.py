"""Provedor rodoviário (ônibus): distância/tempo real via OSRM, viações e links pré-preenchidos."""

from __future__ import annotations

import json
import logging
import urllib.request
from collections.abc import Callable
from typing import Any

from jarvis.travel.links_ranker import build_bus_links
from jarvis.travel.location_resolver import haversine_km, typical_bus_operators
from jarvis.travel.models import BusSearchResult, LocationPoint, TravelQuery

logger = logging.getLogger(__name__)

_OSRM_BASE = "https://router.project-osrm.org/route/v1/driving"
_BUS_TIME_FACTOR = 1.18  # ônibus roda mais devagar que carro + paradas rodoviárias
_BUS_BOARDING_OVERHEAD_MIN = 25


def _query_osrm(
    origin: LocationPoint,
    dest: LocationPoint,
    *,
    opener: Callable[..., Any],
    timeout: float,
) -> tuple[float, int] | None:
    """Consulta distância rodoviária (km) e duração realista de ônibus (min) no OSRM."""
    url = f"{_OSRM_BASE}/{origin.lon:.5f},{origin.lat:.5f};{dest.lon:.5f},{dest.lat:.5f}?overview=false"
    req = urllib.request.Request(url, headers={"User-Agent": "JarvisTravel/1.0"})
    try:
        with opener(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8") or "{}")
    except Exception as exc:
        logger.debug("OSRM falhou (%s -> %s): %s", origin.name, dest.name, exc)
        return None
    routes = data.get("routes") or []
    if data.get("code") != "Ok" or not routes:
        return None
    dist_km = round(float(routes[0].get("distance", 0.0)) / 1000.0, 1)
    drive_min = float(routes[0].get("duration", 0.0)) / 60.0
    bus_min = max(35, int(round(drive_min * _BUS_TIME_FACTOR + _BUS_BOARDING_OVERHEAD_MIN)))
    return dist_km, bus_min


def search_bus(
    origin: LocationPoint,
    dest: LocationPoint,
    query: TravelQuery,
    *,
    opener: Callable[..., Any] = urllib.request.urlopen,
    timeout: float = 5.0,
) -> BusSearchResult:
    """Calcula rota de ônibus, tempo realista, viações operantes e links oficiais na data."""
    if not (origin.bus_reachable and dest.bus_reachable):
        return BusSearchResult(
            available_by_road=False,
            note=f"Não há rota rodoviária direta entre {origin.name} e {dest.name}; o trajeto exige avião.",
        )

    operators = typical_bus_operators(origin, dest)
    links = tuple(build_bus_links(origin, dest, query))
    routed = _query_osrm(origin, dest, opener=opener, timeout=timeout)

    if routed is not None:
        dist_km, bus_min = routed
        route_note = (
            "Distância e tempo calculados pela malha rodoviária real (OSRM). "
            "Portais de ônibus do Brasil não liberam API gratuita de assentos; confira tarifa exata e poltronas no link já filtrado na data."
        )
    else:
        air_km = haversine_km(origin.lat, origin.lon, dest.lat, dest.lon)
        dist_km = round(air_km * 1.26, 1)
        bus_min = max(40, int(round((dist_km / 70.0) * 60 + _BUS_BOARDING_OVERHEAD_MIN)))
        route_note = (
            "Tempo rodoviário estimado pela distância do trecho. "
            "Confira valor exato e poltronas livres na data pelo link pré-preenchido."
        )

    return BusSearchResult(
        available_by_road=True,
        distance_km=dist_km,
        estimated_duration_min=bus_min,
        operators=operators,
        note=route_note,
        booking_links=links,
    )
