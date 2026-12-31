"""Servidor da Esfera (v1.7.0): a "cara" do Jarvis numa janela própria (http://127.0.0.1:8790).

Segurança (é um servidor que manda o Jarvis agir, então é fechado de propósito):
- escuta só em 127.0.0.1 e com a porta exclusiva;
- o cabeçalho Host precisa ser 127.0.0.1/localhost na porta certa (barra DNS rebinding);
- todo pedido de ação exige o token sorteado a cada abertura (vai só dentro da página servida)
  e, se vier Origin, ele precisa ser esta mesma página (um site aberto no navegador não manda aqui);
- corpo JSON até 64 KB, áudio até 8 MB, no máximo 8 telas ouvindo eventos.
"""

from __future__ import annotations

import json
import logging
import queue
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

from jarvis.security.route_shield import HARDENED_EXTRA_HEADERS, inspect_request_path
from jarvis.services import esfera_bus

logger = logging.getLogger(__name__)
WEB = Path(__file__).resolve().parent.parent / "web_esfera"
TIPOS = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}
ESTATICOS = {"/app.js", "/style.css", "/esfera.js", "/viagens.js", "/dev_panel.js", "/avatar_panel.js", "/icone.svg"}
MAX_JSON, MAX_AUDIO, MAX_MEDIA, MAX_TELAS = 64 * 1024, 8 * 1024 * 1024, 12 * 1024 * 1024, 8


