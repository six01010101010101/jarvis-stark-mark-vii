"""Pilar 2: Intelecto, Pesquisa Web Ultrarrápida com Cache SQL e Feed de Conhecimento."""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable

from jarvis.os_pillars.pillar_schema import connect_os_db, ensure_pillar_schema
from jarvis.security.prompt_shield import inspect_external_text
from jarvis.text_utils import normalize

CACHE_TTL_SECONDS = 1800.0
WEB_BUDGET_SECONDS = 1.8
_UA = "JarvisOS/2.0 (Local-First Assistant)"


def _query_hash(query_norm: str) -> str:
    return hashlib.sha256(query_norm.encode("utf-8")).hexdigest()[:32]


def _fetch_wikipedia_pt(query: str, timeout: float = 1.4) -> list[dict[str, str]]:
    url = "https://pt.wikipedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "opensearch", "search": query, "limit": 3, "namespace": 0, "format": "json",
    })
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    titles, descs, links = (data[1] if len(data) > 1 else []), (data[2] if len(data) > 2 else []), (data[3] if len(data) > 3 else [])
    out: list[dict[str, str]] = []
    for i, title in enumerate(titles[:3]):
        out.append({
            "source": "wikipedia-pt",
            "title": inspect_external_text(str(title)).sanitized,
            "snippet": inspect_external_text(str(descs[i] if i < len(descs) else "")).sanitized,
            "url": str(links[i] if i < len(links) else ""),
        })
    return out


def _fetch_duckduckgo_lite(query: str, timeout: float = 1.6) -> list[dict[str, str]]:
    url = "https://lite.duckduckgo.com/lite/?" + urllib.parse.urlencode({"q": query, "kl": "br-pt"})
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 Chrome/130 Safari/537.36"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        page = resp.read().decode("utf-8", errors="ignore")
    links = re.findall(r"<a[^>]+href=\"([^\"]+)\"[^>]*class=['\"]result-link['\"][^>]*>(.*?)</a>", page, re.S)
    snippets = re.findall(r"class=['\"]result-snippet['\"][^>]*>(.*?)</td>", page, re.S)
    out: list[dict[str, str]] = []
    for i, (href, raw_title) in enumerate(links[:4]):
        target = href
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
        if "uddg" in qs:
            target = qs["uddg"][0]
        clean = lambda s: inspect_external_text(html.unescape(re.sub(r"<[^>]+>", "", s)).strip()).sanitized
        out.append({
            "source": "web",
            "title": clean(raw_title),
            "snippet": clean(snippets[i]) if i < len(snippets) else "",
            "url": target if target.startswith("https://") else "",
        })
    return out


