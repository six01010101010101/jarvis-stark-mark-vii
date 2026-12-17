"""Canal de eventos da Esfera (v1.7.0): o Jarvis publica, a tela da esfera escuta (SSE).

Leve e à prova de travas: cada ouvinte tem uma fila curta; se a tela ficar lenta, os eventos
mais velhos são descartados (o Jarvis nunca espera pela tela).
"""

from __future__ import annotations

import queue
import threading
import time
from typing import Any

_ouvintes: list[queue.Queue] = []
_trava = threading.Lock()
_ultimo: dict[str, dict[str, Any]] = {}
_ultimo_nivel = 0.0
_MANTER = ("estado", "pergunta", "resposta", "status", "preferencias")
_observadores: list = []
_ptt_ate = 0.0  # "segure espaço" ativo: a escuta contínua descarta o áudio até esse instante


def observar(funcao) -> None:
    """Chamado (na mesma thread) a cada evento publicado. Uso interno: tempos e estado."""
    if funcao not in _observadores:
        _observadores.append(funcao)


def marcar_ptt(ativo: bool, segundos: float = 35.0) -> None:
    global _ptt_ate
    _ptt_ate = time.monotonic() + segundos if ativo else 0.0


def ptt_ativo() -> bool:
    return time.monotonic() < _ptt_ate


def publicar(tipo: str, **dados: Any) -> None:
    global _ultimo_nivel
    if tipo == "nivel":  # nível do microfone: no máximo ~20 por segundo
        agora = time.monotonic()
        if agora - _ultimo_nivel < 0.05:
            return
        _ultimo_nivel = agora
    evento = {"tipo": tipo, **dados}
    if tipo in _MANTER:
        evento["em"] = round(time.time(), 2)  # a tela ignora balão/legenda antigos ao reabrir
    for funcao in list(_observadores):
        try:
            funcao(evento)
        except Exception:
            pass
    with _trava:
        if tipo in _MANTER:
            _ultimo[tipo] = evento
        alvos = list(_ouvintes)
    for q in alvos:
        try:
            q.put_nowait(evento)
        except queue.Full:
            try:
                q.get_nowait()
                q.put_nowait(evento)
            except (queue.Empty, queue.Full):
                pass


def assinar() -> queue.Queue:
    q: queue.Queue = queue.Queue(maxsize=200)
    with _trava:
        _ouvintes.append(q)
        for evento in _ultimo.values():  # quem chega agora já vê o estado atual
            q.put_nowait(evento)
    return q


def cancelar(q: queue.Queue) -> None:
    with _trava:
        if q in _ouvintes:
            _ouvintes.remove(q)


def ouvintes() -> int:
    with _trava:
        return len(_ouvintes)


def limpar() -> None:
    """Só para testes."""
    global _ptt_ate
    with _trava:
        _ouvintes.clear()
        _ultimo.clear()
        _observadores.clear()
    _ptt_ate = 0.0
