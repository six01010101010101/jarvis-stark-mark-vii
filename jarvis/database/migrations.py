"""Migrações e criação do schema do banco de dados local do J.A.R.V.I.S."""

from __future__ import annotations

import logging
import sqlite3

logger = logging.getLogger(__name__)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT UNIQUE NOT NULL,
    value TEXT NOT NULL,
    category TEXT DEFAULT 'general',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS user_preferences (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS cognitive_artifacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    format TEXT DEFAULT 'markdown',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS intent_cache (
    phrase TEXT PRIMARY KEY,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    reply TEXT NOT NULL,
    hit_count INTEGER DEFAULT 1,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS telemetry_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cpu_percent REAL DEFAULT 0.0,
    ram_used_gb REAL NOT NULL,
    ram_free_gb REAL NOT NULL,
    disk_free_gb REAL NOT NULL,
    power_status TEXT NOT NULL,
    recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS episodic_conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    intent_type TEXT DEFAULT 'dialogue',
    language TEXT DEFAULT 'pt',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS semantic_facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    fact TEXT UNIQUE NOT NULL,
    confidence REAL DEFAULT 1.0,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS collective_insights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic TEXT NOT NULL,
    insight TEXT NOT NULL,
    source TEXT DEFAULT 'collective_mind',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS hivemind_goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    status TEXT DEFAULT 'opened',
    priority INTEGER DEFAULT 1,
    category TEXT DEFAULT 'general',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS knowledge_graph_nodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    node_id TEXT UNIQUE NOT NULL,
    label TEXT NOT NULL,
    node_type TEXT NOT NULL,
    metadata TEXT DEFAULT '{}',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS knowledge_graph_edges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_node TEXT NOT NULL,
    target_node TEXT NOT NULL,
    relation TEXT NOT NULL,
    weight REAL DEFAULT 1.0,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(source_node, target_node, relation)
);

CREATE TABLE IF NOT EXISTS listener_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    state INTEGER DEFAULT 1,
    sensitivity REAL DEFAULT 2.5,
    energy_threshold INTEGER DEFAULT 18,
    pause_threshold REAL DEFAULT 0.45,
    device_index INTEGER DEFAULT 1,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO listener_settings (id, state, sensitivity, energy_threshold, pause_threshold, device_index)
VALUES (1, 1, 2.5, 18, 0.45, 1);

INSERT OR IGNORE INTO semantic_facts (category, fact)
VALUES ('auto_consciencia', 'O projeto Jarvis Stark Mark VII é um sistema operacional de IA multitarefas integrado com GPU RTX 4060, Máquina Virtual e Banco de Dados ao vivo para otimização de tempo e diálogo avançado.');

CREATE TABLE IF NOT EXISTS agenda_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    event_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    focus_notes TEXT DEFAULT '',
    priority INTEGER DEFAULT 2,
    is_meeting INTEGER DEFAULT 0,
    status TEXT DEFAULT 'open',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS personal_payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    amount_brl REAL DEFAULT 0.0,
    due_date TEXT NOT NULL,
    priority INTEGER DEFAULT 2,
    paid INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS project_status (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    squad TEXT DEFAULT '',
    scope_status TEXT DEFAULT 'no prazo',
    time_status TEXT DEFAULT 'em dia',
    cost_status TEXT DEFAULT 'dentro do orçamento',
    active_demands TEXT DEFAULT '',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_memories_key ON memories(key);
CREATE INDEX IF NOT EXISTS idx_artifacts_type ON cognitive_artifacts(type);
CREATE INDEX IF NOT EXISTS idx_conversations_timestamp ON conversations(timestamp);
CREATE INDEX IF NOT EXISTS idx_episodic_created ON episodic_conversations(created_at);
CREATE INDEX IF NOT EXISTS idx_facts_category ON semantic_facts(category);
CREATE INDEX IF NOT EXISTS idx_insights_topic ON collective_insights(topic);
CREATE INDEX IF NOT EXISTS idx_goals_status ON hivemind_goals(status);
CREATE INDEX IF NOT EXISTS idx_graph_edges_src ON knowledge_graph_edges(source_node);
CREATE INDEX IF NOT EXISTS idx_graph_edges_tgt ON knowledge_graph_edges(target_node);
CREATE INDEX IF NOT EXISTS idx_telemetry_time ON telemetry_logs(recorded_at);
CREATE INDEX IF NOT EXISTS idx_agenda_date ON agenda_events(event_date, start_time);
CREATE INDEX IF NOT EXISTS idx_payments_due ON personal_payments(due_date, paid);
"""


def run_migrations(conn: sqlite3.Connection) -> None:
    """Executa o script de inicialização das tabelas relacionais do assistente."""
    from jarvis.travel.repository import ensure_travel_schema

    try:
        with conn:
            conn.executescript(SCHEMA_SQL)
        ensure_travel_schema(conn)
        logger.info("Tabelas e índices do banco SQLite verificados com sucesso.")
    except sqlite3.Error as exc:
        logger.error("Erro ao aplicar migrações do banco de dados: %s", exc)
        raise
