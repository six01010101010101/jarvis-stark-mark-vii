"""Memória compartilhada entre Jarvis, Claude Code, Gemini, n8n e Central.

v1.4.0:
- o texto passa pelo filtro de segredos antes de sair do Jarvis (a memória
  compartilhada nunca guarda senha, chave, token ou código);
- n8n desligado não perde o registro: grava direto no CONTEXTO.md e no
  eventos.jsonl locais (mesmo formato da bridge) e avisa o que ligar;
- o contexto é lido com cache curto (o arquivo é lido antes de cada conversa
  sem custar disco a cada frase).
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_MEMORY_WEBHOOK = "http://127.0.0.1:5678/webhook/memoria-compartilhada"
WEBHOOK_TIMEOUT_SECONDS = 8
_CACHE_TTL_SECONDS = 30.0
_cache_lock = threading.Lock()
_cache: dict[str, object] = {"at": 0.0, "path": "", "mtime": 0.0, "text": ""}


def _desktop_candidates() -> list[Path]:
    home = Path.home()
    names = ("Área de Trabalho", "Area de Trabalho", "Desktop")
    roots = [home / "OneDrive", home]
    return [root / name for root in roots for name in names]


def shared_context_path() -> Path:
    configured = os.getenv("MEMORIA_COMPARTILHADA_PATH")
    if configured:
        return Path(configured)
    from jarvis.paths import central_ken_dir

    central = central_ken_dir() / "memoria-compartilhada" / "CONTEXTO.md"
    if central.exists() or central.parent.parent.is_dir():
        return central
    for desktop in _desktop_candidates():
        candidate = desktop / "Central-Ken" / "memoria-compartilhada" / "CONTEXTO.md"
        if candidate.exists():
            return candidate
    for desktop in _desktop_candidates():
        if desktop.exists():
            return desktop / "Central-Ken" / "memoria-compartilhada" / "CONTEXTO.md"
    return Path.home() / "Desktop" / "Central-Ken" / "memoria-compartilhada" / "CONTEXTO.md"


def read_shared_context(limit: int = 12000, *, use_cache: bool = True) -> str:
    """Conteúdo do CONTEXTO.md (final do arquivo, até ``limit`` caracteres)."""
    path = shared_context_path()
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return ""
    now = time.monotonic()
    with _cache_lock:
        if (
            use_cache and _cache["path"] == str(path) and _cache["mtime"] == mtime
            and now - float(_cache["at"]) < _CACHE_TTL_SECONDS
        ):
            text = str(_cache["text"])
            return text[-limit:].strip()
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return ""
    with _cache_lock:
        _cache.update(at=now, path=str(path), mtime=mtime, text=text)
    return text[-limit:].strip()


def _redact(texto: str) -> str:
    try:
        from jarvis.security.security_guard import SecurityGuard

        return SecurityGuard.redact_secrets(texto)
    except Exception:  # noqa: BLE001 - o filtro nunca pode derrubar o registro
        return texto


RECENT_DUPLICATE_SECONDS = 180


def _recently_saved(target: Path, texto: str, origem: str, *, now: datetime | None = None) -> bool:
    """A mesma linha já foi gravada há pouco (pela bridge, via n8n)?

    v1.5.1: se o n8n repassou o registro para a bridge e depois falhou numa
    etapa seguinte (ex.: Supabase) ou demorou além do timeout, a reserva
    local gravava a MESMA linha de novo. Aqui ela confere as últimas linhas.
    """
    try:
        with target.open("rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - 16384))
            tail = fh.read().decode("utf-8", errors="ignore").splitlines()[-40:]
    except OSError:
        return False
    suffix = f"] [{origem}] {texto}".strip()
    current = now or datetime.now()
    for line in reversed(tail):
        line = line.strip()
        if not line.endswith(suffix) or not line.startswith("- ["):
            continue
        try:
            when = datetime.strptime(line[3:22], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        if abs((current - when).total_seconds()) <= RECENT_DUPLICATE_SECONDS:
            return True
    return False


def save_locally(texto: str, origem: str = "jarvis", *, path: Path | None = None) -> bool:
    """Grava no CONTEXTO.md + eventos.jsonl locais (formato da bridge)."""
    target = path or shared_context_path()
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if target.exists() and _recently_saved(target, texto, origem):
        logger.info("Memória compartilhada: a bridge já tinha gravado este registro; não duplico.")
        with _cache_lock:
            _cache["at"] = 0.0
        return True
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(f"\n- [{stamp}] [{origem}] {texto}")
        events = target.parent / "eventos.jsonl"
        with events.open("a", encoding="utf-8") as fh:
            fh.write("\n" + json.dumps({"data": stamp, "texto": texto, "origem": origem}, ensure_ascii=False))
    except OSError as exc:
        logger.warning("Não consegui gravar a memória compartilhada local: %s", exc)
        return False
    with _cache_lock:
        _cache["at"] = 0.0
    return True


def register_shared_memory(
    texto: str, origem: str = "jarvis", *, opener=None, local_fallback: bool = True,
) -> str:
    texto = _redact(" ".join(str(texto or "").split()))
    if not texto:
        return "O que o senhor quer guardar na memória compartilhada?"
    payload = json.dumps({"texto": texto, "origem": origem}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        os.getenv("MEMORIA_COMPARTILHADA_WEBHOOK", DEFAULT_MEMORY_WEBHOOK),
        data=payload,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(request, timeout=WEBHOOK_TIMEOUT_SECONDS) as response:
            raw = response.read().decode("utf-8") or "{}"
        try:
            data = json.loads(raw)
        except ValueError:
            data = {}
        if isinstance(data, list) and data:
            data = data[0]
        if isinstance(data, dict) and data.get("ok") is False:
            logger.warning("n8n respondeu ok=false ao registrar memória compartilhada.")
        with _cache_lock:
            _cache["at"] = 0.0
        return "Guardado na memória compartilhada das suas IAs."
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        logger.warning("Webhook da memória compartilhada indisponível: %s", exc)
    if local_fallback and save_locally(texto, origem):
        return (
            "O n8n não respondeu, então guardei direto no arquivo da memória compartilhada aqui no PC. "
            "Para ir também pro Supabase, ligue o Docker Desktop com o n8n."
        )
    return "Não consegui registrar na memória compartilhada. Confira o Docker Desktop e o n8n."
