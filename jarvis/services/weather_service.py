"""Serviço de informações meteorológicas em tempo real para o J.A.R.V.I.S."""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)

DEFAULT_CITY = "São Paulo"
TIMEOUT_SECONDS = 3.5
CACHE_SEGUNDOS = 300.0   # v1.7.0: a mesma cidade em menos de 5 min responde na hora

_cache: dict[str, tuple[float, dict]] = {}
_cache_trava = threading.Lock()


def _estilo_jarvis() -> tuple[bool, str]:
    try:
        from jarvis.services import persona
        return persona.estilo_jarvis(), persona.tratamento()
    except Exception:
        return False, "Senhor"


def _graus(valor: object) -> str:
    texto = str(valor).strip()
    return "1 grau" if texto in ("1", "-1") else f"{texto} graus"


def _dados(cidade: str) -> dict:
    chave = cidade.strip().lower()
    with _cache_trava:
        guardado = _cache.get(chave)
        if guardado and time.monotonic() - guardado[0] < CACHE_SEGUNDOS:
            return guardado[1]
    url = f"https://wttr.in/{urllib.parse.quote(cidade)}?format=j1&lang=pt"
    req = urllib.request.Request(url, headers={"User-Agent": "JarvisAssistant/1.0"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
        dados = json.loads(resp.read().decode("utf-8"))
    with _cache_trava:
        _cache[chave] = (time.monotonic(), dados)
    return dados


class WeatherService:
    """Consulta dados de clima e previsão do tempo via API meteorológica em tempo real."""

    def __init__(self, default_city: str = DEFAULT_CITY) -> None:
        self._default_city = default_city

    def get_current_weather(self, city: str | None = None) -> str:
        """Obtém a temperatura atual, sensação térmica e condições do céu."""
        target_city = (city or self._default_city).strip()
        jarvis, t = _estilo_jarvis()

        try:
            data = _dados(target_city)

            current = data["current_condition"][0]
            temp_c = current.get("temp_C", "--")
            feels_c = current.get("FeelsLikeC", temp_c)
            desc_pt = current.get("lang_pt", [{}])[0].get("value")
            if not desc_pt:
                desc_pt = current.get("weatherDesc", [{}])[0].get("value", "tempo estável")
            humidity = current.get("humidity", "--")
            if jarvis:   # v1.7.0: curto, como fala o Jarvis
                return f"{t}, faz {_graus(temp_c)} em {target_city} agora, {desc_pt.lower().strip()}."

            return (
                f"A temperatura atual em {target_city} é de {temp_c}°C, "
                f"com sensação térmica de {feels_c}°C, {desc_pt.lower()} "
                f"e umidade relativa do ar em {humidity}%, senhor."
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Falha ao obter clima para %s: %s", target_city, exc)
            return f"Não foi possível consultar as estações meteorológicas para {target_city} no momento, senhor."

    def get_forecast(self, city: str | None = None) -> str:
        """Obtém a previsão do tempo para o dia seguinte."""
        target_city = (city or self._default_city).strip()
        jarvis, t = _estilo_jarvis()

        try:
            data = _dados(target_city)

            # Dia seguinte é o índice 1 na lista de previsão
            tomorrow = data.get("weather", [])[1] if len(data.get("weather", [])) > 1 else None
            if not tomorrow:
                return f"Não encontrei dados de previsão futura para {target_city}, senhor."

            max_temp = tomorrow.get("maxtempC", "--")
            min_temp = tomorrow.get("mintempC", "--")
            hourly = tomorrow.get("hourly", [{}])[4]
            desc_pt = hourly.get("lang_pt", [{}])[0].get("value")
            if not desc_pt:
                desc_pt = hourly.get("weatherDesc", [{}])[0].get("value", "tempo estável")
            if jarvis:
                return (f"{t}, amanhã em {target_city} a máxima é {max_temp} e a mínima {_graus(min_temp)}, "
                        f"{desc_pt.lower().strip()}.")

            return (
                f"A previsão para amanhã em {target_city} indica {desc_pt.lower()}, "
                f"com máxima prevista de {max_temp}°C e mínima de {min_temp}°C, senhor."
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Falha ao obter previsão para %s: %s", target_city, exc)
            return f"Não foi possível acessar a previsão estendida para {target_city}, senhor."
