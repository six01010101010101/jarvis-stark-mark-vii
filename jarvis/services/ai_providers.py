"""Provedores de IA: detecção do plano do Gemini e IAs gratuitas de reserva.

Duas peças:

1. ``GeminiTierDetector`` + ``TierPolicy`` — a API do Gemini NÃO expõe um
   campo "plano". A detecção é por sondagem: tentamos uma chamada mínima ao
   modelo do plano Pro; se responde, a chave tem acesso ao Pro; se nega ou
   estoura a cota, tratamos como gratuito (e conferimos o modelo gratuito).
   O resultado fica em cache (quem chama decide onde guardar).

2. ``FreeAIProviders`` — adaptadores OpenAI-compatible para provedores com
   camada gratuita (Groq, OpenRouter, DeepSeek, Hugging Face, Mistral).
   Cada um só fica ativo se a chave correspondente estiver no ambiente/.env.
   A cadeia de reserva segue a ordem das configurações: quando o provedor
   principal falha (inclusive erro de cota/429), tenta o próximo.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Mapping

logger = logging.getLogger(__name__)

TIER_FREE = "gratuito"
TIER_PRO = "pro"


def is_quota_error(exc: BaseException | str) -> bool:
    """Reconhece erros de cota/limite (HTTP 429, 'quota', 'rate limit')."""
    text = str(exc).lower()
    return "429" in text or "quota" in text or "rate limit" in text or "rate_limit" in text


# ---------------------------------------------------------------------------
# Detecção de plano do Gemini
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TierDetection:
    tier: str  # "gratuito" | "pro"
    source: str  # "forcado" | "cache" | "sondagem"
    detail: str = ""


class GeminiTierDetector:
    """Detecta o plano da chave do Gemini sondando o acesso aos modelos.

    ``probe`` é injetável para testes: recebe o nome do modelo e retorna
    "ok", "quota" ou "erro". A sonda padrão faz uma chamada mínima real
    pela API do Gemini usando o cliente já configurado do serviço.
    """

    def __init__(
        self, client: object | None = None,
        probe: Callable[[str], str] | None = None,
    ) -> None:
        self._client = client
        self._probe = probe or self._default_probe

    def _default_probe(self, model: str) -> str:
        if self._client is None:
            return "erro"
        try:
            res = self._client.models.generate_content(model=model, contents="ok")  # type: ignore[attr-defined]
            return "ok" if (getattr(res, "text", "") or "ok") else "ok"
        except Exception as exc:
            return "quota" if is_quota_error(exc) else "erro"

    def detect(
        self, *, free_model: str, pro_model: str, forced: str = "auto",
        cached_tier: str | None = None, cache_valid: bool = False,
    ) -> TierDetection:
        """Classifica a chave como "gratuito" ou "pro".

        Ordem: plano forçado nas configurações > cache válido > sondagem.
        Na sondagem, acesso ao modelo Pro significa plano Pro; qualquer
        negativa (cota ou erro) cai para o gratuito.
        """
        forced_norm = (forced or "auto").strip().lower()
        if forced_norm in (TIER_FREE, TIER_PRO):
            return TierDetection(forced_norm, "forcado", "Plano definido nas configurações.")
        if cache_valid and cached_tier in (TIER_FREE, TIER_PRO):
            return TierDetection(cached_tier, "cache", "Plano detectado anteriormente (cache).")

        pro_result = self._probe(pro_model)
        if pro_result == "ok":
            return TierDetection(TIER_PRO, "sondagem", f"O modelo {pro_model} respondeu à sondagem.")
        free_result = self._probe(free_model)
        detail = (
            f"O modelo Pro não respondeu ({pro_result}); "
            f"modelo gratuito: {free_result}."
        )
        return TierDetection(TIER_FREE, "sondagem", detail)


@dataclass(frozen=True)
class TierPolicy:
    """Traduz o plano detectado em modelo padrão e mente coletiva ligada/desligada."""

    free_model: str = "gemini-3.5-flash-lite"
    pro_model: str = "gemini-3.5-pro"
    unlock_pro: bool = True
    collective_free: bool = False
    collective_pro: bool = True

    def effective_tier(self, detected_tier: str) -> str:
        """Se o usuário desligou a liberação automática, o Pro vira gratuito."""
        if detected_tier == TIER_PRO and not self.unlock_pro:
            return TIER_FREE
        return detected_tier

    def model_for(self, detected_tier: str) -> str:
        return self.pro_model if self.effective_tier(detected_tier) == TIER_PRO else self.free_model

    def collective_mind_enabled(self, detected_tier: str) -> bool:
        if self.effective_tier(detected_tier) == TIER_PRO:
            return self.collective_pro
        return self.collective_free


# ---------------------------------------------------------------------------
# IAs gratuitas de reserva (adaptadores OpenAI-compatible)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ProviderSpec:
    name: str
    env_key: str
    base_url: str
    model: str


PROVIDER_SPECS: dict[str, ProviderSpec] = {
    "groq": ProviderSpec(
        "groq", "GROQ_API_KEY",
        "https://api.groq.com/openai/v1/chat/completions", "llama-3.3-70b-versatile",
    ),
    "openrouter": ProviderSpec(
        "openrouter", "OPENROUTER_API_KEY",
        "https://openrouter.ai/api/v1/chat/completions", "meta-llama/llama-3.3-70b-instruct:free",
    ),
    "deepseek": ProviderSpec(
        "deepseek", "DEEPSEEK_API_KEY",
        "https://api.deepseek.com/chat/completions", "deepseek-chat",
    ),
    "huggingface": ProviderSpec(
        "huggingface", "HUGGINGFACE_API_KEY",
        "https://router.huggingface.co/v1/chat/completions", "meta-llama/Llama-3.1-8B-Instruct",
    ),
    "mistral": ProviderSpec(
        "mistral", "MISTRAL_API_KEY",
        "https://api.mistral.ai/v1/chat/completions", "mistral-small-latest",
    ),
}

DEFAULT_FALLBACK_ORDER: tuple[str, ...] = ("groq", "openrouter", "deepseek", "huggingface", "mistral")

# v1.4.0 — reservas LOCAIS (no próprio PC), tentadas depois das da nuvem:
# - hub_local: LiteLLM do Hub (localhost:4000), só com HUB_LOCAL_API_KEY no .env;
# - ollama: Ollama local (localhost:11434), sem chave — responde até sem internet.
LOCAL_PROVIDER_SPECS: dict[str, ProviderSpec] = {
    "hub_local": ProviderSpec(
        "hub_local", "HUB_LOCAL_API_KEY",
        "http://127.0.0.1:4000/v1/chat/completions", "conversa",
    ),
    "ollama": ProviderSpec(
        "ollama", "",
        "http://127.0.0.1:11434/v1/chat/completions", "llama3.2:3b",
    ),
}
LOCAL_FALLBACK_ORDER: tuple[str, ...] = ("hub_local", "ollama")

# http_post(url, payload, headers, timeout) -> (status_http, corpo_json)
HttpPost = Callable[[str, dict, dict, float], tuple[int, dict]]


def _default_http_post(url: str, payload: dict, headers: dict, timeout: float) -> tuple[int, dict]:
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers}, method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8", errors="ignore") or "{}")
    except urllib.error.HTTPError as exc:  # type: ignore[attr-defined]
        try:
            body = json.loads(exc.read().decode("utf-8", errors="ignore") or "{}")
        except Exception:
            body = {}
        return exc.code, body


class OpenAICompatibleProvider:
    """Adaptador genérico para qualquer API de chat no formato OpenAI."""

    def __init__(self, spec: ProviderSpec, api_key: str, http_post: HttpPost = _default_http_post) -> None:
        self.spec = spec
        self._api_key = api_key
        self._http_post = http_post

    @property
    def name(self) -> str:
        return self.spec.name

    def ask(self, question: str, system_instruction: str = "") -> str | None:
        messages: list[dict[str, str]] = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": question})
        payload: dict[str, object] = {"model": self.spec.model, "messages": messages, "temperature": 0.5}
        if self.spec.name == "ollama":
            payload["max_tokens"] = 450
        status, body = self._http_post(
            self.spec.base_url,
            payload,
            {"Authorization": f"Bearer {self._api_key}"},
            25.0 if self.spec.name == "ollama" else 20.0,
        )
        if status == 429:
            raise RuntimeError(f"429 quota esgotada em {self.spec.name}")
        if status >= 400:
            raise RuntimeError(f"HTTP {status} em {self.spec.name}: {str(body)[:160]}")
        try:
            text = str(body["choices"][0]["message"]["content"] or "").strip()
        except Exception:
            return None
        if "<think>" in text:
            from jarvis.services.ollama_optimizer import strip_thinking

            text = strip_thinking(text)
        return text or None


class FreeAIProviders:
    """Cadeia de reserva com as IAs gratuitas que tiverem chave configurada."""

    def __init__(
        self, env: Mapping[str, str] | None = None,
        http_post: HttpPost = _default_http_post,
    ) -> None:
        self._env: Mapping[str, str] = env if env is not None else os.environ
        self._http_post = http_post
        # Ollama local liga sozinho no uso real (ambiente do sistema); com um
        # env explícito (testes/configuração manual) só com JARVIS_OLLAMA=1.
        ollama_default = "1" if env is None else "0"
        self._providers: dict[str, OpenAICompatibleProvider] = {}
        for name, spec in PROVIDER_SPECS.items():
            key = str(self._env.get(spec.env_key, "") or "").strip()
            if key:
                self._providers[name] = OpenAICompatibleProvider(spec, key, http_post)
        for name, spec in LOCAL_PROVIDER_SPECS.items():
            model = str(self._env.get(f"{name.upper()}_MODEL", "") or "").strip() or spec.model
            url = str(self._env.get(f"{name.upper()}_URL", "") or "").strip() or spec.base_url
            local_spec = ProviderSpec(spec.name, spec.env_key, url, model)
            if spec.env_key:
                key = str(self._env.get(spec.env_key, "") or "").strip()
                if key:
                    self._providers[name] = OpenAICompatibleProvider(local_spec, key, http_post)
            elif str(self._env.get("JARVIS_OLLAMA", ollama_default)).strip().lower() not in ("0", "false", "nao", "não"):
                self._providers[name] = OpenAICompatibleProvider(local_spec, "ollama", http_post)

    def available(self, order: list[str] | tuple[str, ...] | None = None) -> list[str]:
        """Nomes dos provedores ativos, na ordem pedida (sem chave = fora)."""
        sequence = list(order) if order else list(DEFAULT_FALLBACK_ORDER)
        # As locais entram sempre no fim (a ordem das configurações só lista
        # as da nuvem): sem internet/cota, o Jarvis ainda responde pelo PC.
        sequence += [name for name in LOCAL_FALLBACK_ORDER if name not in sequence]
        return [name for name in sequence if name in self._providers]

    def provider(self, name: str) -> OpenAICompatibleProvider | None:
        return self._providers.get(name)

    def query_with_fallback(
        self, question: str, system_instruction: str = "",
        order: list[str] | tuple[str, ...] | None = None,
        primary: Callable[[str, str], str | None] | None = None,
    ) -> tuple[str | None, str | None]:
        """Tenta o provedor principal e, em falha/cota, a cadeia de reserva.

        Retorna (resposta, nome_do_provedor) ou (None, None) se todos falharem.
        """
        if primary is not None:
            try:
                text = primary(question, system_instruction)
                if text:
                    return text, "gemini"
            except Exception as exc:
                logger.debug("Provedor principal falhou (%s); tentando reservas.", exc)
        for name in self.available(order):
            provider = self._providers[name]
            try:
                text = provider.ask(question, system_instruction)
            except Exception as exc:
                logger.debug("Reserva %s falhou (%s); tentando a próxima.", name, exc)
                continue
            if text:
                return text, name
        return None, None
