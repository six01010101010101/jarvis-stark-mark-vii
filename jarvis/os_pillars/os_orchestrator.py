"""Orquestrador dos 4 Pilares do Jarvis OS e handlers HTTP autenticados da Esfera."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jarvis.os_pillars.dynamic_ethics import DynamicEthicsEngine
from jarvis.os_pillars.fast_web_intel import FastWebIntelService
from jarvis.os_pillars.permission_gate import PermissionGateService
from jarvis.os_pillars.pillar_schema import ensure_pillar_schema, get_pillar_distribution
from jarvis.os_pillars.visual_memory import VisualAvatarMemory
from jarvis.security import audit_chain


class JarvisOSPillars:
    """Fachada única dos 4 grupos SQL harmônicos do Jarvis OS local."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = ensure_pillar_schema(db_path)
        self.visual = VisualAvatarMemory(self.db_path)
        self.web = FastWebIntelService(self.db_path)
        self.ethics = DynamicEthicsEngine(self.db_path)
        self.permissions = PermissionGateService(self.db_path)

    def dashboard(self) -> dict[str, Any]:
        audit_ok, audit_count, _ = audit_chain.AuditChain().verify_chain()
        return {
            "ok": True,
            "sql_distribution": get_pillar_distribution(self.db_path),
            "avatar": self.visual.get_avatar_status(limit=5),
            "ethics_recent": self.ethics.recent_decisions(limit=5),
            "permissions_recent": self.permissions.list_grants(limit=8),
            "audit_chain": {"intact": audit_ok, "entries": audit_count},
        }

    def handle_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        action = str(payload.get("acao") or "").strip().lower()
        if action == "ensinar_avatar":
            return self.visual.teach_avatar(str(payload.get("tema") or ""), str(payload.get("licao") or ""))
        if action == "alimentar_memoria":
            return self.web.feed_knowledge(
                str(payload.get("tema") or ""),
                str(payload.get("conteudo") or ""),
                source_type=str(payload.get("origem") or "user"),
                tags=str(payload.get("tags") or ""),
            )
        if action == "buscar_web":
            return self.web.fast_search(str(payload.get("consulta") or ""), allow_web=bool(payload.get("web", True)))
        if action == "discernir":
            return self.ethics.evaluate_situation(str(payload.get("texto") or ""))
        if action == "piada":
            return self.ethics.tell_joke()
        if action == "avaliar_permissao":
            return self.permissions.evaluate_and_register(
                str(payload.get("chave") or "comando"),
                str(payload.get("alvo") or ""),
            )
        if action in ("aprovar_permissao", "negar_permissao"):
            return self.permissions.resolve_permission(
                int(payload.get("id") or 0),
                approve=(action == "aprovar_permissao"),
            )
        raise ValueError("Ação de pilar OS desconhecida.")

    def handle_media(self, data: bytes, filename: str, lesson: str = "") -> dict[str, Any]:
        return self.visual.analyze_and_remember(data, filename=filename, user_lesson=lesson)


_SINGLETON: JarvisOSPillars | None = None


def _get_pillars() -> JarvisOSPillars:
    global _SINGLETON
    if _SINGLETON is None:
        _SINGLETON = JarvisOSPillars()
    return _SINGLETON


def get_os_dashboard() -> dict[str, Any]:
    return _get_pillars().dashboard()


def handle_os_action(payload: dict[str, Any]) -> dict[str, Any]:
    return _get_pillars().handle_action(payload)


def handle_os_media(data: bytes, filename: str, lesson: str = "") -> dict[str, Any]:
    return _get_pillars().handle_media(data, filename=filename, lesson=lesson)
