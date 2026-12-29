"""Comandos de voz da Biblioteca do Jarvis (ler livros, listar catálogo e consultar aprendizado)."""

from __future__ import annotations

import re
import threading

from jarvis.commands.registry import Command, CommandContext, Outcome
from jarvis.library.library_service import LibraryService
from jarvis.library.public_domain_catalog import download_starter_pack
from jarvis.services import esfera_bus

_QUERY_PREFIX_RE = re.compile(
    r"^(?:jarvis\s+)?(?:o\s+que\s+voc[eê]\s+aprendeu\s+(?:sobre|em|com)|consulta(?:r)?\s+na\s+biblioteca(?:\s+sobre)?|pesquisa(?:r)?\s+nos\s+livros(?:\s+sobre)?)\s*",
    re.I,
)


def _list_books_handler(ctx: CommandContext, _utterance: str) -> Outcome:
    svc = LibraryService(use_ollama_study=False)
    books = svc.list_learned_books()
    if books:
        esfera_bus.publicar(
            "cartoes",
            origem="biblioteca",
            itens=[
                {"titulo": f"{b.title} ({b.category})", "valor": f"~{b.est_pages} págs", "detalhe": f"{b.author} — {b.summary[:120]}"}
                for b in books[:8]
            ],
        )
    ctx.reply(svc.summarize_catalog())
    return Outcome.CONTINUE


def _ingest_books_handler(ctx: CommandContext, _utterance: str) -> Outcome:
    ctx.reply("Lendo e estudando os livros novos da biblioteca em segundo plano. Te aviso assim que terminar.")

    def _run() -> None:
        svc = LibraryService(use_ollama_study=True)
        rep = svc.ingest_folder()
        if rep.learned:
            titulos = ", ".join(rep.learned_titles[:4])
            ctx.reply(f"Terminei a leitura! Absorvi {rep.learned} livros novos: {titulos}.")
        elif rep.scanned == 0:
            ctx.reply("A pasta biblioteca ainda está vazia. Se quiser, peça para eu baixar os clássicos gratuitos.")
        else:
            ctx.reply(f"Todos os {rep.scanned} livros da biblioteca já estavam lidos e atualizados na minha memória.")

    threading.Thread(target=_run, name="jarvis-ler-biblioteca", daemon=True).start()
    return Outcome.CONTINUE


def _download_pack_handler(ctx: CommandContext, _utterance: str) -> Outcome:
    ctx.reply("Baixando clássicos gratuitos de domínio público em português e iniciando a leitura em segundo plano.")

    def _run() -> None:
        baixados, _erros = download_starter_pack()
        svc = LibraryService(use_ollama_study=True)
        rep = svc.ingest_folder()
        ctx.reply(
            f"Biblioteca pronta! Baixei {len(baixados)} obras e absorvi {rep.learned} livros novos na memória local."
        )

    threading.Thread(target=_run, name="jarvis-baixar-biblioteca", daemon=True).start()
    return Outcome.CONTINUE


def _search_library_handler(ctx: CommandContext, utterance: str) -> Outcome:
    tema = _QUERY_PREFIX_RE.sub("", utterance or "").strip(" ?.!\"'")
    if not tema:
        return _list_books_handler(ctx, utterance)
    svc = LibraryService(use_ollama_study=False)
    hits = svc.search(tema, limit=3)
    if not hits:
        return Outcome.UNHANDLED
    esfera_bus.publicar(
        "cartoes",
        origem="biblioteca",
        itens=[{"titulo": f"{h.title} ({h.author})", "valor": h.category, "detalhe": h.excerpt[:180]} for h in hits],
    )
    top = hits[0]
    ctx.reply(f"Nas minhas leituras de {top.title}, de {top.author}: {top.excerpt[:240]}")
    return Outcome.CONTINUE


def library_commands() -> tuple[Command, ...]:
    """Retorna os comandos de voz da biblioteca de livros e aprendizado local."""
    return (
        Command(
            "library_download",
            ("baixar livros de dominio publico", "baixar livros gratuitos", "baixar classicos", "baixa livros pra ler"),
            _download_pack_handler,
        ),
        Command(
            "library_ingest",
            ("ler livros da biblioteca", "le os livros da biblioteca", "ler livros novos", "estudar biblioteca", "atualizar biblioteca"),
            _ingest_books_handler,
        ),
        Command(
            "library_list",
            ("quais livros voce leu", "quais livros voce ja leu", "listar biblioteca", "mostrar biblioteca", "livros da biblioteca"),
            _list_books_handler,
        ),
        Command(
            "library_search",
            ("o que voce aprendeu sobre", "consulta na biblioteca", "consultar na biblioteca", "pesquisar nos livros"),
            _search_library_handler,
        ),
    )
