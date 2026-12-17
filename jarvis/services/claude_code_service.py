"""Delegação de tarefas do Jarvis para o Claude Code via n8n (+ escritório virtual).

v1.4.0:
- antes de delegar, confere em ~2 s se o n8n (5678) e a bridge do Claude Code
  (5679) respondem; se não, diz EXATAMENTE o que ligar, sem esperar 15 min;
- o escritório virtual abre pelo ``abrir-escritorio.bat`` do Pixel Agents
  quando ele existe (ele sobe o container e cuida do token sozinho — o Jarvis
  nunca lê nem mostra o token); sem o .bat, abre http://localhost:3100.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_CLAUDE_CODE_WEBHOOK = "http://127.0.0.1:5678/webhook/claude-code"
DEFAULT_PIXEL_AGENTS_URL = "http://localhost:3100"
DEFAULT_N8N_HEALTH_URL = "http://127.0.0.1:5678/healthz"
DEFAULT_BRIDGE_URL = "http://127.0.0.1:5679/"
# Claude Code pode levar minutos; a chamada roda em thread, fora da tela.
DELEGATION_TIMEOUT_SECONDS = 900

N8N_OFF_MESSAGE = (
    "O n8n não está respondendo em localhost:5678, então não consigo delegar ao Claude Code agora. "
    "Abra o Docker Desktop e espere o container n8n ficar verde; depois é só pedir de novo."
)
BRIDGE_OFF_MESSAGE = (
    "O n8n está ligado, mas a ponte do Claude Code na porta 5679 não respondeu. "
    "Rode o iniciar-bridge.bat em Escritorio Virtual, Central-Ken, automacao-claude, e peça de novo."
)


def _probe(url: str, opener: Callable[..., object], timeout: float = 2.0) -> bool:
    """True se o endereço responde (qualquer status HTTP < 500 conta)."""
    try:
        with opener(urllib.request.Request(url, method="GET"), timeout=timeout) as resp:  # type: ignore[operator]
            return int(getattr(resp, "status", 200) or 200) < 500
    except urllib.error.HTTPError as exc:
        return exc.code < 500
    except Exception:  # sonda nunca derruba a delegação
        return False


class ClaudeCodeService:
    """Chama o fluxo n8n que executa Claude Code e salva no Supabase."""

    def __init__(
        self,
        webhook_url: str | None = None,
        opener: Callable[..., object] | None = None,
        *,
        health_url: str | None = None,
        bridge_url: str | None = None,
        check_services: bool = True,
    ) -> None:
        self.webhook_url = webhook_url or os.getenv(
            "CLAUDE_CODE_WEBHOOK_URL", DEFAULT_CLAUDE_CODE_WEBHOOK
        )
        self.health_url = health_url or os.getenv("N8N_HEALTH_URL", DEFAULT_N8N_HEALTH_URL)
        self.bridge_url = bridge_url or os.getenv("CLAUDE_BRIDGE_URL", DEFAULT_BRIDGE_URL)
        self._opener = opener or urllib.request.urlopen
        self._check_services = check_services

    def diagnose(self) -> str | None:
        """None se n8n e bridge respondem; senão, a mensagem do que ligar."""
        if not self._check_services:
            return None
        if not _probe(self.health_url, self._opener):
            return N8N_OFF_MESSAGE
        if self.bridge_url and not _probe(self.bridge_url, self._opener):
            return BRIDGE_OFF_MESSAGE
        return None

    def delegar(self, tarefa: str, projeto: str = "teste-escritorio") -> str:
        tarefa = " ".join(str(tarefa or "").split())
        if not tarefa:
            return "O que o senhor quer que o Claude Code faça?"
        problem = self.diagnose()
        if problem:
            return problem
        payload = json.dumps(
            {"tarefa": tarefa, "projeto": projeto}, ensure_ascii=False
        ).encode("utf-8")
        request = urllib.request.Request(
            self.webhook_url,
            data=payload,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        try:
            with self._opener(request, timeout=DELEGATION_TIMEOUT_SECONDS) as response:  # type: ignore[operator]
                raw = response.read().decode("utf-8")  # type: ignore[attr-defined]
        except urllib.error.HTTPError as exc:
            logger.warning("Webhook do Claude Code respondeu HTTP %s", exc.code)
            if exc.code == 404:
                return (
                    "O n8n está ligado, mas o fluxo do Claude Code não está ativo. "
                    "Abra o n8n em localhost:5678 e ative o fluxo 'claude-code'."
                )
            return f"O fluxo do Claude Code no n8n deu erro {exc.code}. Dá uma olhada nas execuções do n8n."
        except (TimeoutError, OSError) as exc:
            if "timed out" in str(exc).lower() or isinstance(exc, TimeoutError):
                return (
                    "O Claude Code está demorando mais de 15 minutos. Ele pode continuar rodando; "
                    "acompanhe no escritório virtual."
                )
            logger.warning("Falha ao chamar o webhook do Claude Code: %s", exc)
            return N8N_OFF_MESSAGE
        try:
            data = json.loads(raw or "{}")
        except ValueError:
            data = {"resposta": raw.strip()[:500]}
        if isinstance(data, list) and data:
            data = data[0]
        resposta = fix_mojibake(str((data or {}).get("resposta") or (data or {}).get("output") or "").strip())
        if resposta:
            return f"Claude Code terminou: {resposta[:600]}"
        return "Claude Code terminou, mas não devolveu texto. O resultado está no escritório virtual e no Supabase."


# v1.5.0: comando de trabalho delegado -> abre o escritório virtual sozinho
# (Pixel Agents mostra o Claude Code trabalhando). No máximo 1x a cada
# OFFICE_REOPEN_SECONDS para não abrir uma aba nova a cada pedido.
AUTO_OPEN_OFFICE = True
OFFICE_REOPEN_SECONDS = 20 * 60
_last_office_open = 0.0


def maybe_open_office(*, opener: Callable[[], object] | None = None, clock: Callable[[], float] | None = None) -> bool:
    """Abre o escritório se ligado nas configurações e não aberto há pouco."""
    global _last_office_open
    import threading
    import time as _time

    if not AUTO_OPEN_OFFICE:
        return False
    now = (clock or _time.monotonic)()
    if _last_office_open and now - _last_office_open < OFFICE_REOPEN_SECONDS:
        return False
    _last_office_open = now
    threading.Thread(target=opener or open_virtual_office, name="jarvis-office", daemon=True).start()
    return True


def fix_mojibake(text: str) -> str:
    """Conserta texto UTF-8 que chegou lido como Latin-1 ("nÃ£o" -> "não").

    O fluxo do n8n às vezes codifica a resposta do Claude Code duas vezes.
    Só troca se a volta der UTF-8 válido; senão devolve o texto como veio.
    """
    if "Ã" not in text and "Â" not in text:
        return text
    try:
        return text.encode("cp1252").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        try:
            return text.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return text


def pixel_agents_launcher() -> Path | None:
    """O abrir-escritorio.bat do Pixel Agents, se instalado."""
    configured = os.getenv("PIXEL_AGENTS_LAUNCHER")
    candidates = [Path(configured)] if configured else []
    from jarvis.paths import pixel_agents_dir

    candidates.append(pixel_agents_dir() / "abrir-escritorio.bat")
    candidates.append(Path.home() / "PixelAgents" / "abrir-escritorio.bat")
    for path in candidates:
        if path.is_file():
            return path
    return None


def open_virtual_office(
    *,
    launcher: Path | None | object = ...,
    popen: Callable[..., object] = subprocess.Popen,
    browser_open: Callable[[str], object] = webbrowser.open,
) -> str:
    """Abre o escritório virtual; devolve a frase para o Jarvis falar."""
    path = pixel_agents_launcher() if launcher is ... else launcher
    if isinstance(path, Path):
        try:
            popen(
                ["cmd.exe", "/c", str(path)],
                cwd=str(path.parent),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return "Abrindo o escritório virtual dos agentes."
        except OSError as exc:
            logger.warning("Não consegui rodar o abrir-escritorio.bat: %s", exc)
    browser_open(DEFAULT_PIXEL_AGENTS_URL)
    return "Abrindo o escritório virtual dos agentes no navegador."
