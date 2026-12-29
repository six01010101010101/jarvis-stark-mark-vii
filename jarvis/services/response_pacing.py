"""Ritmo inteligente de respostas em 2 faixas (< 1 s curto/óbvio · 'Só um instante' <= 5 s complexo)."""

from __future__ import annotations

from dataclasses import dataclass
import re

from jarvis.text_utils import normalize

FAST_MAX_WORDS = 11
FAST_NUM_PREDICT = 100
DEEP_NUM_PREDICT = 280
DEEP_GROUNDING_TIMEOUT_S = 1.1
DEEP_CLOUD_TIMEOUT_S = 3.2
DEEP_TOTAL_BUDGET_S = 4.6

_DEEP_TRIGGERS_RE = re.compile(
    r"\b("
    r"explic\w*|detalh\w*|aprofund\w*|compar\w*|diferenc\w*|vantagens|desvantagens|"
    r"pros e contras|estrateg\w*|planej\w*|arquitetur\w*|analis\w*|resum\w*\s+(?:o|a|os|as|do|da|livro)|"
    r"passo a passo|como funciona|por que|porque\s+.{15,}|me ensina|me diga tudo|"
    r"qual a melhor|vale a pena|escreva|crie um plano|ideias para|historia d[aeo]|filosofia|"
    r"teoria d[aeo]|quais sao as|quais os principais|conselho|o que voce acha|opiniao"
    r")\b",
    re.I,
)
_OBVIOUS_FAST_RE = re.compile(
    r"^(?:oi|ola|bom dia|boa tarde|boa noite|e ai|tudo bem|tudo certo|obrigado|valeu|"
    r"que horas|que dia|qual a data|quem e voce|como voce esta|ta ai|esta ai|pode falar)\b",
    re.I,
)


@dataclass(frozen=True)
class TurnPace:
    """Plano de velocidade, orçamento e estilo de resposta para o turno atual."""

    tier: str  # "fast" (< 1 s) ou "deep" ("Só um instante." + <= 5 s)
    announce_wait: bool
    grounding_timeout_s: float
    cloud_timeout_s: float
    total_budget_s: float
    num_predict: int
    style_directive: str


_FAST_DIRECTIVE = (
    "[RITMO RÁPIDO < 1s] Pergunta simples ou direta: responda de forma inteligente, calorosa e objetiva "
    "em 1 ou 2 frases curtas (até 30 palavras), direto ao ponto, sem rodeios e sem frases genéricas."
)
_DEEP_DIRECTIVE = (
    "[RITMO PROFUNDO <= 5s] Pergunta complexa ou analítica: entregue a resposta mais clara, completa e útil "
    "em 3 frases completas e bem fechadas para voz (até 95 palavras, sem markdown nem listas), trazendo "
    "argumento concreto, exemplo prático e conclusão direta sem cortar no meio."
)


def classify_turn_pace(utterance: str, *, force_deep: bool = False) -> TurnPace:
    """Decide entre faixa rápida (< 1 s) e faixa profunda ('Só um instante.' + <= 5 s)."""
    norm = normalize(utterance or "").strip()
    norm = re.sub(r"^jarvis\s+", "", norm).strip()
    words = norm.split()

    if not force_deep and (not words or _OBVIOUS_FAST_RE.search(norm)):
        return TurnPace(
            tier="fast",
            announce_wait=False,
            grounding_timeout_s=0.0,
            cloud_timeout_s=1.2,
            total_budget_s=0.95,
            num_predict=FAST_NUM_PREDICT,
            style_directive=_FAST_DIRECTIVE,
        )

    is_deep = (
        force_deep
        or len(words) > FAST_MAX_WORDS
        or bool(_DEEP_TRIGGERS_RE.search(norm))
        or "?" in (utterance or "") and len(words) >= 8
    )
    if is_deep:
        return TurnPace(
            tier="deep",
            announce_wait=True,
            grounding_timeout_s=DEEP_GROUNDING_TIMEOUT_S,
            cloud_timeout_s=DEEP_CLOUD_TIMEOUT_S,
            total_budget_s=DEEP_TOTAL_BUDGET_S,
            num_predict=DEEP_NUM_PREDICT,
            style_directive=_DEEP_DIRECTIVE,
        )
    return TurnPace(
        tier="fast",
        announce_wait=False,
        grounding_timeout_s=0.0,
        cloud_timeout_s=1.2,
        total_budget_s=0.95,
        num_predict=FAST_NUM_PREDICT,
        style_directive=_FAST_DIRECTIVE,
    )
