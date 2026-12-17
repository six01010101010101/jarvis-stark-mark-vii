"""Testes v1.3.0: extensão Supabase (status/eventos/config/comandos) + painel.

Usa um http_opener falso que captura as requisições — nenhum acesso de rede.
Também confere a consistência entre schema.sql, painel e o contrato de tabelas.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from jarvis.services.supabase_sync import SupabaseSyncService

PROJECT_DIR = Path(__file__).resolve().parents[1]
# v1.4.0: o painel passou a viver DENTRO do projeto (painel-admin/); a pasta
# irmã antiga continua aceita como alternativa.
PANEL_DIR = next(
    (d for d in (PROJECT_DIR / "painel-admin", PROJECT_DIR.parent / "painel-admin") if (d / "index.html").exists()),
    PROJECT_DIR / "painel-admin",
)

URL = "https://projeto-teste.supabase.co"
KEY = "chave-anon-de-teste"


class FakeResponse:
    def __init__(self, status: int = 201, body: Any = None) -> None:
        self.status = status
        self._body = b"" if body is None else json.dumps(body).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class FakeOpener:
    """Captura requisições e responde conforme a rota (método + tabela)."""

    def __init__(self, routes: dict[tuple[str, str], FakeResponse] | None = None) -> None:
        self.requests: list[dict[str, Any]] = []
        self.routes = routes or {}

    def __call__(self, req: Any, timeout: float = 0) -> FakeResponse:
        body = req.data.decode("utf-8") if req.data else ""
        self.requests.append(
            {
                "method": req.get_method(),
                "url": req.full_url,
                "headers": {k.lower(): v for k, v in req.headers.items()},
                "payload": json.loads(body) if body else None,
                "timeout": timeout,
            }
        )
        for (method, fragment), response in self.routes.items():
            if req.get_method() == method and fragment in req.full_url:
                return response
        return FakeResponse(201)


def make_service(opener: FakeOpener, **kwargs: Any) -> SupabaseSyncService:
    return SupabaseSyncService(URL, KEY, http_opener=opener, **kwargs)


# --------------------------------------------------------------- push_status
def test_push_status_upsert_whitelist_e_headers() -> None:
    opener = FakeOpener()
    service = make_service(opener)

    ok = service.push_status(
        {
            "online": True,
            "versao": "1.3.0",
            "microfone_nome": "DGM",
            "microfone_sinal": "forte",
            "plano_gemini": "gratuito",
            "ultimo_comando": "que horas são",
            "ultima_resposta": "meio-dia",
            "ultimo_erro": "",
            "iniciado_em": "2026-12-11T00:00:00+00:00",
            "coluna_inventada": "não pode subir",
            "id": 99,
        }
    )

    assert ok
    (req,) = opener.requests
    assert req["method"] == "POST"
    assert req["url"] == f"{URL}/rest/v1/jarvis_status"
    assert req["headers"]["apikey"] == KEY
    assert req["headers"]["authorization"] == f"Bearer {KEY}"
    assert "resolution=merge-duplicates" in req["headers"]["prefer"]
    payload = req["payload"]
    assert payload["id"] == 1  # id forçado, não o 99 enviado
    assert payload["versao"] == "1.3.0"
    assert payload["microfone_nome"] == "DGM"
    assert "coluna_inventada" not in payload
    assert payload["atualizado_em"]  # preenchido pelo serviço


def test_push_status_sem_texto_de_conversa_quando_toggle_desligado() -> None:
    opener = FakeOpener()
    service = make_service(opener, sync_conversation_text=False)
    service.push_status({"online": True, "ultimo_comando": "segredo", "ultima_resposta": "segredo"})
    payload = opener.requests[0]["payload"]
    assert payload["ultimo_comando"] == ""
    assert payload["ultima_resposta"] == ""


# ---------------------------------------------------------------- push_event
def test_push_event_registra_tipo_e_texto() -> None:
    opener = FakeOpener()
    service = make_service(opener)
    assert service.push_event("comando", "toca minha música")
    (req,) = opener.requests
    assert req["url"].endswith("/rest/v1/jarvis_eventos")
    assert req["payload"] == {"tipo": "comando", "texto": "toca minha música"}


def test_push_event_toggle_esvazia_texto_de_conversa_mas_nao_tecnico() -> None:
    opener = FakeOpener()
    service = make_service(opener, sync_conversation_text=False)
    service.push_event("resposta", "texto privado")
    service.push_event("erro", "microfone sumiu")
    assert opener.requests[0]["payload"]["texto"] == ""
    assert opener.requests[1]["payload"]["texto"] == "microfone sumiu"


# --------------------------------------------------------- validate config
def test_validate_remote_config_clampa_e_limpa() -> None:
    clean = SupabaseSyncService.validate_remote_config(
        {
            "sensibilidade": 99,
            "microfone_nome": "  " + "D" * 200 + "  ",
            "modo_amigo": True,
            "palavra_ativacao": "  JARVIS2 ",
            "outra_coisa": "ignorar",
        }
    )
    assert clean["sensibilidade"] == 6.0
    assert len(clean["microfone_nome"]) == 120
    assert clean["modo_amigo"] is True
    assert clean["palavra_ativacao"] == "jarvis2"
    assert "outra_coisa" not in clean

    assert SupabaseSyncService.validate_remote_config({"sensibilidade": 0.2}) == {
        "sensibilidade": 1.0
    }
    assert SupabaseSyncService.validate_remote_config({"sensibilidade": 3.5}) == {
        "sensibilidade": 3.5
    }


def test_validate_remote_config_rejeita_invalidos() -> None:
    assert SupabaseSyncService.validate_remote_config(
        {
            "sensibilidade": "alto",
            "microfone_nome": "   ",
            "modo_amigo": "sim",
            "palavra_ativacao": "ei jarvis!",
        }
    ) == {}
    assert SupabaseSyncService.validate_remote_config({"palavra_ativacao": "a"}) == {}
    assert SupabaseSyncService.validate_remote_config({"palavra_ativacao": "x" * 21}) == {}
    assert SupabaseSyncService.validate_remote_config({"sensibilidade": True}) == {}


# ------------------------------------------------- v1.3.2: novos campos
def test_validate_remote_config_v132_novos_campos() -> None:
    clean = SupabaseSyncService.validate_remote_config(
        {
            "nome_usuario": "  Seu Nome  ",
            "idioma": "en-US",
            "ganho_automatico": False,
            "avisar_sem_sinal": True,
            "voz_perfil": "Feminina",
            "voz_velocidade": 999,
            "voz_volume": 2.5,
            "responder_em_voz_alta": False,
            "plano_gemini": "PRO",
            "usar_reserva": True,
            "modo_atualizacoes": "avisar",
            "verificar_ao_abrir": False,
            "tema": "claro",
            "cor_destaque": "#ff8800",
            "sync_supabase": True,
            "sync_conversas": False,
            "modo_desenvolvedor": True,
        }
    )
    assert clean == {
        "nome_usuario": "Seu Nome",
        "idioma": "en-US",
        "ganho_automatico": False,
        "avisar_sem_sinal": True,
        "voz_perfil": "feminina",
        "voz_velocidade": 240,  # clamp 120..240
        "voz_volume": 1.0,  # clamp 0..1
        "responder_em_voz_alta": False,
        "plano_gemini": "pro",
        "usar_reserva": True,
        "modo_atualizacoes": "avisar",
        "verificar_ao_abrir": False,
        "tema": "claro",
        "cor_destaque": "#FF8800",
        "sync_supabase": True,
        "sync_conversas": False,
        "modo_desenvolvedor": True,
    }


def test_validate_remote_config_v132_rejeita_novos_invalidos() -> None:
    assert SupabaseSyncService.validate_remote_config(
        {
            "nome_usuario": "   ",
            "idioma": "fr-FR",
            "ganho_automatico": "sim",
            "voz_perfil": "robô",
            "voz_velocidade": "rápido",
            "voz_volume": "alto",
            "plano_gemini": "ultra",
            "modo_atualizacoes": "sempre",
            "tema": "neon",
            "cor_destaque": "azul",
        }
    ) == {}
    assert SupabaseSyncService.validate_remote_config({"voz_velocidade": 50}) == {
        "voz_velocidade": 120
    }
    assert SupabaseSyncService.validate_remote_config({"voz_volume": -1}) == {
        "voz_volume": 0.0
    }
    assert SupabaseSyncService.validate_remote_config({"cor_destaque": "#12"}) == {}
    assert SupabaseSyncService.validate_remote_config({"nome_usuario": "x" * 100}) == {
        "nome_usuario": "x" * 80
    }
    assert SupabaseSyncService.validate_remote_config("não é dict") == {}  # type: ignore[arg-type]


# ------------------------------------------------------------- fetch config
def test_fetch_remote_config_parseia_e_valida() -> None:
    opener = FakeOpener(
        {
            ("GET", "jarvis_config"): FakeResponse(
                200,
                [{"id": 1, "sensibilidade": 4.5, "microfone_nome": "DGM",
                  "modo_amigo": False, "palavra_ativacao": "Jarvis", "lixo": 1}],
            )
        }
    )
    service = make_service(opener)
    config = service.fetch_remote_config()
    assert config == {
        "sensibilidade": 4.5,
        "microfone_nome": "DGM",
        "modo_amigo": False,
        "palavra_ativacao": "jarvis",
    }
    assert "id=eq.1" in opener.requests[0]["url"]


def test_fetch_remote_config_vazia_retorna_none() -> None:
    opener = FakeOpener({("GET", "jarvis_config"): FakeResponse(200, [])})
    assert make_service(opener).fetch_remote_config() is None


# ------------------------------------------------------------------ comandos
def test_fetch_pending_commands_e_complete_command() -> None:
    opener = FakeOpener(
        {
            ("GET", "jarvis_comandos"): FakeResponse(
                200,
                [
                    {"id": 7, "comando": "testar_microfone", "status": "pendente",
                     "criado_em": "2026-12-11T00:00:00+00:00"},
                    {"id": None, "comando": "quebrado"},
                ],
            )
        }
    )
    service = make_service(opener)
    commands = service.fetch_pending_commands(limit=5)
    assert commands == [
        {"id": 7, "comando": "testar_microfone", "status": "pendente",
         "criado_em": "2026-12-11T00:00:00+00:00"}
    ]
    assert "status=eq.pendente" in opener.requests[0]["url"]
    assert "order=criado_em.asc" in opener.requests[0]["url"]

    assert service.complete_command(7, True, "microfone ok")
    patch = opener.requests[1]
    assert patch["method"] == "PATCH"
    assert "jarvis_comandos?id=eq.7" in patch["url"]
    assert patch["payload"]["status"] == "concluido"
    assert patch["payload"]["resultado"] == "microfone ok"
    assert patch["payload"]["executado_em"]

    assert service.complete_command(8, False, "deu ruim")
    assert opener.requests[2]["payload"]["status"] == "falhou"
    assert service.complete_command("não-numero", True, "x") is False


# ------------------------------------------------------------ offline / off
def test_offline_nao_levanta_excecao() -> None:
    def opener_quebrado(req: Any, timeout: float = 0) -> Any:
        raise OSError("sem internet")

    service = SupabaseSyncService(URL, KEY, http_opener=opener_quebrado)
    assert service.push_status({"online": True}) is False
    assert service.push_event("info", "oi") is False
    assert service.fetch_remote_config() is None
    assert service.fetch_pending_commands() == []
    assert service.complete_command(1, True, "ok") is False


def test_http_erro_retorna_false() -> None:
    opener = FakeOpener({("POST", "jarvis_status"): FakeResponse(401, {"message": "no"})})
    assert make_service(opener).push_status({"online": True}) is False


def test_desabilitado_e_nao_configurado_sao_noop() -> None:
    opener = FakeOpener()
    disabled = make_service(opener, enabled=False)
    assert not disabled.is_configured
    assert disabled.push_status({"online": True}) is False
    assert disabled.push_event("info", "oi") is False
    assert disabled.fetch_remote_config() is None
    assert disabled.fetch_pending_commands() == []
    disabled.sync_memory_async("k", "v")
    disabled.sync_conversation_async("user", "oi")
    assert disabled.start_background(lambda: {"online": True}) is False
    assert opener.requests == []

    sem_chave = SupabaseSyncService(URL, "", http_opener=opener)
    assert not sem_chave.is_configured
    assert sem_chave.push_status({"online": True}) is False
    assert opener.requests == []


def test_sync_conversa_respeita_toggle() -> None:
    opener = FakeOpener()
    service = make_service(opener, sync_conversation_text=False)
    service.sync_conversation_async("user", "privado")
    service.push_async("privado", "resposta privada")
    service.sync_episodic_async("user", "privado")
    time.sleep(0.2)
    assert opener.requests == []

    service.sync_memory_async("musica_preferida", "x")
    deadline = time.time() + 2
    while not opener.requests and time.time() < deadline:
        time.sleep(0.02)
    assert opener.requests[0]["url"].endswith("/rest/v1/jarvis_memories")


# --------------------------------------------------------------- background
def test_background_publica_aplica_config_e_executa_comando() -> None:
    opener = FakeOpener(
        {
            ("GET", "jarvis_config"): FakeResponse(
                200, [{"id": 1, "sensibilidade": 2.0, "modo_amigo": True}]
            ),
            ("GET", "jarvis_comandos"): FakeResponse(
                200, [{"id": 3, "comando": "testar_microfone", "status": "pendente"}]
            ),
        }
    )
    service = make_service(opener)
    configs: list[dict[str, Any]] = []
    done = threading.Event()

    def command_handler(comando: str) -> str:
        done.set()
        return f"executado: {comando}"

    assert service.start_background(
        status_provider=lambda: {"online": True, "versao": "1.3.0"},
        command_handler=command_handler,
        config_handler=configs.append,
        interval_seconds=15,
    )
    try:
        assert done.wait(timeout=5)
        # dá tempo do complete_command sair
        deadline = time.time() + 2
        while time.time() < deadline and not any(
            r["method"] == "PATCH" for r in opener.requests
        ):
            time.sleep(0.02)
    finally:
        service.stop_background()

    urls = [(r["method"], r["url"]) for r in opener.requests]
    assert any(m == "POST" and "jarvis_status" in u for m, u in urls)
    assert configs == [{"sensibilidade": 2.0, "modo_amigo": True}]
    patch = next(r for r in opener.requests if r["method"] == "PATCH")
    assert patch["payload"]["status"] == "concluido"
    assert patch["payload"]["resultado"] == "executado: testar_microfone"


def test_background_handler_que_falha_marca_falhou() -> None:
    opener = FakeOpener(
        {
            ("GET", "jarvis_comandos"): FakeResponse(
                200, [{"id": 4, "comando": "explodir", "status": "pendente"}]
            )
        }
    )
    service = make_service(opener)
    service._background_cycle(  # ciclo único, sem thread
        status_provider=lambda: {"online": True},
        command_handler=lambda comando: (_ for _ in ()).throw(RuntimeError("boom")),
        config_handler=None,
    )
    patch = next(r for r in opener.requests if r["method"] == "PATCH")
    assert patch["payload"]["status"] == "falhou"
    assert "boom" in patch["payload"]["resultado"]


# ------------------------------------------------- consistência painel/schema
CONTRACT_TABLES = {
    "jarvis_status": ["online", "versao", "microfone_nome", "microfone_sinal",
                      "plano_gemini", "ultimo_comando", "ultima_resposta",
                      "ultimo_erro", "iniciado_em", "atualizado_em"],
    "jarvis_eventos": ["tipo", "texto", "criado_em"],
    "jarvis_config": ["sensibilidade", "microfone_nome", "modo_amigo",
                      "palavra_ativacao", "atualizado_em",
                      # v1.3.2 (Painel Admin v2): demais abas de configurações
                      "nome_usuario", "idioma", "ganho_automatico",
                      "avisar_sem_sinal", "voz_perfil", "voz_velocidade",
                      "voz_volume", "responder_em_voz_alta", "plano_gemini",
                      "usar_reserva", "modo_atualizacoes", "verificar_ao_abrir",
                      "tema", "cor_destaque", "sync_supabase", "sync_conversas",
                      "modo_desenvolvedor"],
    "jarvis_comandos": ["comando", "status", "resultado", "criado_em", "executado_em"],
    "jarvis_memories": ["key", "value", "category", "criado_em"],
    "jarvis_conversations": ["role", "content", "criado_em"],
    "jarvis_cognitive_artifacts": ["type", "title", "content", "format", "criado_em"],
    "jarvis_episodic_conversations": ["role", "content", "intent_type", "language", "criado_em"],
}


def test_schema_contem_contrato_e_rls() -> None:
    schema = (PANEL_DIR / "supabase" / "schema.sql").read_text(encoding="utf-8")
    for table, columns in CONTRACT_TABLES.items():
        assert f"create table if not exists public.{table}" in schema, table
        assert f"alter table public.{table}" in schema and "enable row level security" in schema
        for column in columns:
            assert column in schema, f"{table}.{column}"
    assert "check (id = 1)" in schema
    assert "generated always as identity" in schema
    assert "default 'pendente'" in schema
    assert "jarvis_memories_key_unique" in schema
    # seed da config
    assert "insert into public.jarvis_config" in schema
    # políticas: authenticated total + anon mínimo
    assert "to authenticated" in schema
    assert "to anon" in schema


def test_painel_referencia_mesmas_tabelas_e_login() -> None:
    app_js = (PANEL_DIR / "app.js").read_text(encoding="utf-8")
    for table in ("jarvis_status", "jarvis_eventos", "jarvis_config",
                  "jarvis_comandos", "jarvis_memories", "jarvis_conversations"):
        assert f'"{table}"' in app_js, table
    assert "signInWithPassword" in app_js
    assert "signInWithOAuth" in app_js
    assert '"google"' in app_js
    assert '"github"' in app_js  # v1.3.2: botão GitHub
    assert "signUp" in app_js  # cadastro manual por e-mail
    # v1.3.2: erro de provedor não ativado tratado sem travar
    assert "validation_failed" in app_js
    assert "Unsupported provider" in app_js or "unsupported provider" in app_js.lower()
    assert "btn-oauth-desativado" in app_js
    assert "Login por telefone em breve" in (PANEL_DIR / "index.html").read_text(encoding="utf-8")
    assert "textContent" in app_js
    assert ".innerHTML" not in app_js  # texto do banco nunca via innerHTML
    for comando in ("verificar_atualizacao", "testar_microfone", "detectar_microfone"):
        assert comando in (PANEL_DIR / "index.html").read_text(encoding="utf-8")


# ------------------------------------------------- v1.3.2: contrato painel
def _schema_config_columns(schema: str) -> set[str]:
    """Colunas de jarvis_config declaradas no schema.sql (create + alters)."""
    import re

    cols = set()
    for nome in re.findall(r"add column if not exists (\w+)", schema):
        cols.add(nome)
    bloco = re.search(
        r"create table if not exists public\.jarvis_config \((.*?)\);",
        schema, re.S,
    )
    assert bloco, "bloco jarvis_config não encontrado no schema"
    for nome in re.findall(r"^\s*(\w+)\s+", bloco.group(1), re.M):
        cols.add(nome)
    return cols


def test_schema_cobre_todos_os_campos_do_painel_e_do_sync() -> None:
    """Toda coluna que o painel lê/escreve e tudo que o sync aceita existe
    no schema.sql — sem campo órfão dos dois lados."""
    import re

    schema = (PANEL_DIR / "supabase" / "schema.sql").read_text(encoding="utf-8")
    cols = _schema_config_columns(schema)
    index = (PANEL_DIR / "index.html").read_text(encoding="utf-8")
    campos_painel = set(re.findall(r'data-cfg="([^"]+)"', index))
    assert campos_painel, "painel sem campos data-cfg"
    assert campos_painel <= cols, f"campos do painel sem coluna: {campos_painel - cols}"

    # Tudo que validate_remote_config aceita tem coluna (amostra representativa).
    amostra = {
        "sensibilidade": 3.0, "microfone_nome": "DGM", "modo_amigo": True,
        "palavra_ativacao": "jarvis", "nome_usuario": "Ken", "idioma": "pt-BR",
        "ganho_automatico": True, "avisar_sem_sinal": True,
        "voz_perfil": "masculina", "voz_velocidade": 175, "voz_volume": 1.0,
        "responder_em_voz_alta": True, "plano_gemini": "auto",
        "usar_reserva": True, "modo_atualizacoes": "automatico",
        "verificar_ao_abrir": True, "tema": "escuro", "cor_destaque": "#00D4FF",
        "sync_supabase": True, "sync_conversas": True,
        "modo_desenvolvedor": False,
    }
    aceitos = set(SupabaseSyncService.validate_remote_config(amostra))
    assert aceitos == set(amostra), f"validate rejeitou: {set(amostra) - aceitos}"
    assert aceitos <= cols, f"campos aceitos sem coluna: {aceitos - cols}"


def test_painel_nao_referencia_tabela_fora_do_schema() -> None:
    import re

    schema = (PANEL_DIR / "supabase" / "schema.sql").read_text(encoding="utf-8")
    tabelas_schema = set(re.findall(r"create table if not exists public\.(\w+)", schema))
    app_js = (PANEL_DIR / "app.js").read_text(encoding="utf-8")
    tabelas_painel = set(re.findall(r'\.from\("([^"]+)"\)', app_js))
    assert tabelas_painel, "painel sem .from()"
    assert tabelas_painel <= tabelas_schema, f"tabelas sem schema: {tabelas_painel - tabelas_schema}"


def test_painel_sem_chave_service_role() -> None:
    """Só a chave anon pode existir no painel; service_role nunca como valor.
    config.js mantém o aviso em comentário (o teste antigo cobre isso) e
    index.html menciona a chave só no texto de ajuda da tela de setup."""
    import base64
    import json
    import re

    app_js = (PANEL_DIR / "app.js").read_text(encoding="utf-8")
    index = (PANEL_DIR / "index.html").read_text(encoding="utf-8")
    assert "service_role" not in app_js
    assert "eyJ" not in app_js and "eyJ" not in index  # nenhum JWT no código
    assert index.count("service_role") == 1  # só o aviso "nunca a service_role"
    assert "nunca a" in index.split("service_role")[0][-20:]
    config_js = (PANEL_DIR / "config.js").read_text(encoding="utf-8")
    tokens = re.findall(r'"(eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)"', config_js)
    assert len(tokens) == 1, "esperava exatamente um JWT (a chave anon) no config.js"
    payload_b64 = tokens[0].split(".")[1] + "=" * (-len(tokens[0].split(".")[1]) % 4)
    payload = json.loads(base64.urlsafe_b64decode(payload_b64))
    assert payload.get("role") == "anon", f"chave no config.js não é anon: {payload.get('role')}"


IDS_OBRIGATORIOS = [
    # auth
    "btn-google", "btn-github", "btn-cadastrar", "btn-entrar", "login-erro",
    # status / ações do topo
    "status-badge", "st-versao", "st-microfone", "st-sinal", "st-plano",
    "btn-tema", "btn-atualizar", "btn-sair",
    # configurações (uma por aba)
    "cfg-nome-usuario", "cfg-idioma", "cfg-sensibilidade", "cfg-microfone",
    "cfg-ganho-automatico", "cfg-voz-perfil", "cfg-voz-velocidade",
    "cfg-voz-volume", "cfg-modo-amigo", "cfg-palavra", "cfg-plano-gemini",
    "cfg-modo-atualizacoes", "cfg-tema", "cfg-cor-destaque",
    "cfg-sync-supabase", "cfg-sync-conversas", "cfg-modo-desenvolvedor",
    "config-feedback",
    # microfone / comandos / dev
    "mic-barra", "mic-pico", "mic-veredito", "btn-mic-iniciar", "btn-mic-parar",
    "btn-frase-teste", "btn-verificar-agora", "lista-comandos",
    "btn-copiar-diagnostico", "lista-logs", "dev-versao",
    "lista-atividade",
]


def test_html_bem_formado_e_ids_obrigatorios() -> None:
    """Smoke check sem node: html.parser confere o aninhamento e coleta ids."""
    from html.parser import HTMLParser

    class Verificador(HTMLParser):
        VOID = {"meta", "link", "input", "br", "hr", "img"}

        def __init__(self) -> None:
            super().__init__(convert_charrefs=True)
            self.pilha: list[str] = []
            self.ids: set[str] = set()
            self.erros: list[str] = []

        def handle_starttag(self, tag: str, attrs: list) -> None:
            for nome, valor in attrs:
                if nome == "id" and valor:
                    assert valor not in self.ids, f"id duplicado: {valor}"
                    self.ids.add(valor)
            if tag not in self.VOID:
                self.pilha.append(tag)

        def handle_endtag(self, tag: str) -> None:
            if tag in self.VOID:
                return
            if not self.pilha:
                self.erros.append(f"fechamento sem abertura: </{tag}>")
            elif self.pilha[-1] != tag:
                self.erros.append(
                    f"aninhamento errado: esperado </{self.pilha[-1]}>, achado </{tag}>"
                )
                while self.pilha and self.pilha[-1] != tag:
                    self.pilha.pop()
                if self.pilha:
                    self.pilha.pop()
            else:
                self.pilha.pop()

    index = (PANEL_DIR / "index.html").read_text(encoding="utf-8")
    ver = Verificador()
    ver.feed(index)
    ver.close()
    assert not ver.erros, ver.erros
    assert not ver.pilha, f"tags sem fechar: {ver.pilha}"
    faltando = [i for i in IDS_OBRIGATORIOS if i not in ver.ids]
    assert not faltando, f"ids obrigatórios ausentes: {faltando}"
    # todo id referenciado pelo app.js existe no HTML
    import re

    app_js = (PANEL_DIR / "app.js").read_text(encoding="utf-8")
    usados = set(re.findall(r'\$\("([^"]+)"\)', app_js))
    ausentes = sorted(usados - ver.ids)
    assert not ausentes, f"app.js usa ids sem elemento: {ausentes}"


def test_config_placeholders_e_render_yaml() -> None:
    config_js = (PANEL_DIR / "config.js").read_text(encoding="utf-8")
    # v1.3.1: painel já publicado e pré-conectado ao Supabase real do Ken
    # (antes eram placeholders COLE_AQUI). A chave é a anon, pública por
    # design; a service_role nunca pode aparecer como valor.
    assert ".supabase.co" in config_js  # o painel no ar aponta para um projeto Supabase
    assert 'SUPABASE_URL: "COLE_AQUI' not in config_js
    assert 'SUPABASE_ANON_KEY: "COLE_AQUI' not in config_js
    assert "service_role" in config_js  # aviso para nunca usar

    render_yaml = (PANEL_DIR / "render.yaml").read_text(encoding="utf-8")
    assert "jarvis-painel-admin" in render_yaml
    assert "env: static" in render_yaml
    assert "staticPublishPath: ." in render_yaml

    index = (PANEL_DIR / "index.html").read_text(encoding="utf-8")
    assert "@supabase/supabase-js@2" in index
    assert "Falta conectar o Supabase" in index
    assert (PANEL_DIR / "styles.css").exists()
    assert (PANEL_DIR / "README-DEPLOY.md").exists()
