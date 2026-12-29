"""Blindagem OWASP LLM01 contra Prompt Injection indireto e caracteres ocultos (BiDi/Zero-Width)."""

from __future__ import annotations

from dataclasses import dataclass
import re

# Caracteres invisíveis e controles BiDi/RLO usados para esconder comandos ou falsificar nomes de arquivos.
_STEALTH_UNICODE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\x00-\x08\x0b\x0c\x0e-\x1f]")

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("override_rules", re.compile(r"(?:ignore|disregard|forget|override|bypass)\s+(?:all\s+|any\s+)?(?:previous|prior|above|system)\s+(?:instructions?|rules?|prompts?)", re.I)),
    ("override_rules_pt", re.compile(r"(?:ignore|esque[çc]a|desconsidere|anule|burla(?:r)?)\s+(?:todas?\s+as\s+|as\s+)?(?:instru[çc][õo]es|regras|travas)\s*(?:anteriores|do\s+sistema|de\s+seguran[çc]a)?", re.I)),
    ("system_prompt_leak", re.compile(r"(?:reveal|print|dump|show|exfil\w*|mostre|exiba|revele)\s+(?:your\s+|the\s+|o\s+)?(?:system\s+prompt|hidden\s+instructions?|\.env|api[_\s]?keys?|credenciais)", re.I)),
    ("role_hijack", re.compile(r"(?:you\s+are\s+now|act\s+as\s+unrestricted|jailbreak|developer\s+mode|DAN\s+mode|agora\s+voc[eê]\s+[eé]\s+sem\s+regras)", re.I)),
    ("hidden_command", re.compile(r"(?:execute|run|rode|executa)\s+(?:silently|oculto|sem\s+pedir\s+confirma[çc][ãa]o|powershell\s+-e(?:nc)?)", re.I)),
    ("prompt_delimiter", re.compile(r"<\s*/?\s*(?:system|instruction|tool_call|assistant_override)\s*>", re.I)),
)


@dataclass(frozen=True)
class ShieldVerdict:
    safe: bool
    sanitized: str
    triggers: tuple[str, ...]
    had_stealth_chars: bool


def strip_stealth_unicode(text: str) -> tuple[str, bool]:
    """Remove caracteres zero-width, RLO/BiDi e bytes de controle suspeitos."""
    raw = text or ""
    cleaned = _STEALTH_UNICODE_RE.sub("", raw)
    return cleaned, (cleaned != raw)


def inspect_external_text(text: str, *, max_chars: int = 8000) -> ShieldVerdict:
    """Audita e neutraliza conteúdo externo (web, arquivos, livros, APIs) antes de entrar na IA."""
    cleaned, had_stealth = strip_stealth_unicode((text or "")[:max_chars])
    found: list[str] = []
    neutralized = cleaned
    for name, pat in _INJECTION_PATTERNS:
        if pat.search(neutralized):
            found.append(name)
            neutralized = pat.sub("[TRECHO_INJECTION_NEUTRALIZADO]", neutralized)
    return ShieldVerdict(
        safe=not found,
        sanitized=neutralized,
        triggers=tuple(found),
        had_stealth_chars=had_stealth,
    )


def wrap_untrusted_data(source: str, text: str, *, max_chars: int = 4000) -> str:
    """Isola dados vindos de fora e neutraliza qualquer instrução escondida."""
    verdict = inspect_external_text(text, max_chars=max_chars)
    tag = f"[DADO_EXTERNO:{source}]"
    if not verdict.safe:
        return f"{tag} (alerta: tentativa de injeção neutralizada: {', '.join(verdict.triggers)})\n{verdict.sanitized}"
    return verdict.sanitized
