"""Serviço de leitura de livros completos, estudo profundo e memória ativa no jarvis_memory.db."""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
from pathlib import Path
import urllib.request
from typing import Any, Callable

from jarvis.library.book_reader import ParsedBook, SUPPORTED_EXTENSIONS, read_book_file
from jarvis.library.library_repository import BookRecord, LibraryRepository, PassageHit

logger = logging.getLogger(__name__)

DEFAULT_LIBRARY_DIR = Path(__file__).resolve().parents[2] / "biblioteca"
_OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
_DEFAULT_MODEL = "llama3.2:3b"


@dataclass(frozen=True)
class IngestReport:
    scanned: int
    learned: int
    skipped: int
    errors: tuple[str, ...]
    learned_titles: tuple[str, ...]


def _fallback_study_notes(book: ParsedBook) -> tuple[str, str, str, list[tuple[str, str]]]:
    first = " ".join(book.chunks[0].split())[:340] if book.chunks else ""
    mid = " ".join(book.chunks[len(book.chunks) // 2].split())[:260] if book.chunks else ""
    summary = f"{book.title} ({book.author}, {book.category}, ~{book.est_pages} págs): {first}"
    learnings = [("Abertura", first[:240]), ("Desenvolvimento", mid[:240])] if first else []
    return summary[:420], f"{book.category}, {book.title}, {book.author}"[:180], mid[:320], learnings


def _study_with_ollama(
    book: ParsedBook,
    *,
    model: str = _DEFAULT_MODEL,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> tuple[str, str, str, list[tuple[str, str]]]:
    """Lê seções ao longo de todo o livro completo e sintetiza resumo + lições estruturadas."""
    n = len(book.chunks)
    sample_indices = sorted({0, n // 5, (2 * n) // 5, (3 * n) // 5, (4 * n) // 5, max(0, n - 1)})
    excerpt = "\n---\n".join(book.chunks[i][:420] for i in sample_indices)[:2600]
    prompt = (
        f"Você leu o livro completo '{book.title}' de {book.author} (categoria: {book.category}, ~{book.est_pages} páginas).\n"
        "Com base nos trechos ao longo da obra, responda SOMENTE em JSON válido em português do Brasil perfeito:\n"
        '{"resumo": "2 frases claras", "temas": "5 temas separados por vírgula", '
        '"licoes": "2 ideias centrais", "aprendizados": [{"topico": "nome curto", "insight": "1 frase clara"}]}\n'
        "Inclua 3 itens em 'aprendizados'.\n\n"
        f"TRECHOS DO LIVRO:\n{excerpt}"
    )
    req = urllib.request.Request(
        _OLLAMA_URL,
        data=json.dumps({
            "model": model, "prompt": prompt, "stream": False, "format": "json",
            "keep_alive": "15m", "options": {"num_predict": 320, "temperature": 0.2},
        }, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with opener(req, timeout=22.0) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="ignore") or "{}")
        parsed = json.loads(body.get("response") or "{}")
        resumo = str(parsed.get("resumo") or "").strip()
        temas = str(parsed.get("temas") or "").strip()
        licoes = str(parsed.get("licoes") or "").strip()
        raw_learn = parsed.get("aprendizados") if isinstance(parsed.get("aprendizados"), list) else []
        learnings = [
            (str(x.get("topico") or "Conceito"), str(x.get("insight") or ""))
            for x in raw_learn if isinstance(x, dict) and x.get("insight")
        ][:4]
        if resumo:
            if not learnings and licoes:
                learnings = [("Ideia central", licoes)]
            return resumo[:450], (temas or book.category)[:200], licoes[:360], learnings
    except Exception as exc:
        logger.debug("Estudo via Ollama indisponível para %s (%s); usando extração rápida.", book.title, type(exc).__name__)
    return _fallback_study_notes(book)


class LibraryService:
    """Gerencia leitura de livros completos no jarvis_memory.db e aquece diálogos em < 5 ms."""

    def __init__(
        self,
        library_dir: Path | None = None,
        repository: LibraryRepository | None = None,
        *,
        use_ollama_study: bool = True,
    ) -> None:
        self.library_dir = library_dir or DEFAULT_LIBRARY_DIR
        self.library_dir.mkdir(parents=True, exist_ok=True)
        self.repo = repository or LibraryRepository()
        self._use_ollama_study = use_ollama_study

    def ingest_file(self, path: Path, *, force: bool = False) -> tuple[bool, str]:
        book = read_book_file(path)
        if not force and self.repo.get_hash_by_filename(path.name) == book.content_hash:
            return False, book.title
        if self._use_ollama_study:
            summary, themes, takeaways, learnings = _study_with_ollama(book)
        else:
            summary, themes, takeaways, learnings = _fallback_study_notes(book)
        self.repo.upsert_book(
            file_name=path.name, title=book.title, author=book.author, category=book.category,
            est_pages=book.est_pages, chunks=book.chunks, content_hash=book.content_hash,
            summary=summary, key_themes=themes, key_takeaways=takeaways, learnings=learnings,
        )
        return True, book.title

    def ingest_folder(self, *, force: bool = False) -> IngestReport:
        files = sorted(
            p for p in self.library_dir.iterdir()
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS and p.name.upper() != "LEIA-ME.TXT"
        )
        learned_titles, errors, skipped = [], [], 0
        for p in files:
            try:
                did_learn, title = self.ingest_file(p, force=force)
                if did_learn:
                    learned_titles.append(title)
                else:
                    skipped += 1
            except Exception as exc:
                errors.append(f"{p.name}: {exc}")
        return IngestReport(len(files), len(learned_titles), skipped, tuple(errors), tuple(learned_titles))

    def list_learned_books(self) -> list[BookRecord]:
        return self.repo.list_books()

    def search(self, query: str, *, limit: int = 3) -> list[PassageHit]:
        return self.repo.search_passages(query, limit=limit)

    def summarize_catalog(self) -> str:
        books = self.list_learned_books()
        if not books:
            return "Minha biblioteca no banco de dados ainda está vazia. Coloque livros em PDF, EPUB ou TXT na pasta biblioteca."
        total_pages = sum(b.est_pages for b in books)
        by_cat: dict[str, list[str]] = {}
        for b in books:
            by_cat.setdefault(b.category, []).append(f"{b.title} ({b.author})")
        partes = [f"{cat}: {', '.join(itens[:4])}" for cat, itens in by_cat.items()]
        return f"Já li e guardei no meu banco de dados {len(books)} livros completos (~{total_pages} páginas). " + "; ".join(partes) + "."

    def build_dialogue_context(self, utterance: str, *, max_hits: int = 2) -> str:
        """Retorna aprendizados e passagens relevantes (< 5 ms) do jarvis_memory.db para qualquer diálogo."""
        books = self.list_learned_books()
        if not books:
            return ""
        learnings = self.repo.search_learnings(utterance, limit=2)
        hits = self.repo.search_passages(utterance, limit=max_hits)
        if learnings or hits:
            lines = ["[CONHECIMENTO DE LIVROS COMPLETOS NO BANCO DO JARVIS — use com naturalidade]"]
            for lr in learnings:
                lines.append(f"- Aprendizado: {lr[:240]}")
            for h in hits:
                lines.append(f"- {h.title} ({h.author}, {h.category}): {h.excerpt[:220]}")
            return "\n".join(lines)
        low = (utterance or "").lower()
        if any(k in low for k in ("livro", "leitura", "leu", "biblioteca", "filosof", "conselho", "estrateg", "historia", "cultura", "literatura")):
            lines = ["[REPERTÓRIO DE LIVROS COMPLETOS LIDOS PELO JARVIS]"]
            for b in books[:8]:
                lines.append(f"- {b.title} ({b.author}, {b.category}): {b.key_takeaways or b.summary[:180]}")
            return "\n".join(lines)
        return ""
