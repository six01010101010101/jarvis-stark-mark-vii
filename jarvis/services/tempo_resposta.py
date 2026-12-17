"""Quanto o Jarvis demora para começar a responder (v1.7.0).

Mede, a cada pedido falado, o tempo entre o Senhor parar de falar e a voz do Jarvis
começar de verdade (o áudio tocando, não só a esfera mudando de estado):

    fim da fala -> (pausa que fecha a frase) -> (transcrição) -> (cérebro + síntese da voz) -> voz

Grava uma linha no diagnóstico e manda para a esfera, para dar para ver se a meta
de no máximo 3 segundos está sendo cumprida. Não guarda o que foi dito.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable

logger = logging.getLogger(__name__)

META_SEGUNDOS = 3.0

_trava = threading.Lock()
_turno: dict[str, float] = {}
_ultimos: deque[float] = deque(maxlen=20)
_ao_fechar: list[Callable[[], None]] = []
FOLGA_S = 0.05   # o "um instante" sai só no limite (a voz do cache começa em ~0,05 s)


def ao_fechar_frase(funcao: Callable[[], None]) -> None:
    """Registra quem quer se preparar quando o Senhor termina de falar (ex.: abrir a conexão da voz)."""
    if funcao not in _ao_fechar:
        _ao_fechar.append(funcao)


def aquecer_voz() -> None:
    for funcao in list(_ao_fechar):
        try:
            funcao()
        except Exception as exc:
            logger.debug("Aquecimento da voz falhou: %s", exc)


def prazo_primeira_voz() -> float | None:
    """Até quando (relógio monotônico) a 1ª voz precisa começar para cumprir os 3 s. None = sem pedido medido."""
    with _trava:
        if "texto" not in _turno:
            return None
        gasto = _turno["pausa"] + _turno["stt"]
        return _turno["texto"] + max(0.15, META_SEGUNDOS - gasto - FOLGA_S)


def frase_fechada(pausa_s: float, agora: float | None = None) -> None:
    """O microfone fechou uma frase (depois de ``pausa_s`` de silêncio)."""
    t = time.monotonic() if agora is None else agora
    with _trava:
        _turno.clear()
        _turno.update(fechou=t, pausa=max(0.0, float(pausa_s)))
    aquecer_voz()


def transcricao(inicio: float, fim: float | None = None) -> None:
    """A transcrição da frase terminou (``inicio`` = quando começou)."""
    t = time.monotonic() if fim is None else fim
    with _trava:
        if "fechou" in _turno and "texto" not in _turno:
            _turno.update(stt=max(0.0, t - inicio), texto=t)


def voz_comecou(agora: float | None = None) -> float | None:
    """O primeiro áudio da resposta começou a tocar. Devolve o total (s) ou None."""
    t = time.monotonic() if agora is None else agora
    with _trava:
        if "texto" not in _turno:
            return None
        turno = dict(_turno)
        _turno.clear()
    if t - turno["texto"] > 60:   # fala de outra coisa, bem depois: não é a resposta deste pedido
        return None
    pausa, stt = turno["pausa"], turno["stt"]
    resto = max(0.0, t - turno["texto"])
    total = pausa + stt + resto
    _ultimos.append(total)
    logger.info(
        "Tempo de resposta: %.1f s depois que o Senhor parou de falar (pausa %.1f + transcrição %.1f + "
        "cérebro e voz %.1f)%s",
        total, pausa, stt, resto, "" if total <= META_SEGUNDOS else " — acima da meta de 3 s",
    )
    try:
        from jarvis.services import esfera_bus
        esfera_bus.publicar("tempo", segundos=round(total, 2), origem="voz")
    except Exception:
        pass
    return total


def media() -> float | None:
    with _trava:
        return sum(_ultimos) / len(_ultimos) if _ultimos else None


def esquecer() -> None:
    with _trava:
        _turno.clear()
