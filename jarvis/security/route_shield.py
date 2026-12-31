"""Blindagem de rotas anti-inspeção, anti-enumeração e anti-injeções HTTP."""

from __future__ import annotations

import re
from urllib.parse import unquote

from jarvis.security import audit_chain

_PROBE_PATH_RE = re.compile(
    r"(?:^|/)(?:\.env(?:\.[^/]*)?|\.git(?:/|$)|\.svn|\.htaccess|wp-admin|wp-login|phpmyadmin|phpinfo|"
    r"admin(?:/|$)|debug(?:/|$)|swagger|openapi|api-docs|graphql|metrics|actuator|server-status|"
    r"robots\.txt|sitemap\.xml|console(?:/|$)|shell(?:/|$)|cgi-bin(?:/|$)|etc/passwd|win\.ini)",
    re.I,
)

_TRAVERSAL_RE = re.compile(r"(?:\.\.[/\\]|[/\\]\.\.|\x00|%00|%2e%2e|%252e|\\)", re.I)

_INJECTION_QUERY_RE = re.compile(
    r"(?:<\s*script\b|javascript:|onerror\s*=|onload\s*=|"
    r"\bunion\s+(?:all\s+)?select\b|\bdrop\s+table\b|\binformation_schema\b|"
    r";\s*(?:cmd|powershell|bash|sh|curl|wget)\b|\$\(|`[^`]+`)",
    re.I,
)

HARDENED_EXTRA_HEADERS: dict[str, str] = {
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "X-Permitted-Cross-Domain-Policies": "none",
    "X-Download-Options": "noopen",
}


def inspect_request_path(raw_path: str, *, client: str = "local") -> tuple[bool, str]:
    """Retorna (bloqueado, motivo) para tentativas de enumeração, traversal ou injeção."""
    raw = raw_path or "/"
    decoded = unquote(raw)
    decoded_twice = unquote(decoded)
    for candidate in (raw, decoded, decoded_twice):
        if _TRAVERSAL_RE.search(candidate):
            audit_chain.log_security_event("http_route_shield", "blocked", risk="alto", detail=f"traversal:{client}:{raw[:120]}")
            return True, "traversal"
        path_only = candidate.split("?", 1)[0]
        if _PROBE_PATH_RE.search(path_only):
            audit_chain.log_security_event("http_route_shield", "blocked", risk="medio", detail=f"probe:{client}:{path_only[:120]}")
            return True, "probe"
        if _INJECTION_QUERY_RE.search(candidate):
            audit_chain.log_security_event("http_route_shield", "blocked", risk="alto", detail=f"injection:{client}:{raw[:120]}")
            return True, "injection"
    return False, ""
