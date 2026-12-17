"""Comandos de voz da memória compartilhada."""

from __future__ import annotations

import re

from jarvis.commands.registry import Command, CommandContext, Outcome
from jarvis.services.shared_memory import read_shared_context, register_shared_memory

# v1.4.0: sem âncora ^ (antes "ok, guarda na memória..." não casava) e
# tolerante a acento ("memória"/"memoria") e a "pra"/"na".
_PREFIX = re.compile(
    r"(?:guarda|guardar|guarde|salva|salvar|salve|registra|registrar|registre|anota|anotar|anote|coloca|poe)"
    r"\s+(?:isso\s+)?(?:na|pra|para\s+a|em)\s+(?:nossa\s+)?mem[oó]ria\s+compartilhada\s*(?:que|:|,)?\s*(.*)$",
    re.IGNORECASE,
)


def extrair_memoria(utterance: str) -> str:
    match = _PREFIX.search(" ".join(str(utterance or "").split()))
    return match.group(1).strip(" .,:") if match else ""


def _guardar(ctx: CommandContext, utterance: str) -> Outcome:
    texto = extrair_memoria(utterance)
    if not texto:
        ctx.reply("O que o senhor quer guardar na memória compartilhada?")
        return Outcome.CONTINUE

    # Roda na thread do assistente (nunca na da tela), com timeout curto e
    # fallback local: a resposta sai na ordem certa da conversa.
    ctx.reply(register_shared_memory(texto))
    return Outcome.CONTINUE


def _ler(ctx: CommandContext, _utterance: str) -> Outcome:
    contexto = read_shared_context(limit=2500)
    if not contexto:
        ctx.reply("A memória compartilhada ainda está vazia.")
        return Outcome.CONTINUE
    linhas = [l.strip("- ").strip() for l in contexto.splitlines() if l.strip().startswith("- [")]
    if linhas:
        ultimas = "; ".join(linhas[-3:])
        ctx.reply(f"Os registros mais recentes da memória compartilhada são: {ultimas}")
    else:
        ctx.reply(contexto[-600:])
    return Outcome.CONTINUE


def shared_memory_commands() -> list[Command]:
    return [
        Command(
            "guardar_memoria_compartilhada",
            (
                r"re:\b(?:guarda|guardar|guarde|salva|salvar|salve|registra|registrar|registre|anota|anotar|anote|coloca|poe)"
                r"\s+(?:isso\s+)?(?:na|pra|para a|em)\s+(?:nossa\s+)?memoria\s+compartilhada\b",
            ),
            _guardar,
        ),
        Command(
            "ler_memoria_compartilhada",
            (
                "o que tem na memoria compartilhada",
                "le a memoria compartilhada",
                "ler memoria compartilhada",
                "ler a memoria compartilhada",
                "mostra a memoria compartilhada",
            ),
            _ler,
        ),
    ]
