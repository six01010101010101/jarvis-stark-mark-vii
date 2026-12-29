"""Repositório SQLite do Briefing Diário: agenda, pagamentos prioritários e projetos ETC/Squad."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any

from jarvis.database.migrations import run_migrations


@dataclass(frozen=True)
class AgendaEvent:
    id: int
    title: str
    event_date: str
    start_time: str
    end_time: str
    focus_notes: str = ""
    priority: int = 2
    is_meeting: bool = False
    status: str = "open"


@dataclass(frozen=True)
class PaymentItem:
    id: int
    title: str
    amount_brl: float
    due_date: str
    priority: int = 2
    paid: bool = False


@dataclass(frozen=True)
class ProjectETC:
    id: int
    name: str
    squad: str
    scope_status: str
    time_status: str
    cost_status: str
    active_demands: str


class BriefingRepository:
    """Persistência local em SQLite para agenda, vencimentos e projetos ETC/Squad."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        run_migrations(conn)

    @classmethod
    def from_memory(cls, memory: Any) -> "BriefingRepository | None":
        """Constrói a partir do MemoryRepository (reaproveita a mesma conexão SQLite)."""
        db = getattr(memory, "_db", None)
        if db is None or not hasattr(db, "get_connection"):
            return None
        return cls(db.get_connection())

    # -------------------------------------------------------------- agenda
    def add_event(
        self,
        title: str,
        event_date: str,
        start_time: str,
        end_time: str,
        *,
        focus_notes: str = "",
        priority: int = 2,
        is_meeting: bool = False,
    ) -> AgendaEvent:
        clean_title = title.strip()[:160]
        if not clean_title:
            raise ValueError("O compromisso precisa de um título.")
        with self._conn:
            cur = self._conn.execute(
                """INSERT INTO agenda_events (title, event_date, start_time, end_time, focus_notes, priority, is_meeting)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (clean_title, event_date, start_time, end_time, focus_notes.strip()[:300],
                 max(1, min(3, int(priority))), 1 if is_meeting else 0),
            )
        return AgendaEvent(int(cur.lastrowid or 0), clean_title, event_date, start_time, end_time,
                           focus_notes.strip(), max(1, min(3, int(priority))), is_meeting, "open")

    def list_events(self, event_date: str, *, include_done: bool = False) -> list[AgendaEvent]:
        sql = "SELECT id, title, event_date, start_time, end_time, focus_notes, priority, is_meeting, status FROM agenda_events WHERE event_date = ?"
        if not include_done:
            sql += " AND status = 'open'"
        sql += " ORDER BY start_time ASC, priority ASC"
        rows = self._conn.execute(sql, (event_date,)).fetchall()
        return [
            AgendaEvent(int(r[0]), str(r[1]), str(r[2]), str(r[3]), str(r[4]),
                        str(r[5] or ""), int(r[6]), bool(r[7]), str(r[8]))
            for r in rows
        ]

    def list_events_range(self, start_date: str, end_date: str) -> list[AgendaEvent]:
        rows = self._conn.execute(
            """SELECT id, title, event_date, start_time, end_time, focus_notes, priority, is_meeting, status
               FROM agenda_events WHERE event_date BETWEEN ? AND ? AND status = 'open'
               ORDER BY priority ASC, event_date ASC, start_time ASC""",
            (start_date, end_date),
        ).fetchall()
        return [
            AgendaEvent(int(r[0]), str(r[1]), str(r[2]), str(r[3]), str(r[4]),
                        str(r[5] or ""), int(r[6]), bool(r[7]), str(r[8]))
            for r in rows
        ]

    # ---------------------------------------------------------- pagamentos
    def add_payment(self, title: str, due_date: str, amount_brl: float = 0.0, *, priority: int = 1) -> PaymentItem:
        clean_title = title.strip()[:140]
        if not clean_title:
            raise ValueError("O pagamento precisa de uma descrição.")
        amt = max(0.0, float(amount_brl))
        with self._conn:
            cur = self._conn.execute(
                "INSERT INTO personal_payments (title, amount_brl, due_date, priority) VALUES (?, ?, ?, ?)",
                (clean_title, amt, due_date, max(1, min(3, int(priority)))),
            )
        return PaymentItem(int(cur.lastrowid or 0), clean_title, amt, due_date, max(1, min(3, int(priority))), False)

    def list_due_payments(self, start_date: str, end_date: str) -> list[PaymentItem]:
        rows = self._conn.execute(
            """SELECT id, title, amount_brl, due_date, priority, paid
               FROM personal_payments WHERE paid = 0 AND due_date <= ?
               ORDER BY due_date ASC, priority ASC""",
            (end_date,),
        ).fetchall()
        return [PaymentItem(int(r[0]), str(r[1]), float(r[2] or 0.0), str(r[3]), int(r[4]), bool(r[5])) for r in rows]

    def mark_payment_paid(self, title_fragment: str) -> bool:
        frag = f"%{title_fragment.strip()}%"
        with self._conn:
            cur = self._conn.execute(
                "UPDATE personal_payments SET paid = 1 WHERE paid = 0 AND lower(title) LIKE lower(?)",
                (frag,),
            )
        return cur.rowcount > 0

    # -------------------------------------------------- projetos ETC/Squad
    def upsert_project(
        self,
        name: str,
        *,
        squad: str = "",
        scope_status: str = "no prazo",
        time_status: str = "em dia",
        cost_status: str = "dentro do orçamento",
        active_demands: str = "",
    ) -> ProjectETC:
        clean_name = name.strip()[:120]
        if not clean_name:
            raise ValueError("O projeto precisa de um nome.")
        with self._conn:
            self._conn.execute(
                """INSERT INTO project_status (name, squad, scope_status, time_status, cost_status, active_demands, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(name) DO UPDATE SET
                     squad = CASE WHEN excluded.squad != '' THEN excluded.squad ELSE project_status.squad END,
                     scope_status = excluded.scope_status,
                     time_status = excluded.time_status,
                     cost_status = excluded.cost_status,
                     active_demands = CASE WHEN excluded.active_demands != '' THEN excluded.active_demands ELSE project_status.active_demands END,
                     updated_at = CURRENT_TIMESTAMP""",
                (clean_name, squad.strip()[:100], scope_status.strip()[:100],
                 time_status.strip()[:100], cost_status.strip()[:100], active_demands.strip()[:300]),
            )
        row = self._conn.execute(
            "SELECT id, name, squad, scope_status, time_status, cost_status, active_demands FROM project_status WHERE name = ?",
            (clean_name,),
        ).fetchone()
        return ProjectETC(int(row[0]), str(row[1]), str(row[2] or ""), str(row[3]), str(row[4]), str(row[5]), str(row[6] or ""))

    def list_projects(self, name_filter: str = "") -> list[ProjectETC]:
        if name_filter.strip():
            rows = self._conn.execute(
                """SELECT id, name, squad, scope_status, time_status, cost_status, active_demands
                   FROM project_status WHERE lower(name) LIKE lower(?) OR lower(squad) LIKE lower(?)
                   ORDER BY updated_at DESC""",
                (f"%{name_filter.strip()}%", f"%{name_filter.strip()}%"),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT id, name, squad, scope_status, time_status, cost_status, active_demands FROM project_status ORDER BY updated_at DESC"
            ).fetchall()
        return [ProjectETC(int(r[0]), str(r[1]), str(r[2] or ""), str(r[3]), str(r[4]), str(r[5]), str(r[6] or "")) for r in rows]
