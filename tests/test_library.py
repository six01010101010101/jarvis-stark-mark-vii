"""Testes TDD da Biblioteca local (leitura TXT/MD/EPUB/PDF, FTS5 BM25, estudo e recall em diálogos)."""

from __future__ import annotations

import io
from pathlib import Path
import zipfile

from jarvis.library.book_reader import read_book_file
from jarvis.library.library_repository import LibraryRepository
from jarvis.library.library_service import LibraryService
from jarvis.library.public_domain_catalog import PublicDomainBook, download_starter_pack


def test_read_book_cleans_gutenberg_and_infers_metadata(tmp_path: Path) -> None:
    sample = (
        "Header lixo\n*** START OF THE PROJECT GUTENBERG EBOOK TEST ***\n\n"
        + ("A estratégia nasce da clareza, disciplina e conhecimento do terreno. " * 25)
        + "\n\n"
        + ("Quem conhece a si mesmo e ao cenário decide melhor sob pressão. " * 25)
        + "\n*** END OF THE PROJECT GUTENBERG EBOOK TEST ***\nFooter lixo"
    )
    book_file = tmp_path / "estrategia__arte-da-guerra__sun-tzu.txt"
    book_file.write_text(sample, encoding="utf-8")

    parsed = read_book_file(book_file)
    assert parsed.category == "Estrategia"
    assert parsed.title == "Arte Da Guerra"
    assert parsed.author == "Sun Tzu"
    assert "Header lixo" not in parsed.chunks[0]
    assert "Footer lixo" not in parsed.chunks[-1]
    assert len(parsed.chunks) >= 2


def test_read_epub_extracts_clean_text(tmp_path: Path) -> None:
    epub = tmp_path / "filosofia__manual__epicteto.epub"
    with zipfile.ZipFile(epub, "w") as zf:
        zf.writestr(
            "OEBPS/cap1.xhtml",
            "<html><head><title>x</title><style>p{}</style></head><body>"
            "<h1>Manual</h1><p>Algumas coisas dependem de nós e outras não dependem de nós. "
            "A serenidade nasce de focar a energia no que está sob o nosso controle diário.</p></body></html>",
        )
    parsed = read_book_file(epub)
    assert parsed.category == "Filosofia"
    assert "serenidade" in parsed.chunks[0].lower()


def test_library_ingest_fts5_search_and_dialogue_recall(tmp_path: Path) -> None:
    lib_dir = tmp_path / "biblioteca"
    lib_dir.mkdir()
    (lib_dir / "ficcao__o-alienista__machado-de-assis.txt").write_text(
        "Simão Bacamarte fundou a Casa Verde em Itaguaí para estudar a razão e a loucura humana. " * 12,
        encoding="utf-8",
    )
    (lib_dir / "historia__historia-da-grecia__fernandes-costa.txt").write_text(
        "Na Grécia Antiga, Atenas desenvolveu a democracia, a filosofia socrática e o teatro clássico. " * 12,
        encoding="utf-8",
    )

    repo = LibraryRepository(db_path=tmp_path / "lib.db")
    svc = LibraryService(library_dir=lib_dir, repository=repo, use_ollama_study=False)

    rep1 = svc.ingest_folder()
    assert rep1.scanned == 2 and rep1.learned == 2 and rep1.skipped == 0
    # Segunda passada ignora o que já foi lido (hash igual)
    rep2 = svc.ingest_folder()
    assert rep2.learned == 0 and rep2.skipped == 2

    # Busca FTS5 sem acento encontra Grécia Antiga / democracia
    hits = svc.search("como surgiu a democracia na grecia antiga")
    assert hits and "Grécia" in hits[0].excerpt

    # Recall automático aquece qualquer diálogo relevante com passagens + aprendizados
    assert repo.count_learnings() >= 2
    ctx = svc.build_dialogue_context("Me fala sobre a Casa Verde de Itaguaí")
    assert "CONHECIMENTO DE LIVROS COMPLETOS NO BANCO DO JARVIS" in ctx
    assert "Simão Bacamarte" in ctx


def test_download_starter_pack_saves_atomically_and_skips_existing(tmp_path: Path) -> None:
    class _FakeResp:
        def __init__(self, data: bytes) -> None:
            self._buf = io.BytesIO(data)

        def read(self) -> bytes:
            return self._buf.read()

        def __enter__(self) -> "_FakeResp":
            return self

        def __exit__(self, *a: object) -> None:
            return None

    item = PublicDomainBook(999, "historia", "teste-brasil", "autor-x", "Teste Brasil", "Autor X")
    payload = ("Texto histórico real de teste sobre o Brasil. " * 30).encode("utf-8")
    baixados, erros = download_starter_pack(
        tmp_path, books=(item,), opener=lambda _r, timeout=15: _FakeResp(payload)
    )
    assert len(baixados) == 1 and not erros
    assert (tmp_path / "LEIA-ME.txt").exists()
    # Segunda chamada pula arquivo já baixado
    baixados2, _ = download_starter_pack(
        tmp_path, books=(item,), opener=lambda _r, timeout=15: _FakeResp(payload)
    )
    assert baixados2 == []
