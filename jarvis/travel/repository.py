"""Repositório SQLite para planos de viagem salvos e origem padrão do usuário."""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from typing import Any

from jarvis.travel.models import TravelPlan

logger = logging.getLogger(__name__)

TRAVEL_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS travel_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    origin_name TEXT NOT NULL,
    origin_iata TEXT NOT NULL,
    destination_name TEXT NOT NULL,
    destination_iata TEXT NOT NULL,
    departure_date TEXT NOT NULL,
    return_date TEXT DEFAULT '',
    mode TEXT NOT NULL,
    best_price_brl REAL,
    carrier TEXT DEFAULT '',
    weather_summary TEXT DEFAULT '',
    best_site TEXT DEFAULT '',
    best_url TEXT DEFAULT '',
    summary TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_travel_plans_created ON travel_plans(created_at DESC);
"""

DEFAULT_ORIGIN_PREF_KEY = "travel_default_origin"


@dataclass(frozen=True)
class SavedTravelPlan:
    """Registro persistido de uma consulta/plano de viagem."""

    id: int
    origin_name: str
    destination_name: str
    departure_date: str
    return_date: str
    mode: str
    best_price_brl: float | None
    carrier: str
    best_site: str
    best_url: str
    summary: str
    created_at: str


def ensure_travel_schema(conn: sqlite3.Connection) -> None:
    """Cria a tabela travel_plans de forma idempotente."""
    with conn:
        conn.executescript(TRAVEL_SCHEMA_SQL)


class TravelRepository:
    """Acesso a dados de viagens e preferências de origem no SQLite do J.A.R.V.I.S."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        ensure_travel_schema(conn)

    @classmethod
    def from_memory(cls, memory: Any) -> "TravelRepository | None":
        db = getattr(memory, "_db", None)
        if db is None:
            return None
        try:
            return cls(db.get_connection())
        except Exception as exc:
            logger.debug("TravelRepository indisponível: %s", exc)
            return None

    def get_default_origin(self, fallback: str = "São Paulo") -> str:
        try:
            row = self._conn.execute(
                "SELECT value FROM user_preferences WHERE key = ?",
                (DEFAULT_ORIGIN_PREF_KEY,),
            ).fetchone()
            return str(row[0]).strip() if row and str(row[0]).strip() else fallback
        except sqlite3.Error:
            return fallback

    def set_default_origin(self, city_name: str) -> str:
        clean = (city_name or "").strip()
        if not clean:
            raise ValueError("Cidade de origem vazia.")
        with self._conn:
            self._conn.execute(
                "INSERT INTO user_preferences (key, value, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP",
                (DEFAULT_ORIGIN_PREF_KEY, clean),
            )
        return clean

    def save_plan(self, plan: TravelPlan) -> int:
        cheapest = plan.flights.cheapest if plan.flights else None
        price = cheapest.price_brl if cheapest else None
        carrier = cheapest.airline if cheapest else (
            plan.bus.operators[0] if plan.bus and plan.bus.operators else (
                plan.flights.typical_airlines[0] if plan.flights and plan.flights.typical_airlines else ""
            )
        )
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO travel_plans (
                    origin_name, origin_iata, destination_name, destination_iata,
                    departure_date, return_date, mode, best_price_brl, carrier,
                    weather_summary, best_site, best_url, summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    plan.origin.display_name,
                    plan.origin.iata,
                    plan.destination.display_name,
                    plan.destination.iata,
                    plan.query.departure_date,
                    plan.query.return_date or "",
                    plan.query.mode,
                    price,
                    carrier,
                    plan.weather.summary if plan.weather else "",
                    plan.best_link.site if plan.best_link else "",
                    plan.best_link.url if plan.best_link else "",
                    plan.spoken_summary,
                ),
            )
            return int(cur.lastrowid or 0)

    def recent_plans(self, limit: int = 5) -> list[SavedTravelPlan]:
        rows = self._conn.execute(
            """
            SELECT id, origin_name, destination_name, departure_date, return_date, mode,
                   best_price_brl, carrier, best_site, best_url, summary, created_at
            FROM travel_plans
            ORDER BY id DESC
            LIMIT ?
            """,
            (max(1, limit),),
        ).fetchall()
        return [
            SavedTravelPlan(
                id=int(r[0]),
                origin_name=str(r[1]),
                destination_name=str(r[2]),
                departure_date=str(r[3]),
                return_date=str(r[4] or ""),
                mode=str(r[5]),
                best_price_brl=float(r[6]) if r[6] is not None else None,
                carrier=str(r[7] or ""),
                best_site=str(r[8] or ""),
                best_url=str(r[9] or ""),
                summary=str(r[10]),
                created_at=str(r[11] or ""),
            )
            for r in rows
        ]

    def latest_plan(self) -> SavedTravelPlan | None:
        plans = self.recent_plans(limit=1)
        return plans[0] if plans else None
