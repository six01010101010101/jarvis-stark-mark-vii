"""Sincronização opcional em nuvem com Supabase (PostgREST) em segundo plano.

Além de sincronizar memórias/conversas (comportamento original), o serviço
conecta o Jarvis ao painel admin hospedado (Render + Supabase):

- ``push_status`` publica o estado atual em ``jarvis_status`` (linha id=1);
- ``push_event`` registra eventos em ``jarvis_eventos``;
- ``fetch_remote_config`` lê ``jarvis_config`` (editada no painel);
- ``fetch_pending_commands`` / ``complete_command`` executam os comandos
  enviados pelo painel via ``jarvis_comandos``;
- ``start_background`` roda esse ciclo numa thread daemon com backoff.

Tudo é stdlib (urllib), tolerante a ficar offline e nunca levanta exceção
para o chamador: falhas retornam ``False``/``None``/``[]`` e são logadas.

Privacidade: com ``sync_conversation_text=False`` nenhum texto de conversa
sobe para a nuvem — conversas episódicas e turnos são pulados, eventos de
conversa/comando/resposta vão com texto vazio e os campos
``ultimo_comando``/``ultima_resposta`` do status vão em branco. Status
técnico (versão, microfone, plano) e memórias continuam sincronizando.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 4.0

# Colunas de jarvis_status que o Jarvis pode publicar (id/atualizado_em são
# preenchidos pelo próprio serviço).
STATUS_COLUMNS = (
    "online",
    "versao",
    "microfone_nome",
    "microfone_sinal",
    "plano_gemini",
    "ultimo_comando",
    "ultima_resposta",
    "ultimo_erro",
    "iniciado_em",
)

# Tipos de evento cujo texto é conteúdo de conversa (respeitam o toggle de
# privacidade sync_conversation_text).
CONVERSATION_EVENT_TYPES = frozenset(
    {"conversa", "conversacao", "comando", "resposta", "usuario", "assistente"}
)

_WAKE_WORD_RE = re.compile(r"^[a-z0-9]{2,20}$")

# http_opener(req, timeout=...) -> resposta com .status e .read()
# (context manager opcional). Injetável para testes; padrão: urlopen.
HttpOpener = Callable[..., Any]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sem_segredos(payload: dict[str, Any]) -> dict[str, Any]:
    from jarvis.security.security_guard import SecurityGuard

    return {k: SecurityGuard.redact_secrets(v) if isinstance(v, str) else v for k, v in payload.items()}


class SupabaseSyncService:
    """Sincroniza o Jarvis com o Supabase sem bloquear a UI nem o loop de voz."""

    def __init__(
        self,
        supabase_url: str | None = None,
        supabase_key: str | None = None,
        *,
        enabled: bool = True,
        sync_conversation_text: bool = True,
        http_opener: HttpOpener | None = None,
        url: str | None = None,
        key: str | None = None,
    ) -> None:
        # url/key são aliases curtos aceitos por conveniência.
        self._url = (supabase_url or url or "").strip().rstrip("/")
        self._key = (supabase_key or key or "").strip()
        self._enabled = bool(enabled)
        self._sync_conversation_text = bool(sync_conversation_text)
        self._opener: HttpOpener = http_opener or urllib.request.urlopen
        self._bg_thread: threading.Thread | None = None
        self._bg_stop = threading.Event()
        self._last_remote_config: dict[str, Any] | None = None

    @property
    def is_configured(self) -> bool:
        return bool(self._enabled and self._url and self._key)

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def sync_conversation_text(self) -> bool:
        return self._sync_conversation_text

    # ------------------------------------------------------------------ HTTP
    def _request(
        self,
        method: str,
        table: str,
        payload: dict[str, Any] | None = None,
        query: str = "",
    ) -> tuple[bool, Any]:
        """Chamada PostgREST genérica. Retorna (ok, json_parseado_ou_None)."""
        if not self.is_configured:
            return False, None

        endpoint = f"{self._url}/rest/v1/{table}"
        if query:
            endpoint = f"{endpoint}?{query}"
        # nenhuma chave ou senha sobe para a nuvem, nem se alguém ditou uma na conversa
        data = json.dumps(_sem_segredos(payload)).encode("utf-8") if payload is not None else None
        headers = {
            "apikey": self._key,
            "Authorization": f"Bearer {self._key}",
            "Content-Type": "application/json",
            "User-Agent": "JarvisAssistant/1.0",
        }
        if method in ("POST", "PATCH"):
            headers["Prefer"] = "return=minimal,resolution=merge-duplicates"

        try:
            req = urllib.request.Request(endpoint, data=data, headers=headers, method=method)
            resp = self._opener(req, timeout=TIMEOUT_SECONDS)
            # urlopen devolve context manager; fakes de teste podem não ser.
            if hasattr(resp, "__enter__"):
                with resp as opened:
                    status, body = self._read_response(opened)
            else:
                status, body = self._read_response(resp)
            if status not in (200, 201, 204):
                logger.debug("Supabase %s %s -> HTTP %s", method, table, status)
                return False, None
            parsed: Any = None
            if body:
                try:
                    parsed = json.loads(body)
                except (ValueError, TypeError):
                    parsed = None
            return True, parsed
        except Exception as exc:  # noqa: BLE001 - offline nunca derruba o Jarvis
            logger.debug("Sincronização Supabase (%s %s) pendente: %s", method, table, exc)
            return False, None

    @staticmethod
    def _read_response(resp: Any) -> tuple[int, str]:
        status = getattr(resp, "status", None)
        if status is None and hasattr(resp, "getcode"):
            status = resp.getcode()
        raw = resp.read() if hasattr(resp, "read") else b""
        if isinstance(raw, bytes):
            body = raw.decode("utf-8", errors="replace")
        else:
            body = str(raw or "")
        return int(status or 0), body

    def _post(self, table: str, payload: dict[str, Any]) -> bool:
        ok, _ = self._request("POST", table, payload)
        return ok

    # ------------------------------------------------- status / eventos
    def push_status(self, status: dict[str, Any]) -> bool:
        """Publica o estado atual (upsert da linha id=1 de jarvis_status)."""
        if not self.is_configured:
            return False
        payload: dict[str, Any] = {"id": 1, "atualizado_em": _now_iso()}
        for column in STATUS_COLUMNS:
            if column in status and status[column] is not None:
                payload[column] = status[column]
        if not self._sync_conversation_text:
            for column in ("ultimo_comando", "ultima_resposta"):
                if column in payload:
                    payload[column] = ""
        return self._post("jarvis_status", payload)

    def push_event(self, tipo: str, texto: str = "") -> bool:
        """Registra um evento em jarvis_eventos.

        Com ``sync_conversation_text=False``, eventos de conversa/comando/
        resposta sobem com texto vazio (o painel mostra que algo aconteceu,
        sem o conteúdo).
        """
        if not self.is_configured:
            return False
        tipo_limpo = str(tipo or "").strip().lower()[:40] or "info"
        texto_limpo = str(texto or "")[:2000]
        if not self._sync_conversation_text and tipo_limpo in CONVERSATION_EVENT_TYPES:
            texto_limpo = ""
        return self._post("jarvis_eventos", {"tipo": tipo_limpo, "texto": texto_limpo})

    def push_status_async(self, status: dict[str, Any]) -> None:
        if self.is_configured:
            threading.Thread(
                target=lambda: self.push_status(status),
                name="supabase-status",
                daemon=True,
            ).start()

    def push_event_async(self, tipo: str, texto: str = "") -> None:
        if self.is_configured:
            threading.Thread(
                target=lambda: self.push_event(tipo, texto),
                name="supabase-evento",
                daemon=True,
            ).start()

    # ------------------------------------------------- config remota
    @staticmethod
    def validate_remote_config(raw: dict[str, Any]) -> dict[str, Any]:
        """Valida/limpa a config vinda do painel; só chaves válidas entram."""
        if not isinstance(raw, dict):
            return {}
        clean: dict[str, Any] = {}

        sensibilidade = raw.get("sensibilidade")
        if isinstance(sensibilidade, (int, float)) and not isinstance(sensibilidade, bool):
            clean["sensibilidade"] = max(1.0, min(6.0, float(sensibilidade)))

        # v1.3.4 — pausa que fecha a frase (mesma faixa do VAD: 0.35–2.5 s).
        tolerancia = raw.get("tolerancia_silencio_segundos")
        if isinstance(tolerancia, (int, float)) and not isinstance(tolerancia, bool):
            clean["tolerancia_silencio_segundos"] = max(0.35, min(2.5, float(tolerancia)))

        microfone = raw.get("microfone_nome")
        if isinstance(microfone, str) and microfone.strip():
            clean["microfone_nome"] = microfone.strip()[:120]

        modo_amigo = raw.get("modo_amigo")
        if isinstance(modo_amigo, bool):
            clean["modo_amigo"] = modo_amigo

        palavra = raw.get("palavra_ativacao")
        if isinstance(palavra, str):
            palavra_limpa = palavra.strip().lower()
            if _WAKE_WORD_RE.match(palavra_limpa):
                clean["palavra_ativacao"] = palavra_limpa

        # --- v1.3.2 (Painel Admin v2): demais abas de configurações --------
        # Tudo aqui é só validação/limpeza; o que cada campo faz no PC está
        # em jarvis/app.py _apply_remote_config. Campos que o Jarvis ainda
        # não aplica em tempo real são apenas guardados nas configurações
        # locais (o painel avisa "aplica no próximo reinício").

        nome = raw.get("nome_usuario")
        if isinstance(nome, str) and nome.strip():
            clean["nome_usuario"] = nome.strip()[:80]

        idioma = raw.get("idioma")
        if isinstance(idioma, str) and idioma.strip() in ("pt-BR", "en-US", "es-ES", "auto"):
            clean["idioma"] = idioma.strip()

        for chave_bool in (
            "ganho_automatico",
            "avisar_sem_sinal",
            "responder_em_voz_alta",
            "usar_reserva",
            "verificar_ao_abrir",
            "sync_supabase",
            "sync_conversas",
            "modo_desenvolvedor",
        ):
            valor = raw.get(chave_bool)
            if isinstance(valor, bool):
                clean[chave_bool] = valor

        perfil = raw.get("voz_perfil")
        if isinstance(perfil, str) and perfil.strip().lower() in ("masculina", "feminina"):
            clean["voz_perfil"] = perfil.strip().lower()

        velocidade = raw.get("voz_velocidade")
        if isinstance(velocidade, (int, float)) and not isinstance(velocidade, bool):
            clean["voz_velocidade"] = int(max(120, min(240, int(velocidade))))

        volume = raw.get("voz_volume")
        if isinstance(volume, (int, float)) and not isinstance(volume, bool):
            clean["voz_volume"] = max(0.0, min(1.0, float(volume)))

        plano = raw.get("plano_gemini")
        if isinstance(plano, str) and plano.strip().lower() in ("auto", "gratuito", "pro"):
            clean["plano_gemini"] = plano.strip().lower()

        modo_upd = raw.get("modo_atualizacoes")
        if isinstance(modo_upd, str) and modo_upd.strip().lower() in (
            "automatico",
            "avisar",
            "desligado",
        ):
            clean["modo_atualizacoes"] = modo_upd.strip().lower()

        tema = raw.get("tema")
        if isinstance(tema, str) and tema.strip().lower() in ("escuro", "claro"):
            clean["tema"] = tema.strip().lower()

        cor = raw.get("cor_destaque")
        if isinstance(cor, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", cor.strip()):
            clean["cor_destaque"] = cor.strip().upper()

        return clean

    def fetch_remote_config(self) -> dict[str, Any] | None:
        """Lê jarvis_config (id=1) já validada; None se offline/sem linha."""
        ok, parsed = self._request(
            "GET", "jarvis_config", query="select=*&id=eq.1&limit=1"
        )
        if not ok or not isinstance(parsed, list) or not parsed:
            return None
        return self.validate_remote_config(parsed[0])

    # ------------------------------------------------- comandos remotos
    def fetch_pending_commands(self, limit: int = 5) -> list[dict[str, Any]]:
        """Comandos pendentes do painel, do mais antigo para o mais novo."""
        safe_limit = max(1, min(50, int(limit or 5)))
        ok, parsed = self._request(
            "GET",
            "jarvis_comandos",
            query=(
                "select=id,comando,status,criado_em"
                f"&status=eq.pendente&order=criado_em.asc&limit={safe_limit}"
            ),
        )
        if not ok or not isinstance(parsed, list):
            return []
        commands: list[dict[str, Any]] = []
        for item in parsed:
            if isinstance(item, dict) and item.get("id") is not None and item.get("comando"):
                commands.append(
                    {
                        "id": item["id"],
                        "comando": str(item["comando"]),
                        "status": str(item.get("status") or "pendente"),
                        "criado_em": item.get("criado_em"),
                    }
                )
        return commands

    def complete_command(self, cmd_id: Any, ok: bool, resultado: str = "") -> bool:
        """Marca um comando como concluido/falhou com o resultado."""
        try:
            safe_id = int(cmd_id)
        except (TypeError, ValueError):
            return False
        payload = {
            "status": "concluido" if ok else "falhou",
            "resultado": str(resultado or "")[:2000],
            "executado_em": _now_iso(),
        }
        success, _ = self._request(
            "PATCH", "jarvis_comandos", payload, query=f"id=eq.{safe_id}"
        )
        return success

    # ------------------------------------------------- loop em background
    def start_background(
        self,
        status_provider: Callable[[], dict[str, Any]],
        command_handler: Callable[[str], str] | None = None,
        config_handler: Callable[[dict[str, Any]], None] | None = None,
        interval_seconds: float = 15,
    ) -> bool:
        """Inicia o ciclo painel<->Jarvis numa thread daemon.

        A cada ciclo: publica status, busca config remota (chama
        ``config_handler`` só quando muda) e executa comandos pendentes via
        ``command_handler(comando) -> str``. Falha de rede dobra o intervalo
        (backoff até 5 min) e sucesso restaura o intervalo normal.
        Retorna False se não configurado ou já rodando.
        """
        if not self.is_configured:
            return False
        if self._bg_thread is not None and self._bg_thread.is_alive():
            return False
        self._bg_stop.clear()
        base_interval = max(2.0, float(interval_seconds or 15))

        def _loop() -> None:
            wait = base_interval
            while not self._bg_stop.is_set():
                success = False
                try:
                    success = self._background_cycle(
                        status_provider, command_handler, config_handler
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Ciclo Supabase em background falhou: %s", exc)
                if success:
                    wait = base_interval
                else:
                    wait = min(wait * 2, 300.0)
                self._bg_stop.wait(wait)

        self._bg_thread = threading.Thread(
            target=_loop, name="supabase-background", daemon=True
        )
        self._bg_thread.start()
        return True

    def _background_cycle(
        self,
        status_provider: Callable[[], dict[str, Any]],
        command_handler: Callable[[str], str] | None,
        config_handler: Callable[[dict[str, Any]], None] | None,
    ) -> bool:
        try:
            status = status_provider() or {}
        except Exception as exc:  # noqa: BLE001
            logger.debug("status_provider falhou: %s", exc)
            status = {"online": True}
        pushed = self.push_status(status)

        if config_handler is not None:
            config = self.fetch_remote_config()
            if config is not None and config != self._last_remote_config:
                self._last_remote_config = config
                try:
                    config_handler(config)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("config_handler falhou: %s", exc)

        if command_handler is not None:
            for command in self.fetch_pending_commands():
                try:
                    resultado = command_handler(command["comando"])
                    self.complete_command(command["id"], True, str(resultado or "ok"))
                except Exception as exc:  # noqa: BLE001
                    logger.debug("command_handler falhou: %s", exc)
                    self.complete_command(command["id"], False, str(exc))

        return pushed

    def stop_background(self) -> None:
        self._bg_stop.set()
        thread = self._bg_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._bg_thread = None

    # ------------------------------------------------- sync original (async)
    def sync_memory_async(self, key: str, value: str, category: str = "general") -> None:
        """Envia memória para o Supabase em thread paralela (0ms no loop principal)."""
        if not self.is_configured:
            return

        def _worker() -> None:
            self._post("jarvis_memories", {"key": key, "value": value, "category": category})

        threading.Thread(target=_worker, name="supabase-sync-mem", daemon=True).start()

    def sync_conversation_async(self, role: str, content: str) -> None:
        """Envia interação para o Supabase em thread paralela."""
        if not self.is_configured or not self._sync_conversation_text:
            return

        def _worker() -> None:
            self._post("jarvis_conversations", {"role": role, "content": content})

        threading.Thread(target=_worker, name="supabase-sync-chat", daemon=True).start()

    def push_async(self, user_text: str, reply_text: str) -> None:
        """Envia o turno completo (usuário + resposta) em background (Fire-and-Forget)."""
        if not self.is_configured or not self._sync_conversation_text:
            return

        def _worker() -> None:
            if user_text.strip():
                self._post("jarvis_conversations", {"role": "user", "content": user_text.strip()})
            if reply_text.strip():
                self._post("jarvis_conversations", {"role": "assistant", "content": reply_text.strip()})

        threading.Thread(target=_worker, name="supabase-push-async", daemon=True).start()

    def sync_artifact_async(self, artifact_type: str, title: str, content: str, format_type: str = "markdown") -> None:
        """Envia artefato cognitivo para o Supabase em thread paralela."""
        if not self.is_configured:
            return

        def _worker() -> None:
            self._post(
                "jarvis_cognitive_artifacts",
                {"type": artifact_type, "title": title, "content": content, "format": format_type},
            )

        threading.Thread(target=_worker, name="supabase-sync-art", daemon=True).start()

    def sync_episodic_async(self, role: str, content: str, intent_type: str = "dialogue", lang: str = "pt") -> None:
        if not self.is_configured or not self._sync_conversation_text:
            return

        def _worker() -> None:
            self._post("jarvis_episodic_conversations", {"role": role, "content": content, "intent_type": intent_type, "language": lang})

        threading.Thread(target=_worker, name="supabase-sync-episodic", daemon=True).start()
