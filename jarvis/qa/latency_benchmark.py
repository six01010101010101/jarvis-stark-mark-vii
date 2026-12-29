"""Benchmark real de latência: Ollama local (TTFT e total), motor determinístico e serviços."""

from __future__ import annotations

import logging
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from jarvis.qa.models import LatencySample
from jarvis.services.fact_grounder import try_exact_calculation
from jarvis.services.ollama_optimizer import DEFAULT_NUM_CTX, ollama_stream_chat
from jarvis.services.ollama_routing import FAST_MODEL, list_installed_models

logger = logging.getLogger(__name__)
_DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"


def _probe_http(name: str, url: str, opener: Callable[..., Any], slo_ms: float = 500.0) -> LatencySample:
    t0 = time.monotonic()
    try:
        with opener(urllib.request.Request(url, method="GET"), timeout=2.0) as resp:
            code = int(getattr(resp, "status", 200) or 200)
        ms = round((time.monotonic() - t0) * 1000, 1)
        return LatencySample(name, "http", ms, ms, slo_ms, code < 500 and ms <= slo_ms, f"HTTP {code}")
    except urllib.error.HTTPError as exc:
        ms = round((time.monotonic() - t0) * 1000, 1)
        return LatencySample(name, "http", ms, ms, slo_ms, exc.code < 500 and ms <= slo_ms, f"HTTP {exc.code}")
    except Exception as exc:
        ms = round((time.monotonic() - t0) * 1000, 1)
        return LatencySample(name, "http", None, ms, slo_ms, False, f"offline ({type(exc).__name__})")


def _bench_deterministic_math() -> LatencySample:
    t0 = time.monotonic()
    ans = try_exact_calculation("quanto e 15% de 2400")
    ms = round((time.monotonic() - t0) * 1000, 2)
    ok = bool(ans and "360" in ans and ms <= 50.0)
    return LatencySample("Motor Matemático Local", "deterministico", ms, ms, 50.0, ok, ans or "sem resposta")


def _bench_command_registry() -> LatencySample:
    from jarvis.commands import build_registry

    reg = build_registry()
    t0 = time.monotonic()
    cmd = reg.find("quanto ta a passagem para o rio amanha")
    ms = round((time.monotonic() - t0) * 1000, 2)
    ok = cmd is not None and ms <= 60.0
    return LatencySample("Despacho de Comandos", "registry", ms, ms, 60.0, ok, cmd.name if cmd else "não encontrado")


def _bench_ollama_model(
    base_url: str,
    model: str,
    *,
    slo_ttft_ms: float = 1500.0,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> LatencySample:
    """Mede TTFT (1ª frase falável) e tempo total de inferência no Ollama local."""
    t0 = time.monotonic()
    first_ms: list[float] = []

    def _on_first(_sentence: str) -> None:
        if not first_ms:
            first_ms.append(round((time.monotonic() - t0) * 1000, 1))

    try:
        msg = ollama_stream_chat(
            base_url,
            model,
            [
                {"role": "system", "content": "Responda em uma frase curta em português."},
                {"role": "user", "content": "Diga apenas: sistemas operacionais e prontos."},
            ],
            timeout=25.0,
            num_ctx=DEFAULT_NUM_CTX,
            num_predict=48,
            temperature=0.1,
            on_first_sentence=_on_first,
            opener=opener,
        )
        total_ms = round((time.monotonic() - t0) * 1000, 1)
        ttft = first_ms[0] if first_ms else total_ms
        text = str(msg.get("content") or "").strip()
        ok = bool(text) and ttft <= slo_ttft_ms
        return LatencySample(f"Ollama Local ({model})", model, ttft, total_ms, slo_ttft_ms, ok, f"1ª frase {ttft:.0f}ms | total {total_ms:.0f}ms")
    except Exception as exc:
        total_ms = round((time.monotonic() - t0) * 1000, 1)
        return LatencySample(f"Ollama Local ({model})", model, None, total_ms, slo_ttft_ms, False, f"falhou: {type(exc).__name__}")


def run_latency_benchmark(
    *,
    ollama_url: str = "",
    check_services: bool = True,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> list[LatencySample]:
    """Executa bateria de latência real (determinístico, registry, Ollama local e serviços)."""
    samples: list[LatencySample] = [_bench_deterministic_math(), _bench_command_registry()]
    base = (ollama_url or os.getenv("OLLAMA_URL") or _DEFAULT_OLLAMA_URL).strip()
    installed = list_installed_models(base, opener=opener, timeout=1.5, force=True)

    if installed:
        target = FAST_MODEL if FAST_MODEL in installed else installed[0]
        # 1ª medição de aquecimento + medição real (evita falso alarme em carga fria)
        first = _bench_ollama_model(base, target, slo_ttft_ms=1500.0, opener=opener)
        if not first.ok and first.ttft_ms is not None:
            second = _bench_ollama_model(base, target, slo_ttft_ms=1500.0, opener=opener)
            samples.append(second)
        else:
            samples.append(first)
    else:
        samples.append(LatencySample("Ollama Local", FAST_MODEL, None, 0.0, 1500.0, False, "Ollama offline ou sem modelos"))

    if check_services:
        for name, url in (
            ("Hub LiteLLM (4000)", "http://127.0.0.1:4000/health"),
            ("n8n Automação (5678)", "http://127.0.0.1:5678/healthz"),
            ("Agência IA (5680)", "http://127.0.0.1:5680/health"),
            ("Pixel Agents (3100)", "http://127.0.0.1:3100/"),
        ):
            samples.append(_probe_http(name, url, opener=opener))
    return samples
