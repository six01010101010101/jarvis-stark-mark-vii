"""Comandos avançados de viagem: roteiro dia a dia (Ollama local), melhor data e checklist."""

from __future__ import annotations

import re
from datetime import date
from typing import Callable

from jarvis.commands.registry import Command, CommandContext, Outcome
from jarvis.services import esfera_bus
from jarvis.text_utils import normalize
from jarvis.travel.aviation_checklist import build_travel_checklist
from jarvis.travel.date_comparator import compare_best_dates
from jarvis.travel.itinerary_builder import build_day_by_day_itinerary
from jarvis.travel.links_ranker import is_safe_https_url
from jarvis.travel.location_resolver import default_origin, resolve_location
from jarvis.travel.query_parser import parse_travel_query
from jarvis.travel.repository import TravelRepository
from jarvis.travel.weather_provider import fetch_travel_weather

DateClock = Callable[[], date]


def _repo(ctx: CommandContext) -> TravelRepository | None:
    repo = TravelRepository.from_memory(ctx.memory)
    if repo is not None:
        return repo
    try:
        from jarvis.database.connection import DatabaseConnection

        return TravelRepository(DatabaseConnection().get_connection())
    except Exception:
        return None


def _extract_dest_fallback(utterance: str) -> str:
    norm = normalize(utterance)
    skip = {"viagem", "bagagem", "visto", "passaporte", "dias", "aviao", "onibus", "roteiro", "mao", "porao", "documentos"}
    pattern = re.compile(
        r"\b(?:em|no|na|nos|nas|para|pra|pro|de)\s+(?:o\s+|a\s+|os\s+|as\s+)?([a-z][a-z\s]{1,32}?)"
        r"(?=\s+(?:dia|em|no|na|de\s+\d|por\s+\d|\d+\s+dias|amanha|semana|mes|aviao|onibus|e\s)|$)"
    )
    for m in pattern.finditer(norm):
        cand = m.group(1).strip()
        if cand and cand not in skip:
            return cand
    return ""


def _resolve_context(ctx: CommandContext, utterance: str, clock: DateClock):
    repo = _repo(ctx)
    def_orig = repo.get_default_origin() if repo else "São Paulo"
    query = parse_travel_query(utterance, default_origin=def_orig, today=clock())
    dest_txt = query.destination_text or _extract_dest_fallback(utterance)
    origin = resolve_location(query.origin_text) or default_origin()
    dest = resolve_location(dest_txt) if dest_txt else None
    return query, origin, dest


def travel_extra_commands(
    *,
    clock: DateClock = date.today,
    use_local_ollama: bool = True,
) -> list[Command]:
    """Comandos de voz para roteiro dia a dia, comparador de melhor data e checklist."""

    def itinerary_cmd(ctx: CommandContext, utterance: str) -> Outcome:
        query, origin, dest = _resolve_context(ctx, utterance, clock)
        if dest is None:
            ctx.reply("Para qual cidade ou país você quer montar o roteiro? Ex.: 'monta um roteiro de 3 dias em Lisboa'.")
            return Outcome.CONTINUE
        esfera_bus.publicar("ferramenta", rotulo=f"Montando roteiro local para {dest.name}...")
        it = build_day_by_day_itinerary(origin, dest, query, today=clock(), use_local_ollama=use_local_ollama)
        if it.cards:
            esfera_bus.publicar("cartoes", origem="viagem", itens=list(it.cards))
        if is_safe_https_url(it.booking_url):
            esfera_bus.publicar("ferramenta", rotulo=f"Passagens ({dest.name}): {it.booking_url}")
        ctx.reply(it.spoken_summary)
        return Outcome.CONTINUE

    def best_date_cmd(ctx: CommandContext, utterance: str) -> Outcome:
        query, origin, dest = _resolve_context(ctx, utterance, clock)
        if dest is None:
            ctx.reply("Para qual destino você quer comparar as melhores datas?")
            return Outcome.CONTINUE
        esfera_bus.publicar("ferramenta", rotulo=f"Comparando melhores datas para {dest.name}...")
        comp = compare_best_dates(
            origin,
            dest,
            anchor_iso=query.departure_date if query.date_explicit else "",
            mode=query.mode,
            today=clock(),
        )
        if comp.cards:
            esfera_bus.publicar("cartoes", origem="viagem", itens=list(comp.cards))
        if comp.best and is_safe_https_url(comp.best.booking_url):
            esfera_bus.publicar("ferramenta", rotulo=f"Melhor data ({comp.best.label}): {comp.best.booking_url}")
        ctx.reply(comp.spoken_summary)
        return Outcome.CONTINUE

    def checklist_cmd(ctx: CommandContext, utterance: str) -> Outcome:
        query, _origin, dest = _resolve_context(ctx, utterance, clock)
        if dest is None:
            ctx.reply("Para qual destino você quer o checklist de documentos, visto e bagagem?")
            return Outcome.CONTINUE
        weather = fetch_travel_weather(dest, query.departure_date, today=clock())
        chk = build_travel_checklist(dest, mode=query.mode, weather=weather)
        esfera_bus.publicar("cartoes", origem="viagem", itens=list(chk.cards))
        ctx.reply(chk.spoken_summary)
        return Outcome.CONTINUE

    return [
        Command(
            "roteiro_viagem",
            (
                "montar roteiro",
                "monta um roteiro",
                "criar roteiro",
                "cria um roteiro",
                "roteiro de viagem",
                "roteiro para",
                "roteiro em",
                "roteiro de",
            ),
            itinerary_cmd,
        ),
        Command(
            "melhor_data_viagem",
            (
                "melhor data para",
                "melhor dia para",
                "dia mais barato para",
                "data mais barata para",
                "comparar datas para",
                "melhores datas para",
                "quando e melhor ir para",
            ),
            best_date_cmd,
        ),
        Command(
            "checklist_viagem",
            (
                "checklist de viagem",
                "checklist para",
                "o que levar para",
                "precisa de visto",
                "documentos para viajar",
                "regra de bagagem",
                "regras de bagagem",
                "bagagem de mao",
                "passaporte para",
            ),
            checklist_cmd,
        ),
    ]
