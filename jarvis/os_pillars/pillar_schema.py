"""Esquema SQLite distribuído em 4 grupos funcionais para o Jarvis OS local.

Grupos SQL (todos em WAL mode + FTS5 + consultas 100% parametrizadas):
  1. visual_avatar  -> os_visual_memories (+ FTS5), os_avatar_state
  2. intellect_web  -> os_web_cache, os_knowledge_feed (+ FTS5)
  3. dynamic_ethics -> os_ethical_decisions, os_dialogue_style
  4. security_gates -> os_permission_grants
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

DEFAULT_OS_DB = Path(__file__).resolve().parents[2] / "jarvis_memory.db"

PILLAR_GROUPS: dict[str, tuple[str, ...]] = {
    "visual_avatar": ("os_visual_memories", "os_avatar_state"),
    "intellect_web": ("os_web_cache", "os_knowledge_feed"),
    "dynamic_ethics": ("os_ethical_decisions", "os_dialogue_style"),
    "security_gates": ("os_permission_grants",),
}

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS os_visual_memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    media_type TEXT NOT NULL CHECK(media_type IN ('image', 'video', 'screen')),
    title TEXT NOT NULL,
    file_path TEXT NOT NULL DEFAULT '',
    sha256 TEXT NOT NULL DEFAULT '',
    width INTEGER NOT NULL DEFAULT 0,
    height INTEGER NOT NULL DEFAULT 0,
    dominant_palette TEXT NOT NULL DEFAULT '',
    visual_summary TEXT NOT NULL DEFAULT '',
    detected_entities_json TEXT NOT NULL DEFAULT '[]',
    user_lesson TEXT NOT NULL DEFAULT '',
    jarvis_teaching TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_os_visual_sha ON os_visual_memories(sha256);
CREATE INDEX IF NOT EXISTS idx_os_visual_created ON os_visual_memories(created_at DESC);

CREATE VIRTUAL TABLE IF NOT EXISTS os_visual_memories_fts USING fts5(
    title, visual_summary, user_lesson, jarvis_teaching,
    content='os_visual_memories', content_rowid='id', tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS os_avatar_state (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    persona_name TEXT NOT NULL DEFAULT 'Jarvis OS',
    mood TEXT NOT NULL DEFAULT 'atento',
    teaching_level INTEGER NOT NULL DEFAULT 1,
    interactions_count INTEGER NOT NULL DEFAULT 0,
    last_topic TEXT NOT NULL DEFAULT 'pronto para operar',
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
INSERT OR IGNORE INTO os_avatar_state (id) VALUES (1);

CREATE TABLE IF NOT EXISTS os_web_cache (
    query_hash TEXT PRIMARY KEY,
    query_norm TEXT NOT NULL,
    answer_summary TEXT NOT NULL,
    sources_json TEXT NOT NULL DEFAULT '[]',
    latency_ms INTEGER NOT NULL DEFAULT 0,
    hits INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_os_web_expires ON os_web_cache(expires_at);

CREATE TABLE IF NOT EXISTS os_knowledge_feed (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'user',
    content TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL DEFAULT 1.0,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_os_feed_created ON os_knowledge_feed(created_at DESC);

CREATE VIRTUAL TABLE IF NOT EXISTS os_knowledge_feed_fts USING fts5(
    topic, content, tags,
    content='os_knowledge_feed', content_rowid='id', tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS os_ethical_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_prompt TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK(verdict IN ('certo', 'errado', 'atencao', 'neutro')),
    reasoning TEXT NOT NULL,
    advice_given TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_os_ethics_created ON os_ethical_decisions(created_at DESC);

CREATE TABLE IF NOT EXISTS os_dialogue_style (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS os_permission_grants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action_key TEXT NOT NULL,
    risk_level TEXT NOT NULL CHECK(risk_level IN ('safe', 'confirm', 'high', 'blocked')),
    target_summary TEXT NOT NULL,
    decision TEXT NOT NULL CHECK(decision IN ('pending', 'approved', 'denied', 'blocked')),
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    resolved_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_os_perm_decision ON os_permission_grants(decision, created_at DESC);
"""


def connect_os_db(db_path: Path | None = None) -> sqlite3.Connection:
    path = Path(db_path or DEFAULT_OS_DB)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=10.0)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def ensure_pillar_schema(db_path: Path | None = None) -> Path:
    path = Path(db_path or DEFAULT_OS_DB)
    with connect_os_db(path) as con:
        con.executescript(_SCHEMA_SQL)
    return path


def get_pillar_distribution(db_path: Path | None = None) -> dict[str, Any]:
    """Retorna a distribuição real de registros nos 4 grupos SQL do Jarvis OS."""
    path = ensure_pillar_schema(db_path)
    groups: dict[str, dict[str, Any]] = {}
    with connect_os_db(path) as con:
        for group_name, tables in PILLAR_GROUPS.items():
            counts: dict[str, int] = {}
            for table in tables:
                counts[table] = int(con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            groups[group_name] = {"tables": counts, "total": sum(counts.values())}
        books_count = 0
        try:
            books_count = int(con.execute("SELECT COUNT(*) FROM books").fetchone()[0])
        except sqlite3.OperationalError:
            books_count = 0
    return {
        "db_name": path.name,
        "journal_mode": "WAL",
        "groups": groups,
        "books_assimilated": books_count,
    }
