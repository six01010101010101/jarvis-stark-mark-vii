"""Testes da detecção de plano do Gemini e das IAs gratuitas de reserva.

Tudo com dublês: nenhuma chamada de rede real é feita.
"""

from __future__ import annotations

from jarvis.services.ai_providers import (
    FreeAIProviders,
    GeminiTierDetector,
    TierPolicy,
    is_quota_error,
)
from jarvis.services.gemini_service import GeminiAnswerService

FREE_MODEL = "gemini-3.5-flash-lite"
PRO_MODEL = "gemini-3.5-pro"


def _detector(probe_results: dict[str, str]) -> GeminiTierDetector:
    return GeminiTierDetector(client=None, probe=lambda model: probe_results.get(model, "erro"))


# ---------------------------------------------------------------------------
# Detecção de plano por sondagem
# ---------------------------------------------------------------------------

def test_tier_detection_pro_when_pro_model_answers() -> None:
    det = _detector({PRO_MODEL: "ok", FREE_MODEL: "ok"})
    result = det.detect(free_model=FREE_MODEL, pro_model=PRO_MODEL)
    assert result.tier == "pro"
    assert result.source == "sondagem"


def test_tier_detection_free_when_pro_denied() -> None:
    det = _detector({PRO_MODEL: "quota", FREE_MODEL: "ok"})
    result = det.detect(free_model=FREE_MODEL, pro_model=PRO_MODEL)
    assert result.tier == "gratuito"


def test_tier_detection_free_when_pro_errors() -> None:
    det = _detector({PRO_MODEL: "erro", FREE_MODEL: "ok"})
    assert det.detect(free_model=FREE_MODEL, pro_model=PRO_MODEL).tier == "gratuito"


def test_tier_forced_is_respected_without_probing() -> None:
    calls: list[str] = []
    det = GeminiTierDetector(client=None, probe=lambda m: calls.append(m) or "ok")
    assert det.detect(free_model=FREE_MODEL, pro_model=PRO_MODEL, forced="pro").tier == "pro"
    assert det.detect(free_model=FREE_MODEL, pro_model=PRO_MODEL, forced="gratuito").tier == "gratuito"
    assert det.detect(free_model=FREE_MODEL, pro_model=PRO_MODEL, forced="pro").source == "forcado"
    assert calls == []  # forçado não sonda a API


def test_tier_cache_is_respected() -> None:
    calls: list[str] = []
    det = GeminiTierDetector(client=None, probe=lambda m: calls.append(m) or "ok")
    result = det.detect(
        free_model=FREE_MODEL, pro_model=PRO_MODEL, cached_tier="pro", cache_valid=True,
    )
    assert result.tier == "pro" and result.source == "cache"
    assert calls == []
    # Cache vencido volta a sondar:
    result2 = det.detect(
        free_model=FREE_MODEL, pro_model=PRO_MODEL, cached_tier="gratuito", cache_valid=False,
    )
    assert result2.source == "sondagem" and calls


def test_is_quota_error_recognition() -> None:
    assert is_quota_error(RuntimeError("429 Too Many Requests"))
    assert is_quota_error("quota exceeded for this key")
    assert is_quota_error("Rate limit reached")
    assert not is_quota_error(RuntimeError("500 internal"))


# ---------------------------------------------------------------------------
# Política do plano: modelo e mente coletiva
# ---------------------------------------------------------------------------

def test_tier_policy_model_and_collective_gating() -> None:
    policy = TierPolicy(
        free_model=FREE_MODEL, pro_model=PRO_MODEL,
        unlock_pro=True, collective_free=False, collective_pro=True,
    )
    assert policy.model_for("pro") == PRO_MODEL
    assert policy.model_for("gratuito") == FREE_MODEL
    assert policy.collective_mind_enabled("pro") is True
    assert policy.collective_mind_enabled("gratuito") is False


def test_tier_policy_without_unlock_keeps_free_model() -> None:
    policy = TierPolicy(free_model=FREE_MODEL, pro_model=PRO_MODEL, unlock_pro=False)
    assert policy.model_for("pro") == FREE_MODEL
    assert policy.collective_mind_enabled("pro") is False  # plano efetivo = gratuito


def test_gemini_service_apply_tier_switches_model() -> None:
    service = GeminiAnswerService(api_key="<redacted>", model=FREE_MODEL, fallback_enabled=False)
    service.apply_tier("pro", model=PRO_MODEL, collective_enabled=True)
    assert service.detected_tier == "pro"
    assert service._model == PRO_MODEL
    assert service.collective_mind_enabled is True
    service.apply_tier("gratuito", model=FREE_MODEL, collective_enabled=False)
    assert service._model == FREE_MODEL
    assert service.collective_mind_enabled is False


# ---------------------------------------------------------------------------
# IAs gratuitas de reserva
# ---------------------------------------------------------------------------

def _ok_post(text: str):
    def _post(url: str, payload: dict, headers: dict, timeout: float) -> tuple[int, dict]:
        return 200, {"choices": [{"message": {"content": text}}]}
    return _post


def test_providers_inactive_without_keys() -> None:
    providers = FreeAIProviders(env={}, http_post=_ok_post("x"))
    assert providers.available() == []
    text, who = providers.query_with_fallback("pergunta")
    assert text is None and who is None


def test_fallback_skips_keyless_and_follows_order() -> None:
    seen_urls: list[str] = []

    def post(url: str, payload: dict, headers: dict, timeout: float) -> tuple[int, dict]:
        seen_urls.append(url)
        return 200, {"choices": [{"message": {"content": f"resposta de {url.split('/')[2]}"}}]}

    env = {"OPENROUTER_API_KEY": "k1", "MISTRAL_API_KEY": "k2"}  # groq/deepseek/hf sem chave
    providers = FreeAIProviders(env=env, http_post=post)
    assert providers.available() == ["openrouter", "mistral"]
    text, who = providers.query_with_fallback("q", order=["groq", "openrouter", "mistral"])
    assert who == "openrouter"  # groq pulado (sem chave), ordem respeitada
    assert "openrouter" in (text or "")
    assert len(seen_urls) == 1


def test_quota_error_on_primary_triggers_fallback_chain() -> None:
    def failing_primary(question: str, system: str) -> str | None:
        raise RuntimeError("429 quota esgotada no Gemini")

    providers = FreeAIProviders(env={"GROQ_API_KEY": "k"}, http_post=_ok_post("resposta da reserva"))
    text, who = providers.query_with_fallback("q", primary=failing_primary)
    assert text == "resposta da reserva"
    assert who == "groq"


def test_fallback_moves_to_next_provider_on_quota() -> None:
    def post(url: str, payload: dict, headers: dict, timeout: float) -> tuple[int, dict]:
        if "groq" in url:
            return 429, {"error": "quota"}
        return 200, {"choices": [{"message": {"content": "openrouter respondeu"}}]}

    env = {"GROQ_API_KEY": "k", "OPENROUTER_API_KEY": "k"}
    providers = FreeAIProviders(env=env, http_post=post)
    text, who = providers.query_with_fallback("q", order=["groq", "openrouter"])
    assert who == "openrouter"
    assert text == "openrouter respondeu"


def test_gemini_service_uses_fallback_when_supplier_fails() -> None:
    service = GeminiAnswerService(api_key="<redacted>", model=FREE_MODEL, fallback_enabled=False)
    service._fallback = FreeAIProviders(env={"GROQ_API_KEY": "k"}, http_post=_ok_post("via reserva"))
    service._supplier = type("S", (), {"query_knowledge": lambda self, q, system_instruction="": None})()
    assert service.ask("qual a capital da França?") == "via reserva"