class FastWebIntelService:
    """Grupo SQL 2: cache SQL instantâneo (< 5 ms), busca paralela curta e feed de conhecimento."""

    def __init__(
        self,
        db_path: Path | None = None,
        *,
        providers: tuple[Callable[[str, float], list[dict[str, str]]], ...] | None = None,
    ) -> None:
        self.db_path = ensure_pillar_schema(db_path)
        self._providers = providers or (_fetch_duckduckgo_lite, _fetch_wikipedia_pt)

    def feed_knowledge(self, topic: str, content: str, *, source_type: str = "user", tags: str = "") -> dict[str, Any]:
        safe_topic = inspect_external_text(topic.strip()[:140]).sanitized
        safe_content = inspect_external_text(content.strip()[:4000]).sanitized
        safe_tags = inspect_external_text(tags.strip()[:200]).sanitized
        if not safe_topic or not safe_content:
            raise ValueError("Informe o tema e o conteúdo para alimentar a memória intelectual.")
        with connect_os_db(self.db_path) as con:
            cur = con.execute(
                "INSERT INTO os_knowledge_feed (topic, source_type, content, tags) VALUES (?, ?, ?, ?)",
                (safe_topic, source_type[:20], safe_content, safe_tags),
            )
            row_id = int(cur.lastrowid)
            con.execute(
                "INSERT INTO os_knowledge_feed_fts(rowid, topic, content, tags) VALUES (?, ?, ?, ?)",
                (row_id, safe_topic, safe_content, safe_tags),
            )
        return {"ok": True, "id": row_id, "topic": safe_topic}

    def search_local_feed(self, query: str, limit: int = 3) -> list[dict[str, Any]]:
        tokens = [t for t in re.findall(r"[a-z0-9]{3,}", normalize(query))[:5]]
        if not tokens:
            return []
        expr = " OR ".join(f'"{t}"' for t in tokens)
        with connect_os_db(self.db_path) as con:
            rows = con.execute(
                """SELECT f.id, f.topic, f.content, f.source_type, f.created_at
                   FROM os_knowledge_feed_fts idx
                   JOIN os_knowledge_feed f ON f.id = idx.rowid
                   WHERE os_knowledge_feed_fts MATCH ?
                   ORDER BY bm25(os_knowledge_feed_fts) LIMIT ?""",
                (expr, max(1, min(limit, 10))),
            ).fetchall()
        return [dict(r) for r in rows]

    def fast_search(self, query: str, *, allow_web: bool = True) -> dict[str, Any]:
        t0 = time.perf_counter()
        clean_q = inspect_external_text(query.strip()[:220]).sanitized
        if not clean_q:
            raise ValueError("Consulta vazia.")
        q_norm = normalize(clean_q)
        q_hash = _query_hash(q_norm)
        now = time.time()

        local_hits = self.search_local_feed(clean_q, limit=2)
        with connect_os_db(self.db_path) as con:
            cached = con.execute(
                "SELECT answer_summary, sources_json, hits FROM os_web_cache WHERE query_hash = ? AND expires_at > ?",
                (q_hash, now),
            ).fetchone()
            if cached:
                con.execute("UPDATE os_web_cache SET hits = hits + 1 WHERE query_hash = ?", (q_hash,))
                ms = max(1, int((time.perf_counter() - t0) * 1000))
                return {
                    "ok": True,
                    "query": clean_q,
                    "cached": True,
                    "latency_ms": ms,
                    "summary": cached["answer_summary"],
                    "sources": json.loads(cached["sources_json"] or "[]"),
                    "local_hits": local_hits,
                }

        results: list[dict[str, str]] = []
        if allow_web:
            with ThreadPoolExecutor(max_workers=len(self._providers), thread_name_prefix="jarvis-web") as pool:
                futs = [pool.submit(fn, clean_q, WEB_BUDGET_SECONDS) for fn in self._providers]
                try:
                    for fut in as_completed(futs, timeout=WEB_BUDGET_SECONDS + 0.25):
                        try:
                            results.extend(fut.result() or [])
                        except Exception:
                            pass
                except TimeoutError:
                    pass

        seen_urls: set[str] = set()
        unique: list[dict[str, str]] = []
        for item in results:
            u = item.get("url") or item.get("title") or ""
            if u and u not in seen_urls:
                seen_urls.add(u)
                unique.append(item)

        if unique:
            summary = " | ".join(
                f"{r['title']}: {r['snippet'][:140]}" if r.get("snippet") else r["title"]
                for r in unique[:3]
            )
        elif local_hits:
            summary = local_hits[0]["content"][:280]
        else:
            summary = "Sem retorno rápido da web agora; tente refinar ou alimentar sua base local."

        ms = max(1, int((time.perf_counter() - t0) * 1000))
        if unique:
            with connect_os_db(self.db_path) as con:
                con.execute(
                    """INSERT OR REPLACE INTO os_web_cache
                       (query_hash, query_norm, answer_summary, sources_json, latency_ms, hits, created_at, expires_at)
                       VALUES (?, ?, ?, ?, ?, 1, ?, ?)""",
                    (q_hash, q_norm, summary, json.dumps(unique[:5], ensure_ascii=False), ms, now, now + CACHE_TTL_SECONDS),
                )
        return {
            "ok": True,
            "query": clean_q,
            "cached": False,
            "latency_ms": ms,
            "summary": summary,
            "sources": unique[:5],
            "local_hits": local_hits,
        }
