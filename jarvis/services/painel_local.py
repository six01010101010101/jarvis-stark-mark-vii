"""Ligação do Jarvis com o Painel Admin local do escritório (v1.6.0).

- a cada 15 s conta ao Painel como está (versão, microfone, voz, último comando resumido);
- a cada 3 s busca comandos que o Ken mandou pelo Painel (com senha) e devolve o resultado;
- avisa o Painel das ações feitas (XP e conquistas da gamificação).

Tudo só em 127.0.0.1. Se o Painel estiver fechado, nada trava: só tenta de novo depois.
"""

from __future__ import annotations

import json
import logging
import threading
import urllib.request
from typing import Any, Callable

logger = logging.getLogger(__name__)

ENDERECO_PADRAO = "http://127.0.0.1:5691"


def _local(endereco: str) -> str:
    """Só aceita o próprio PC (o Painel interno recusa quem vem de fora)."""
    e = (endereco or "").strip().rstrip("/")
    if e.startswith(("http://127.0.0.1:", "http://localhost:")):
        return e
    return ENDERECO_PADRAO


class PainelLocal:
    def __init__(self, status: Callable[[], dict[str, Any]], executar: Callable[[str], str],
                 endereco: str = ENDERECO_PADRAO, intervalo_status: float = 15.0,
                 intervalo_comandos: float = 3.0) -> None:
        self._status = status
        self._executar = executar
        self._url = _local(endereco)
        self._int_status = max(5.0, float(intervalo_status))
        self._int_cmd = max(1.0, float(intervalo_comandos))
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None
        self.online = False

    # ---------------------------------------------------------------- rede
    def _pedir(self, caminho: str, corpo: dict | None = None, timeout: float = 3.0) -> Any:
        dados = None if corpo is None else json.dumps(corpo, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self._url + caminho, data=dados,
                                     headers={"Content-Type": "application/json", "X-EV": "1"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8") or "null")

    def evento(self, tipo: str, titulo: str, dados: dict | None = None) -> None:
        """Avisa o Painel sem esperar (nunca atrasa a resposta do Jarvis)."""
        corpo = {"origem": "jarvis", "tipo": tipo, "titulo": str(titulo)[:160], "dados": dados or {}}

        def enviar() -> None:
            try:
                self._pedir("/interno/evento", corpo)
            except Exception:
                pass
        threading.Thread(target=enviar, name="jarvis-painel-evento", daemon=True).start()

    # --------------------------------------------------------------- ciclo
    def iniciar(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._parar.clear()
        self._thread = threading.Thread(target=self._laco, name="jarvis-painel-local", daemon=True)
        self._thread.start()

    def parar(self) -> None:
        self._parar.set()

    def _laco(self) -> None:
        proximo_status = 0.0
        relogio = 0.0
        while not self._parar.is_set():
            try:
                if relogio >= proximo_status:
                    self._pedir("/interno/jarvis/status", self._status())
                    proximo_status = relogio + self._int_status
                    if not self.online:
                        logger.info("Painel local conectado (%s).", self._url)
                    self.online = True
                for cmd in self._pedir("/interno/jarvis/comandos") or []:
                    self._rodar(cmd)
            except Exception as exc:
                if self.online:
                    logger.info("Painel local indisponível (%s); tento de novo depois.", type(exc).__name__)
                self.online = False
                proximo_status = relogio + self._int_status  # fechado: tenta com calma
                self._parar.wait(self._int_status)
                relogio += self._int_status
                continue
            self._parar.wait(self._int_cmd)
            relogio += self._int_cmd

    def _rodar(self, cmd: dict) -> None:
        cid, texto = cmd.get("id"), str(cmd.get("comando") or "")
        try:
            resultado, ok = self._executar(texto), True
        except Exception as exc:  # o Jarvis segue de pé mesmo se o comando falhar
            resultado, ok = f"Falhou: {exc}", False
        if str(resultado).startswith("Recusado"):
            ok = False
        try:
            self._pedir(f"/interno/jarvis/comandos/{int(cid)}", {"ok": ok, "resultado": str(resultado)[:2000]})
        except Exception as exc:
            logger.debug("Resultado do comando %s não entregue: %s", cid, exc)
