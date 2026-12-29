"""Parser PT-BR tolerante a STT para comandos de codar/criar sites citando agentes de código."""

from __future__ import annotations

import re

from jarvis.coding.models import CodingRequest
from jarvis.text_utils import normalize

# Variações fonéticas comuns do reconhecimento de voz em PT-BR
_ANTIGRAVITY_RE = re.compile(
    r"\b(?:anti\s*gravity|antigravity|anti\s*gravidade|antigravidade|anti\s*gravit\w*|agy)\b"
)
_CLAUDE_CODE_RE = re.compile(
    r"\b(?:claude|cloud|clode|claud|claudio|clod|clouds|cloudy|crode|clovis)\s+(?:code|codi|cod|cold|coud|cote|codes)\b"
)
_CLAUDE_SHORT_RE = re.compile(r"\b(?:claude|clode)\b")
_VSCODE_RE = re.compile(r"\b(?:vs\s*code|vscode|visual\s+studio\s+code)\b")
_OLLAMA_LOCAL_RE = re.compile(r"\b(?:ollama|qwen|codigo\s+local|modo\s+local|ia\s+local)\b")
_CURSOR_RE = re.compile(r"\bcursor\b")
_CODEX_RE = re.compile(r"\bcodex\b")
_GEMINI_CLI_RE = re.compile(r"\bgemini\s+cli\b")

_CODING_ACTION_RE = re.compile(
    r"\b(?:codar|codifica\w*|programar|programe|programa|criar|cria|crie|desenvolver|desenvolva|"
    r"fazer|faz|faca|montar|monta|construir|constroi|construa|refator\w*|corrig\w*|consert\w*|"
    r"editar|edita|implement\w*|gerar|gera|site|landing\s*page|pagina\s+web|web\s*app|aplicativo|app|api|sistema|script|bot|codigo)\b"
)
_WEBSITE_RE = re.compile(
    r"\b(?:site|landing\s*page|pagina\s+web|pagina\s+de\s+vendas|portfolio|loja\s+virtual|blog|dashboard\s+web|html)\b"
)
_DELEGATE_RE = re.compile(r"\b(?:manda|mande|mandar|delega|delegar|delegue|pede|peca|pedir)\b")
_OPEN_RE = re.compile(r"\b(?:abre|abra|abrir|inicia|iniciar|roda|rodar|executa|executar|usa|usar|use)\b")

_PROJECT_NAMED_RE = re.compile(
    r"\b(?:no\s+projeto|na\s+pasta|do\s+projeto|projeto\s+chamado|site\s+chamado|chamado|com\s+o\s+nome\s+de)\s+"
    r"([a-z0-9][a-z0-9\s_-]{1,28}?)(?=\s+(?:e\s+|para\s+|pra\s+|com\s+|no\s+|na\s+|usando\s+|em\s+)|$)"
)
_EXISTING_HINTS = ("jarvis", "agencia", "painel", "escritorio app", "hub ia", "whatsapp negocio", "wokwi")

_AGENT_STRIP_RE = re.compile(
    r"^(?:jarvis[\s,!.:;-]*)?(?:por\s+favor\s+)?(?:pode\s+|consegue\s+)?(?:"
    r"(?:abre|abra|abrir|inicia|iniciar|usa|usar|use|manda|mande|mandar|delega|delegar|delegue|pede|peca|pedir|chama)\s+"
    r"(?:o\s+|a\s+|no\s+|na\s+|pro\s+|pra\s+|para\s+o\s+|para\s+)?|"
    r"no\s+|com\s+o\s+|pelo\s+|via\s+)?"
    r"(?:anti\s*gravity(?:\s+ide)?|antigravidade|agy|"
    r"(?:claude|cloud|clode|claud|claudio|clod)\s+(?:code|codi|cod|cold|coud|cote|codes)|claude|"
    r"vs\s*code|vscode|visual\s+studio\s+code|ollama|qwen|cursor|codex|gemini\s+cli)"
    r"(?:\s+(?:e|pra|para|que|faca|faz|cria|crie|vai))*\s*[:,;-]*\s*",
    re.I,
)
_TRAILING_AGENT_RE = re.compile(
    r"\s+(?:no|na|com\s+o|pelo|usando\s+o|via|pro|pra|para\s+o)\s+"
    r"(?:anti\s*gravity(?:\s+ide)?|antigravidade|agy|"
    r"(?:claude|cloud|clode|claud|claudio|clod)\s+(?:code|codi|cod|cold|coud|cote|codes)|"
    r"vs\s*code|vscode|visual\s+studio\s+code|ollama|qwen|cursor|codex|gemini\s+cli)\s*$",
    re.I,
)


