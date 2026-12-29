"""Fluxo de comunicação de ponta a ponta do J.A.R.V.I.S. (entrada, conversa e despedida)."""

from __future__ import annotations

import random
import re
from collections.abc import Callable
from typing import Any

from jarvis.services import communication_templates as tpl
from jarvis.services import persona

_SENHOR_KEN_RE = re.compile(r"\bmeu amigo e senhor ken\b", re.I)
_SENHOR_NOME_RE = re.compile(r"\bsenhor\s+ken\b", re.I)
_VOCATIVO_SENHOR_FIM_RE = re.compile(r",\s*senhor(?=[.!?,;:\s]|$)", re.I)
_VOCATIVO_SENHOR_INICIO_RE = re.compile(r"(^|(?<=[.!?…]\s))senhor,\s*", re.I)
_PRONOMES_SENHOR: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bo senhor deseja\b", re.I), "você quer"),
    (re.compile(r"\bo senhor gostaria\b", re.I), "você gostaria"),
    (re.compile(r"\bo senhor quer\b", re.I), "você quer"),
    (re.compile(r"\bo senhor precisa\b", re.I), "você precisa"),
    (re.compile(r"\bpara o senhor\b", re.I), "pra você"),
    (re.compile(r"\bao senhor\b", re.I), "pra você"),
)


def _active_treatment(override: str | None = None) -> str:
    return (override or persona.tratamento() or "Chefe").strip() or "Chefe"


def _active_style(override: str | None = None) -> str:
    return (override or persona.estilo() or "amigo").strip().lower()


def adapt_treatment(text: str, treatment: str | None = None) -> str:
    """Alinha falas antigas ('senhor', 'senhor Ken') ao tratamento configurado (ex.: 'Chefe')."""
    if not text:
        return text
    t = _active_treatment(treatment)
    if t.lower() == "senhor":
        return text
    t_cap = t[:1].upper() + t[1:]
    out = _SENHOR_KEN_RE.sub(t, text)
    out = _SENHOR_NOME_RE.sub(t, out)
    out = _VOCATIVO_SENHOR_FIM_RE.sub(f", {t}", out)
    out = _VOCATIVO_SENHOR_INICIO_RE.sub(f"{t_cap}, ", out)
    for pattern, replacement in _PRONOMES_SENHOR:
        out = pattern.sub(replacement, out)
    return re.sub(r"\s{2,}", " ", out).strip()


def _active_goals(memory: Any) -> list[str]:
    if memory is None or not hasattr(memory, "get_goals"):
        return []
    try:
        rows = memory.get_goals(status="opened", limit=5) or []
        return [str(r.get("title") or "").strip() for r in rows if r.get("title")]
    except Exception:
        return []


def _offline_essential_services(services: Any) -> list[str]:
    if services is None or not hasattr(services, "snapshot"):
        return []
    try:
        snap = services.snapshot() or []
    except Exception:
        return []
    essenciais = {"ollama", "n8n"}
    return [str(s.label) for s in snap if getattr(s, "key", "") in essenciais and getattr(s, "ok", None) is False]


def build_startup_greeting(
    user_name: str,
    hour: int,
    *,
    memory: Any = None,
    services: Any = None,
    estilo: str | None = None,
    tratamento: str | None = None,
    choose: Callable[[tuple[str, ...]], str] = random.choice,
) -> str:
    """Saudação natural por horário + mini-briefing (metas ativas e alertas) em até 3 frases."""
    saudacao = persona.saudacao_do_horario(hour)
    t = _active_treatment(tratamento)
    st = _active_style(estilo)
    if st == "jarvis":
        opener = choose(tpl.ENTRY_OPENERS_JARVIS).format(saudacao=saudacao, t=t)
    else:
        nome = (user_name or "").strip()
        vocativo = nome if (nome and nome.lower() != "ken" and tratamento is None and t.lower() == "senhor") else t
        opener = choose(tpl.ENTRY_OPENERS_AMIGO[saudacao]).format(t=vocativo, user=nome or "Ken")

    parts = [opener]
    highlights: list[str] = []
    if memory is not None:
        try:
            from jarvis.repositories.briefing_repository import BriefingRepository
            from jarvis.services.daily_briefing import DailyBriefingService

            repo = BriefingRepository.from_memory(memory)
            if repo is not None:
                highlights = DailyBriefingService(repo, memory=memory).startup_highlights()
        except Exception:
            highlights = []
    parts.extend(highlights[:2])

    goals = _active_goals(memory)
    if len(parts) < 3 and len(goals) == 1:
        parts.append(f"Você tem uma meta aberta: {goals[0]}.")
    elif len(parts) < 3 and len(goals) > 1:
        parts.append(f"Você tem {len(goals)} metas abertas, começando por {goals[0]}.")

    offline = _offline_essential_services(services)
    if offline:
        verbo = "está fora do ar" if len(offline) == 1 else "estão fora do ar"
        parts.append(f"Só um aviso: {', '.join(offline)} {verbo} agora.")
    elif len(parts) == 1 and st != "jarvis":
        parts.append(choose(tpl.ENTRY_INVITES))

    return " ".join(parts[:3])


