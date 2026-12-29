"""Executor seguro de suítes de testes automatizados (pytest, unittest, npm test)."""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jarvis.services.pc_tools import ambiente_sem_segredos, redact
from jarvis.workspace.models import TestSuiteResult

logger = logging.getLogger(__name__)

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_PASSED_RE = re.compile(r"(\d+)\s+passed", re.I)
_FAILED_RE = re.compile(r"(\d+)\s+(?:failed|errors?)", re.I)
_SKIPPED_RE = re.compile(r"(\d+)\s+skipped", re.I)
_UNITTEST_RE = re.compile(r"Ran\s+(\d+)\s+tests?", re.I)


def detect_test_command(project_dir: Path) -> tuple[str, list[str]] | None:
    """Detecta automaticamente o runner oficial de testes do projeto (sem comandos arbitrários)."""
    if not project_dir.is_dir():
        return None

    venv_py = project_dir / ".venv" / "Scripts" / "python.exe"
    py_exe = str(venv_py) if venv_py.is_file() else sys.executable

    has_pytest_files = (project_dir / "pytest.ini").is_file() or (project_dir / "tests").is_dir()
    if has_pytest_files:
        return "pytest", [py_exe, "-m", "pytest", "-q", "--tb=short"]

    pkg_json = project_dir / "package.json"
    if pkg_json.is_file():
        try:
            scripts = (json.loads(pkg_json.read_text(encoding="utf-8") or "{}")).get("scripts") or {}
            if isinstance(scripts, dict) and scripts.get("test") and "no test specified" not in str(scripts["test"]).lower():
                npm = shutil.which("npm.cmd") or shutil.which("npm")
                if npm:
                    return "npm test", [npm, "test"]
        except (OSError, ValueError):
            pass

    if any(project_dir.glob("test_*.py")):
        return "unittest", [py_exe, "-m", "unittest", "discover", "-v"]
    return None


def parse_test_counts(output: str, exit_code: int) -> tuple[int, int, int]:
    """Extrai (passed, failed, skipped) da saída do pytest/unittest/npm."""
    text = output or ""
    passed = sum(int(m.group(1)) for m in _PASSED_RE.finditer(text))
    failed = sum(int(m.group(1)) for m in _FAILED_RE.finditer(text))
    skipped = sum(int(m.group(1)) for m in _SKIPPED_RE.finditer(text))
    if passed == 0 and failed == 0:
        if m := _UNITTEST_RE.search(text):
            total = int(m.group(1))
            if exit_code == 0:
                passed = total
            else:
                failed = max(1, total)
    return passed, failed, skipped


def run_project_tests(
    project_dir: str | Path,
    *,
    timeout: float = 180.0,
    runner: Callable[..., Any] = subprocess.run,
) -> TestSuiteResult:
    """Executa a suíte de testes do projeto em ambiente sem segredos e devolve resumo estruturado."""
    path = Path(project_dir)
    name = path.name or str(path)
    detected = detect_test_command(path)
    if detected is None:
        return TestSuiteResult(
            project_name=name,
            runner="nenhum",
            passed=0,
            failed=0,
            skipped=0,
            duration_s=0.0,
            ok=False,
            summary=f"Não encontrei suíte de testes configurada em {name}.",
        )

    runner_label, cmd = detected
    env = ambiente_sem_segredos(manter=("SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "TEMP", "TMP", "USERPROFILE", "HOMEDRIVE", "HOMEPATH"))
    env["PYTHONIOENCODING"] = "utf-8"

    t0 = time.monotonic()
    try:
        proc = runner(
            cmd,
            cwd=str(path),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        dt = round(time.monotonic() - t0, 1)
        return TestSuiteResult(name, runner_label, 0, 1, 0, dt, False, f"A suíte de testes de {name} excedeu o tempo limite ({int(timeout)}s).")
    except OSError as exc:
        dt = round(time.monotonic() - t0, 1)
        return TestSuiteResult(name, runner_label, 0, 1, 0, dt, False, f"Não consegui iniciar {runner_label} em {name}: {exc}.")

    dt = round(time.monotonic() - t0, 1)
    combined = redact(((proc.stdout or "") + "\n" + (proc.stderr or "")).strip())
    tail = "\n".join(combined.splitlines()[-12:])
    passed, failed, skipped = parse_test_counts(combined, int(proc.returncode))
    ok = int(proc.returncode) == 0

    if ok:
        skip_txt = f", {skipped} ignorado(s)" if skipped else ""
        cnt_txt = f"{passed} teste(s) passaram{skip_txt}" if passed else "suíte aprovada"
        summary = f"Suíte de {name} ({runner_label}) 100% verde em {dt}s: {cnt_txt}."
    else:
        det = f"{failed} falha(s)" + (f" e {passed} aprovado(s)" if passed else "")
        summary = f"A suíte de {name} ({runner_label}) terminou com erro em {dt}s ({det})."

    return TestSuiteResult(name, runner_label, passed, failed, skipped, dt, ok, summary, tail)
