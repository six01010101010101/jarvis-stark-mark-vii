"""Escolhe o modelo do Gemini por pedido: rápido no dia a dia, forte no difícil.

v1.5.0 — "Pro só no difícil":
- conversa curta / ação simples  -> modelo rápido (o do plano, ex.: flash-lite);
- planejar, analisar, comparar, depurar, explicar a fundo -> escada de modelos
  fortes, na ordem das configurações. Modelo sem cota (429), sobrecarregado
  (503) ou fechado para a conta (404) é pulado e fica de castigo por um tempo,
  para não perder segundos tentando de novo a cada frase.

Nada aqui liga faturamento: se a chave não tiver cota para o modelo forte, o
pedido difícil cai no rápido sozinho. Se o Ken liberar faturamento um dia, o
modelo forte passa a responder sem mudar código.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Iterable

from jarvis.text_utils import normalize

DEFAULT_FAST_MODEL = "gemini-3.5-flash-lite"
DEFAULT_DEEP_MODELS: tuple[str, ...] = (
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
    "gemini-3.7-flash",
    "gemini-3.5-flash",
)

# Quanto tempo um modelo fica de castigo depois de cada tipo de falha.
PENALTY_SECONDS = {
    "quota": 15 * 60,      # 429: cota do dia/minuto acabou
    "busy": 3 * 60,        # 503: sobrecarga passageira
    "gone": 24 * 3600,     # 404: modelo fechado para a conta
    "other": 60,
}

_DEEP_HINTS = re.compile(
    r"\b(planej\w*|plano de|estrateg\w*|analis\w*|analise|compar\w*|explique|explica (?:melhor|direito|a fundo)|"
    r"detalhad\w*|passo a passo|por que|porque (?:isso|o|a)|resolv\w*|soluc\w*|depur\w*|debug\w*|"
    r"erro no codigo|codigo|programa\w*|algoritmo|arquitetura|otimiz\w*|calcul\w* (?:o|a) (?:custo|valor)|"
    r"resum\w* (?:esse|este|o) |escrev\w* (?:um|uma) (?:texto|email|artigo|roteiro|plano)|"
    r"melhor (?:forma|jeito|opcao)|vale a pena|pros e contras|diagnostic\w*)\b"
)


def classify_failure(exc: BaseException | str) -> str:
    text = str(exc).lower()
    if "429" in text or "resource_exhausted" in text or "quota" in text:
        return "quota"
    if ("503" in text or "unavailable" in text or "overloaded" in text or "high demand" in text
            or "504" in text or "deadline" in text or "timed out" in text or "timeout" in text):
        return "busy"   # v1.7.0: 504 / estouro de prazo = servidor sobrecarregado, não tenta de novo já
    if "404" in text or "not_found" in text or "no longer available" in text:
        return "gone"
    return "other"


def is_deep_request(utterance: str) -> bool:
    """Pedido que merece o modelo forte (planejar, analisar, código, a fundo)."""
    text = normalize(utterance or "")
    if not text:
        return False
    if _DEEP_HINTS.search(text):
        return True
    # Pedido longo de verdade costuma ser problema para resolver, não papo.
    return len(text.split()) >= 28


class ModelRouter:
    def __init__(
        self,
        fast_model: str = DEFAULT_FAST_MODEL,
        deep_models: Iterable[str] = DEFAULT_DEEP_MODELS,
        *,
        deep_enabled: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.fast_model = (fast_model or DEFAULT_FAST_MODEL).replace("models/", "")
        self.deep_models = tuple(m.replace("models/", "") for m in deep_models if m)
        self.deep_enabled = deep_enabled
        self._clock = clock
        self._penalty: dict[str, float] = {}
        self._lock = threading.Lock()

    def available(self, model: str) -> bool:
        with self._lock:
            until = self._penalty.get(model, 0.0)
        return self._clock() >= until

    def mark_failure(self, model: str, exc: BaseException | str) -> str:
        kind = classify_failure(exc)
        with self._lock:
            self._penalty[model] = self._clock() + PENALTY_SECONDS[kind]
        return kind

    def mark_success(self, model: str) -> None:
        with self._lock:
            self._penalty.pop(model, None)

    def candidates(self, utterance: str, *, force_deep: bool = False) -> list[str]:
        """Modelos a tentar, em ordem; o rápido fica sempre como última rede."""
        order: list[str] = []
        if self.deep_enabled and (force_deep or is_deep_request(utterance)):
            order.extend(m for m in self.deep_models if self.available(m))
        if self.fast_model not in order:
            order.append(self.fast_model)
        return order

    def status_text(self) -> str:
        now = self._clock()
        with self._lock:
            blocked = [m for m, until in self._penalty.items() if until > now]
        return f"rápido={self.fast_model}; fortes={len(self.deep_models) - len([m for m in blocked if m in self.deep_models])}/{len(self.deep_models)} disponíveis"
