"""Comandos de voz para delegar ao Claude Code e abrir o escritório virtual.

v1.4.0:
- aceita as variações que o reconhecimento de voz costuma produzir para
  "Claude Code" ("cloud code", "clode code", "cláudio code"...) e "pra";
- reconstrói nome de arquivo falado ("arquivo teste jarvis ponto txt" ->
  "arquivo teste-jarvis.txt");
- o escritório abre pelo lançador do Pixel Agents (sobe o container e cuida
  do token sem o Jarvis ver o token).
"""

from __future__ import annotations

import re
import threading

from jarvis.commands.registry import Command, CommandContext, Outcome
from jarvis.services.claude_code_service import ClaudeCodeService, maybe_open_office, open_virtual_office
from jarvis.text_utils import normalize

_SERVICE = ClaudeCodeService()

# Como o STT costuma escrever "Claude Code" em pt-BR.
CLAUDE_NAME = r"(?:claude|cloud|clode|claud|claudio|clod|clouds|cloudy|crode|clovis|cloves|close|clube|claude's)\s+(?:code|codi|cod|cold|coud|cote|codes)"
_VERBS = r"(?:manda|mande|mandar|pede|peca|pedir|delega|delegar|delegue|fala|avisa|chama)"
_TO = r"(?:pro|pra|para|para\s+o|pra\s+o|ao|o)"
_PREFIXES = (
    rf"{_VERBS}\s+{_TO}\s+{CLAUDE_NAME}",
    rf"{_VERBS}\s+{CLAUDE_NAME}",
    rf"{CLAUDE_NAME}\s*,?\s+(?:faz|faca|cria|criar|crie|por favor)",
    rf"^{CLAUDE_NAME}",
)
_FILE_EXTS = ("txt", "md", "py", "json", "html", "css", "js", "csv", "bat", "ps1", "yaml", "yml")
_FILE_RE = re.compile(
    r"\b(arquivo|arquivos)\s+(?:chamado\s+|com\s+o\s+nome\s+(?:de\s+)?)?"
    r"((?:[\w-]+\s+){0,3}?[\w-]+)\s+(?:ponto\s+)?(" + "|".join(_FILE_EXTS) + r")\b",
    re.IGNORECASE,
)


def reconstruir_nome_arquivo(texto: str) -> str:
    """'arquivo teste jarvis ponto txt' -> 'arquivo teste-jarvis.txt'."""

    def _join(match: re.Match[str]) -> str:
        stem = "-".join(match.group(2).split())
        return f"{match.group(1)} {stem}.{match.group(3).lower()}"

    return _FILE_RE.sub(_join, texto)


def extrair_tarefa(utterance: str) -> str:
    texto = " ".join(str(utterance or "").split())
    for prefix in _PREFIXES:
        match = re.search(prefix + r"\s*[:,-]?\s*(.*)$", texto, re.IGNORECASE)
        if match:
            tarefa = match.group(match.lastindex or 1).strip() if match.lastindex else ""
            tarefa = re.sub(r"^(?:faz|faca|por favor|que)\s+", "", tarefa, flags=re.IGNORECASE)
            return reconstruir_nome_arquivo(tarefa).strip()
    return ""


def _delegar(ctx: CommandContext, utterance: str, service: ClaudeCodeService = _SERVICE) -> Outcome:
    tarefa = extrair_tarefa(utterance)
    if not tarefa:
        ctx.reply("O que o senhor quer que o Claude Code faça?", pending_intent="claude_code")
        return Outcome.CONTINUE
    problem = service.diagnose()
    if problem:
        ctx.reply(problem)
        return Outcome.CONTINUE
    ctx.reply(
        f"Beleza, mandei pro Claude Code: {tarefa}. Te aviso quando terminar; "
        "dá para acompanhar no escritório virtual."
    )
    maybe_open_office()

    def trabalhar() -> None:
        ctx.reply(service.delegar(tarefa))

    threading.Thread(target=trabalhar, name="jarvis-claude-code", daemon=True).start()
    return Outcome.CONTINUE


def _abrir_escritorio(ctx: CommandContext, _utterance: str) -> Outcome:
    ctx.reply(open_virtual_office())
    return Outcome.CONTINUE


def is_claude_code_request(utterance: str) -> bool:
    return bool(re.search(CLAUDE_NAME, normalize(utterance)))


def claude_commands(service: ClaudeCodeService | None = None) -> list[Command]:
    active = service or _SERVICE
    return [
        Command(
            "delegar_claude_code",
            (
                "manda pro claude code",
                "manda para o claude code",
                "mande pro claude code",
                "pede pro claude code",
                "pede para o claude code",
                "delegar pro claude code",
                "claude code faz",
                rf"re:\b{_VERBS}\s+(?:{_TO}\s+)?{CLAUDE_NAME}\b",
                rf"re:^{CLAUDE_NAME}\b",
            ),
            lambda ctx, utt: _delegar(ctx, utt, active),
        ),
        Command(
            "abrir_escritorio_virtual",
            (
                "abre o escritorio virtual",
                "abrir o escritorio virtual",
                "abre escritorio virtual",
                "abrir escritorio virtual",
                "escritorio virtual",
                "escritorio dos agentes",
                "abre o pixel agents",
                "abrir pixel agents",
                "pixel agents",
                "mostra o escritorio dos agentes",
            ),
            _abrir_escritorio,
        ),
    ]
