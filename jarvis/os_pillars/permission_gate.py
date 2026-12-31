"""Pilar 4: Governança de Permissões para Ações Perigosas ligada à auditoria SHA-256."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jarvis.os_pillars.pillar_schema import connect_os_db, ensure_pillar_schema
from jarvis.security import audit_chain
from jarvis.security.prompt_shield import inspect_external_text
from jarvis.services import command_policy as cp


class PermissionGateService:
    """Grupo SQL 4: avalia risco, trava ações perigosas até permissão e audita tudo."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = ensure_pillar_schema(db_path)

    def evaluate_and_register(self, action_key: str, command_or_target: str) -> dict[str, Any]:
        safe_action = inspect_external_text(action_key.strip()[:80]).sanitized or "acao"
        safe_target = inspect_external_text(command_or_target.strip()[:400]).sanitized
        if not safe_target:
            raise ValueError("Descreva o comando ou alvo para avaliação de permissão.")

        pol = cp.evaluate_shell_command(safe_target)
        tier, reason = pol.level, pol.reason
        if tier == cp.BLOCKED:
            risk, decision = "blocked", "blocked"
        elif tier == cp.CONFIRM_HIGH:
            risk, decision = "high", "pending"
        elif tier == cp.CONFIRM_LOW:
            risk, decision = "confirm", "pending"
        else:
            risk, decision = "safe", "approved"

        with connect_os_db(self.db_path) as con:
            cur = con.execute(
                """INSERT INTO os_permission_grants
                   (action_key, risk_level, target_summary, decision, reason, resolved_at)
                   VALUES (?, ?, ?, ?, ?, CASE WHEN ? IN ('approved', 'blocked') THEN datetime('now','localtime') ELSE '' END)""",
                (safe_action, risk, safe_target, decision, reason, decision),
            )
            grant_id = int(cur.lastrowid)

        audit_chain.log_security_event(
            safe_action,
            f"permission_{decision}",
            risk=risk,
            detail=f"{safe_target[:160]} ({reason})",
        )
        return {
            "ok": True,
            "id": grant_id,
            "action_key": safe_action,
            "risk_level": risk,
            "decision": decision,
            "needs_permission": decision == "pending",
            "blocked": decision == "blocked",
            "reason": reason,
        }

    def resolve_permission(self, grant_id: int, approve: bool) -> dict[str, Any]:
        with connect_os_db(self.db_path) as con:
            row = con.execute(
                "SELECT id, action_key, risk_level, target_summary, decision FROM os_permission_grants WHERE id = ?",
                (int(grant_id),),
            ).fetchone()
            if not row:
                raise ValueError("Solicitação de permissão não encontrada.")
            if row["decision"] == "blocked":
                raise ValueError("Ação bloqueada pela política de segurança nunca pode ser aprovada.")
            new_decision = "approved" if approve else "denied"
            con.execute(
                "UPDATE os_permission_grants SET decision = ?, resolved_at = datetime('now', 'localtime') WHERE id = ?",
                (new_decision, int(grant_id)),
            )
        audit_chain.log_security_event(
            row["action_key"],
            f"permission_{new_decision}",
            risk=row["risk_level"],
            detail=f"grant#{grant_id}: {row['target_summary'][:140]}",
        )
        return {"ok": True, "id": int(grant_id), "decision": new_decision}

    def list_grants(self, limit: int = 10) -> list[dict[str, Any]]:
        with connect_os_db(self.db_path) as con:
            rows = con.execute(
                "SELECT id, action_key, risk_level, target_summary, decision, reason, created_at, resolved_at "
                "FROM os_permission_grants ORDER BY id DESC LIMIT ?",
                (max(1, min(limit, 30)),),
            ).fetchall()
        return [dict(r) for r in rows]
