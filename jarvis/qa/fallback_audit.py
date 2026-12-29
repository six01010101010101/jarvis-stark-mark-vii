"""Auditoria determinística de cenários de fallback entre modelos e roteamento local."""

from __future__ import annotations

from jarvis.qa.models import ScenarioResult
from jarvis.services.model_router import ModelRouter
from jarvis.services.ollama_optimizer import strip_thinking
from jarvis.services.ollama_routing import (
    CODE_MODEL,
    FAST_MODEL,
    REASONING_MODEL,
    choose_ollama_model,
    select_tools_for_utterance,
)


def run_fallback_audit() -> list[ScenarioResult]:
    """Executa 8 cenários QA validando cooldowns (429/503/404), recuperação e roteamento local."""
    results: list[ScenarioResult] = []
    now = [1000.0]
    router = ModelRouter(
        fast_model="gemini-fast",
        deep_models=("gemini-pro-1", "gemini-pro-2"),
        deep_enabled=True,
        clock=lambda: now[0],
    )

    # 1. Quota 429 no modelo forte #1 -> cai automaticamente no modelo forte #2
    kind_429 = router.mark_failure("gemini-pro-1", "HTTP 429 RESOURCE_EXHAUSTED quota")
    cands_1 = router.candidates("analise a arquitetura desse sistema")
    ok_1 = kind_429 == "quota" and cands_1 == ["gemini-pro-2", "gemini-fast"]
    results.append(ScenarioResult("fallback", "FB-01", "Quota 429 pula modelo penalizado e tenta próximo", ok_1, "gemini-pro-2 -> gemini-fast", " -> ".join(cands_1)))

    # 2. Sobrecarga 503 no modelo forte #2 -> cai no modelo rápido (última rede)
    kind_503 = router.mark_failure("gemini-pro-2", "503 Service Unavailable overloaded")
    cands_2 = router.candidates("analise a arquitetura desse sistema")
    ok_2 = kind_503 == "busy" and cands_2 == ["gemini-fast"]
    results.append(ScenarioResult("fallback", "FB-02", "503 em todos modelos fortes faz fallback para rápido", ok_2, "gemini-fast", " -> ".join(cands_2)))

    # 3. Recuperação após expiração do cooldown (503 dura 3 min)
    now[0] += 185.0
    cands_3 = router.candidates("analise a arquitetura desse sistema")
    ok_3 = "gemini-pro-2" in cands_3 and "gemini-pro-1" not in cands_3
    results.append(ScenarioResult("fallback", "FB-03", "Modelo 503 recupera após 3 min mantendo 429 em castigo", ok_3, "gemini-pro-2 volta; pro-1 bloqueado", " -> ".join(cands_3)))

    # 4. Erro 404 (modelo indisponível) aplica penalidade longa (24h)
    kind_404 = router.mark_failure("gemini-pro-2", "404 NOT_FOUND model no longer available")
    now[0] += 3600.0  # +1h ainda deve estar fora
    ok_4 = kind_404 == "gone" and not router.available("gemini-pro-2")
    results.append(ScenarioResult("fallback", "FB-04", "404 aplica castigo longo (24h) sem travar fila", ok_4, "gone + indisponível após 1h", f"{kind_404} / avail={router.available('gemini-pro-2')}"))

    # 5. Roteamento local Ollama por especialidade (voz 3B / código 7B / raciocínio 7B)
    installed = (FAST_MODEL, CODE_MODEL, REASONING_MODEL)
    m_voice = choose_ollama_model("oi tudo bem", "auto", installed)
    m_code = choose_ollama_model("corrige esse bug no script python", "auto", installed)
    m_reason = choose_ollama_model("compare pros e contras dessa estrategia", "auto", installed)
    ok_5 = (m_voice, m_code, m_reason) == (FAST_MODEL, CODE_MODEL, REASONING_MODEL)
    results.append(ScenarioResult("fallback", "FB-05", "Roteamento local Ollama escolhe 3B voz / 7B código / 7B raciocínio", ok_5, f"{FAST_MODEL}/{CODE_MODEL}/{REASONING_MODEL}", f"{m_voice}/{m_code}/{m_reason}"))

    # 6. Fallback local quando modelo 7B não está instalado -> cai no 3B disponível
    m_fb = choose_ollama_model("refatore esse codigo python", "auto", (FAST_MODEL,))
    ok_6 = m_fb == FAST_MODEL
    results.append(ScenarioResult("fallback", "FB-06", "Fallback local para 3B quando 7B especializado está ausente", ok_6, FAST_MODEL, m_fb))

    # 7. Filtro dinâmico de ferramentas mantém contexto enxuto (sem enviar todas as tools)
    dummy_tools = [{"type": "function", "function": {"name": n, "description": n}} for n in ("abrir", "docker", "github", "plano_viagem", "cotacoes", "briefing_diario")]
    sel = [t["function"]["name"] for t in select_tools_for_utterance("quanto ta a passagem de aviao pro rio", dummy_tools)]
    ok_7 = "plano_viagem" in sel and len(sel) <= 3
    results.append(ScenarioResult("fallback", "FB-07", "Filtro dinâmico de tools injeta só ferramentas relevantes", ok_7, "inclui plano_viagem (<=3 tools)", str(sel)))

    # 8. Higienização de blocos <think> (DeepSeek R1) antes de falar em voz alta
    cleaned = strip_thinking("<think>raciocinio interno secreto</think>Resposta limpa ao Chefe.")
    ok_8 = cleaned == "Resposta limpa ao Chefe." and "<think>" not in cleaned
    results.append(ScenarioResult("fallback", "FB-08", "Strip de tags <think> impede vazamento de raciocínio no TTS", ok_8, "Resposta limpa ao Chefe.", cleaned))

    return results
