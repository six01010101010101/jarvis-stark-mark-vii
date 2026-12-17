"""Status ao vivo do ambiente do Ken (para o painel da tela e para o agente).

Cada serviço é sondado em paralelo com tempo curto; o resultado fica em cache
para a tela não esperar ninguém. Nada aqui lê ou mostra chaves: só pergunta
"está no ar?" e, para Gemini/Supabase, se há configuração preenchida.
"""

from __future__ import annotations

import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True)
class ServiceState:
    key: str
    label: str
    ok: bool | None          # True no ar, False fora, None desconhecido/opcional
    detail: str
    url: str = ""            # o que abrir ao clicar
    fix: str = ""            # o que fazer se estiver fora


def http_alive(url: str, timeout: float = 1.5) -> bool:
    """Responde HTTP (qualquer código < 500, inclusive 401/404) = no ar."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=timeout) as r:
            return r.status < 500
    except urllib.error.HTTPError as exc:
        return exc.code < 500
    except Exception:
        return False


def _docker_running(run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> tuple[bool | None, str]:
    if not shutil.which("docker"):
        return None, "não instalado"
    try:
        res = run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True, timeout=5,
                  creationflags=_NO_WINDOW, encoding="utf-8", errors="replace")
    except Exception:
        return False, "Docker Desktop não respondeu"
    if res.returncode != 0:
        return False, "Docker Desktop fechado"
    names = [n for n in res.stdout.split() if n]
    return True, f"{len(names)} containers no ar"


def _gh_status(run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> tuple[bool | None, str]:
    from jarvis.services.pc_tools import find_gh

    gh = find_gh()
    if not gh:
        return None, "gh não instalado"
    try:
        res = run([gh, "auth", "status"], capture_output=True, text=True, timeout=8,
                  creationflags=_NO_WINDOW, encoding="utf-8", errors="replace")
    except Exception:
        return False, "gh não respondeu"
    out = (res.stdout or "") + (res.stderr or "")
    if res.returncode == 0 and "Logged in" in out:
        import re

        m = re.search(r"account\s+(\S+)", out)
        return True, f"logado{(' como ' + m.group(1)) if m else ''}"
    return False, "falta 'gh auth login'"


class ServiceMonitor:
    """Sonda o ambiente em segundo plano; ``snapshot()`` nunca bloqueia."""

    def __init__(
        self,
        *,
        gemini_ok: Callable[[], bool] = lambda: False,
        supabase_ok: Callable[[], bool | None] = lambda: None,
        probe: Callable[[str], bool] = http_alive,
        interval_seconds: float = 20.0,
    ) -> None:
        self._gemini_ok = gemini_ok
        self._supabase_ok = supabase_ok
        self._probe = probe
        self._interval = interval_seconds
        self._states: list[ServiceState] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._slow_cache: dict[str, tuple[float, tuple[bool | None, str]]] = {}
        self._listeners: list[Callable[[list[ServiceState]], None]] = []

    def on_change(self, callback: Callable[[list[ServiceState]], None]) -> None:
        self._listeners.append(callback)

    def snapshot(self) -> list[ServiceState]:
        with self._lock:
            return list(self._states)

    def start(self) -> None:
        threading.Thread(target=self._run, name="jarvis-service-monitor", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.refresh()
            except Exception:
                pass
            self._stop.wait(self._interval)

    def _slow(self, key: str, fn: Callable[[], tuple[bool | None, str]], ttl: float) -> tuple[bool | None, str]:
        now = time.monotonic()
        cached = self._slow_cache.get(key)
        if cached and now - cached[0] < ttl:
            return cached[1]
        value = fn()
        self._slow_cache[key] = (now, value)
        return value

    def refresh(self) -> list[ServiceState]:
        http_checks = {
            "n8n": "http://127.0.0.1:5678/healthz",
            "bridge": "http://127.0.0.1:5679/health",
            "pixel": "http://127.0.0.1:3100/",
            "hub": "http://127.0.0.1:4000/health/liveliness",
            "webui": "http://127.0.0.1:3000/",
            "ollama": "http://127.0.0.1:11434/api/tags",
        }
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {k: pool.submit(self._probe, url) for k, url in http_checks.items()}
            docker_f = pool.submit(self._slow, "docker", _docker_running, 30)
            gh_f = pool.submit(self._slow, "gh", _gh_status, 300)
            alive = {k: f.result() for k, f in futures.items()}
            docker = docker_f.result()
            gh = gh_f.result()
        try:
            gem = bool(self._gemini_ok())
        except Exception:
            gem = False
        try:
            supa = self._supabase_ok()
        except Exception:
            supa = None
        on = lambda ok: "no ar" if ok else "fora do ar"  # noqa: E731
        states = [
            ServiceState("gemini", "Gemini", gem, "respondendo" if gem else "sem rede/cota — usando reservas"),
            ServiceState("claude", "Claude Code", alive["bridge"] and alive["n8n"],
                         "pronto para delegar" if alive["bridge"] and alive["n8n"] else
                         ("ligue a bridge (iniciar-bridge.bat)" if alive["n8n"] else "ligue o n8n no Docker"),
                         fix="Escritorio Virtual\\Central-Ken\\automacao-claude\\iniciar-bridge.bat"),
            ServiceState("pixel", "Escritório", alive["pixel"], on(alive["pixel"]), url="http://localhost:3100"),
            ServiceState("n8n", "n8n", alive["n8n"], on(alive["n8n"]), url="http://localhost:5678"),
            ServiceState("hub", "Hub local", alive["hub"], on(alive["hub"]), url="http://localhost:3000"),
            ServiceState("ollama", "Ollama", alive["ollama"], on(alive["ollama"])),
            ServiceState("docker", "Docker", docker[0], docker[1], url="http://localhost:9000"),
            ServiceState("github", "GitHub", gh[0], gh[1], url="https://github.com"),
            ServiceState("supabase", "Supabase", supa, "sincronizando" if supa else ("desligado" if supa is None else "sem conexão")),
        ]
        with self._lock:
            changed = states != self._states
            self._states = states
        if changed:
            for cb in list(self._listeners):
                try:
                    cb(states)
                except Exception:
                    pass
        return states

    def summary_text(self) -> str:
        states = self.snapshot() or self.refresh()
        parts = []
        for s in states:
            mark = "ligado" if s.ok else ("desligado" if s.ok is False else "não configurado")
            parts.append(f"{s.label}: {mark} ({s.detail})")
        return "; ".join(parts)
