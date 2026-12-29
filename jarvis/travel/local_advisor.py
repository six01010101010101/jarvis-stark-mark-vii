"""Inteligência local de viagens via Ollama (síntese custo-benefício estritamente ancorada em fatos)."""

from __future__ import annotations

import logging
import os
import re
import urllib.request
from collections.abc import Callable
from typing import Any

from jarvis.services.ollama_optimizer import (
    DEFAULT_NUM_CTX,
    ollama_stream_chat,
    strip_thinking,
)
from jarvis.services.ollama_routing import FAST_MODEL, REASONING_MODEL, list_installed_models
from jarvis.travel.location_resolver import format_duration
from jarvis.travel.models import BusSearchResult, FlightSearchResult, LocationPoint, TravelQuery, TravelWeather, TrustedLink

logger = logging.getLogger(__name__)

_DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
_URL_RE = re.compile(r"https?://\S+")


def format_brl(value: float | None) -> str:
    if value is None:
        return ""
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def build_facts_block(
    query: TravelQuery,
    origin: LocationPoint,
    dest: LocationPoint,
    flights: FlightSearchResult | None,
    bus: BusSearchResult | None,
    weather: TravelWeather | None,
    best_link: TrustedLink | None,
) -> str:
    """Serializa apenas os fatos reais coletados para ancorar o modelo local (zero invenção)."""
    dep_br = f"{query.departure_date[8:10]}/{query.departure_date[5:7]}/{query.departure_date[:4]}"
    lines = [
        f"Rota: {origin.display_name} ({origin.iata}) -> {dest.display_name} ({dest.iata})",
        f"Data ida: {dep_br}" + (f" | Volta: {query.return_date[8:10]}/{query.return_date[5:7]}" if query.return_date else " (somente ida)"),
        f"Modo pedido: {query.mode}",
    ]
    if flights is not None:
        if flights.available is True and flights.cheapest is not None:
            ch = flights.cheapest
            stops = "voo direto" if ch.stops == 0 else f"{ch.stops} escala(s)"
            price_s = format_brl(ch.price_brl) if ch.price_brl else "tarifa no link"
            lines.append(
                f"Avião (AO VIVO - {flights.source}): disponível na data! Melhor oferta: {price_s} pela {ch.airline}, "
                f"duração {format_duration(ch.duration_minutes)}, {stops}, saída {ch.departure_time} / chegada {ch.arrival_time}."
            )
        elif flights.available is False:
            lines.append(f"Avião: sem voos disponíveis encontrados para {dep_br}. {flights.note}")
        else:
            lines.append(
                f"Avião: tempo estimado de voo direto {format_duration(flights.estimated_duration_min)} "
                f"({flights.distance_km:.0f} km); cias típicas: {', '.join(flights.typical_airlines[:4])}. "
                f"Tarifa exata ao vivo não confirmada automaticamente ({flights.note})."
            )
    if bus is not None:
        if bus.available_by_road:
            lines.append(
                f"Ônibus: rota rodoviária de {bus.distance_km:.0f} km, duração aproximada {format_duration(bus.estimated_duration_min)}; "
                f"viações principais: {', '.join(bus.operators[:4])}. Tarifa exata de ônibus disponível no link filtrado na data."
            )
        else:
            lines.append(f"Ônibus: indisponível por via terrestre ({bus.note}).")
    if weather is not None and weather.summary:
        lines.append(f"Clima: {weather.summary}")
    if best_link is not None:
        lines.append(f"Melhor site confiável custo-benefício: {best_link.site} ({best_link.reason}).")
    return "\n".join(lines)


