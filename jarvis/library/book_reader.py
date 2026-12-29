"""Leitor universal de livros locais (.txt, .md, .pdf, .epub) em blocos para indexação."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from html.parser import HTMLParser
from pathlib import Path
import re
import zipfile

SUPPORTED_EXTENSIONS = frozenset({".txt", ".md", ".pdf", ".epub"})
CHUNK_TARGET_CHARS = 1100
CHUNK_OVERLAP_CHARS = 140
MAX_BOOK_CHARS = 2_500_000

_GUTENBERG_START_RE = re.compile(r"\*\*\*\s*START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*?\*\*\*", re.I | re.S)
_GUTENBERG_END_RE = re.compile(r"\*\*\*\s*END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*", re.I | re.S)


@dataclass(frozen=True)
class ParsedBook:
    file_path: Path
    title: str
    author: str
    category: str
    content_hash: str
    char_count: int
    est_pages: int
    chunks: tuple[str, ...]


class _HtmlTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []
        self._skip = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "head"):
            self._skip = True
        elif tag in ("p", "div", "br", "h1", "h2", "h3", "h4", "li"):
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "head"):
            self._skip = False

    def handle_data(self, data: str) -> None:
        if not self._skip and data:
            self._parts.append(data)

    def get_text(self) -> str:
        return "".join(self._parts)


def _clean_text(raw: str) -> str:
    text = (raw or "").replace("\r\n", "\n").replace("\r", "\n")
    m_start = _GUTENBERG_START_RE.search(text)
    if m_start:
        text = text[m_start.end():]
    m_end = _GUTENBERG_END_RE.search(text)
    if m_end:
        text = text[:m_end.start()]
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()[:MAX_BOOK_CHARS]


def _read_txt_md(path: Path) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def _read_pdf(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages = [(page.extract_text() or "").strip() for page in reader.pages]
    return "\n\n".join(p for p in pages if p)


def _read_epub(path: Path) -> str:
    texts: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        names = sorted(
            n for n in zf.namelist()
            if n.lower().endswith((".xhtml", ".html", ".htm")) and "toc" not in n.lower()
        )
        for name in names:
            raw_html = zf.read(name).decode("utf-8", errors="replace")
            parser = _HtmlTextExtractor()
            parser.feed(raw_html)
            chunk = parser.get_text().strip()
            if chunk:
                texts.append(chunk)
    return "\n\n".join(texts)


def split_into_chunks(text: str, target_chars: int = CHUNK_TARGET_CHARS, overlap: int = CHUNK_OVERLAP_CHARS) -> tuple[str, ...]:
    """Divide o texto em passagens coerentes respeitando parágrafos e frases."""
    if not text:
        return ()
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks: list[str] = []
    buf = ""
    for para in paragraphs:
        if len(para) > target_chars:
            if buf:
                chunks.append(buf.strip())
                buf = ""
            start = 0
            while start < len(para):
                end = min(len(para), start + target_chars)
                if end < len(para):
                    cut = para.rfind(". ", start + target_chars // 2, end)
                    if cut > start:
                        end = cut + 1
                piece = para[start:end].strip()
                if piece:
                    chunks.append(piece)
                if end >= len(para):
                    break
                start = max(start + 1, end - overlap)
            continue
        if buf and len(buf) + len(para) + 2 > target_chars:
            chunks.append(buf.strip())
            tail = buf[-overlap:].strip() if overlap > 0 and len(buf) > overlap else ""
            if tail and " " in tail:
                tail = tail[tail.find(" ") + 1 :].strip()
            buf = f"{tail}\n\n{para}".strip() if tail else para
        else:
            buf = f"{buf}\n\n{para}".strip() if buf else para
    if buf.strip():
        chunks.append(buf.strip())
    return tuple(chunks)


def _infer_meta_from_filename(path: Path) -> tuple[str, str, str]:
    """Infere (categoria, titulo, autor) de nomes como 'ficcao__o-alienista__machado-de-assis.txt'."""
    parts = [p.strip() for p in path.stem.split("__") if p.strip()]
    if len(parts) >= 3:
        return parts[0].title(), parts[1].replace("-", " ").replace("_", " ").title(), parts[2].replace("-", " ").replace("_", " ").title()
    if len(parts) == 2:
        return "Geral", parts[0].replace("-", " ").replace("_", " ").title(), parts[1].replace("-", " ").replace("_", " ").title()
    clean_title = path.stem.replace("-", " ").replace("_", " ").strip().title()
    return "Geral", clean_title, "Desconhecido"


def read_book_file(path: Path) -> ParsedBook:
    """Extrai, limpa e fragmenta um livro local (.txt, .md, .pdf ou .epub)."""
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Formato não suportado: {ext}")
    raw = _read_pdf(path) if ext == ".pdf" else (_read_epub(path) if ext == ".epub" else _read_txt_md(path))
    cleaned = _clean_text(raw)
    if len(cleaned) < 80:
        raise ValueError(f"Livro com texto insuficiente para leitura: {path.name}")
    category, title, author = _infer_meta_from_filename(path)
    chunks = split_into_chunks(cleaned)
    digest = hashlib.sha256(cleaned.encode("utf-8", errors="ignore")).hexdigest()[:20]
    est_pages = max(1, round(len(cleaned) / 1800))
    return ParsedBook(
        file_path=path,
        title=title,
        author=author,
        category=category,
        content_hash=digest,
        char_count=len(cleaned),
        est_pages=est_pages,
        chunks=chunks,
    )
