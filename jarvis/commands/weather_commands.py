"""Comandos de voz para consulta de clima, temperatura e previsão do tempo."""

from __future__ import annotations

import re

from jarvis.commands.registry import Command, CommandContext, Outcome
from jarvis.services.weather_service import WeatherService
from jarvis.text_utils import normalize

_weather = WeatherService()


def _extract_city(utterance: str) -> str | None:
    norm = normalize(utterance)
    match = re.search(r"(?:em|de|no|na|para)\s+([a-z\s]+)$", norm)
    if match:
        city = match.group(1).strip()
        ignore = ("amanha", "hoje", "agora", "tarde", "noite")
        if city not in ignore:
            return city.title()
    return None


def _cidade_falada(utterance: str) -> str | None:
    """Como _extract_city, mas guarda os acentos de como ele falou ("São Paulo", não "Sao Paulo")."""
    cidade = _extract_city(utterance)
    if cidade is None:
        return None
    utterance = re.sub(r"(?:\s+(?:agora|hoje|amanh[ãa]|cedo|de manh[ãa]|[àa] tarde|[àa] noite))+[\s?.!]*$", "",
                       utterance.strip(), flags=re.I)
    cidade = _extract_city(utterance) or cidade
    original = re.search(r"(?:em|de|no|na|para)\s+([^\W\d_][\w\s]*?)[\s?.!]*$", utterance.strip(), re.I)
    if original and normalize(original.group(1)) == normalize(cidade):
        return " ".join(p if p.lower() in ("de", "do", "da", "dos", "das") else p[:1].upper() + p[1:]
                        for p in original.group(1).split())
    return cidade


def _weather_current(ctx: CommandContext, utterance: str) -> Outcome:
    city = _cidade_falada(utterance)
    report = _weather.get_current_weather(city)
    ctx.reply(report)
    return Outcome.CONTINUE


def _weather_forecast(ctx: CommandContext, utterance: str) -> Outcome:
    city = _cidade_falada(utterance)
    report = _weather.get_forecast(city)
    ctx.reply(report)
    return Outcome.CONTINUE


def weather_commands() -> list[Command]:
    """Retorna comandos de consulta meteorológica em tempo real."""
    return [
        Command(
            "previsao_tempo",
            (
                "previsao do tempo", "previsao para amanha", "vai chover", "tempo amanha",
                "como vai o tempo", "como vai estar o tempo", "como vai ficar o tempo",
                "previsao de chuva", "previsao meteorologica", "previsao",
            ),
            _weather_forecast,
        ),
        Command(
            "clima_atual",
            (
                "clima", "temperatura", "como esta o tempo", "como ta o tempo",
                "quantos graus", "sensacao termica", "esta calor", "esta frio",
            ),
            _weather_current,
        ),
    ]
