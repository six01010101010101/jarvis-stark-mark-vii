"""Comandos de humor: piada de amigo, sem repetir e sem encerrar a conversa."""

from __future__ import annotations

import random
from jarvis.commands.registry import Command, CommandContext, Outcome

TECH_JOKES: tuple[str, ...] = (
    "Por que o programador foi ao médico? Porque ele estava com dor nas costas... de tanto carregar o projeto nas costas!",
    "Existem 10 tipos de pessoas no mundo: as que entendem binário e as que não entendem.",
    "O que o objeto disse para a classe? 'Você não tem métodos para me controlar!'",
    "Por que o computador foi preso? Porque ele executou um processo suspeito!",
    "Qual é o café preferido do desenvolvedor? O Java, é claro!",
    "Um SQL entra num bar, vai até duas mesas e pergunta: 'Posso dar um JOIN em vocês?'",
    "Sabe qual é a diferença entre um bug e uma feature? A feature vem documentada, senhor!",
    "Por que o livro de matemática se suicidou? Porque ele tinha muitos problemas.",
    "O que o roteador falou para o computador? 'Calma aí, vamos manter uma boa conexão entre a gente.'",
    "Por que o desenvolvedor não gosta de natureza? Porque tem muito bug solto por lá!",
)


_last_joke = ""


def next_joke() -> str:
    """Próxima piada, nunca a mesma duas vezes seguidas."""
    global _last_joke
    choices = [joke for joke in TECH_JOKES if joke != _last_joke] or list(TECH_JOKES)
    _last_joke = random.choice(choices)
    return _last_joke


def _tell_joke_handler(ctx: CommandContext, _utterance: str) -> Outcome:
    """Conta uma piada e mantém a conversa aberta (quer outra? é só pedir)."""
    ctx.reply(f"Aqui vai uma para descontrair, Ken: {next_joke()} Quer outra ou prefere conversar?")
    return Outcome.CONTINUE


def joke_commands() -> tuple[Command, ...]:
    """Retorna comandos de piadas do Jarvis."""
    return (
        Command(
            name="tell_funny_joke",
            triggers=(
                "conta uma piada", "conte uma piada", "me conte uma piada",
                "me conta uma piada", "faz uma piada", "fale uma piada",
                "diga uma piada", "manda uma piada", "outra piada",
                "conta piada", "me faz rir", "quero rir",
            ),
            handler=_tell_joke_handler,
        ),
    )
