"""Resolução de cidades/estados/países (catálogo offline + Open-Meteo Geocoding) e cálculos geodésicos."""

from __future__ import annotations

import json
import logging
import math
import re
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from jarvis.text_utils import normalize
from jarvis.travel.catalog_data import (
    AIRLINES_BY_REGION,
    BUS_OPERATORS_BY_REGION,
    CATALOG_ENTRIES,
    DEFAULT_ORIGIN,
)
from jarvis.travel.models import LocationPoint

logger = logging.getLogger(__name__)

_LOOKUP: dict[str, LocationPoint] = {}
for _keys, _loc in CATALOG_ENTRIES:
    for _k in _keys:
        _LOOKUP[normalize(_k)] = _loc

_ALL_POINTS: tuple[LocationPoint, ...] = tuple(loc for _, loc in CATALOG_ENTRIES)
_MERCOSUL_BUS_COUNTRIES = frozenset({"BR", "AR", "UY", "PY", "CL", "BO"})
_GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calcula a distância em linha reta (grande círculo) em quilômetros."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(min(1.0, math.sqrt(a))), 1)


def estimate_flight_minutes(distance_km: float) -> int:
    """Estima duração realista de voo direto (subida/táxi + cruzeiro ~810 km/h)."""
    if distance_km <= 0:
        return 45
    cruise_kmh = 780.0 if distance_km < 900 else 840.0
    return max(40, int(round((distance_km / cruise_kmh) * 60 + 35)))


def format_duration(minutes: int | None) -> str:
    """Formata minutos em texto natural PT-BR (ex.: '1h 10min' ou '6h 30min')."""
    if minutes is None or minutes <= 0:
        return "não informada"
    h, m = divmod(int(minutes), 60)
    if h and m:
        return f"{h}h {m:02d}min"
    if h:
        return f"{h}h"
    return f"{m}min"


def nearest_known_airport(lat: float, lon: float, country_code: str = "") -> LocationPoint:
    """Encontra o aeroporto mais próximo no catálogo (priorizando o mesmo país)."""
    pool = [p for p in _ALL_POINTS if p.country_code == country_code] if country_code else []
    candidates = pool or list(_ALL_POINTS)
    return min(candidates, key=lambda p: haversine_km(lat, lon, p.lat, p.lon))


def _slugify(text: str, suffix: str = "") -> str:
    base = re.sub(r"[^a-z0-9]+", "-", normalize(text)).strip("-")
    if suffix:
        return f"{base}-{normalize(suffix)}"
    return base


def _geocode_online(
    query: str,
    *,
    opener: Callable[..., Any] = urllib.request.urlopen,
    timeout: float = 5.0,
) -> LocationPoint | None:
    """Resolve qualquer cidade/estado/país do mundo via Open-Meteo Geocoding (grátis, sem chave)."""
    params = urllib.parse.urlencode({"name": query, "count": 3, "language": "pt", "format": "json"})
    req = urllib.request.Request(f"{_GEOCODE_URL}?{params}", headers={"User-Agent": "JarvisTravel/1.0"})
    try:
        with opener(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8") or "{}")
    except Exception as exc:
        logger.debug("Geocoding falhou para '%s': %s", query, exc)
        return None
    results = data.get("results") or []
    if not results:
        return None
    pick = next((r for r in results if r.get("country_code") == "BR"), results[0])
    lat = float(pick.get("latitude", 0.0))
    lon = float(pick.get("longitude", 0.0))
    cc = str(pick.get("country_code") or "").upper()
    name = str(pick.get("name") or query.title())
    country = str(pick.get("country") or "")
    admin1 = str(pick.get("admin1") or "")
    hub = nearest_known_airport(lat, lon, cc)
    bus_ok = cc in _MERCOSUL_BUS_COUNTRIES and hub.bus_reachable
    state_abbr = hub.state if cc == "BR" else ""
    return LocationPoint(
        name=name,
        state=state_abbr or (admin1[:2].upper() if cc == "BR" else ""),
        country=country,
        country_code=cc,
        iata=hub.iata,
        lat=lat,
        lon=lon,
        bus_reachable=bus_ok,
        bus_slug=_slugify(name, state_abbr) if bus_ok else "",
        region=hub.region,
    )


def resolve_location(
    name: str,
    *,
    allow_online: bool = True,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> LocationPoint | None:
    """Resolve nome de cidade, estado, código IATA ou país para LocationPoint."""
    raw = (name or "").strip(" .,?!;:")
    if not raw:
        return None
    norm = normalize(raw)
    norm = re.sub(r"^(?:o|a|os|as|no|na|nos|nas|do|da|de|em)\s+", "", norm).strip()
    if norm in _LOOKUP:
        return _LOOKUP[norm]
    # Correspondência parcial segura para nomes compostos (ex.: "cidade de salvador")
    for key, loc in _LOOKUP.items():
        if len(key) >= 4 and re.search(rf"\b{re.escape(key)}\b", norm):
            return loc
    if allow_online:
        return _geocode_online(raw, opener=opener)
    return None


def typical_airlines(origin: LocationPoint, dest: LocationPoint) -> tuple[str, ...]:
    """Retorna companhias aéreas típicas da rota com base na região de destino."""
    if origin.country_code == "BR" and dest.country_code == "BR":
        return AIRLINES_BY_REGION["BR"]
    return AIRLINES_BY_REGION.get(dest.region, ("LATAM", "GOL", "Azul", "TAP Air Portugal"))


def typical_bus_operators(origin: LocationPoint, dest: LocationPoint) -> tuple[str, ...]:
    """Retorna viações rodoviárias principais do corredor entre origem e destino."""
    if not (origin.bus_reachable and dest.bus_reachable):
        return ()
    if dest.country_code != "BR":
        return BUS_OPERATORS_BY_REGION["SA"]
    return BUS_OPERATORS_BY_REGION.get(dest.region, BUS_OPERATORS_BY_REGION["SE"])


def default_origin() -> LocationPoint:
    """Retorna o ponto de origem padrão (São Paulo - GRU)."""
    return DEFAULT_ORIGIN