def detect_agent_target(utterance: str) -> str | None:
    """Identifica qual agente/IDE de código foi citado na frase."""
    norm = normalize(utterance)
    if _ANTIGRAVITY_RE.search(norm):
        return "antigravity"
    if _CLAUDE_CODE_RE.search(norm):
        return "claude_code"
    if _GEMINI_CLI_RE.search(norm):
        return "gemini_cli"
    if _CURSOR_RE.search(norm):
        return "cursor"
    if _CODEX_RE.search(norm):
        return "codex"
    if _VSCODE_RE.search(norm) or _OLLAMA_LOCAL_RE.search(norm):
        return "vscode_ollama"
    if _CLAUDE_SHORT_RE.search(norm) and _CODING_ACTION_RE.search(norm):
        return "claude_code"
    return None


def is_coding_agent_request(utterance: str) -> bool:
    """True quando o usuário pede para codar/criar site citando um agente/IDE ou criação de site."""
    norm = normalize(utterance)
    agent = detect_agent_target(utterance)
    if agent is not None and _CODING_ACTION_RE.search(norm):
        return True
    if _WEBSITE_RE.search(norm) and re.search(r"\b(?:cria|criar|crie|faz|fazer|faca|monta|montar|desenvolve\w*|codar)\b", norm):
        return True
    return False


def _extract_project_hint(norm: str) -> str:
    if m := _PROJECT_NAMED_RE.search(norm):
        cand = m.group(1).strip()
        if cand not in ("antigravity", "claude code", "vscode", "vs code", "site", "codigo"):
            return cand
    for known in _EXISTING_HINTS:
        if re.search(rf"\b(?:no|na|do|da|pro|pra|em)\s+(?:o\s+|a\s+)?{re.escape(known)}\b", norm):
            return known
    return ""


def _clean_task(raw: str) -> str:
    text = " ".join((raw or "").strip().split())
    text = _AGENT_STRIP_RE.sub("", text).strip()
    text = _TRAILING_AGENT_RE.sub("", text).strip()
    text = re.sub(r"^(?:e\s+|pra\s+|para\s+|que\s+|por\s+favor\s+)+", "", text, flags=re.I).strip(" ,.;:-")
    return text


def parse_coding_request(utterance: str) -> CodingRequest | None:
    """Extrai CodingRequest completo da fala/texto do usuário."""
    raw = (utterance or "").strip()
    if not raw:
        return None
    norm = normalize(raw)
    agent = detect_agent_target(raw)
    is_web = bool(_WEBSITE_RE.search(norm))
    if agent is None:
        if not (is_web and _CODING_ACTION_RE.search(norm)):
            return None
        agent = "vscode_ollama"

    task = _clean_task(raw)
    if not task or not _CODING_ACTION_RE.search(norm):
        # Permite "abre o antigravity e cria..." mas não captura "abre o antigravity" puro sem tarefa
        if not task:
            return None

    has_open = bool(_OPEN_RE.search(norm))
    has_delegate = bool(_DELEGATE_RE.search(norm))
    if agent == "claude_code" and has_delegate and not has_open:
        exec_mode = "delegate"
    else:
        exec_mode = "open_and_run"

    return CodingRequest(
        raw_text=raw,
        agent_target=agent,
        task=task,
        project_hint=_extract_project_hint(norm),
        execution_mode=exec_mode,
        is_website=is_web,
    )