def build_deterministic_summary(
    query: TravelQuery,
    origin: LocationPoint,
    dest: LocationPoint,
    flights: FlightSearchResult | None,
    bus: BusSearchResult | None,
    weather: TravelWeather | None,
    best_link: TrustedLink | None,
) -> str:
    """Resumo direto, natural e 100% factual (usado quando Ollama não responde ou em modo instantâneo)."""
    dep_br = f"{query.departure_date[8:10]}/{query.departure_date[5:7]}"
    parts: list[str] = [f"Plano de viagem de {origin.name} para {dest.display_name} em {dep_br}."]

    if flights is not None and query.mode in ("aviao", "ambos"):
        if flights.available is True and flights.cheapest is not None:
            ch = flights.cheapest
            stops = "direto" if ch.stops == 0 else f"com {ch.stops} escala(s)"
            price_s = f"a partir de {format_brl(ch.price_brl)}" if ch.price_brl else "com horário disponível"
            parts.append(
                f"De avião há disponibilidade: {price_s} pela {ch.airline}, levando {format_duration(ch.duration_minutes)} ({stops})."
            )
        elif flights.available is False:
            parts.append(f"De avião não encontrei disponibilidade confirmada em {dep_br}.")
        else:
            cias = ", ".join(flights.typical_airlines[:3])
            parts.append(
                f"De avião o voo direto leva cerca de {format_duration(flights.estimated_duration_min)} "
                f"(cias principais: {cias}); para o valor exato na data, o Google Flights pediu verificação humana, mas o link exato já está pronto na tela."
            )

    if bus is not None and query.mode in ("onibus", "ambos"):
        if bus.available_by_road:
            ops = ", ".join(bus.operators[:3])
            parts.append(
                f"De ônibus são cerca de {bus.distance_km:.0f} km e {format_duration(bus.estimated_duration_min)} de estrada (viações: {ops})."
            )
        elif query.mode == "onibus":
            parts.append(bus.note)

    if weather is not None and weather.source != "unavailable":
        parts.append(weather.summary)

    if best_link is not None:
        parts.append(
            f"O melhor site confiável custo-benefício agora é o {best_link.site}; coloquei o link clicável no cartão da Esfera e no chat (se quiser, diga 'abre o link da viagem')."
        )
    return " ".join(parts)


def synthesize_with_local_ollama(
    query: TravelQuery,
    facts_block: str,
    fallback_summary: str,
    *,
    ollama_url: str = "",
    prefer_reasoning: bool = False,
    opener: Callable[..., Any] = urllib.request.urlopen,
    timeout: float = 12.0,
) -> tuple[str, str]:
    """Usa o Ollama local (RTX 4060) para gerar recomendação inteligente custo-benefício ancorada nos fatos.

    Retorna (texto_falavel, modelo_usado).
    """
    base = (ollama_url or os.getenv("OLLAMA_URL") or _DEFAULT_OLLAMA_URL).strip()
    installed = list_installed_models(base, opener=opener, timeout=1.2)
    if not installed:
        return fallback_summary, "deterministico"

    model = FAST_MODEL if FAST_MODEL in installed else installed[0]
    system_prompt = (
        "Você é o J.A.R.V.I.S., consultor local especialista em viagens e aviação falando com o Chefe em PT-BR. "
        "Os fatos exatos (preços, tempos, clima e link) já serão informados antes da sua fala. "
        "Escreva APENAS uma recomendação prática e inteligente de 1 a 2 frases curtas (máximo 35 palavras): "
        "compare custo-benefício (tempo de avião vs ônibus se aplicável), dê uma dica prática para o clima da data "
        "(roupa/chuva/frio) ou dica de compra (conferir dias vizinhos/bagagem). "
        "PROIBIDO inventar preços, horários, companhias ou links e PROIBIDO repetir todos os números já ditos."
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"Pedido: {query.raw_text}\n\n[FATOS VERIFICADOS]\n{facts_block}"},
    ]
    is_reasoning = model == REASONING_MODEL
    try:
        msg = ollama_stream_chat(
            base,
            model,
            messages,
            timeout=max(timeout, 25.0) if is_reasoning else timeout,
            num_ctx=DEFAULT_NUM_CTX,
            num_predict=650 if is_reasoning else 120,
            temperature=0.25,
            opener=opener,
        )
        advice = _URL_RE.sub("", strip_thinking(str(msg.get("content") or ""))).strip()
        advice = re.sub(r"^(?:dica(?:\s+do\s+jarvis)?|recomenda[çc][ãa]o)\s*[:\-–]\s*", "", advice, flags=re.I).strip()
        if len(advice) >= 20:
            return f"{fallback_summary} Dica do Jarvis: {advice}", model
    except Exception as exc:
        logger.debug("Síntese local Ollama falhou (usando determinístico): %s", exc)
    return fallback_summary, "deterministico"