class _Servidor(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class EsferaServidor:
    def __init__(self, acoes: dict[str, Callable[..., Any]], porta: int = 8790) -> None:
        self.acoes = acoes
        self.porta = int(porta)
        self.token = secrets.token_urlsafe(24)
        from jarvis.security.api_shield import APIShield
        self._shield = APIShield(max_requests=180, window_seconds=60.0, max_payload_bytes=MAX_AUDIO)
        self._srv: _Servidor | None = None
        self._telas = 0
        self._trava = threading.Lock()

    @property
    def endereco(self) -> str:
        return f"http://127.0.0.1:{self.porta}/"

    def iniciar(self) -> bool:
        try:
            self._srv = _Servidor(("127.0.0.1", self.porta), self._handler())
        except OSError as exc:
            logger.warning("Esfera: porta %s ocupada (%s).", self.porta, exc)
            return False
        threading.Thread(target=self._srv.serve_forever, name="jarvis-esfera", daemon=True).start()
        logger.info("Esfera pronta em %s", self.endereco)
        return True

    def parar(self) -> None:
        if self._srv is not None:
            self._srv.shutdown()
            self._srv.server_close()
            self._srv = None

    # ---------------------------------------------------------------- http
    def _handler(self):
        dono = self

        class H(BaseHTTPRequestHandler):
            server_version = "Jarvis"
            sys_version = ""
            timeout = 60

            def log_message(self, *a: Any) -> None:
                pass

            def _cabecalhos(self, tipo: str, tamanho: int | None = None) -> None:
                self.send_header("Content-Type", tipo)
                if tamanho is not None:
                    self.send_header("Content-Length", str(tamanho))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                self.send_header("Cross-Origin-Opener-Policy", "same-origin")
                for hk, hv in HARDENED_EXTRA_HEADERS.items():
                    self.send_header(hk, hv)
                self.send_header("Content-Security-Policy",
                                 "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                 "img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'")
                self.send_header("Permissions-Policy", "microphone=(self), camera=(), geolocation=()")

            def _json(self, codigo: int, dados: Any) -> None:
                corpo = json.dumps(dados, ensure_ascii=False).encode("utf-8")
                self.send_response(codigo)
                self._cabecalhos("application/json; charset=utf-8", len(corpo))
                self.end_headers()
                self.wfile.write(corpo)

            def _host_ok(self) -> bool:
                return (self.headers.get("Host") or "") in (f"127.0.0.1:{dono.porta}", f"localhost:{dono.porta}")

            def _origem_ok(self) -> bool:
                sec_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
                if sec_site == "cross-site":
                    return False
                origem = self.headers.get("Origin")
                return origem is None or origem in (f"http://127.0.0.1:{dono.porta}", f"http://localhost:{dono.porta}")

            def _token_ok(self, valor: str | None) -> bool:
                return bool(valor) and secrets.compare_digest(str(valor).encode("utf-8", "replace"), dono.token.encode())

            # ------------------------------------------------------- GET
            def do_GET(self) -> None:
                if not (self._host_ok() and self._origem_ok()):
                    return self._json(403, {"erro": "origem"})
                blocked_path, _ = inspect_request_path(self.path, client=self.client_address[0])
                if blocked_path:
                    return self._json(404, {"erro": "não encontrado"})
                url = urlparse(self.path)
                if url.path != "/eventos" and dono._shield.is_rate_limited(self.client_address[0]):
                    return self._json(429, {"erro": "limite de requisições excedido"})
                if url.path in ("/", "/index.html"):
                    html = (WEB / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", dono.token)
                    corpo = html.encode("utf-8")
                    self.send_response(200)
                    self._cabecalhos(TIPOS[".html"], len(corpo))
                    self.end_headers()
                    return self.wfile.write(corpo)
                if url.path in ESTATICOS:
                    arq = WEB / url.path.lstrip("/")
                    corpo = arq.read_bytes()
                    self.send_response(200)
                    self._cabecalhos(TIPOS.get(arq.suffix, "application/octet-stream"), len(corpo))
                    self.end_headers()
                    return self.wfile.write(corpo)
                if url.path == "/saude":  # só diz se a esfera está de pé (usado pela 2ª abertura do atalho)
                    return self._json(200, dono.acoes["saude"]())
                token = (parse_qs(url.query).get("t") or [""])[0]
                if not self._token_ok(token):
                    return self._json(401, {"erro": "token"})
                if url.path == "/eventos":
                    return self._eventos()
                if url.path in ("/config", "/status", "/viagens", "/dev", "/os-pilares"):
                    try:
                        chave = "os_pilares" if url.path == "/os-pilares" else url.path.lstrip("/")
                        return self._json(200, dono.acoes[chave]())
                    except Exception as exc:
                        logger.warning("Esfera %s falhou: %s", url.path, exc)
                        return self._json(500, {"erro": "falhou"})
                self._json(404, {"erro": "não encontrado"})

            def _eventos(self) -> None:
                with dono._trava:
                    if dono._telas >= MAX_TELAS:
                        return self._json(429, {"erro": "telas demais"})
                    dono._telas += 1
                fila = esfera_bus.assinar()
                try:
                    self.send_response(200)
                    self._cabecalhos("text/event-stream; charset=utf-8")
                    self.end_headers()
                    while True:
                        try:
                            evento = fila.get(timeout=15)
                            dados = json.dumps(evento, ensure_ascii=False)
                            self.wfile.write(f"data: {dados}\n\n".encode("utf-8"))
                        except queue.Empty:
                            self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                except (OSError, ConnectionError):
                    pass
                finally:
                    esfera_bus.cancelar(fila)
                    with dono._trava:
                        dono._telas -= 1

            # ------------------------------------------------------ POST
            def _descartar_corpo(self, tamanho: int) -> None:
                """Lê (e joga fora) um corpo pequeno antes de recusar: no Windows, responder sem ler
                faz a conexão ser anulada no meio do envio e a tela vê erro de rede em vez da recusa."""
                if 0 < tamanho <= 256 * 1024:
                    try:
                        self.rfile.read(tamanho)
                    except OSError:
                        pass

            def do_POST(self) -> None:
                if dono._shield.is_rate_limited(self.client_address[0]):
                    return self._json(429, {"erro": "limite de requisições excedido"})
                if not (self._host_ok() and self._origem_ok()):
                    return self._json(403, {"erro": "origem"})
                blocked_path, _ = inspect_request_path(self.path, client=self.client_address[0])
                if blocked_path:
                    return self._json(404, {"erro": "não encontrado"})
                if not self._token_ok(self.headers.get("X-Jarvis-Token")):
                    return self._json(401, {"erro": "token"})
                try:
                    tamanho = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    return self._json(400, {"erro": "tamanho"})
                if tamanho < 0:                       # tamanho negativo faria o servidor esperar para sempre
                    return self._json(400, {"erro": "tamanho"})
                rota = urlparse(self.path).path
                tipo = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if rota == "/voz":
                    if not tipo.startswith("audio/") or not 0 < tamanho <= MAX_AUDIO:
                        self._descartar_corpo(tamanho)
                        return self._json(413 if tamanho > MAX_AUDIO else 400, {"erro": "áudio inválido"})
                    audio = self.rfile.read(tamanho)
                    return self._json(200, dono.acoes["voz"](audio, tipo))
                if rota == "/midia":
                    if not (tipo.startswith("image/") or tipo.startswith("video/")) or not 0 < tamanho <= MAX_MEDIA:
                        self._descartar_corpo(tamanho)
                        return self._json(413 if tamanho > MAX_MEDIA else 400, {"erro": "mídia inválida"})
                    blob = self.rfile.read(tamanho)
                    nome = unquote(self.headers.get("X-Media-Name") or "midia")[:120]
                    licao = unquote(self.headers.get("X-Media-Lesson") or "")[:600]
                    try:
                        return self._json(200, dono.acoes["os_midia"](blob, nome, licao))
                    except ValueError as exc:
                        return self._json(400, {"ok": False, "erro": str(exc)[:200]})
                    except Exception as exc:
                        logger.warning("Esfera /midia falhou: %s", exc)
                        return self._json(500, {"erro": "falhou"})
                if tipo != "application/json" or tamanho > MAX_JSON:
                    self._descartar_corpo(tamanho)
                    return self._json(415, {"erro": "use JSON"})
                try:
                    corpo = json.loads(self.rfile.read(tamanho).decode("utf-8") or "{}")
                except (ValueError, UnicodeDecodeError):
                    return self._json(400, {"erro": "JSON inválido"})
                if not isinstance(corpo, dict):
                    return self._json(400, {"erro": "JSON inválido"})
                rotas = {"/texto": "texto", "/parar": "parar", "/nova": "nova", "/config": "salvar_config",
                         "/acao": "acao", "/ouvir-voz": "ouvir_voz", "/gravando": "gravando",
                         "/viagens": "viagens_acao", "/dev": "dev_acao", "/os-pilares": "os_pilares_acao"}
                if rota not in rotas:
                    return self._json(404, {"erro": "não encontrado"})
                try:
                    return self._json(200, dono.acoes[rotas[rota]](corpo) or {"ok": True})
                except ValueError as exc:
                    return self._json(400, {"ok": False, "erro": str(exc)[:200]})
                except Exception as exc:  # a tela recebe o erro; o Jarvis continua de pé
                    logger.warning("Esfera %s falhou: %s", rota, exc)
                    return self._json(500, {"erro": "falhou"})

        return H
