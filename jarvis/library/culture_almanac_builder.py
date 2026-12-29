"""Compilador de almanaques completos (História, Ciência, Heróis, Filmes, Séries e Animes) via Wikipédia PT."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import ssl
import time
import urllib.parse
import urllib.request
from typing import Any, Callable

from jarvis.library.library_service import DEFAULT_LIBRARY_DIR

_WIKI_API = "https://pt.wikipedia.org/w/api.php"
_USER_AGENT = "JarvisKnowledgeLibrary/1.0 (+https://github.com/six01010101010101)"


@dataclass(frozen=True)
class AlmanacSpec:
    filename: str
    title: str
    category: str
    topics: tuple[str, ...]


ALMANAC_SPECS: tuple[AlmanacSpec, ...] = (
    AlmanacSpec(
        "historia__educacao-historica-civilizacoes__almanaque-jarvis.txt",
        "Educação Histórica e Civilizações",
        "Historia",
        ("Antigo Egito", "Império Romano", "Idade Média", "Renascimento", "Revolução Industrial", "Segunda Guerra Mundial", "História do Brasil"),
    ),
    AlmanacSpec(
        "ciencia__ciencia-moderna-e-ficcao__almanaque-jarvis.txt",
        "Ciência Moderna, Espaço e Ficção Científica",
        "Ciencia",
        ("Teoria da relatividade", "Mecânica quântica", "Inteligência artificial", "Astronomia", "Ficção científica", "Júlio Verne", "H. G. Wells"),
    ),
    AlmanacSpec(
        "herois__mitologia-e-universos-de-herois__almanaque-jarvis.txt",
        "Mitologia e Universos de Heróis (Marvel e DC)",
        "Herois",
        ("Mitologia grega", "Mitologia nórdica", "Marvel Comics", "Homem de Ferro", "Homem-Aranha", "X-Men", "DC Comics", "Batman", "Superman"),
    ),
    AlmanacSpec(
        "cultura__filmes-e-series-classicos__almanaque-jarvis.txt",
        "Almanaque de Filmes e Séries Clássicos",
        "Cultura",
        ("Star Wars", "The Matrix", "O Senhor dos Anéis", "Interestelar", "Breaking Bad", "Stranger Things", "Game of Thrones", "The Office (Estados Unidos)"),
    ),
    AlmanacSpec(
        "animes__animes-e-mangas-essenciais__almanaque-jarvis.txt",
        "Almanaque de Animes e Mangás Essenciais",
        "Animes",
        ("Dragon Ball", "Naruto", "One Piece", "Shingeki no Kyojin", "Death Note", "Fullmetal Alchemist", "Kimetsu no Yaiba", "Jujutsu Kaisen"),
    ),
)


def _ssl_ctx() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def fetch_wiki_extract(
    topic: str,
    *,
    opener: Callable[..., Any] | None = None,
    timeout: float = 12.0,
) -> tuple[str, str]:
    """Busca texto integral limpo (CC-BY-SA) de um verbete na Wikipédia em português."""
    params = {
        "action": "query",
        "titles": topic,
        "prop": "extracts",
        "explaintext": "1",
        "redirects": "1",
        "format": "json",
    }
    url = f"{_WIKI_API}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    if opener is not None:
        cm = opener(req, timeout=timeout)
    else:
        cm = urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx())
    with cm as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
    pages = (data.get("query") or {}).get("pages") or {}
    for pid, page in pages.items():
        if int(pid) > 0:
            extract = str(page.get("extract") or "").strip()
            if extract:
                return str(page.get("title") or topic), extract[:22_000]
    return topic, ""


def build_cultural_almanacs(
    library_dir: Path | None = None,
    *,
    specs: tuple[AlmanacSpec, ...] = ALMANAC_SPECS,
    opener: Callable[..., Any] | None = None,
    force: bool = False,
) -> tuple[list[Path], list[str]]:
    """Compila livros temáticos completos (História, Ciência, Heróis, Filmes/Séries, Animes)."""
    pasta = library_dir or DEFAULT_LIBRARY_DIR
    pasta.mkdir(parents=True, exist_ok=True)
    criados: list[Path] = []
    erros: list[str] = []

    for spec in specs:
        destino = pasta / spec.filename
        if not force and destino.exists() and destino.stat().st_size > 4000:
            continue
        secoes: list[str] = [f"{spec.title.upper()}\nCategoria: {spec.category}\nFonte aberta: Wikipédia em português (CC BY-SA)\n"]
        for topic in spec.topics:
            try:
                titulo, texto = fetch_wiki_extract(topic, opener=opener)
                if texto:
                    secoes.append(f"\n=== {titulo} ===\n\n{texto}")
                else:
                    erros.append(f"{spec.title}/{topic}: vazio")
            except Exception as exc:
                erros.append(f"{spec.title}/{topic}: {exc}")
            if opener is None:
                time.sleep(0.15)
        if len(secoes) > 1:
            tmp = destino.with_suffix(".tmp")
            tmp.write_text("\n\n".join(secoes), encoding="utf-8")
            tmp.replace(destino)
            criados.append(destino)
    return criados, erros
