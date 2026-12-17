"""Voz Edge mais rápida (v1.7.0): conexões já abertas e dois pedidos em paralelo.

O edge-tts abre uma conexão nova a cada frase (~0,5 s só para conectar) e o servidor da
Microsoft às vezes demora segundos para começar a mandar o áudio. Aqui:

- as conexões ficam abertas e são reaproveitadas (vale para várias frases seguidas);
- quando o Senhor termina de falar, ``aquecer()`` já abre as conexões, enquanto a fala é
  transcrita e o cérebro pensa;
- cada frase é pedida em TRÊS conexões ao mesmo tempo e vale a que chegar primeiro — corta
  as demoras de 2-3 s que o servidor tem de vez em quando.

Usa as peças internas do edge-tts; se a versão dele mudar e algo quebrar, ``sintetizar``
devolve None e o NeuralSpeaker volta para o caminho normal do edge-tts.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Any
from xml.sax.saxutils import escape

logger = logging.getLogger(__name__)

PARALELOS = 3            # pedidos simultâneos por frase (o servidor varia muito de um pedido para outro)
REFORCO_APOS_S = 0.6     # se nenhum respondeu nisso, sai mais um pedido
MAX_CONEXOES = 5
OCIOSA_MAX_S = 40.0      # conexão parada há mais que isso é descartada (o servidor fecha as ociosas)
ESPERA_MENSAGEM_S = 6.0  # sem nenhuma mensagem do servidor nesse tempo = conexão morta

_CONFIG_AUDIO = (
    "X-Timestamp:{data}\r\nContent-Type:application/json; charset=utf-8\r\nPath:speech.config\r\n\r\n"
    '{{"context":{{"synthesis":{{"audio":{{"metadataoptions":{{"sentenceBoundaryEnabled":"false",'
    '"wordBoundaryEnabled":"false"}},"outputFormat":"audio-24khz-48kbitrate-mono-mp3"}}}}}}}}\r\n'
)


class _Conexao:
    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.usada_em = time.monotonic()

    def viva(self) -> bool:
        return not self.ws.closed and time.monotonic() - self.usada_em < OCIOSA_MAX_S


class EdgeRapido:
    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pronto = threading.Event()
        self._trava = threading.Lock()
        self._livres: list[_Conexao] = []
        self._sessao: Any = None
        self.desligado = False
        self.pedidos = 0
        self.falhas = 0

    # ------------------------------------------------------------ laço
    def _garantir_laco(self) -> asyncio.AbstractEventLoop | None:
        if self.desligado:
            return None
        with self._trava:
            if self._loop is None:
                self._loop = asyncio.new_event_loop()
                threading.Thread(target=self._rodar, name="jarvis-edge-rapido", daemon=True).start()
        self._pronto.wait(2.0)
        return self._loop if self._pronto.is_set() else None

    def _rodar(self) -> None:
        assert self._loop is not None
        asyncio.set_event_loop(self._loop)
        self._pronto.set()
        self._loop.run_forever()

    # ------------------------------------------------------------ uso
    def aquecer(self, quantas: int = PARALELOS) -> None:
        """Abre as conexões já (sem esperar). Chamado quando o Senhor termina de falar."""
        loop = self._garantir_laco()
        if loop is not None:
            asyncio.run_coroutine_threadsafe(self._aquecer(quantas), loop)

    def sintetizar(self, texto: str, voz: str, rate: str, volume: str, pitch: str, prazo: float = 8.0) -> bytes | None:
        """MP3 da frase, ou None (aí quem chamou usa o edge-tts normal)."""
        loop = self._garantir_laco()
        if loop is None or not texto.strip():
            return None
        futuro = asyncio.run_coroutine_threadsafe(self._sintetizar(texto, voz, rate, volume, pitch), loop)
        try:
            dados = futuro.result(timeout=prazo)
        except Exception as exc:
            futuro.cancel()
            logger.debug("Voz rápida falhou (%s); usando o edge-tts normal.", type(exc).__name__)
            dados = None
        self.pedidos += 1
        if not dados:
            self.falhas += 1
        return dados or None

    # ------------------------------------------------------------ assíncrono
    async def _sessao_http(self) -> Any:
        if self._sessao is None or self._sessao.closed:
            import aiohttp
            self._sessao = aiohttp.ClientSession(trust_env=True)
        return self._sessao

    async def _conectar(self) -> _Conexao:
        from edge_tts.constants import SEC_MS_GEC_VERSION, WSS_HEADERS, WSS_URL
        from edge_tts.drm import DRM
        from edge_tts.network import SSL_CTX
        from edge_tts.protocol import connect_id
        sessao = await self._sessao_http()
        ws = await asyncio.wait_for(sessao.ws_connect(
            f"{WSS_URL}&ConnectionId={connect_id()}&Sec-MS-GEC={DRM.generate_sec_ms_gec()}"
            f"&Sec-MS-GEC-Version={SEC_MS_GEC_VERSION}",
            compress=15, headers=DRM.headers_with_muid(WSS_HEADERS), ssl=SSL_CTX), timeout=5.0)
        return _Conexao(ws)

    async def _aquecer(self, quantas: int) -> None:
        self._livres = [c for c in self._livres if c.viva()]
        faltam = max(0, quantas - len(self._livres))
        novas = await asyncio.gather(*(self._conectar() for _ in range(faltam)), return_exceptions=True)
        for c in novas:
            if isinstance(c, _Conexao):
                self._devolver(c)

    async def _pegar(self) -> _Conexao:
        while self._livres:
            c = self._livres.pop()
            if c.viva():
                return c
            await c.ws.close()
        return await self._conectar()

    def _devolver(self, c: _Conexao) -> None:
        if c.ws.closed:
            return
        if len(self._livres) >= MAX_CONEXOES:
            asyncio.ensure_future(c.ws.close())
            return
        c.usada_em = time.monotonic()
        self._livres.append(c)

    async def _pedir(self, c: _Conexao, texto: str, cfg: Any) -> bytes:
        import aiohttp
        from edge_tts.protocol import connect_id, date_to_string, mkssml, ssml_headers_plus_data
        from edge_tts.text import remove_incompatible_characters
        await c.ws.send_str(_CONFIG_AUDIO.format(data=date_to_string()))
        await c.ws.send_str(ssml_headers_plus_data(connect_id(), date_to_string(),
                                                   mkssml(cfg, escape(remove_incompatible_characters(texto)))))
        audio = bytearray()
        while True:
            m = await c.ws.receive(timeout=ESPERA_MENSAGEM_S)
            if m.type == aiohttp.WSMsgType.TEXT:
                if "Path:turn.end" in m.data:
                    break
            elif m.type == aiohttp.WSMsgType.BINARY:
                cab = int.from_bytes(m.data[:2], "big")
                if len(m.data) > cab + 2 and b"Path:audio" in m.data[2:cab + 2]:
                    audio += m.data[cab + 2:]
            else:
                raise ConnectionError(f"conexão da voz fechou ({m.type})")
        if not audio:
            raise ConnectionError("a voz não mandou áudio")
        return bytes(audio)

    async def _uma(self, texto: str, cfg: Any) -> bytes | None:
        c: _Conexao | None = None
        try:
            c = await self._pegar()
            dados = await self._pedir(c, texto, cfg)
            self._devolver(c)
            return dados
        except Exception as exc:
            logger.debug("Pedido de voz falhou: %s", exc)
            if c is not None:
                try:
                    await c.ws.close()
                except Exception:
                    pass
            return None

    async def _sintetizar(self, texto: str, voz: str, rate: str, volume: str, pitch: str) -> bytes | None:
        from edge_tts.config import TTSConfig
        cfg = TTSConfig(voz, rate, volume, pitch, "SentenceBoundary")
        tarefas = {asyncio.ensure_future(self._uma(texto, cfg)) for _ in range(PARALELOS)}
        reforcou = False
        try:
            while tarefas:
                feitas, tarefas = await asyncio.wait(tarefas, timeout=None if reforcou else REFORCO_APOS_S,
                                                     return_when=asyncio.FIRST_COMPLETED)
                for t in feitas:
                    if t.result():
                        return t.result()   # as outras terminam sozinhas e devolvem a conexão
                if not feitas and not reforcou:
                    reforcou = True
                    tarefas.add(asyncio.ensure_future(self._uma(texto, cfg)))
            return None
        finally:
            asyncio.ensure_future(self._aquecer(PARALELOS))   # deixa conexões prontas para a próxima frase


_instancia: EdgeRapido | None = None
_inst_trava = threading.Lock()


def instancia() -> EdgeRapido:
    global _instancia
    with _inst_trava:
        if _instancia is None:
            _instancia = EdgeRapido()
        return _instancia
