"""Serviço de Briefing Diário: agenda, horários livres, prioridades, pagamentos e projetos ETC/Squad."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from jarvis.repositories.briefing_repository import AgendaEvent, BriefingRepository
from jarvis.services.goal_tracker import GoalTracker


def _to_minutes(hhmm: str) -> int:
    parts = (hhmm or "09:00").split(":")
    try:
        return max(0, min(24 * 60, int(parts[0]) * 60 + int(parts[1] if len(parts) > 1 else 0)))
    except ValueError:
        return 9 * 60


def _fmt_minutes(total: int) -> str:
    h, m = divmod(max(0, min(24 * 60, total)), 60)
    return f"{h}h" if m == 0 else f"{h}h{m:02d}"


def _fmt_brl(amount: float) -> str:
    if amount <= 0:
        return ""
    reais, centavos = divmod(int(round(amount * 100)), 100)
    return f" de {reais} reais" if centavos == 0 else f" de {reais} reais e {centavos} centavos"


def find_free_slots(
    events: list[AgendaEvent],
    *,
    work_start: str = "09:00",
    work_end: str = "18:00",
    min_minutes: int = 30,
) -> list[tuple[str, str, int]]:
    """Calcula janelas sem tempo reservado dentro da jornada útil."""
    day_start, day_end = _to_minutes(work_start), _to_minutes(work_end)
    busy = sorted(
        (max(day_start, _to_minutes(ev.start_time)), min(day_end, max(max(day_start, _to_minutes(ev.start_time)) + 15, _to_minutes(ev.end_time))))
        for ev in events
        if _to_minutes(ev.start_time) < day_end and _to_minutes(ev.end_time) > day_start
    )
    merged: list[tuple[int, int]] = []
    for s, e in busy:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))

    slots: list[tuple[str, str, int]] = []
    cursor = day_start
    for s, e in merged:
        if s - cursor >= min_minutes:
            slots.append((_fmt_minutes(cursor), _fmt_minutes(s), s - cursor))
        cursor = max(cursor, e)
    if day_end - cursor >= min_minutes:
        slots.append((_fmt_minutes(cursor), _fmt_minutes(day_end), day_end - cursor))
    return slots


class DailyBriefingService:
    """Orquestra o resumo diário/amanhã, lacunas livres, vencimentos e ETC/Squad para voz e Esfera."""

    def __init__(self, repo: BriefingRepository, memory: Any = None, *, clock=datetime.now) -> None:
        self._repo = repo
        self._memory = memory
        self._clock = clock

    def _today(self) -> date:
        return self._clock().date()

    def _day_label(self, target: date) -> str:
        today = self._today()
        if target == today:
            return "hoje"
        if target == today + timedelta(days=1):
            return "amanhã"
        return f"dia {target.day} do {target.month}"

    def summarize_agenda(self, target_date: date | None = None, *, include_free_slots: bool = True) -> tuple[str, list[dict[str, Any]]]:
        """Resumo falado da agenda + reuniões com foco + janelas sem tempo reservado."""
        day = target_date or self._today()
        label = self._day_label(day)
        events = self._repo.list_events(day.isoformat())
        slots = find_free_slots(events) if include_free_slots else []
        cards = [{"chave": f"agenda_{day.isoformat()}", "nome": f"Agenda ({label})", "icone": "bolsa",
                  "valor": f"{len(events)} {'item' if len(events) == 1 else 'itens'}",
                  "detalhe": f"{len(slots)} janela(s) livre(s)" if include_free_slots else ""}]
        if not events:
            return f"Sua agenda de {label} está totalmente livre, das 9h às 18h sem compromissos marcados.", cards

        listed = [f"{ev.title} às {_fmt_minutes(_to_minutes(ev.start_time))}" for ev in events[:3]]
        parts = [f"Para {label}, você tem {len(events)} {'compromisso' if len(events) == 1 else 'compromissos'}: {', '.join(listed)}."]
        meetings = [ev for ev in events if ev.is_meeting or ev.priority == 1]
        if meetings:
            top = meetings[0]
            parts.append(
                f"Destaque em {top.title}, com foco em {top.focus_notes}." if top.focus_notes
                else f"Destaque principal: {top.title} às {_fmt_minutes(_to_minutes(top.start_time))}."
            )
        if include_free_slots:
            if slots:
                free_txt = ", ".join(f"das {s} às {e}" for s, e, _ in slots[:3])
                parts.append(f"Sem tempo reservado: {free_txt}.")
            else:
                parts.append("O dia útil está todo ocupado, sem janelas livres entre 9h e 18h.")
        return " ".join(parts), cards

    def summarize_payments(self, days_ahead: int = 3) -> tuple[str, list[dict[str, Any]]]:
        """Lista pagamentos pessoais prioritários vencendo hoje ou nos próximos dias."""
        today = self._today()
        limit = today + timedelta(days=days_ahead)
        items = self._repo.list_due_payments(today.isoformat(), limit.isoformat())
        cards = [{"chave": "pagamentos", "nome": "Pagamentos", "icone": "moeda",
                  "valor": str(len(items)), "detalhe": f"próximos {days_ahead} dias"}]
        if not items:
            return f"Nenhum pagamento prioritário vencendo hoje nem nos próximos {days_ahead} dias.", cards
        descs = [
            f"{p.title}{_fmt_brl(p.amount_brl)} ({'vence hoje' if p.due_date <= today.isoformat() else 'vence dia ' + p.due_date[8:10]})"
            for p in items[:3]
        ]
        return f"Atenção nos pagamentos: {', '.join(descs)}.", cards

    def summarize_projects(self, name_filter: str = "") -> tuple[str, list[dict[str, Any]]]:
        """Status ETC (Escopo, Tempo e Custo) e demandas em andamento da Squad."""
        projects = self._repo.list_projects(name_filter)
        if not projects:
            return "Ainda não há projetos ou demandas de Squad cadastrados. Pode dizer 'atualizar projeto' para registrar.", []
        cards = [
            {"chave": f"proj_{p.id}", "nome": p.name[:24], "icone": "ia", "valor": p.time_status[:22],
             "detalhe": f"Escopo: {p.scope_status} · Custo: {p.cost_status}"[:50]}
            for p in projects[:3]
        ]
        lines = [
            f"Projeto {p.name}{' na squad ' + p.squad if p.squad else ''}: escopo {p.scope_status}, "
            f"tempo {p.time_status} e custo {p.cost_status}." + (f" Demandas ativas: {p.active_demands}." if p.active_demands else "")
            for p in projects[:2]
        ]
        return " ".join(lines), cards

    def weekly_priority(self) -> str:
        """Grande prioridade da semana unindo metas abertas e eventos prioritários."""
        goals = GoalTracker(self._memory).list_goals(status="opened", limit=3) if self._memory else []
        today = self._today()
        urgent = [e for e in self._repo.list_events_range(today.isoformat(), (today + timedelta(days=7)).isoformat()) if e.priority == 1]
        parts = []
        if goals:
            parts.append(f"Sua grande prioridade nas metas é {goals[0].title}.")
        if urgent:
            e = urgent[0]
            parts.append(f"Na agenda da semana, foco em {e.title} ({self._day_label(date.fromisoformat(e.event_date))} às {_fmt_minutes(_to_minutes(e.start_time))}).")
        return " ".join(parts) if parts else "Nenhuma prioridade urgente marcada para esta semana."

    def build_full_briefing(self, target_date: date | None = None) -> tuple[str, list[dict[str, Any]]]:
        """Briefing completo: agenda + lacunas + prioridade da semana + pagamentos + projetos ETC."""
        day = target_date or self._today()
        agenda_txt, agenda_cards = self.summarize_agenda(day, include_free_slots=True)
        pay_txt, pay_cards = self.summarize_payments(days_ahead=3)
        proj_txt, proj_cards = self.summarize_projects()
        prio = self.weekly_priority()
        parts = [agenda_txt]
        if "Nenhuma prioridade" not in prio:
            parts.append(prio)
        if "Nenhum pagamento" not in pay_txt:
            parts.append(pay_txt)
        if "Ainda não há projetos" not in proj_txt:
            parts.append(proj_txt)
        return " ".join(parts), (agenda_cards + pay_cards + proj_cards)[:4]

    def startup_highlights(self) -> list[str]:
        """Até 2 destaques curtos para o mini-briefing ao entrar."""
        today_iso = self._today().isoformat()
        highlights: list[str] = []
        events = self._repo.list_events(today_iso)
        if events:
            first, t_str = events[0], _fmt_minutes(_to_minutes(events[0].start_time))
            highlights.append(
                f"Hoje você tem {first.title} às {t_str}." if len(events) == 1
                else f"Hoje você tem {len(events)} compromissos, começando com {first.title} às {t_str}."
            )
        due_today = self._repo.list_due_payments(today_iso, today_iso)
        if due_today:
            highlights.append(f"Lembrete: {due_today[0].title}{_fmt_brl(due_today[0].amount_brl)} vence hoje.")
        return highlights
