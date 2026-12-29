"""Comandos de voz/texto do subprojeto de Viagens e Aviação do J.A.R.V.I.S."""

from __future__ import annotations

import re
import webbrowser
from datetime import date
from typing import Callable

from jarvis.commands.registry import Command, CommandContext, Outcome
from jarvis.services import esfera_bus
from jarvis.text_utils import normalize
from jarvis.travel.links_ranker import is_safe_https_url
from jarvis.travel.location_resolver import resolve_location
from jarvis.travel.planner_service import TravelPlannerService
from jarvis.travel.repository import TravelRepository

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


def travel_commands(
    *,
    clock: DateClock = date.today,
    use_local_ollama: bool = True,
    open_browser: Callable[[str], bool] = webbrowser.open,
) -> list[Command]:
    """Retorna os comandos de voz de planejamento de viagem, link e origem padrão."""

    def plan_trip_cmd(ctx: CommandContext, utterance: str) -> Outcome:
        repo = _repo(ctx)
        svc = TravelPlannerService(repository=repo, clock=clock, use_local_ollama=use_local_ollama)
        esfera_bus.publicar("ferramenta", rotulo="Consultando voos, ônibus e clima...")
        plan = svc.plan_trip(utterance)
        if plan is None:
            ctx.reply(
                "Qual é o destino da viagem? Você pode falar cidade, estado ou país, a data e se quer avião ou ônibus."
            )
            return Outcome.CONTINUE

        if plan.cards:
            esfera_bus.publicar("cartoes", origem="viagem", itens=plan.cards)
        if plan.best_link and is_safe_https_url(plan.best_link.url):
            esfera_bus.publicar("ferramenta", rotulo=f"Melhor site ({plan.best_link.site}): {plan.best_link.url}")
            extras = [lk for lk in plan.links if lk.url != plan.best_link.url and is_safe_https_url(lk.url)][:2]
            for lk in extras:
                esfera_bus.publicar("ferramenta", rotulo=f"Alternativa ({lk.site}): {lk.url}")

        ctx.reply(plan.spoken_summary)
        return Outcome.CONTINUE

    def open_travel_link_cmd(ctx: CommandContext, _utterance: str) -> Outcome:
        repo = _repo(ctx)
        latest = repo.latest_plan() if repo else None
        if latest is None or not is_safe_https_url(latest.best_url):
            ctx.reply("Ainda não tenho um link de viagem salvo. Pergunte primeiro sobre algum destino.")
            return Outcome.CONTINUE
        open_browser(latest.best_url)
        ctx.reply(
            f"Abri no navegador o {latest.best_site} com a viagem para {latest.destination_name} em "
            f"{latest.departure_date[8:10]}/{latest.departure_date[5:7]}."
        )
        return Outcome.CONTINUE

    def set_origin_cmd(ctx: CommandContext, utterance: str) -> Outcome:
        repo = _repo(ctx)
        if repo is None:
            ctx.reply("Não consegui acessar suas preferências agora.")
            return Outcome.CONTINUE
        m = re.search(r"\b(?:para|pra|como|em|eh|e)\s+([a-z][a-z\s]{1,35})$", normalize(utterance))
        city_raw = m.group(1).strip() if m else ""
        loc = resolve_location(city_raw) if city_raw else None
        if loc is None:
            current = repo.get_default_origin()
            ctx.reply(f"Sua origem padrão de viagem atual é {current}. Para trocar, diga por exemplo 'definir origem de viagem para Campinas'.")
            return Outcome.CONTINUE
        repo.set_default_origin(loc.name)
        ctx.reply(f"Origem padrão de viagem atualizada para {loc.display_name} ({loc.iata}).")
        return Outcome.CONTINUE

    def list_saved_trips_cmd(ctx: CommandContext, _utterance: str) -> Outcome:
        repo = _repo(ctx)
        plans = repo.recent_plans(limit=3) if repo else []
        if not plans:
            ctx.reply("Você ainda não tem planos de viagem salvos.")
            return Outcome.CONTINUE
        parts = []
        cards = []
        for p in plans:
            dep_br = f"{p.departure_date[8:10]}/{p.departure_date[5:7]}"
            price_s = f" por R$ {p.best_price_brl:,.0f}".replace(",", ".") if p.best_price_brl else ""
            parts.append(f"{p.origin_name} para {p.destination_name} em {dep_br}{price_s}")
            if is_safe_https_url(p.best_url):
                cards.append({
                    "nome": f"{p.destination_name} ({dep_br})",
                    "valor": p.best_site or "Ver oferta",
                    "detalhe": p.carrier or p.mode,
                    "icone": "viagem",
                    "url": p.best_url,
                    "cta": "Abrir site",
                })
        if cards:
            esfera_bus.publicar("cartoes", origem="viagem", itens=cards[:4])
        ctx.reply("Seus últimos planos de viagem: " + "; ".join(parts) + ".")
        return Outcome.CONTINUE

    return [
        Command(
            "abrir_link_viagem",
            (
                "abrir link da viagem",
                "abre o link da viagem",
                "abrir link da passagem",
                "abre o link da passagem",
                "abrir site da viagem",
                "abrir site da passagem",
                "abre o site da passagem",
            ),
            open_travel_link_cmd,
        ),
        Command(
            "definir_origem_viagem",
            (
                "definir origem de viagem",
                "mudar origem de viagem",
                "trocar origem de viagem",
                "minha origem de viagem",
            ),
            set_origin_cmd,
        ),
        Command(
            "listar_viagens_salvas",
            (
                "minhas viagens",
                "viagens salvas",
                "ultimo plano de viagem",
                "historico de viagens",
            ),
            list_saved_trips_cmd,
        ),
        Command(
            "plano_viagem",
            (
                "plano de viagem",
                "planejar viagem",
                "quanto ta a passagem",
                "quanto esta a passagem",
                "quanto custa a passagem",
                "preco da passagem",
                "valor da passagem",
                "passagem para",
                "passagem pra",
                "passagens para",
                "passagem de aviao",
                "passagem de onibus",
                "voo para",
                "voos para",
                "tem voo",
                "onibus para",
                "viagem para",
                "viajar para",
                "comparar aviao e onibus",
            ),
            plan_trip_cmd,
        ),
    ]
