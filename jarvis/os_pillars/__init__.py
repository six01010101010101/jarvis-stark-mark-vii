"""Os 4 Pilares do Jarvis OS local (SQL distribuído em 4 grupos harmônicos)."""

from jarvis.os_pillars.dynamic_ethics import DynamicEthicsEngine
from jarvis.os_pillars.fast_web_intel import FastWebIntelService
from jarvis.os_pillars.os_orchestrator import JarvisOSPillars, get_os_dashboard, handle_os_action, handle_os_media
from jarvis.os_pillars.permission_gate import PermissionGateService
from jarvis.os_pillars.pillar_schema import ensure_pillar_schema, get_pillar_distribution
from jarvis.os_pillars.visual_memory import VisualAvatarMemory

__all__ = [
    "DynamicEthicsEngine",
    "FastWebIntelService",
    "JarvisOSPillars",
    "PermissionGateService",
    "VisualAvatarMemory",
    "ensure_pillar_schema",
    "get_os_dashboard",
    "get_pillar_distribution",
    "handle_os_action",
    "handle_os_media",
]
