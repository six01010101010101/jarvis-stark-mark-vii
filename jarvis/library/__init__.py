"""Biblioteca local e motor de aprendizado contínuo por leitura do J.A.R.V.I.S."""

from __future__ import annotations

from jarvis.library.book_reader import ParsedBook, SUPPORTED_EXTENSIONS, read_book_file
from jarvis.library.library_repository import BookRecord, LibraryRepository, PassageHit
from jarvis.library.library_service import DEFAULT_LIBRARY_DIR, IngestReport, LibraryService

__all__ = [
    "BookRecord",
    "DEFAULT_LIBRARY_DIR",
    "IngestReport",
    "LibraryRepository",
    "LibraryService",
    "ParsedBook",
    "PassageHit",
    "SUPPORTED_EXTENSIONS",
    "read_book_file",
]
