"""Trilha de auditoria criptográfica (Hash-Chain SHA-256 tamper-evident, zero segredos)."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import threading
from typing import Any

from jarvis.security.security_guard import SecurityGuard

DEFAULT_AUDIT_LOG = Path(__file__).resolve().parents[2] / "logs" / "security-audit.jsonl"
GENESIS_HASH = "0" * 64


class AuditChain:
    """Registra eventos de segurança encadeados por SHA-256; qualquer adulteração é detectável."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or DEFAULT_AUDIT_LOG
        self._lock = threading.Lock()

    @staticmethod
    def _compute_hash(entry_without_hash: dict[str, Any]) -> str:
        canonical = json.dumps(entry_without_hash, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _last_hash(self) -> str:
        if not self._path.is_file():
            return GENESIS_HASH
        try:
            lines = [ln for ln in self._path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
            if not lines:
                return GENESIS_HASH
            return str(json.loads(lines[-1]).get("hash") or GENESIS_HASH)
        except Exception:
            return GENESIS_HASH

    def record(self, action: str, decision: str, *, risk: str = "baixo", detail: str = "") -> dict[str, Any]:
        """Grava um evento higienizado (nunca armazena segredos) encadeado ao hash anterior."""
        safe_detail = SecurityGuard.redact_secrets((detail or "")[:240])
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            prev = self._last_hash()
            payload = {
                "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "action": (action or "")[:80],
                "decision": (decision or "")[:32],
                "risk": (risk or "baixo")[:24],
                "detail": safe_detail,
                "prev_hash": prev,
            }
            entry = {**payload, "hash": self._compute_hash(payload)}
            with self._path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            return entry

    def verify_chain(self) -> tuple[bool, int, str]:
        """Valida toda a cadeia SHA-256. Retorna (integra, total_eventos, motivo_erro)."""
        if not self._path.is_file():
            return True, 0, ""
        lines = [ln for ln in self._path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
        expected_prev = GENESIS_HASH
        for idx, raw in enumerate(lines, 1):
            try:
                entry = json.loads(raw)
            except ValueError:
                return False, idx - 1, f"linha {idx}: JSON corrompido"
            if entry.get("prev_hash") != expected_prev:
                return False, idx - 1, f"linha {idx}: prev_hash adulterado"
            stored_hash = str(entry.get("hash") or "")
            base = {k: v for k, v in entry.items() if k != "hash"}
            if self._compute_hash(base) != stored_hash:
                return False, idx - 1, f"linha {idx}: hash inválido (registro alterado)"
            expected_prev = stored_hash
        return True, len(lines), ""


_default_chain = AuditChain()


def log_security_event(action: str, decision: str, *, risk: str = "baixo", detail: str = "") -> dict[str, Any]:
    return _default_chain.record(action, decision, risk=risk, detail=detail)
