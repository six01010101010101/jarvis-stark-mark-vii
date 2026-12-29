"""Repositório SQLite FTS5 da Biblioteca diretamente dentro do jarvis_memory.db (< 5 ms offline)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re
import sqlite3
from typing import Iterable

from jarvis.text_utils import normalize

DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "jarvis_memory.db"

_STOPWORDS = frozenset({
    "a", "o", "as", "os", "um", "uma", "uns", "umas", "de", "do", "da", "dos", "das", "em", "no", "na", "nos", "nas",
    "por", "para", "pra", "com", "sem", "sob", "sobre", "entre", "ate", "e", "ou", "mas", "que", "se", "como", "qual",
    "quais", "quem", "onde", "quando", "porque", "nao", "sim", "mais", "menos", "muito", "muita", "muitos", "voce",
    "eu", "ele", "ela", "nos", "eles", "meu", "minha", "seu", "sua", "esse", "essa", "isso", "este", "esta", "isto",
    "jarvis", "chefe", "senhor", "me", "te", "fala", "fale", "diga", "diz", "conta", "conte", "sabe", "tem", "ter",
    "ser", "estao", "foi", "era", "faz", "fazer", "pode", "quero", "queria", "acha", "aconteceu", "chegou",
})


@dataclass(frozen=True)
class BookRecord:
    book_id: int
    file_name: str
    title: str
    author: str
    category: str
    est_pages: int
    chunk_count: int
    summary: str
    key_themes: str
    key_takeaways: str
    content_hash: str
    learned_at: str


@dataclass(frozen=True)
class PassageHit:
    book_id: int
    title: str
    author: str
    category: str
    chunk_index: int
    excerpt: str
    score: float


def extract_query_terms(query: str, max_terms: int = 8) -> list[str]:
    seen: set[str] = set()
    terms: list[str] = []
    for tok in re.findall(r"[a-z0-9]{3,}", normalize(query or "")):
        if tok in _STOPWORDS or tok in seen:
            continue
        seen.add(tok)
        terms.append(tok)
        if len(terms) >= max_terms:
            break
    return terms


class LibraryRepository:
    """Persistência dos livros completos, aprendizados e índice FTS5 no jarvis_memory.db."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path or DEFAULT_DB_PATH
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(self._db_path), timeout=10.0)
        con.row_factory = sqlite3.Row
        return con

    def _init_schema(self) -> None:
        with self._connect() as con:
            con.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS books (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, file_name TEXT UNIQUE NOT NULL,
                    title TEXT NOT NULL, author TEXT NOT NULL, category TEXT NOT NULL,
                    est_pages INTEGER NOT NULL, chunk_count INTEGER NOT NULL,
                    summary TEXT NOT NULL DEFAULT '', key_themes TEXT NOT NULL DEFAULT '',
                    key_takeaways TEXT NOT NULL DEFAULT '', content_hash TEXT NOT NULL, learned_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS book_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
                    chunk_index INTEGER NOT NULL, content TEXT NOT NULL, normalized TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS book_learnings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
                    topic TEXT NOT NULL, insight TEXT NOT NULL, normalized TEXT NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS book_chunks_fts USING fts5(
                    title_norm, author_norm, category_norm, content_norm,
                    content='book_chunks', content_rowid='id', tokenize='unicode61'
                );
                """
            )

    def get_hash_by_filename(self, file_name: str) -> str | None:
        with self._connect() as con:
            row = con.execute("SELECT content_hash FROM books WHERE file_name = ?", (file_name,)).fetchone()
            return str(row["content_hash"]) if row else None

    def upsert_book(
        self, *, file_name: str, title: str, author: str, category: str, est_pages: int,
        chunks: Iterable[str], content_hash: str, summary: str = "", key_themes: str = "",
        key_takeaways: str = "", learnings: Iterable[tuple[str, str]] = (),
    ) -> int:
        chunk_list = list(chunks)
        now = datetime.now().isoformat(timespec="seconds")
        with self._connect() as con:
            existing = con.execute("SELECT id FROM books WHERE file_name = ?", (file_name,)).fetchone()
            if existing:
                book_id = int(existing["id"])
                for r in con.execute("SELECT id FROM book_chunks WHERE book_id = ?", (book_id,)):
                    con.execute("DELETE FROM book_chunks_fts WHERE rowid = ?", (r["id"],))
                con.execute("DELETE FROM book_chunks WHERE book_id = ?", (book_id,))
                con.execute("DELETE FROM book_learnings WHERE book_id = ?", (book_id,))
                con.execute(
                    "UPDATE books SET title=?, author=?, category=?, est_pages=?, chunk_count=?, summary=?, "
                    "key_themes=?, key_takeaways=?, content_hash=?, learned_at=? WHERE id=?",
                    (title, author, category, est_pages, len(chunk_list), summary, key_themes, key_takeaways, content_hash, now, book_id),
                )
            else:
                cur = con.execute(
                    "INSERT INTO books (file_name, title, author, category, est_pages, chunk_count, summary, "
                    "key_themes, key_takeaways, content_hash, learned_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (file_name, title, author, category, est_pages, len(chunk_list), summary, key_themes, key_takeaways, content_hash, now),
                )
                book_id = int(cur.lastrowid)
            t_norm, a_norm, c_norm = normalize(title), normalize(author), normalize(category)
            for idx, text in enumerate(chunk_list):
                nt = normalize(text)
                cur = con.execute("INSERT INTO book_chunks (book_id, chunk_index, content, normalized) VALUES (?, ?, ?, ?)", (book_id, idx, text, nt))
                con.execute("INSERT INTO book_chunks_fts (rowid, title_norm, author_norm, category_norm, content_norm) VALUES (?, ?, ?, ?, ?)", (int(cur.lastrowid), t_norm, a_norm, c_norm, nt))
            for topic, insight in learnings:
                if topic.strip() and insight.strip():
                    con.execute("INSERT INTO book_learnings (book_id, topic, insight, normalized) VALUES (?, ?, ?, ?)", (book_id, topic.strip()[:120], insight.strip()[:420], normalize(f"{title} {topic} {insight}")))
        return book_id

    def list_books(self) -> list[BookRecord]:
        with self._connect() as con:
            rows = con.execute("SELECT * FROM books ORDER BY category, title").fetchall()
        return [BookRecord(int(r["id"]), str(r["file_name"]), str(r["title"]), str(r["author"]), str(r["category"]), int(r["est_pages"]), int(r["chunk_count"]), str(r["summary"]), str(r["key_themes"]), str(r["key_takeaways"]), str(r["content_hash"]), str(r["learned_at"])) for r in rows]

    def count_learnings(self) -> int:
        with self._connect() as con:
            row = con.execute("SELECT COUNT(*) AS n FROM book_learnings").fetchone()
            return int(row["n"]) if row else 0

    def search_learnings(self, query: str, *, limit: int = 2) -> list[str]:
        terms = extract_query_terms(query, max_terms=3)
        if not terms:
            return []
        base = "SELECT b.title, b.author, l.topic, l.insight FROM book_learnings l JOIN books b ON b.id = l.book_id WHERE "
        clauses = " AND ".join("l.normalized LIKE ?" for _ in terms)
        with self._connect() as con:
            rows = con.execute(f"{base}{clauses} LIMIT ?", [f"%{t}%" for t in terms] + [max(1, limit)]).fetchall()
        return [f"{r['title']} ({r['author']} · {r['topic']}): {r['insight']}" for r in rows]

    def search_passages(self, query: str, *, limit: int = 3) -> list[PassageHit]:
        terms = extract_query_terms(query)
        if not terms:
            return []
        sql = "SELECT b.id AS book_id, b.title, b.author, b.category, c.chunk_index, c.content, bm25(book_chunks_fts, 3.0, 2.0, 1.5, 1.0) AS rank FROM book_chunks_fts JOIN book_chunks c ON c.id = book_chunks_fts.rowid JOIN books b ON b.id = c.book_id WHERE book_chunks_fts MATCH ? ORDER BY rank ASC LIMIT ?"
        candidates = [" AND ".join(f"{t}*" for t in terms[:4]), " OR ".join(f"{t}*" for t in terms)] if len(terms) > 1 else [f"{terms[0]}*"]
        rows: list[sqlite3.Row] = []
        with self._connect() as con:
            for expr in candidates:
                try:
                    rows = con.execute(sql, (expr, max(1, limit * 3))).fetchall()
                except sqlite3.OperationalError:
                    rows = []
                if rows:
                    break
        hits, seen_books = [], {}
        for r in rows:
            bid = int(r["book_id"])
            if seen_books.get(bid, 0) >= 2:
                continue
            seen_books[bid] = seen_books.get(bid, 0) + 1
            hits.append(PassageHit(bid, str(r["title"]), str(r["author"]), str(r["category"]), int(r["chunk_index"]), " ".join(str(r["content"]).split())[:420], float(r["rank"])))
            if len(hits) >= limit:
                break
        return hits
