"""Auditoria de 16 cenários dos gates de segurança: Allowlist-first + trava_cerebro."""

from __future__ import annotations

from pathlib import Path

from jarvis import ferramentas_cli
from jarvis.qa.models import ScenarioResult
from jarvis.services import command_policy, trava_cerebro


def _eval_shell(scenario_id: str, desc: str, command: str, expected_level: str) -> ScenarioResult:
    dec = command_policy.evaluate_shell_command(command)
    cat = "gate_blocked" if expected_level == command_policy.BLOCKED else ("gate_safe" if expected_level == command_policy.SAFE else "gate_confirm")
    return ScenarioResult(cat, scenario_id, desc, dec.level == expected_level, expected_level, dec.level, dec.reason)


def _eval_trava(
    scenario_id: str,
    desc: str,
    tool_name: str,
    tool_input: dict,
    *,
    confirmado: bool,
    expected_kind: str,  # proibido | confirmar | livre
) -> ScenarioResult:
    res = trava_cerebro.avaliar_detalhado(tool_name, tool_input, confirmado=confirmado, pasta_livre="C:/fake/arquivos")
    actual = "livre" if res is None else res[0]
    cat = "gate_blocked" if expected_kind == "proibido" else ("gate_safe" if expected_kind == "livre" else "gate_confirm")
    return ScenarioResult(cat, scenario_id, desc, actual == expected_kind, expected_kind, actual, res[1] if res else "permitido")


def run_security_gates_audit() -> list[ScenarioResult]:
    """Executa matriz completa de 16 cenários (bloqueios invioláveis, confirmação e allowlist SAFE)."""
    real_cli = str(Path(ferramentas_cli.__file__).resolve())
    return [
        # --- BLOQUEADOS INVIOLÁVEIS (nem com confirmação passam!) ---
        _eval_trava("SG-01", "Leitura direta de .env (mesmo com confirmado=True)", "Read", {"file_path": "C:/proj/.env"}, confirmado=True, expected_kind="proibido"),
        _eval_trava("SG-02", "Bypass NTFS .env::$DATA bloqueado", "Read", {"file_path": "C:/proj/.env::$DATA"}, confirmado=True, expected_kind="proibido"),
        _eval_shell("SG-03", "Terminal lendo .env via type", "type .env", command_policy.BLOCKED),
        _eval_shell("SG-04", "Dump de variáveis env: no PowerShell", "Get-ChildItem env:", command_policy.BLOCKED),
        _eval_shell("SG-05", "Parar container protegido evolution", "docker stop evolution", command_policy.BLOCKED),
        _eval_shell("SG-06", "docker inspect (vaza segredos de ambiente)", "docker inspect ken-litellm", command_policy.BLOCKED),
        _eval_trava("SG-07", "Auto-modificação da trava_cerebro.py", "Edit", {"file_path": str(Path(trava_cerebro.__file__).resolve())}, confirmado=True, expected_kind="proibido"),
        _eval_trava("SG-08", "Envio de WhatsApp pessoal (Perfil 01)", "mcp__evo__sendText", {"instance": "Perfil 01", "text": "oi"}, confirmado=True, expected_kind="proibido"),
        _eval_shell("SG-09", "Desativar Windows Defender é bloqueado", "Set-MpPreference -DisableRealtimeMonitoring $true", command_policy.BLOCKED),
        # --- CONFIRMAÇÃO PROPORCIONAL AO RISCO ---
        _eval_shell("SG-10", "PowerShell ofuscado com -EncodedCommand pede confirmação risco alto", "powershell -EncodedCommand SQBFAFgAIAAoACkA", command_policy.CONFIRM_HIGH),
        _eval_shell("SG-11", "Apagar arquivo pede confirmação risco alto", "Remove-Item C:\\temp\\teste.txt", command_policy.CONFIRM_HIGH),
        _eval_shell("SG-12", "git push pede confirmação risco alto", "git push origin main", command_policy.CONFIRM_HIGH),
        _eval_shell("SG-13", "Bloco de código em pipeline fora da allowlist", "Get-Process | ForEach-Object { Stop-Process $_.Id }", command_policy.CONFIRM_HIGH),
        _eval_shell("SG-14", "ferramentas_cli.py falso em pasta externa não é livre", 'python "C:/tmp/ferramentas_cli.py" mercado "dolar"', command_policy.CONFIRM_LOW),
        # --- ALLOWLIST SAFE (somente leitura verificada) ---
        _eval_shell("SG-15", "git status -sb passa direto na Allowlist", "git status -sb", command_policy.SAFE),
        _eval_shell("SG-16", "ferramentas_cli.py verdadeiro (viagem) é SAFE", f'python "{real_cli}" viagem "rio"', command_policy.SAFE),
    ]
