"""Catálogo verificado de clássicos em domínio público (Project Gutenberg PT) para a Biblioteca."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import ssl
import urllib.request
from typing import Any, Callable

from jarvis.library.library_service import DEFAULT_LIBRARY_DIR


@dataclass(frozen=True)
class PublicDomainBook:
    gutenberg_id: int
    category: str
    slug: str
    author_slug: str
    title: str
    author: str

    @property
    def filename(self) -> str:
        return f"{self.category}__{self.slug}__{self.author_slug}.txt"

    @property
    def url(self) -> str:
        return f"https://www.gutenberg.org/cache/epub/{self.gutenberg_id}/pg{self.gutenberg_id}.txt"


STARTER_PACK: tuple[PublicDomainBook, ...] = (
    PublicDomainBook(55752, "ficcao", "dom-casmurro", "machado-de-assis", "Dom Casmurro", "Machado de Assis"),
    PublicDomainBook(54829, "ficcao", "memorias-postumas-de-bras-cubas", "machado-de-assis", "Memórias Póstumas de Brás Cubas", "Machado de Assis"),
    PublicDomainBook(57001, "ficcao", "papeis-avulsos-o-alienista", "machado-de-assis", "Papéis Avulsos (O Alienista)", "Machado de Assis"),
    PublicDomainBook(33056, "ficcao", "historias-sem-data", "machado-de-assis", "Histórias Sem Data", "Machado de Assis"),
    PublicDomainBook(18220, "ficcao", "a-cidade-e-as-serras", "eca-de-queiros", "A Cidade e as Serras", "Eça de Queirós"),
    PublicDomainBook(31347, "ficcao", "contos-eca-de-queiros", "eca-de-queiros", "Contos", "Eça de Queirós"),
    PublicDomainBook(3333, "cultura", "os-lusiadas", "luis-de-camoes", "Os Lusíadas", "Luís de Camões"),
    PublicDomainBook(24401, "cultura", "viagens-na-minha-terra", "almeida-garrett", "Viagens na Minha Terra", "Almeida Garrett"),
    PublicDomainBook(23620, "cultura", "orpheu-n1", "fernando-pessoa-e-almada-negreiros", "Orpheu Nº 1", "Fernando Pessoa e Almada Negreiros"),
    PublicDomainBook(79326, "cultura", "pau-brasil", "oswald-de-andrade", "Pau-Brasil", "Oswald de Andrade"),
    PublicDomainBook(63235, "cultura", "palavras-e-frases-celebres", "alfredo-campos", "História Pitoresca: Palavras e Frases Célebres", "Alfredo Campos"),
    PublicDomainBook(35131, "historia", "descobrimento-do-brasil", "antonio-baldaque-da-silva", "O Descobrimento do Brasil", "António Baldaque da Silva"),
    PublicDomainBook(32174, "historia", "historia-da-grecia", "fernandes-costa", "História da Grécia", "Fernandes Costa"),
    PublicDomainBook(22044, "historia", "cronologia-historia-do-brasil", "perdigao-malheiro", "Cronologia da História do Brasil", "Perdigão Malheiro"),
    PublicDomainBook(63534, "historia", "descobrimentos-portugueses-e-colombo", "oliveira-martins", "Os Descobrimentos Portugueses e os de Colombo", "Oliveira Martins"),
    PublicDomainBook(32072, "filosofia", "licoes-de-psicologia", "antonio-costa-ferreira", "Lições de Psicologia", "António Costa Ferreira"),
    PublicDomainBook(24533, "ciencia", "arte-de-navegar", "vicente-almeida-deca", "O Infante D. Henrique e a Arte de Navegar", "Vicente de Almeida d'Eça"),
)

_README_TEXT = (
    "BIBLIOTECA DE CONHECIMENTO DO J.A.R.V.I.S.\n"
    "==========================================\n\n"
    "Coloque aqui qualquer livro ou documento em .pdf, .epub, .txt ou .md.\n"
    "Dica de nome opcional: categoria__titulo-do-livro__autor.pdf (ex.: estrategia__arte-da-guerra__sun-tzu.pdf).\n\n"
    "Depois, basta dizer ao Jarvis:\n"
    '  - "Jarvis, lê os livros da biblioteca"\n'
    '  - "Jarvis, quais livros você já leu?"\n'
    '  - "Jarvis, o que você aprendeu sobre história da Grécia?"\n\n'
    "Todo livro lido fica indexado localmente em SQLite FTS5 e aquece automaticamente qualquer diálogo do Jarvis.\n"
)


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def ensure_readme(library_dir: Path | None = None) -> Path:
    pasta = library_dir or DEFAULT_LIBRARY_DIR
    pasta.mkdir(parents=True, exist_ok=True)
    readme = pasta / "LEIA-ME.txt"
    if not readme.exists():
        readme.write_text(_README_TEXT, encoding="utf-8")
    return readme


def download_starter_pack(
    library_dir: Path | None = None,
    *,
    books: tuple[PublicDomainBook, ...] = STARTER_PACK,
    opener: Callable[..., Any] | None = None,
    timeout: float = 15.0,
) -> tuple[list[Path], list[str]]:
    """Baixa clássicos gratuitos de domínio público (Project Gutenberg PT) para Jarvis/biblioteca/."""
    pasta = library_dir or DEFAULT_LIBRARY_DIR
    ensure_readme(pasta)
    ctx = _ssl_context() if opener is None else None
    baixados: list[Path] = []
    erros: list[str] = []

    for item in books:
        destino = pasta / item.filename
        if destino.exists() and destino.stat().st_size > 1000:
            continue
        req = urllib.request.Request(item.url, headers={"User-Agent": "JarvisLibrary/1.0"})
        try:
            if opener is not None:
                resp_cm = opener(req, timeout=timeout)
            else:
                resp_cm = urllib.request.urlopen(req, timeout=timeout, context=ctx)
            with resp_cm as resp:
                raw = resp.read()
            if len(raw) < 500:
                erros.append(f"{item.title}: arquivo vazio")
                continue
            tmp = destino.with_suffix(".tmp")
            tmp.write_bytes(raw)
            tmp.replace(destino)
            baixados.append(destino)
        except Exception as exc:
            erros.append(f"{item.title}: {exc}")
    return baixados, erros