def build_presence_reply(
    kind: str,
    *,
    estilo: str | None = None,
    tratamento: str | None = None,
    choose: Callable[[tuple[str, ...]], str] = random.choice,
) -> str:
    """Resposta natural para presença, cumprimentos e bem-estar nos estilos amigo e jarvis."""
    st = _active_style(estilo)
    t = _active_treatment(tratamento)
    if st == "jarvis":
        chave = "presenca" if kind == "acorda" else kind
        return persona.curta(chave)
    opcoes = tpl.PRESENCE_AMIGO.get(kind) or tpl.PRESENCE_AMIGO["presenca"]
    return choose(opcoes).format(t=t)


def build_farewell(
    hour: int,
    *,
    estilo: str | None = None,
    tratamento: str | None = None,
    choose: Callable[[tuple[str, ...]], str] = random.choice,
) -> str:
    """Despedida natural e contextual pelo horário ao encerrar uma conversa ('tchau')."""
    st = _active_style(estilo)
    t = _active_treatment(tratamento)
    if st == "jarvis":
        return persona.curta("tchau", hora=hour)
    pool = tpl.FAREWELL_NIGHT if (hour >= 18 or hour < 4) else tpl.FAREWELL_DAY
    return choose(pool).format(t=t)


def build_shutdown_farewell(
    hour: int,
    *,
    estilo: str | None = None,
    tratamento: str | None = None,
    saved_summary: bool = False,
) -> str:
    """Despedida limpa ao desligar o Jarvis ou fechar a Esfera."""
    st = _active_style(estilo)
    t = _active_treatment(tratamento)
    is_night = hour >= 18 or hour < 4
    if st == "jarvis":
        base = f"Desligando. Bom descanso, {t}." if is_night else f"Desligando. Até logo, {t}."
        return f"Resumo salvo. {base}" if saved_summary else base
    prefix = "Deixei o resumo da conversa salvo. " if saved_summary else ""
    ending = f"Encerrando por aqui, {t}. Bom descanso!" if is_night else f"Encerrando por aqui, {t}. Até a próxima!"
    return prefix + ending


def build_offline_fallback(
    utterance: str,
    *,
    tratamento: str | None = None,
    choose: Callable[[tuple[str, ...]], str] = random.choice,
) -> str:
    """Fallback amigável que mantém a imersão (sem citar 'robô')."""
    t = _active_treatment(tratamento)
    snippet = (utterance or "").strip()[:80]
    return choose(tpl.OFFLINE_FALLBACKS).format(t=t, u=snippet)


def build_friend_prompt_rules(tratamento: str | None = None) -> str:
    """Regras de comunicação natural para o modo 'amigo' nos prompts de LLM."""
    t = _active_treatment(tratamento)
    return (
        f"Converse como um parceiro de confiança e amigo próximo: natural, caloroso, direto e sem fórmula repetida. "
        f"Chame-o de \"{t}\" apenas quando soar natural (ao cumprimentar ou destacar algo importante — nunca em toda frase "
        f"e nunca use \"senhor\"). Respostas curtas para voz (1 a 3 frases por padrão; detalhe mais só se ele pedir), "
        f"sem markdown, sem emojis e sem comentar que você é um robô ou assistente."
    )
