"""Suíte de QA & Benchmark do J.A.R.V.I.S.: latência local, fallback de modelos e gates de segurança."""

from __future__ import annotations

from jarvis.qa.fallback_audit import run_fallback_audit
from jarvis.qa.gates_audit import run_security_gates_audit
from jarvis.qa.latency_benchmark import run_latency_benchmark
from jarvis.qa.models import LatencySample, QABenchmarkReport, ScenarioResult
from jarvis.qa.suite_service import QASuiteService

__all__ = [
    "LatencySample",
    "QABenchmarkReport",
    "QASuiteService",
    "ScenarioResult",
    "run_fallback_audit",
    "run_latency_benchmark",
    "run_security_gates_audit",
]
