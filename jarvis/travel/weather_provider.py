"""Provedor de clima por data exata no destino via Open-Meteo (100% grátis, sem chave)."""

from __future__ import annotations

import json
import logging
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from jarvis.travel.models import LocationPoint, TravelWeather

logger = logging.getLogger(__name__)

_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"

_WMO_PT: dict[int, str] = {
    0: "céu limpo",
    1: "predominantemente limpo",
    2: "parcialmente nublado",
    3: "nublado",
    45: "neblina",
    48: "neblina intensa",
    51: "garoa leve",
    53: "garoa moderada",
    55: "garoa forte",
    61: "chuva fraca",
    63: "chuva moderada",
    65: "chuva forte",
    71: "neve fraca",
    73: "neve moderada",
    75: "neve forte",
    80: "pancadas leves de chuva",
    81: "pancadas moderadas de chuva",
    82: "pancadas fortes de chuva",
    95: "trovoadas",
    96: "tempestade com granizo",
    99: "tempestade severa",
}


def _wmo_label(code: Any) -> str:
    try:
        return _WMO_PT.get(int(code), "tempo variável")
    except (TypeError, ValueError):
        return "tempo variável"


def _fetch_json(url: str, opener: Callable[..., Any], timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "JarvisTravel/1.0"})
    with opener(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8") or "{}")


def _forecast_exact(
    dest: LocationPoint,
    target_iso: str,
    opener: Callable[..., Any],
    timeout: float,
) -> TravelWeather | None:
    params = urllib.parse.urlencode(
        {
            "latitude": f"{dest.lat:.4f}",
            "longitude": f"{dest.lon:.4f}",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "start_date": target_iso,
            "end_date": target_iso,
            "timezone": "auto",
        }
    )
    data = _fetch_json(f"{_FORECAST_URL}?{params}", opener, timeout)
    daily = data.get("daily") or {}
    t_max_list = daily.get("temperature_2m_max") or []
    t_min_list = daily.get("temperature_2m_min") or []
    if not t_max_list or not t_min_list or t_max_list[0] is None:
        return None
    t_min = round(float(t_min_list[0]), 1)
    t_max = round(float(t_max_list[0]), 1)
    rain_raw = (daily.get("precipitation_probability_max") or [None])[0]
    rain = int(round(float(rain_raw))) if rain_raw is not None else None
    cond = _wmo_label((daily.get("weather_code") or [None])[0])
    rain_txt = f", chance de chuva de {rain}%" if rain is not None else ""
    summary = f"Previsão para {dest.name} em {target_iso[8:10]}/{target_iso[5:7]}: {cond}, mínima de {t_min:.0f}°C e máxima de {t_max:.0f}°C{rain_txt}."
    return TravelWeather(dest.name, target_iso, t_min, t_max, rain, cond, summary, "forecast")


def _historical_season(
    dest: LocationPoint,
    target_d: date,
    opener: Callable[..., Any],
    timeout: float,
) -> TravelWeather | None:
    ref_year = target_d.year - 1
    try:
        anchor = target_d.replace(year=ref_year)
    except ValueError:
        anchor = date(ref_year, target_d.month, 28)
    start = (anchor - timedelta(days=3)).isoformat()
    end = (anchor + timedelta(days=3)).isoformat()
    params = urllib.parse.urlencode(
        {
            "latitude": f"{dest.lat:.4f}",
            "longitude": f"{dest.lon:.4f}",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum",
            "start_date": start,
            "end_date": end,
            "timezone": "auto",
        }
    )
    data = _fetch_json(f"{_ARCHIVE_URL}?{params}", opener, timeout)
    daily = data.get("daily") or {}
    maxs = [float(x) for x in (daily.get("temperature_2m_max") or []) if x is not None]
    mins = [float(x) for x in (daily.get("temperature_2m_min") or []) if x is not None]
    precs = [float(x) for x in (daily.get("precipitation_sum") or []) if x is not None]
    if not maxs or not mins:
        return None
    t_min = round(sum(mins) / len(mins), 1)
    t_max = round(sum(maxs) / len(maxs), 1)
    rain_pct = int(round(100 * sum(1 for p in precs if p >= 1.0) / len(precs))) if precs else None
    cond = "período chuvoso típico" if (rain_pct or 0) >= 50 else "clima típico ameno/seco"
    summary = (
        f"Como {target_d.strftime('%d/%m')} passa de 16 dias, pela média climática histórica de {dest.name} "
        f"nessa época faz entre {t_min:.0f}°C e {t_max:.0f}°C ({cond}; previsão exata abre 16 dias antes)."
    )
    return TravelWeather(dest.name, target_d.isoformat(), t_min, t_max, rain_pct, cond, summary, "historical_average")


def fetch_travel_weather(
    dest: LocationPoint,
    target_iso: str,
    *,
    today: date | None = None,
    opener: Callable[..., Any] = urllib.request.urlopen,
    timeout: float = 5.0,
) -> TravelWeather:
    """Busca previsão exata (até 15 dias) ou média histórica sazonal (>15 dias) no Open-Meteo."""
    ref = today or date.today()
    try:
        target_d = date.fromisoformat(target_iso)
    except ValueError:
        return TravelWeather(dest.name, target_iso, summary="Data inválida para consulta de clima.", source="unavailable")

    delta = (target_d - ref).days
    try:
        if 0 <= delta <= 15:
            res = _forecast_exact(dest, target_iso, opener, timeout)
            if res is not None:
                return res
        elif delta > 15:
            res = _historical_season(dest, target_d, opener, timeout)
            if res is not None:
                return res
    except Exception as exc:
        logger.debug("Open-Meteo falhou para %s em %s: %s", dest.name, target_iso, exc)

    return TravelWeather(
        dest.name,
        target_iso,
        summary=f"Não consegui obter a previsão climática de {dest.name} para {target_d.strftime('%d/%m')} agora.",
        source="unavailable",
    )
