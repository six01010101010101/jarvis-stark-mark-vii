"""Modelos tipados de resultados da Suíte de QA & Benchmark do J.A.R.V.I.S."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class LatencySample:
    """Medição real de latência (TTFT e total) de um componente ou modelo."""

    target: str
    model: str
    ttft_ms: float | None
    total_ms: float
    slo_ms: float
    ok: bool
    detail: str = ""


@dataclass(frozen=True)
class ScenarioResult:
    """Resultado de um cenário determinístico de QA (fallback ou gate de segurança)."""

    category: str  # fallback | gate_blocked | gate_confirm | gate_safe
    scenario_id: str
    description: str
    passed: bool
    expected: str
    actual: str
    detail: str = ""


@dataclass
class QABenchmarkReport:
    """Relatório completo da execução da suíte QA (latência + fallback + segurança)."""

    generated_at: str
    latency_samples: list[LatencySample] = field(default_factory=list)
    fallback_scenarios: list[ScenarioResult] = field(default_factory=list)
    gate_scenarios: list[ScenarioResult] = field(default_factory=list)
    total_passed: int = 0
    total_checks: int = 0
    pass_rate_pct: float = 0.0
    saved_report_path: str = ""
    spoken_summary: str = ""
    cards: list[dict[str, str]] = field(default_factory=list)
