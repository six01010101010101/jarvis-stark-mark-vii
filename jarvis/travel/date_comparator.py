"""Comparador inteligente de melhor data para viajar (clima real 7 dias + tarifas ao vivo/heurística)."""

from __future__ import annotations

import json
import logging
import os
import urllib.parse
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from jarvis.travel.flight_provider import search_flights
from jarvis.travel.links_ranker import build_bus_links, build_google_flights_url, is_safe_https_url
from jarvis.travel.local_advisor import format_brl
from jarvis.travel.models import LocationPoint, TravelQuery

logger = logging.getLogger(__name__)

_WEEKDAY_PT = ("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")
_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
# Ter/Qua/Qui historicamente têm menor pressão tarifária; Sex/Dom são pico de demanda.
_WEEKDAY_COST_BONUS = {0: 4, 1: 12, 2: 14, 3: 10, 4: -8, 5: 2, 6: -6}


@dataclass(frozen=True)
class DateCandidate:
    """Uma data avaliada com clima real, preço ao vivo (se disponível), score e link exato."""

    iso_date: str
    label: str
    temp_min_c: float | None
    temp_max_c: float | None
    rain_prob_pct: int | None
    live_price_brl: float | None
    airline: str
    score: float
    reason: str
    booking_url: str


@dataclass(frozen=True)
class DateComparisonResult:
    """Ranking das melhores datas na janela avaliada."""

    origin_label: str
    destination_label: str
    mode: str
    candidates: tuple[DateCandidate, ...]
    best: DateCandidate | None
    has_live_prices: bool
    spoken_summary: str
    cards: tuple[dict[str, str], ...]


def _fetch_window_weather(
    dest: LocationPoint,
    start_d: date,
    days: int,
    opener: Callable[..., Any],
    timeout: float = 5.0,
) -> dict[str, tuple[float | None, float | None, int | None]]:
    """Busca previsão diária Open-Meteo em 1 única chamada para toda a janela."""
    end_d = start_d + timedelta(days=days - 1)
    params = urllib.parse.urlencode(
        {
            "latitude": f"{dest.lat:.4f}",
            "longitude": f"{dest.lon:.4f}",
            "daily": "temperature_2m_min,temperature_2m_max,precipitation_probability_max",
            "start_date": start_d.isoformat(),
            "end_date": end_d.isoformat(),
            "timezone": "auto",
        }
    )
    req = urllib.request.Request(f"{_FORECAST_URL}?{params}", headers={"User-Agent": "JarvisTravel/1.0"})
    try:
        with opener(req, timeout=timeout) as resp:
            daily = (json.loads(resp.read().decode("utf-8") or "{}")).get("daily") or {}
    except Exception as exc:
        logger.debug("Open-Meteo janela falhou: %s", exc)
        return {}
    dates = daily.get("time") or []
    mins = daily.get("temperature_2m_min") or []
    maxs = daily.get("temperature_2m_max") or []
    rains = daily.get("precipitation_probability_max") or []
    out: dict[str, tuple[float | None, float | None, int | None]] = {}
    for i, iso in enumerate(dates):
        t_min = float(mins[i]) if i < len(mins) and mins[i] is not None else None
        t_max = float(maxs[i]) if i < len(maxs) and maxs[i] is not None else None
        rain = int(round(float(rains[i]))) if i < len(rains) and rains[i] is not None else None
        out[str(iso)] = (t_min, t_max, rain)
    return out


def _day_link(origin: LocationPoint, dest: LocationPoint, iso_d: str, mode: str) -> str:
    q = TravelQuery(f"viagem {iso_d}", origin.name, dest.name, iso_d, mode=mode, date_explicit=True)
    if mode == "onibus" and origin.bus_reachable and dest.bus_reachable:
        links = build_bus_links(origin, dest, q)
        if links:
            return links[0].url
    return build_google_flights_url(origin, dest, q)


