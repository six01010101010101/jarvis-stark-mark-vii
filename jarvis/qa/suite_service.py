"""Orquestrador da Suíte QA & Benchmark + gerador de relatório Markdown e cartões da Esfera."""

from __future__ import annotations

import logging
import urllib.request
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis.qa.fallback_audit import run_fallback_audit
from jarvis.qa.gates_audit import run_security_gates_audit
from jarvis.qa.latency_benchmark import run_latency_benchmark
from jarvis.qa.models import LatencySample, QABenchmarkReport, ScenarioResult

logger = logging.getLogger(__name__)


def _render_markdown(report: QABenchmarkReport) -> str:
    lines = [
        f"# Relatório QA & Benchmark — J.A.R.V.I.S. ({report.generated_at})",
        "",
        f"**Score Geral:** `{report.total_passed}/{report.total_checks}` ({report.pass_rate_pct:.1f}%)",
        "",
        "## 1. Benchmark de Latência",
        "| Componente | Modelo | TTFT (ms) | Total (ms) | SLO (ms) | Status | Detalhe |",
        "|---|---|---:|---:|---:|---|---|",
    ]
    for s in report.latency_samples:
        ttft = f"{s.ttft_ms:.1f}" if s.ttft_ms is not None else "—"
        lines.append(f"| {s.target} | {s.model} | {ttft} | {s.total_ms:.1f} | {s.slo_ms:.0f} | {'PASS' if s.ok else 'FAIL'} | {s.detail} |")

    lines += ["", "## 2. Matriz de Fallback & Roteamento de Modelos", "| ID | Cenário | Esperado | Obtido | Status |", "|---|---|---|---|---|"]
    for sc in report.fallback_scenarios:
        lines.append(f"| {sc.scenario_id} | {sc.description} | {sc.expected} | {sc.actual} | {'PASS' if sc.passed else 'FAIL'} |")

    lines += ["", "## 3. Auditoria dos Gates de Segurança (Allowlist + Trava)", "| ID | Cenário | Esperado | Obtido | Status |", "|---|---|---|---|---|"]
    for sc in report.gate_scenarios:
        lines.append(f"| {sc.scenario_id} | {sc.description} | {sc.expected} | {sc.actual} | {'PASS' if sc.passed else 'FAIL'} |")
    return "\n".join(lines) + "\n"


def _save_report(markdown: str, output_dir: Path | None) -> str:
    base = output_dir or (Path(__file__).resolve().parents[2] / "cerebro" / "arquivos")
    try:
        base.mkdir(parents=True, exist_ok=True)
        path = base / f"relatorio-qa-{datetime.now():%Y%m%d-%H%M}.md"
        path.write_text(markdown, encoding="utf-8")
        return str(path)
    except OSError as exc:
        logger.debug("Falha ao salvar relatório QA: %s", exc)
        return ""


class QASuiteService:
    """Executa bateria completa QA (latência, fallback e segurança) e gera relatório."""

    def __init__(
        self,
        *,
        opener: Callable[..., Any] = urllib.request.urlopen,
        output_dir: Path | None = None,
        check_services: bool = True,
    ) -> None:
        self._opener = opener
        self._output_dir = output_dir
        self._check_services = check_services

    def run_all(self, *, ollama_url: str = "") -> QABenchmarkReport:
        latency = run_latency_benchmark(ollama_url=ollama_url, check_services=self._check_services, opener=self._opener)
        fallbacks = run_fallback_audit()
        gates = run_security_gates_audit()

        lat_ok = sum(1 for x in latency if x.ok)
        fb_ok = sum(1 for x in fallbacks if x.passed)
        gate_ok = sum(1 for x in gates if x.passed)
        total_checks = len(latency) + len(fallbacks) + len(gates)
        total_passed = lat_ok + fb_ok + gate_ok
        rate = round((100.0 * total_passed / total_checks), 1) if total_checks else 0.0

        ollama_s = next((s for s in latency if s.target.startswith("Ollama Local")), None)
        ollama_txt = (
            f"Ollama local respondeu a 1ª frase em {ollama_s.ttft_ms:.0f} ms"
            if ollama_s and ollama_s.ttft_ms is not None
            else "Ollama local indisponível nesta medição"
        )

        report = QABenchmarkReport(
            generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            latency_samples=latency,
            fallback_scenarios=fallbacks,
            gate_scenarios=gates,
            total_passed=total_passed,
            total_checks=total_checks,
            pass_rate_pct=rate,
        )
        saved = _save_report(_render_markdown(report), self._output_dir)
        report.saved_report_path = saved
        fname = Path(saved).name if saved else "memória"

        report.spoken_summary = (
            f"Auditoria QA concluída: {total_passed} de {total_checks} verificações aprovadas ({rate:.0f}%). "
            f"{ollama_txt}. Fallback de modelos: {fb_ok} de {len(fallbacks)} OK. "
            f"Gates de segurança e allowlist: {gate_ok} de {len(gates)} OK. "
            f"Relatório completo salvo em {fname}."
        )
        report.cards = self._build_cards(latency, fallbacks, gates, ollama_s, total_passed, total_checks, rate)
        return report

    @staticmethod
    def _build_cards(
        latency: list[LatencySample],
        fallbacks: list[ScenarioResult],
        gates: list[ScenarioResult],
        ollama_s: LatencySample | None,
        total_passed: int,
        total_checks: int,
        rate: float,
    ) -> list[dict[str, str]]:
        fb_ok = sum(1 for x in fallbacks if x.passed)
        gate_ok = sum(1 for x in gates if x.passed)
        return [
            {
                "nome": "Score QA Jarvis",
                "valor": f"{rate:.0f}%",
                "detalhe": f"{'▲' if total_passed == total_checks else '▼'} {total_passed}/{total_checks} cenários aprovados",
                "icone": "ia" if total_passed == total_checks else "alerta",
            },
            {
                "nome": "Latência Ollama Local",
                "valor": f"{ollama_s.ttft_ms:.0f} ms" if ollama_s and ollama_s.ttft_ms is not None else "Offline",
                "detalhe": ollama_s.detail if ollama_s else f"{sum(1 for x in latency if x.ok)}/{len(latency)} probes OK",
                "icone": "ia" if ollama_s and ollama_s.ok else "alerta",
            },
            {
                "nome": "Fallback de Modelos",
                "valor": f"{fb_ok}/{len(fallbacks)}",
                "detalhe": "▲ 429, 503, 404, 3B/7B e <think>" if fb_ok == len(fallbacks) else "▼ falha em cenário",
                "icone": "ia" if fb_ok == len(fallbacks) else "alerta",
            },
            {
                "nome": "Gates Allowlist/Trava",
                "valor": f"{gate_ok}/{len(gates)}",
                "detalhe": "▲ .env, evolution, NTFS e Allowlist" if gate_ok == len(gates) else "▼ alerta de segurança",
                "icone": "ia" if gate_ok == len(gates) else "alerta",
            },
        ]
