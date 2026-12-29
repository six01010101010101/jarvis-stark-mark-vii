"""Comandos de voz do Briefing Diário: agenda, horários livres, pagamentos e projetos ETC/Squad."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Callable

from jarvis.commands.registry import Command, CommandContext, Outcome
from jarvis.repositories.briefing_repository import BriefingRepository
from jarvis.services import briefing_parser as parser
from jarvis.services import esfera_bus
from jarvis.services.daily_briefing import DailyBriefingService
from jarvis.text_utils import normalize

Clock = Callable[[], datetime]


def _service(ctx: CommandContext, clock: Clock) -> DailyBriefingService | None:
    repo = BriefingRepository.from_memory(ctx.memory)
    if repo is None:
        return None
    return DailyBriefingService(repo, memory=ctx.memory, clock=clock)


def _deliver(ctx: CommandContext, text: str, cards: list | None = None, origin: str = "briefing") -> Outcome:
    if cards:
        esfera_bus.publicar("cartoes", origem=origin, itens=cards)
    ctx.reply(text)
    return Outcome.CONTINUE


def briefing_commands(clock: Clock = datetime.now) -> list[Command]:
    """Retorna comandos de voz para briefing, agenda, lacunas livres, pagamentos e ETC/Squad."""

    def full_briefing(ctx: CommandContext, utterance: str) -> Outcome:
        svc = _service(ctx, clock)
        if svc is None:
            ctx.reply("O módulo de agenda local não está disponível agora.")
            return Outcome.CONTINUE
        target = parser.parse_target_date(utterance, clock().date())
        text, cards = svc.build_full_briefing(target)
        return _deliver(ctx, text, cards, "briefing")

    def query_agenda(ctx: CommandContext, utterance: str) -> Outcome:
        svc = _service(ctx, clock)
        if svc is None:
            ctx.reply("O módulo de agenda local não está disponível agora.")
            return Outcome.CONTINUE
        target = parser.parse_target_date(utterance, clock().date())
        text, cards = svc.summarize_agenda(target, include_free_slots=True)
        return _deliver(ctx, text, cards, "agenda")

    def add_agenda_event(ctx: CommandContext, utterance: str) -> Outcome:
        repo = BriefingRepository.from_memory(ctx.memory)
        if repo is None:
            ctx.reply("Não consegui acessar o banco da agenda agora.")
            return Outcome.CONTINUE
        info = parser.parse_event_details(utterance, clock().date())
        ev = repo.add_event(
            str(info["title"]),
            str(info["event_date"]),
            str(info["start_time"]),
            str(info["end_time"]),
            focus_notes=str(info["focus_notes"]),
            priority=int(info["priority"]),
            is_meeting=bool(info["is_meeting"]),
        )
        foco = f" com foco em {ev.focus_notes}" if ev.focus_notes else ""
        ctx.reply(f"Anotado na agenda: {ev.title} no dia {ev.event_date[8:10]}/{ev.event_date[5:7]} das {ev.start_time} às {ev.end_time}{foco}.")
        return Outcome.CONTINUE

    def query_payments(ctx: CommandContext, _utterance: str) -> Outcome:
        svc = _service(ctx, clock)
        if svc is None:
            ctx.reply("Não consegui acessar os pagamentos agora.")
            return Outcome.CONTINUE
        text, cards = svc.summarize_payments(days_ahead=3)
        return _deliver(ctx, text, cards, "pagamentos")

    def add_payment(ctx: CommandContext, utterance: str) -> Outcome:
        repo = BriefingRepository.from_memory(ctx.memory)
        if repo is None:
            ctx.reply("Não consegui salvar o pagamento agora.")
            return Outcome.CONTINUE
        info = parser.parse_payment_details(utterance, clock().date())
        item = repo.add_payment(str(info["title"]), str(info["due_date"]), float(info["amount_brl"]), priority=int(info["priority"]))
        valor = f" de {item.amount_brl:.2f} reais".replace(".", ",") if item.amount_brl > 0 else ""
        ctx.reply(f"Pagamento salvo: {item.title}{valor}, vencendo em {item.due_date[8:10]}/{item.due_date[5:7]}.")
        return Outcome.CONTINUE

    def pay_bill(ctx: CommandContext, utterance: str) -> Outcome:
        repo = BriefingRepository.from_memory(ctx.memory)
        if repo is None:
            ctx.reply("Não consegui atualizar o pagamento agora.")
            return Outcome.CONTINUE
        frag = re.sub(
            r"^(?:jarvis\s+)?(?:ja\s+|já\s+)?(?:paguei|marcar\s+pagamento|pagamento\s+pago|conta\s+paga)\s*(?:o\s+|a\s+|do\s+|da\s+|de\s+)?",
            "",
            utterance.strip(),
            flags=re.I,
        )
        frag = re.sub(r"\s+(?:como\s+)?pag[oa]\s*$", "", frag, flags=re.I).strip(" .")
        if not frag:
            ctx.reply("Qual pagamento você quer marcar como pago?")
            return Outcome.CONTINUE
        if repo.mark_payment_paid(frag):
            ctx.reply(f"Beleza, marquei '{frag}' como pago.")
        else:
            ctx.reply(f"Não encontrei nenhum pagamento em aberto com o nome '{frag}'.")
        return Outcome.CONTINUE

    def query_projects(ctx: CommandContext, utterance: str) -> Outcome:
        svc = _service(ctx, clock)
        if svc is None:
            ctx.reply("Não consegui acessar o status dos projetos agora.")
            return Outcome.CONTINUE
        norm = normalize(utterance)
        m = re.search(r"(?:projeto|squad)\s+([a-z0-9_-]+)", norm)
        filt = m.group(1) if m and m.group(1) not in ("etc", "status", "de", "do", "da", "em") else ""
        text, cards = svc.summarize_projects(filt)
        return _deliver(ctx, text, cards, "projetos")

    def update_project(ctx: CommandContext, utterance: str) -> Outcome:
        repo = BriefingRepository.from_memory(ctx.memory)
        if repo is None:
            ctx.reply("Não consegui atualizar o projeto agora.")
            return Outcome.CONTINUE
        fields = parser.parse_project_update(utterance)
        proj = repo.upsert_project(
            fields["name"],
            squad=fields.get("squad", ""),
            scope_status=fields.get("scope_status", "no prazo"),
            time_status=fields.get("time_status", "em dia"),
            cost_status=fields.get("cost_status", "dentro do orçamento"),
            active_demands=fields.get("active_demands", ""),
        )
        ctx.reply(f"Status atualizado para {proj.name}: escopo {proj.scope_status}, tempo {proj.time_status} e custo {proj.cost_status}.")
        return Outcome.CONTINUE

    return [
        Command("briefing_diario", (
            "resumo do dia", "briefing do dia", "meu briefing", "briefing matinal", "como esta meu dia",
            "como ta meu dia", "prioridade da semana", "grande prioridade",
        ), full_briefing),
        Command("consultar_agenda", (
            "minha agenda", "agenda de hoje", "agenda de amanha", "resume minha agenda", "resuma minha agenda",
            "resumir minha agenda", "reunioes de hoje", "reunioes de amanha", "reuniao importante",
            "sem tempo reservado", "horarios livres", "horario livre", "janelas livres",
        ), query_agenda),
        Command("agendar_compromisso", (
            "agendar", "marcar reuniao", "marcar compromisso", "novo compromisso", "nova reuniao",
        ), add_agenda_event),
        Command("pagamentos_prioritarios", (
            "meus pagamentos", "pagamentos vencendo", "pagamento prioritario", "pagamentos prioritarios",
            "contas de hoje", "o que vence hoje", "contas vencendo", "algum pagamento",
        ), query_payments),
        Command("cadastrar_pagamento", (
            "cadastrar pagamento", "adicionar pagamento", "registrar pagamento", "novo pagamento", "lembrar pagamento",
        ), add_payment),
        Command("marcar_pagamento_pago", (
            "marcar pagamento", "pagamento pago", "conta paga", "paguei o", "paguei a",
        ), pay_bill),
        Command("status_projetos_etc", (
            "status do projeto", "status etc", "escopo tempo e custo", "demandas da squad",
            "demandas em andamento", "status da squad", "meus projetos",
        ), query_projects),
        Command("atualizar_projeto_etc", (
            "atualizar projeto", "cadastrar projeto", "registrar projeto", "atualizar status do projeto",
        ), update_project),
    ]