def _fetch_live_prices_for_window(
    origin: LocationPoint,
    dest: LocationPoint,
    day_isos: list[str],
    opener: Callable[..., Any],
) -> dict[str, tuple[float, str]]:
    """Se houver chave oficial (SerpApi/Amadeus), consulta preços reais das datas em paralelo."""
    has_api = bool(os.getenv("SERPAPI_API_KEY", "").strip() or (os.getenv("AMADEUS_CLIENT_ID", "").strip() and os.getenv("AMADEUS_CLIENT_SECRET", "").strip()))
    if not has_api:
        return {}

    def _one(iso_d: str) -> tuple[str, float | None, str]:
        q = TravelQuery(iso_d, origin.name, dest.name, iso_d, mode="aviao", date_explicit=True)
        res = search_flights(origin, dest, q, opener=opener, enable_fast_flights=False)
        ch = res.cheapest
        return (iso_d, ch.price_brl if ch else None, ch.airline if ch else "")

    prices: dict[str, tuple[float, str]] = {}
    with ThreadPoolExecutor(max_workers=min(4, len(day_isos))) as pool:
        for iso_d, price, airline in pool.map(_one, day_isos[:4]):
            if price is not None and price > 0:
                prices[iso_d] = (price, airline)
    return prices


def compare_best_dates(
    origin: LocationPoint,
    dest: LocationPoint,
    *,
    anchor_iso: str = "",
    mode: str = "aviao",
    days: int = 7,
    today: date | None = None,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> DateComparisonResult:
    """Compara uma janela de datas por clima real (Open-Meteo), perfil tarifário e preço ao vivo."""
    ref = today or date.today()
    try:
        anchor = date.fromisoformat(anchor_iso) if anchor_iso else (ref + timedelta(days=2))
    except ValueError:
        anchor = ref + timedelta(days=2)
    start_d = max(ref + timedelta(days=1), anchor - timedelta(days=1))
    window_days = max(3, min(7, days))
    day_objs = [start_d + timedelta(days=i) for i in range(window_days)]
    day_isos = [d.isoformat() for d in day_objs]

    weather_map = _fetch_window_weather(dest, start_d, window_days, opener) if (start_d - ref).days <= 12 else {}
    live_prices = _fetch_live_prices_for_window(origin, dest, day_isos, opener) if mode != "onibus" else {}
    min_price = min((p for p, _ in live_prices.values()), default=0.0)

    candidates: list[DateCandidate] = []
    for d in day_objs:
        iso = d.isoformat()
        t_min, t_max, rain = weather_map.get(iso, (None, None, None))
        price_info = live_prices.get(iso)
        price_val = price_info[0] if price_info else None
        airline = price_info[1] if price_info else ""
        score = 50.0 + _WEEKDAY_COST_BONUS.get(d.weekday(), 0)
        reasons: list[str] = []
        if d.weekday() in (1, 2, 3):
            reasons.append("meio de semana · tarifa tende a cair")
        elif d.weekday() in (4, 6):
            reasons.append("pico de procura")
        if rain is not None:
            score += max(-30.0, (50 - rain) * 0.45)
            reasons.append(f"chuva {rain}%")
        if price_val is not None and min_price > 0:
            score += max(-30.0, (min_price / price_val) * 35.0)
            reasons.insert(0, f"{format_brl(price_val)} ({airline})")
        label = f"{_WEEKDAY_PT[d.weekday()]} {d.strftime('%d/%m')}"
        candidates.append(
            DateCandidate(iso, label, t_min, t_max, rain, price_val, airline, round(score, 1), ", ".join(reasons) or "boa janela", _day_link(origin, dest, iso, mode))
        )

    ranked = sorted(candidates, key=lambda c: c.score, reverse=True)
    best, has_live, top3 = (ranked[0] if ranked else None), bool(live_prices), ranked[:3]
    if best is None:
        spoken = f"Não consegui montar o comparativo de datas para {dest.display_name} agora."
    else:
        criterio = "preço real e clima" if has_live else "menor risco de chuva e dias de meio de semana (tarifa tende a cair)"
        top_txt = "; ".join(f"{c.label} ({c.reason})" for c in top3)
        spoken = f"Comparando {window_days} datas para {dest.display_name} por {criterio}, a melhor opção é {best.label} ({best.reason}). Top 3: {top_txt}. Coloquei os links diretos de cada data nos cartões da Esfera."
    icone = "aviao" if mode != "onibus" else "onibus"
    cards = tuple(
        {"nome": f"#{i + 1} Melhor data · {dest.name}", "valor": format_brl(c.live_price_brl) if c.live_price_brl else c.label, "detalhe": f"{c.label} · {c.reason}"[:74], "icone": icone, "url": c.booking_url if is_safe_https_url(c.booking_url) else "", "cta": f"Ver {c.label}"}
        for i, c in enumerate(top3)
    )
    return DateComparisonResult(origin.display_name, dest.display_name, mode, tuple(ranked), best, has_live, spoken, cards)
