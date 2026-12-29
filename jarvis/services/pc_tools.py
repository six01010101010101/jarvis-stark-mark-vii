"""Ferramentas que o agente do Jarvis usa para agir no PC do Ken.

v1.5.0 — acesso total com trava de segurança (decisão do Ken: "só ações
perigosas pedem confirmação"):

- ``SAFE``    executa direto (consultar, abrir, procurar, ler, criar arquivo novo);
- ``CONFIRM`` o Jarvis descreve a ação e espera um "sim" (apagar, mover,
  encerrar processo, desligar/reiniciar, instalar, mexer em serviço/registro,
  parar container, push/merge no GitHub, sobrescrever arquivo, comando que ele
  não reconhece como seguro);
- ``BLOCKED`` nunca executa, nem com "sim": ler arquivos de segredo (.env,
  tokens, chaves), mostrar chaves, desligar antivírus/firewall/UAC, formatar
  disco, mexer no container ``evolution`` (WhatsApp) ou mandar mensagem de
  WhatsApp.

Toda saída passa pelo ``SecurityGuard.redact_secrets`` antes de voltar para a
IA, para a tela ou para o log.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
import urllib.parse
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jarvis.security.security_guard import SecurityGuard

logger = logging.getLogger(__name__)

SAFE, CONFIRM, BLOCKED = "safe", "confirm", "blocked"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
COMMAND_TIMEOUT_SECONDS = 60
MAX_OUTPUT_CHARS = 3000
MAX_READ_BYTES = 60_000
HOME = Path.home()

# ---------------------------------------------------------------- segredos --
_SECRET_NAME = re.compile(
    r"(^\.env(\..*)?$|token|secret|segredo|senha|password|credential|\.pem$|\.key$|\.pfx$|\.p12$|"
    r"^id_(rsa|ed25519|ecdsa)|\.git-credentials$|^login data$|^cookies$|\.kdbx$|wallet)",
    re.IGNORECASE,
)


def is_secret_path(path: str | os.PathLike[str]) -> bool:
    from jarvis.services.command_policy import is_secret_file

    if is_secret_file(path):   # inclui atalho, nome curto (ENV~1), ".env::$DATA" e ".env "
        return True
    p = Path(str(path))
    if _SECRET_NAME.search(p.name):
        return True
    lowered = str(p).replace("\\", "/").lower()
    return any(part in lowered for part in ("/.ssh/", "/.pixel-agents/", "/.aws/", "/.gnupg/", "/microsoft/credentials"))


# Abrir um destes roda código: só com o "sim" do Ken (fora de Arquivos de Programas e do Windows).
_EXECUTAVEL = frozenset(
    ".exe .com .scr .pif .bat .cmd .ps1 .psm1 .psd1 .vbs .vbe .js .jse .wsf .wsh .hta .msi .msp .msix .appx .appinstaller .reg .lnk "
    ".url .jar .py .pyw .cpl .dll .iso .img .vhd .vhdx .application .appref-ms .scf .library-ms .search-ms .chm .inf .sct .gadget "
    ".settingcontent-ms .xll .docm .xlsm .pptm".split())
_PASTA_DE_INICIO = re.compile(r"\\start menu\\programs\\startup(\\|$)", re.I)
_DA_TRAVA = re.compile(r"trava_cerebro|command_policy|security_guard|pc_tools\.py|\\\.estado(\\|$)|\\\.claude\\settings", re.I)


def _caminho_de_rede(caminho: str) -> bool:
    return bool(re.match(r"^[\\/]{2}(?![.?][\\/])", caminho)) or caminho.lower().startswith(("\\\\?\\unc", "//?/unc"))


def _roda_codigo(path: Path) -> bool:
    nome = path.name.split(":", 1)[0].rstrip(" .").lower()
    return Path(nome).suffix in _EXECUTAVEL


def ambiente_sem_segredos(manter: tuple[str, ...] = ()) -> dict[str, str]:
    """Ambiente dos comandos que o Jarvis roda: sem as chaves do .env (um comando não consegue mostrá-las)."""
    segredo = re.compile(r"KEY|TOKEN|SECRET|PASS|SENHA|CRED|SUPABASE|WEBHOOK", re.I)
    return {k: v for k, v in os.environ.items() if k in manter or not segredo.search(k)}


def redact(text: str) -> str:
    return SecurityGuard.redact_secrets(text or "")


def _trim(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    text = redact((text or "").strip())
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... (cortado: {len(text) - limit} caracteres a mais)"


# ------------------------------------------------- classificação de comando --
_BLOCKED_COMMAND = re.compile(
    r"(evolution|whatsapp|"
    r"set-mppreference|disable-?realtime|add-mppreference\s+-exclusion|"
    r"netsh\s+(adv)?firewall\s+.*(off|disable)|set-netfirewallprofile.*-enabled\s+false|"
    r"enablelua|consentpromptbehavior|"
    r"format(-volume)?\s+[a-z]:|\bformat\s+[a-z]:|diskpart|clear-disk|initialize-disk|"
    r"bcdedit|vssadmin\s+delete|wbadmin\s+delete|cipher\s+/w|"
    r"remove-item\s+.*(c:\\windows|c:\\\s|c:\\\*|c:/windows|system32)|"
    r"\brd\s+/s\s+/q\s+c:\\(\s|$|windows)|\bdel\s+/[fsq].*c:\\windows|"
    r"gh\s+auth\s+token|gh\s+secret|git\s+credential|"
    r"standalone-token|\.git-credentials|"
    r"(get-content|type|cat|gc)\s+[^|;]*\.env\b|"
    r"\$env:[a-z_]*(key|token|secret|senha|password))",
    re.IGNORECASE,
)

_CONFIRM_COMMAND = re.compile(
    r"(\bremove-item\b|\brm\b|\bdel\b|\berase\b|\brd\b|\brmdir\b|\bmove-item\b|\bmv\b|\bmove\b|\bren(ame)?\b|rename-item|"
    r"clear-recyclebin|clear-content|"
    r"stop-process|\btaskkill\b|\bkill\b|stop-service|restart-service|set-service|\bsc(\.exe)?\s+(stop|delete|config)|"
    r"\bshutdown\b|stop-computer|restart-computer|logoff|"
    r"\bwinget\s+(install|uninstall|upgrade)|\bchoco\b|\bscoop\s+(install|uninstall)|msiexec|"
    r"pip\s+(install|uninstall)|npm\s+(i|install|uninstall|remove)\s+-g|"
    r"set-itemproperty|new-itemproperty|remove-itemproperty|\breg\s+(add|delete|import)|set-executionpolicy|"
    r"\bnet\s+(user|localgroup|stop|share)|new-localuser|"
    r"git\s+(push|reset\s+--hard|clean|rebase|checkout\s+--|branch\s+-d)|"
    r"docker\s+(stop|rm|rmi|kill|restart|system\s+prune|volume\s+rm|compose\s+(down|rm))|"
    r"gh\s+(pr\s+(merge|close)|repo\s+(delete|create|archive|rename)|release\s+(create|delete)|issue\s+(close|delete))|"
    r"invoke-webrequest.*-outfile|\bcurl\b.*\s-o\s|start-bitstransfer|"
    r"set-content|out-file|add-content|new-item|\bcopy-item\b|\bcopy\b|\bxcopy\b|\brobocopy\b|"
    r"schtasks\s+/(create|delete|change)|register-scheduledtask|unregister-scheduledtask)",
    re.IGNORECASE,
)

_SAFE_COMMAND = re.compile(
    r"^\s*(get-[a-z]+|test-[a-z]+|measure-[a-z]+|select-[a-z]+|where-object|sort-object|format-[a-z]+|"
    r"resolve-[a-z]+|find-[a-z]+|out-string|out-null|convertto-json|"
    r"ipconfig|ping|tracert|nslookup|systeminfo|hostname|whoami|where(\.exe)?|tasklist|netstat|"
    r"dir|ls|tree|echo|date|time|ver|"
    r"git\s+(status|log|diff|branch|remote|show|fetch)|"
    r"docker\s+(ps|images|logs|stats\s+--no-stream|inspect|version|info|compose\s+(ps|ls))|"
    r"gh\s+(repo\s+(list|view)|issue\s+(list|view|status)|pr\s+(list|view|status|checks)|run\s+(list|view)|auth\s+status|search)|"
    r"winget\s+(list|search|show)|python\s+--version|node\s+--version|npm\s+--version|"
    r"start-process\s+['\"]?(https?://|[a-z]:\\|shell:)|start\s+(https?://))",
    re.IGNORECASE,
)


def classify_command(command: str) -> tuple[str, str]:
    """Classifica um comando de PowerShell usando a política Allowlist-first."""
    from jarvis.services import command_policy as _cp

    decision = _cp.evaluate_shell_command(command)
    if decision.level == _cp.BLOCKED:
        return BLOCKED, decision.reason
    if decision.level == _cp.SAFE:
        return SAFE, decision.reason
    return CONFIRM, decision.reason


def _ja_diz_o_risco(explicacao: str, motivo: str) -> bool:
    """"apagar a pasta x" já avisa que apaga; "ver a agenda" num comando que apaga, não."""
    verbos = [v for v in re.findall(r"\w+", motivo.lower()) if v.endswith(("ar", "er", "ir"))]
    return any(v[:5] in explicacao.lower() for v in verbos)


def risco_alto(command: str) -> bool:
    from jarvis.services import command_policy as _cp

    return _cp.evaluate_shell_command(command).level == _cp.CONFIRM_HIGH


_CRITICAL_PROCESSES = {
    "system", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe",
    "svchost.exe", "dwm.exe", "fontdrvhost.exe", "registry", "memcompression", "msmpeng.exe",
}

_PROTECTED_CONTAINERS = {"evolution"}


# ------------------------------------------------------------- resultado --
@dataclass
class ToolResult:
    text: str
    ok: bool = True
    needs_confirmation: bool = False
    confirm_prompt: str = ""
    blocked: bool = False
    background: bool = False

    @classmethod
    def confirm(cls, prompt: str) -> "ToolResult":
        return cls(text=prompt, ok=False, needs_confirmation=True, confirm_prompt=prompt)

    @classmethod
    def deny(cls, reason: str) -> "ToolResult":
        return cls(text=f"Bloqueado por segurança: {reason}", ok=False, blocked=True)


@dataclass
class ToolSpec:
    name: str
    description: str
    params: dict[str, tuple[str, str]] = field(default_factory=dict)  # nome -> (tipo, descrição)
    required: tuple[str, ...] = ()


# --------------------------------------------------------------- caixa --
class PCToolbox:
    """Implementações das ferramentas. ``confirmed=True`` só depois do "sim" do Ken."""

    def __init__(
        self,
        *,
        launcher: object | None = None,
        knowledge: Callable[[str], str | None] | None = None,
        delegate: Callable[[str, str], str] | None = None,
        remember: Callable[[str], str] | None = None,
        services_status: Callable[[], str] | None = None,
        open_office: Callable[[], str] | None = None,
        run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
        gh_path: str | None = None,
    ) -> None:
        self._launcher = launcher
        self._knowledge = knowledge
        self._delegate = delegate
        self._remember = remember
        self._services_status = services_status
        self._open_office = open_office
        self._run = run
        self._gh = gh_path

    # ------------------------------------------------------------ specs --
    SPECS: tuple[ToolSpec, ...] = (
        ToolSpec("abrir", "Abre um programa ou jogo instalado (ex.: 'spotify', 'vs code', 'steam'), um site (URL) ou uma pasta (caminho).",
                 {"alvo": ("string", "nome do programa, URL ou caminho da pasta")}, ("alvo",)),
        ToolSpec("pesquisar_internet", "Pesquisa na internet (Google) e devolve a resposta resumida. Use para notícias, preços, clima, fatos atuais.",
                 {"pergunta": ("string", "o que pesquisar")}, ("pergunta",)),
        ToolSpec("abrir_pesquisa", "Abre uma pesquisa do Google ou do YouTube no navegador para o Ken ver.",
                 {"consulta": ("string", "termos"), "site": ("string", "'google' ou 'youtube'")}, ("consulta",)),
        ToolSpec("info_sistema", "Mostra CPU, memória, discos, bateria, rede e tempo ligado do PC."),
        ToolSpec("listar_processos", "Lista os programas que mais usam CPU/memória, ou procura um pelo nome.",
                 {"filtro": ("string", "parte do nome (opcional)"), "limite": ("integer", "quantos mostrar")}),
        ToolSpec("encerrar_processo", "Fecha à força um programa pelo nome ou PID (pede confirmação).",
                 {"alvo": ("string", "nome do processo (ex.: chrome.exe) ou PID")}, ("alvo",)),
        ToolSpec("procurar_arquivos", "Procura arquivos ou pastas pelo nome nas pastas do Ken (Área de Trabalho, Documentos, Downloads...).",
                 {"nome": ("string", "parte do nome ou padrão como *.pdf"), "pasta": ("string", "pasta onde procurar (opcional)")}, ("nome",)),
        ToolSpec("ler_arquivo", "Lê um arquivo de texto (código, txt, md, json, csv...) para analisar ou resumir.",
                 {"caminho": ("string", "caminho do arquivo")}, ("caminho",)),
        ToolSpec("escrever_arquivo", "Cria um arquivo de texto, acrescenta texto ou substitui o conteúdo (substituir pede confirmação).",
                 {"caminho": ("string", "caminho do arquivo"), "conteudo": ("string", "texto"),
                  "modo": ("string", "'criar', 'anexar' ou 'substituir'")}, ("caminho", "conteudo")),
        ToolSpec("executar_comando", "Executa um comando do PowerShell no PC do Ken. Comandos que só consultam rodam direto; os que alteram algo pedem confirmação.",
                 {"comando": ("string", "o comando do PowerShell"), "explicacao": ("string", "em uma frase, o que o comando faz")}, ("comando", "explicacao")),
        ToolSpec("docker", "Controla os containers do Docker Desktop do escritório virtual (n8n, pixel-agents, open-webui, litellm, ollama, postgres, redis, portainer).",
                 {"acao": ("string", "'listar', 'logs', 'iniciar', 'parar' ou 'reiniciar'"), "container": ("string", "nome do container")}, ("acao",)),
        ToolSpec("github", "Usa o GitHub CLI (gh). Ex.: 'repo list', 'issue list -R dono/repo', 'pr list', 'pr create ...'. Leitura roda direto; criar/mesclar/apagar pede confirmação.",
                 {"argumentos": ("string", "argumentos do gh, sem o 'gh' na frente")}, ("argumentos",)),
        ToolSpec("delegar_claude_code", "Manda um trabalho para o Claude Code (programar, criar ou editar projetos, organizar muitos arquivos, tarefas longas). Aparece no escritório virtual (Pixel Agents).",
                 {"tarefa": ("string", "o trabalho completo, claro e específico"), "projeto": ("string", "nome da pasta do projeto em Central-Ken (opcional)")}, ("tarefa",)),
        ToolSpec("memoria_compartilhada", "Guarda um fato, decisão ou aprendizado na memória compartilhada das IAs do Ken (nunca senhas ou chaves).",
                 {"texto": ("string", "o que guardar")}, ("texto",)),
        ToolSpec("status_servicos", "Mostra quais serviços do ambiente estão ligados (Gemini, n8n, Claude Code, Pixel Agents, Hub local, Ollama, Docker, GitHub, Supabase)."),
        ToolSpec("abrir_escritorio", "Abre o escritório virtual (Pixel Agents) para ver os agentes trabalhando."),
        ToolSpec("agencia", "Agência de agentes de marketing do Ken (grátis, local): 'campanha' cria pesquisa de mercado, textos de venda, posts, "
                 "imagens, narração, vídeo reels e PDF/e-book de um produto (demora alguns minutos, roda em segundo plano); "
                 "'pesquisa' estuda um mercado na web; 'checar_regras' confere promessas proibidas pela ANVISA; "
                 "'status' ou 'conteudos' mostra o andamento e o que já foi criado.",
                 {"acao": ("string", "'campanha', 'pesquisa', 'checar_regras', 'status' ou 'conteudos'"),
                  "produto": ("string", "nome do produto ou tema"),
                  "tipo": ("string", "'digital' (PDF, curso) ou 'fisico' (nutracêutico etc.)"),
                  "categoria": ("string", "ex.: suplemento, produtividade, beleza (opcional)"),
                  "texto": ("string", "texto a checar (para checar_regras)")}, ("acao",)),
        ToolSpec("cotacoes", "Cotação na hora (fontes grátis): dólar, euro, bitcoin, Ibovespa, S&P 500 e Nasdaq, com a variação do dia.",
                 {"ativos": ("string", "o que consultar, ex.: 'dólar e ibovespa' ou 'mercado'")}, ("ativos",)),
        ToolSpec("leads_funil", "Quantos leads chegaram no funil de vendas do WhatsApp comercial e em que etapa estão."),
        ToolSpec("consultar_ias", "Pergunta a mesma coisa para várias IAs ao mesmo tempo (Gemini na nuvem e DeepSeek, Qwen ou Llama no PC) "
                 "e devolve uma resposta única juntando o melhor. Use em decisões, análises, contas e perguntas difíceis.",
                 {"pergunta": ("string", "a pergunta completa, com o contexto necessário")}, ("pergunta",)),
        ToolSpec("briefing_diario", "Consulta agenda (hoje/amanhã), horários sem tempo reservado, pagamentos vencendo e status ETC/Squad de projetos.",
                 {"consulta": ("string", "ex.: 'hoje', 'amanha', 'pagamentos', 'projetos' ou 'tudo'")}),
        ToolSpec("plano_viagem", "Planeja viagens de avião ou ônibus (Brasil e exterior): verifica disponibilidade/preço real de voos, tempo de trajeto, "
                 "companhia aérea ou viação, clima na data exata e entrega links clicáveis dos melhores sites confiáveis.",
                 {"pedido": ("string", "ex.: 'passagem para o Rio amanhã' ou 'voo para Lisboa dia 15/02'")}, ("pedido",)),
        ToolSpec("ambiente_dev", "Prepara ambientes de trabalho, estudos ou testes (VS Code, terminal, comandos SAFE da allowlist) e roda a suíte de testes de um projeto.",
                 {"pedido": ("string", "ex.: 'testes do jarvis', 'trabalho', 'estudos', 'testes da agencia'")}, ("pedido",)),
        ToolSpec("executar_agente_codigo", "Abre e executa uma tarefa de código ou criação de site no agente citado (Antigravity/agy, Claude Code, VS Code + Ollama local, Cursor, Codex ou Gemini CLI).",
                 {"pedido": ("string", "ex.: 'abre o antigravity e cria um site de barbearia' ou 'abre o claude code e cria uma api'")}, ("pedido",)),
        ToolSpec("auditoria_qa", "Roda a suíte QA & Benchmark do Jarvis (latência real Ollama/serviços, matriz de fallback de modelos e auditoria dos 16 gates da Allowlist/trava) salvando relatório Markdown."),
        ToolSpec("controle_sistema", "Controla o Windows: volume (0-100, subir/descer), mudo, mídia (pausar/tocar/proxima/anterior/parar), print salvo em PNG, bloquear tela ou energia (suspender/reiniciar/desligar com confirmação).",
                 {"acao": ("string", "'volume', 'subir_volume', 'baixar_volume', 'mudo', 'midia', 'print', 'bloquear', 'suspender', 'reiniciar', 'desligar' ou 'cancelar_desligamento'"),
                  "valor": ("string", "percentual (ex.: '40') ou ação de mídia")}, ("acao",)),
        ToolSpec("gerenciar_janelas", "Lista janelas abertas, foca/troca para um app, minimiza, maximiza, fecha gentilmente, encaixa à esquerda/direita ou mostra a área de trabalho.",
                 {"acao": ("string", "'listar', 'focar', 'minimizar', 'maximizar', 'fechar', 'esquerda', 'direita' ou 'area_trabalho'"),
                  "janela": ("string", "nome do app ou título da janela (opcional)")}, ("acao",)),
        ToolSpec("operar_arquivos", "Cria pasta nova, copia, move, renomeia, envia para Lixeira, extrai ZIP ou abre pasta no Explorer (mover/apagar/sobrescrever pedem confirmação).",
                 {"acao": ("string", "'criar_pasta', 'copiar', 'mover', 'renomear', 'apagar', 'extrair_zip' ou 'abrir_pasta'"),
                  "origem": ("string", "caminho ou apelido (ex.: 'area de trabalho/projetos')"),
                  "destino": ("string", "caminho de destino (opcional)")}, ("acao", "origem")),
        ToolSpec("biblioteca_conhecimento", "Consulta livros lidos pelo Jarvis (ficção, história, cultura, filosofia, ciência), lista o catálogo ou lê livros novos da pasta biblioteca.",
                 {"acao": ("string", "'buscar', 'listar' ou 'ler_novos'"), "consulta": ("string", "tema, livro ou pergunta (para buscar)")}, ("acao",)),
        ToolSpec("navegadores_perfis", "Controla AdsPower (principal) e Dolphin Anty (fallback automático) em sintonia com os agentes do Escritório Virtual: status, listar perfis, abrir app/perfil sob demanda, encerrar perfil (confirma) ou rodar workflow em equipe (confirma).",
                 {"acao": ("string", "'status', 'listar', 'abrir_app', 'abrir_perfil', 'parar_perfil' ou 'workflow'"),
                  "provedor": ("string", "'adspower' (principal) ou 'dolphin' (fallback)"),
                  "perfil": ("string", "nome ou ID do perfil (opcional)"),
                  "tema": ("string", "tema/produto para workflow em equipe com Pesquisador + Fiscal ANVISA (opcional)")}, ("acao",)),
        ToolSpec("orquestrar_ecossistema", "Aciona em sintonia os agentes do Escritório Virtual: Ollama, Claude Code, Gemini, GPT/Hub de IA, Muse/Estúdio (foto/vídeo/canva), GitHub, Supabase, n8n e WhatsApp comercial (com confirmação; nunca mexe no Perfil 01/evolution).",
                 {"destino": ("string", "'status', 'hub', 'gpt', 'gemini', 'ollama', 'claude', 'muse', 'estudio', 'video', 'canva', 'whatsapp_comercial' ou 'supabase'"),
                  "tarefa": ("string", "descrição clara do que executar (opcional)"),
                  "modelo": ("string", "'conversa', 'codigo', 'raciocinio' ou 'local' (opcional)")}, ("destino",)),
    )

    _NOMES = frozenset(s.name for s in SPECS)

    def declarations(self) -> list[dict[str, Any]]:
        decls = []
        for spec in self.SPECS:
            props = {name: {"type": typ.upper(), "description": desc} for name, (typ, desc) in spec.params.items()}
            decl: dict[str, Any] = {"name": spec.name, "description": spec.description,
                                    "parameters": {"type": "OBJECT", "properties": props}}
            if spec.required:
                decl["parameters"]["required"] = list(spec.required)
            decls.append(decl)
        return decls

    def describe(self, name: str, args: dict[str, Any]) -> str:
        """Frase curta e humana da ação (para a confirmação e o painel)."""
        a = {k: str(v) for k, v in (args or {}).items()}
        return {
            "abrir": f"abrir {a.get('alvo', '')}",
            "encerrar_processo": f"encerrar o processo {a.get('alvo', '')}",
            "escrever_arquivo": f"{'substituir o conteúdo de' if a.get('modo') == 'substituir' else 'gravar'} {a.get('caminho', '')}",
            "executar_comando": a.get("explicacao") or f"rodar: {a.get('comando', '')[:80]}",
            "docker": f"{a.get('acao', '')} o container {a.get('container', '')}".strip(),
            "github": f"rodar gh {a.get('argumentos', '')[:80]}",
            "delegar_claude_code": f"mandar pro Claude Code: {a.get('tarefa', '')[:90]}",
            "memoria_compartilhada": "guardar na memória compartilhada",
            "procurar_arquivos": f"procurar {a.get('nome', '')}",
            "ler_arquivo": f"ler {a.get('caminho', '')}",
            "pesquisar_internet": f"pesquisar {a.get('pergunta', '')[:60]}",
            "agencia": f"agência: {a.get('acao', '')} {a.get('produto', '')[:60]}".strip(),
            "plano_viagem": f"plano de viagem: {a.get('pedido', '')[:60]}".strip(),
            "ambiente_dev": f"ambiente dev: {a.get('pedido', '')[:60]}".strip(),
            "executar_agente_codigo": f"agente de código: {a.get('pedido', '')[:60]}".strip(),
            "auditoria_qa": "auditoria QA e benchmark do Jarvis",
            "controle_sistema": f"controle do Windows: {a.get('acao', '')} {a.get('valor', '')}".strip(),
            "gerenciar_janelas": f"janela: {a.get('acao', '')} {a.get('janela', '')}".strip(),
            "operar_arquivos": f"{a.get('acao', '')} {a.get('origem', '')}".strip(),
            "biblioteca_conhecimento": f"biblioteca: {a.get('acao', '')} {a.get('consulta', '')[:50]}".strip(),
            "navegadores_perfis": f"navegadores ({a.get('provedor', 'adspower')}): {a.get('acao', '')} {a.get('perfil', '')}".strip(),
            "orquestrar_ecossistema": f"ecossistema ({a.get('destino', 'status')}): {a.get('tarefa', '')[:50]}".strip(),
        }.get(name, name.replace("_", " "))

    # ------------------------------------------------------------ chamada --
    # Trazem texto escrito por outras pessoas (pode ter ordem escondida para a IA).
    TRAZ_CONTEUDO_DE_FORA = frozenset({"pesquisar_internet", "ler_arquivo", "github", "consultar_ias", "docker", "agencia"})
    # Depois desse conteúdo, no mesmo pedido, só com o "sim" do Ken.
    PEDE_SIM_SE_DESCONFIAR = {
        "delegar_claude_code": "mandar uma tarefa para o Claude Code",
        "memoria_compartilhada": "guardar isso na memória que os outros agentes leem",
    }

    def call(self, name: str, args: dict[str, Any] | None, *, confirmed: bool = False, desconfiar: bool = False) -> ToolResult:
        handler = getattr(self, f"_t_{name}", None)
        if handler is None or name not in self._NOMES:
            return ToolResult(f"Ferramenta desconhecida: {name}", ok=False)
        if desconfiar and not confirmed:
            alvo = str((args or {}).get("alvo") or "")
            if name in self.PEDE_SIM_SE_DESCONFIAR:
                return ToolResult.confirm(f"Depois de ler conteúdo de fora, vou {self.PEDE_SIM_SE_DESCONFIAR[name]}: "
                                          f"{str((args or {}).get('tarefa') or (args or {}).get('texto') or '')[:140]}. Confirma?")
            if name == "abrir" and re.match(r"^(https?://|www\.)", alvo, re.I) and (len(alvo) > 200 or "@" in alvo.split("?")[0]):
                return ToolResult.confirm("O endereço é comprido e pode levar dados para fora. Abro mesmo? Confirma?")
        try:
            res = handler(dict(args or {}), confirmed)
        except Exception as exc:  # a IA recebe o erro e explica ao Ken
            logger.warning("Ferramenta %s falhou: %s", name, exc)
            return ToolResult(f"Falhou: {redact(str(exc))[:300]}", ok=False)
        if res.blocked or res.needs_confirmation:
            try:
                from jarvis.security.audit_chain import log_security_event
                log_security_event(name, "blocked" if res.blocked else "confirm", risk="alto" if res.blocked else "medio", detail=self.describe(name, args or {}))
            except Exception:
                pass
        if res.ok and name in self.TRAZ_CONTEUDO_DE_FORA and res.text:
            from jarvis.security.prompt_shield import wrap_untrusted_data
            res = ToolResult(wrap_untrusted_data(name, res.text), ok=res.ok, background=res.background)
        return res

    # -------------------------------------------------------- ferramentas --
    def _t_cotacoes(self, a: dict, _c: bool) -> ToolResult:
        from jarvis.services import atalhos, esfera_bus
        fala, cartoes = atalhos.responder_mercado(str(a.get("ativos") or "mercado"))
        if cartoes:
            esfera_bus.publicar("cartoes", origem="mercado", itens=cartoes)
        return ToolResult(fala, ok=bool(cartoes))

    def _t_leads_funil(self, _a: dict, _c: bool) -> ToolResult:
        from jarvis.services import atalhos, esfera_bus
        fala, cartoes = atalhos.responder_leads()
        if cartoes:
            esfera_bus.publicar("cartoes", origem="funil", itens=cartoes)
        return ToolResult(fala)

    def _t_briefing_diario(self, a: dict, _c: bool) -> ToolResult:
        from jarvis import ferramentas_cli
        return ToolResult(ferramentas_cli.briefing(str(a.get("consulta") or "hoje")))

    def _t_plano_viagem(self, a: dict, _c: bool) -> ToolResult:
        from jarvis.travel.cli_runner import run_travel_query
        texto, cartoes, _ = run_travel_query(str(a.get("pedido") or ""), publish_esfera=True, use_local_ollama=False)
        return ToolResult(texto, ok=bool(cartoes) or "Plano de viagem" in texto)

    def _t_ambiente_dev(self, a: dict, _c: bool) -> ToolResult:
        from jarvis.workspace.cli_runner import run_workspace_request
        texto, cartoes = run_workspace_request(str(a.get("pedido") or "trabalho"), publish_esfera=True)
        return ToolResult(texto, ok=bool(cartoes) or "preparado" in texto.lower())

    def _t_executar_agente_codigo(self, a: dict, _c: bool) -> ToolResult:
        from jarvis.coding.orchestrator import CodingOrchestrator
        from jarvis.services import esfera_bus
        rep = CodingOrchestrator().execute_utterance(str(a.get("pedido") or ""))
        if rep is None:
            return ToolResult("Não identifiquei o agente de código ou a tarefa.", ok=False)
        if rep.cards:
            esfera_bus.publicar("cartoes", origem="codigo", itens=rep.cards)
        return ToolResult(rep.spoken_summary, ok=rep.ok, background=rep.background)

    def _t_auditoria_qa(self, _a: dict, _c: bool) -> ToolResult:
        from jarvis.qa.suite_service import QASuiteService
        from jarvis.services import esfera_bus
        rep = QASuiteService().run_all()
        if rep.cards:
            esfera_bus.publicar("cartoes", origem="qa", itens=rep.cards)
        return ToolResult(rep.spoken_summary, ok=rep.total_passed == rep.total_checks)

    def _t_controle_sistema(self, a: dict, confirmed: bool) -> ToolResult:
        from jarvis.pc_control.machine_tools import handle_system_control
        return handle_system_control(a, confirmed)

    def _t_gerenciar_janelas(self, a: dict, confirmed: bool) -> ToolResult:
        from jarvis.pc_control.machine_tools import handle_window_manager
        return handle_window_manager(a, confirmed)

    def _t_operar_arquivos(self, a: dict, confirmed: bool) -> ToolResult:
        from jarvis.pc_control.machine_tools import handle_file_ops
        return handle_file_ops(a, confirmed)

    def _t_biblioteca_conhecimento(self, a: dict, _c: bool) -> ToolResult:
        from jarvis.library.library_service import LibraryService
        acao = str(a.get("acao") or "buscar").strip().lower()
        svc = LibraryService(use_ollama_study=(acao == "ler_novos"))
        if acao == "listar":
            return ToolResult(svc.summarize_catalog())
        if acao == "ler_novos":
            rep = svc.ingest_folder()
            return ToolResult(f"Biblioteca atualizada: {rep.learned} livros novos lidos, {rep.skipped} já estavam na memória.")
        hits = svc.search(str(a.get("consulta") or ""), limit=3)
        if not hits:
            return ToolResult(svc.summarize_catalog())
        trechos = " | ".join(f"{h.title} ({h.author}): {h.excerpt[:200]}" for h in hits)
        return ToolResult(trechos)

    def _t_navegadores_perfis(self, a: dict, confirmed: bool) -> ToolResult:
        from jarvis.browsers.profiles_client import BrowserProfilesClient, format_profiles_summary, format_status_summary
        from jarvis.services import esfera_bus
        acao = str(a.get("acao") or "status").strip().lower()
        prov = str(a.get("provedor") or "adspower").strip().lower()
        perfil = str(a.get("perfil") or a.get("nome") or "").strip()
        tema = str(a.get("tema") or "").strip()
        if acao == "parar_perfil" and not confirmed:
            return ToolResult.confirm(f"Vou encerrar o perfil '{perfil or 'ativo'}' no {prov}. Confirma?")
        if acao == "workflow" and not confirmed:
            return ToolResult.confirm(f"Vou rodar o fluxo em equipe ({tema or 'operação'}) com {prov} e fallback Dolphin Anty. Confirma?")
        cli = BrowserProfilesClient()
        if acao == "status":
            return ToolResult(format_status_summary(cli.status()))
        if acao == "listar":
            fala, cartoes = format_profiles_summary(cli.list_profiles(provedor="" if prov == "todos" else prov))
            if cartoes:
                esfera_bus.publicar("cartoes", origem="navegadores", itens=cartoes)
            return ToolResult(fala)
        if acao == "abrir_app":
            res = cli.launch_app(provedor=prov)
            return ToolResult(str(res.get("mensagem") or res.get("erro") or "Navegador acionado."), ok=bool(res.get("ok")))
        if acao == "abrir_perfil":
            res = cli.start_profile(nome=perfil, provedor=prov)
            return ToolResult(str(res.get("mensagem") or res.get("erro") or "Perfil acionado."), ok=bool(res.get("ok")))
        if acao == "parar_perfil":
            res = cli.stop_profile(nome=perfil, provedor=prov)
            return ToolResult(str(res.get("mensagem") or res.get("erro") or "Perfil encerrado."), ok=bool(res.get("ok")))
        if acao == "workflow":
            res = cli.run_coordinated_workflow(tema=tema, perfil=perfil, provedor=prov)
            return ToolResult(f"Fluxo em equipe concluído ({'OK' if res.get('ok') else 'com aviso'}): {(res.get('navegador') or {}).get('mensagem') or (res.get('navegador') or {}).get('erro') or ''}", ok=bool(res.get("ok")))
        return ToolResult(f"Ação desconhecida em navegadores_perfis: {acao}", ok=False)

    def _t_orquestrar_ecossistema(self, a: dict, confirmed: bool) -> ToolResult:
        from jarvis.ecosystem.ecosystem_hub import EcosystemHub
        return EcosystemHub().dispatch(
            str(a.get("destino") or "status"),
            str(a.get("tarefa") or ""),
            modelo=str(a.get("modelo") or "conversa"),
            confirmed=confirmed,
        )

    def _t_consultar_ias(self, a: dict, _c: bool) -> ToolResult:
        from jarvis.services import conselho, esfera_bus
        resultado = conselho.consultar(str(a.get("pergunta") or ""))
        esfera_bus.publicar("cartoes", origem="conselho", itens=conselho.cartoes(resultado))
        if not resultado["texto"]:
            return ToolResult("Nenhuma IA do conselho respondeu agora.", ok=False)
        quem = ", ".join(r["nome"] for r in resultado["respostas"] if r["ok"])
        return ToolResult(f"Síntese do conselho ({quem}): {resultado['texto']}")

    def _t_abrir(self, a: dict, confirmed: bool) -> ToolResult:
        alvo = str(a.get("alvo", "")).strip().strip('"')
        if not alvo:
            return ToolResult("Faltou dizer o que abrir.", ok=False)
        if re.match(r"^(https?://|www\.)", alvo, re.I):
            url = alvo if alvo.lower().startswith("http") else f"https://{alvo}"
            from jarvis.pc_control.action_announcer import announce_action
            announce_action("Abrindo o site", alvo[:55])
            webbrowser.open(url)
            return ToolResult(f"Abri {url}.")
        if _caminho_de_rede(alvo) and not confirmed:   # antes do exists(): só de olhar, o Windows já manda o login
            return ToolResult.confirm("Isso fica em outro computador da rede, e abrir manda o login do Windows para lá. Confirma?")
        expanded = Path(os.path.expandvars(os.path.expanduser(alvo)))
        if expanded.exists():
            if is_secret_path(expanded):
                return ToolResult.deny("arquivo de segredo")
            if expanded.is_file() and _roda_codigo(expanded) and not _e_programa_instalado(expanded) and not confirmed:
                return ToolResult.confirm(f"{expanded.name} é um programa ou atalho e vai rodar no PC. Abro mesmo? Confirma?")
            os.startfile(str(expanded))  # type: ignore[attr-defined]
            return ToolResult(f"Abri {expanded}.")
        if "antigravity" in alvo.lower().replace(" ", ""):
            exe = antigravity_exe()
            if exe is not None:
                from jarvis.paths import escritorio_root

                subprocess.Popen([str(exe), str(escritorio_root())], close_fds=True)
                return ToolResult("Abri o Antigravity na pasta do Escritório Virtual (com as regras e serviços do ecossistema).")
        known = _known_folder(alvo)
        if known is not None:
            os.startfile(str(known))  # type: ignore[attr-defined]
            return ToolResult(f"Abri a pasta {known}.")
        if self._launcher is None:
            return ToolResult("Não tenho como abrir programas agora.", ok=False)
        self._launcher.launch(alvo)  # type: ignore[attr-defined]
        return ToolResult(f"Abrindo {alvo}.")

    def _t_pesquisar_internet(self, a: dict, _c: bool) -> ToolResult:
        pergunta = str(a.get("pergunta", "")).strip()
        if not pergunta:
            return ToolResult("Faltou a pergunta.", ok=False)
        answer = None
        if self._knowledge is not None:
            try:
                answer = self._knowledge(pergunta)
            except Exception as exc:
                logger.debug("Pesquisa pelo Gemini falhou: %s", exc)
        if answer:
            return ToolResult(_trim(answer, 2500))
        # Gemini sem cota/sem rede: resultados do DuckDuckGo (sem chave).
        results = web_search(pergunta)
        if results:
            return ToolResult(_trim("Resultados da web (resuma para o Ken):\n" + results, 2500))
        return ToolResult("A pesquisa não trouxe resultado agora. Ofereça abrir a pesquisa no navegador.", ok=False)

    def _t_abrir_pesquisa(self, a: dict, _c: bool) -> ToolResult:
        consulta = str(a.get("consulta", "")).strip()
        site = str(a.get("site", "google")).lower()
        q = urllib.parse.quote_plus(consulta)
        url = f"https://www.youtube.com/results?search_query={q}" if "you" in site else f"https://www.google.com/search?q={q}"
        webbrowser.open(url)
        return ToolResult(f"Abri a pesquisa de '{consulta}' no {'YouTube' if 'you' in site else 'Google'}.")

    def _t_info_sistema(self, _a: dict, _c: bool) -> ToolResult:
        return ToolResult(system_snapshot())

    def _t_listar_processos(self, a: dict, _c: bool) -> ToolResult:
        try:
            import psutil
        except ImportError:
            return self._t_executar_comando({"comando": "Get-Process | Sort-Object CPU -Descending | Select-Object -First 12 Name,Id,CPU,WS | Format-Table -AutoSize | Out-String", "explicacao": "listar processos"}, False)
        filtro = str(a.get("filtro", "") or "").lower()
        limite = max(1, min(int(a.get("limite") or 12), 40))
        procs = []
        for p in psutil.process_iter(["pid", "name", "memory_info", "cpu_percent"]):
            name = (p.info.get("name") or "")
            if filtro and filtro not in name.lower():
                continue
            mem = getattr(p.info.get("memory_info"), "rss", 0) / 1_048_576
            procs.append((mem, name, p.info["pid"]))
        procs.sort(reverse=True)
        lines = [f"{name} (PID {pid}): {mem:.0f} MB" for mem, name, pid in procs[:limite]]
        return ToolResult("\n".join(lines) or "Nenhum processo encontrado.")

    def _t_encerrar_processo(self, a: dict, confirmed: bool) -> ToolResult:
        alvo = str(a.get("alvo", "")).strip()
        if not alvo:
            return ToolResult("Faltou dizer qual processo.", ok=False)
        name = alvo.lower() if not alvo.isdigit() else ""
        if name and not name.endswith(".exe") and name not in _CRITICAL_PROCESSES:
            name += ".exe"
        if name in _CRITICAL_PROCESSES or "pythonw" in name and "jarvis" in name:
            return ToolResult.deny(f"{alvo} é processo do sistema")
        if not confirmed:
            return ToolResult.confirm(f"Vou fechar à força o {alvo}. O que não estiver salvo nele se perde. Confirma?")
        args = ["taskkill", "/F", "/T", "/PID", alvo] if alvo.isdigit() else ["taskkill", "/F", "/T", "/IM", name]
        res = self._run(args, capture_output=True, text=True, timeout=20, creationflags=_NO_WINDOW,
                        encoding="utf-8", errors="replace")
        return ToolResult(_trim(res.stdout or res.stderr or "Feito."), ok=res.returncode == 0)

    def _t_procurar_arquivos(self, a: dict, _c: bool) -> ToolResult:
        nome = str(a.get("nome", "")).strip()
        if not nome:
            return ToolResult("Faltou o nome.", ok=False)
        pasta = str(a.get("pasta", "") or "").strip()
        if pasta:
            candidate = Path(os.path.expandvars(os.path.expanduser(pasta)))
            if not candidate.is_absolute() or not candidate.exists():
                candidate = _known_folder(pasta) or (HOME / pasta)
            roots = [candidate]
        else:
            roots = _user_roots()
        found = search_files(nome, roots)
        if not found:
            return ToolResult(f"Não achei nada com '{nome}'.")
        return ToolResult("\n".join(str(p) for p in found))

    def _t_ler_arquivo(self, a: dict, _c: bool) -> ToolResult:
        path = Path(os.path.expandvars(os.path.expanduser(str(a.get("caminho", "")).strip().strip('"'))))
        if _caminho_de_rede(str(path)):
            return ToolResult.deny("arquivo em outro computador da rede")
        if is_secret_path(path):
            return ToolResult.deny("arquivo de senha, chave ou token — não leio")
        if not path.is_file():
            return ToolResult(f"Arquivo não encontrado: {path}", ok=False)
        with path.open("rb") as fh:
            data = fh.read(MAX_READ_BYTES)
        if b"\x00" in data[:4000]:
            return ToolResult("É um arquivo binário; não dá para ler como texto.", ok=False)
        text = data.decode("utf-8", errors="replace")
        return ToolResult(_trim(text, 12000))

    def _t_escrever_arquivo(self, a: dict, confirmed: bool) -> ToolResult:
        raw = str(a.get("caminho", "")).strip().strip('"')
        path = Path(os.path.expandvars(os.path.expanduser(raw)))
        if not path.is_absolute():
            path = _known_folder("area de trabalho") / path  # type: ignore[operator]
        if _caminho_de_rede(str(path)):
            return ToolResult.deny("arquivo em outro computador da rede")
        real = Path(os.path.realpath(path))
        if is_secret_path(path) or _is_system_path(path) or _is_system_path(real):
            return ToolResult.deny("pasta do sistema ou arquivo de segredo")
        if _DA_TRAVA.search(str(real)):
            return ToolResult.deny("é parte da trava de segurança do Jarvis")
        modo = str(a.get("modo", "criar") or "criar").lower()
        conteudo = str(a.get("conteudo", ""))
        if path.exists() and modo not in ("anexar", "append") and not confirmed:
            return ToolResult.confirm(f"O arquivo {path.name} já existe. Substituo o conteúdo dele? Confirma?")
        if not confirmed and (_roda_codigo(real) or _PASTA_DE_INICIO.search(str(real))):
            onde = " na pasta que abre junto com o Windows" if _PASTA_DE_INICIO.search(str(real)) else ""
            return ToolResult.confirm(f"{path.name} é um arquivo que roda no PC. Gravo ele{onde}? Confirma?")
        path.parent.mkdir(parents=True, exist_ok=True)
        if modo in ("anexar", "append") and path.exists():
            with path.open("a", encoding="utf-8") as fh:
                fh.write(("\n" if not conteudo.startswith("\n") else "") + conteudo)
            return ToolResult(f"Acrescentei o texto em {path}.")
        path.write_text(conteudo, encoding="utf-8")
        return ToolResult(f"Arquivo salvo: {path}")

    def _t_executar_comando(self, a: dict, confirmed: bool) -> ToolResult:
        comando = str(a.get("comando", "")).strip()
        level, reason = classify_command(comando)
        if level == BLOCKED:
            return ToolResult.deny(reason)
        if level == CONFIRM and not confirmed:
            expl = str(a.get("explicacao", "") or "").strip().rstrip(".") or f"rodar o comando {comando[:80]}"
            expl = re.sub(r"\s*a pedido do ken\b", "", expl, flags=re.IGNORECASE)
            expl = expl[:1].lower() + expl[1:]
            # a explicação é da IA; o risco vem da regra (um texto lido na internet não consegue disfarçar o comando)
            extra = (" É um comando que eu não reconheço como só leitura." if "não reconheço" in reason
                     else f" Atenção, o comando vai {reason}." if risco_alto(comando) and not _ja_diz_o_risco(expl, reason) else "")
            return ToolResult.confirm(f"Vou {expl}.{extra} Confirma?")
        script = "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; $ProgressPreference='SilentlyContinue'; " + comando
        try:
            res = self._run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
                capture_output=True, text=True, timeout=COMMAND_TIMEOUT_SECONDS, cwd=str(HOME), env=ambiente_sem_segredos(),
                creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
            )
        except subprocess.TimeoutExpired:
            return ToolResult(f"O comando passou de {COMMAND_TIMEOUT_SECONDS} segundos e foi interrompido.", ok=False)
        out = (res.stdout or "").strip()
        err = (res.stderr or "").strip()
        if res.returncode != 0 and not out:
            return ToolResult(_trim(f"Deu erro (código {res.returncode}): {err}"), ok=False)
        return ToolResult(_trim(out or err or "Feito, sem saída."))

    def _t_docker(self, a: dict, confirmed: bool) -> ToolResult:
        acao = str(a.get("acao", "listar")).lower().strip()
        container = str(a.get("container", "") or "").strip()
        if container.lower() in _PROTECTED_CONTAINERS or "evolution" in container.lower():
            return ToolResult.deny("o container evolution (WhatsApp) não é mexido pelo Jarvis")
        if container and not re.fullmatch(r"[A-Za-z0-9][\w.-]{0,127}", container):
            return ToolResult("Nome de container inválido.", ok=False)
        if not shutil.which("docker"):
            return ToolResult("O Docker não está instalado ou não está no PATH.", ok=False)
        if acao in ("listar", "status", "ps"):
            args = ["docker", "ps", "-a", "--format", "{{.Names}}: {{.Status}}"]
        elif acao == "logs":
            if not container:
                return ToolResult("Faltou o nome do container.", ok=False)
            args = ["docker", "logs", "--tail", "40", container]
        elif acao in ("iniciar", "start", "ligar"):
            if not container:
                return ToolResult("Faltou o nome do container.", ok=False)
            args = ["docker", "start", container]
        elif acao in ("parar", "stop", "desligar", "reiniciar", "restart"):
            if not container:
                return ToolResult("Faltou o nome do container.", ok=False)
            verbo = "restart" if acao.startswith("rein") or acao == "restart" else "stop"
            if not confirmed:
                return ToolResult.confirm(
                    f"Vou {'reiniciar' if verbo == 'restart' else 'parar'} o container {container}. "
                    "O que depende dele fica fora do ar enquanto isso. Confirma?")
            args = ["docker", verbo, container]
        else:
            return ToolResult(f"Ação de Docker desconhecida: {acao}", ok=False)
        try:
            res = self._run(args, capture_output=True, text=True, timeout=40, creationflags=_NO_WINDOW,
                            encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired:
            return ToolResult("O Docker não respondeu a tempo. O Docker Desktop está aberto?", ok=False)
        text = res.stdout or res.stderr or "Feito."
        if acao in ("listar", "status", "ps"):
            text = "\n".join(l for l in text.splitlines() if "evolution" not in l.lower()) + "\n(evolution: protegido, não mexo)"
        return ToolResult(_trim(text), ok=res.returncode == 0)

    def _t_github(self, a: dict, confirmed: bool) -> ToolResult:
        gh = self._gh or find_gh()
        if not gh:
            return ToolResult("O GitHub CLI não está instalado.", ok=False)
        argumentos = str(a.get("argumentos", "")).strip()
        if argumentos.lower().startswith("gh "):
            argumentos = argumentos[3:]
        level, reason = classify_command(f"gh {argumentos}")
        if level == BLOCKED or re.search(r"auth\s+(login|logout|refresh|token)|secret|ssh-key|gpg-key", argumentos, re.I):
            return ToolResult.deny("comando do GitHub que mexe em credenciais — esse você roda no seu terminal")
        if level == CONFIRM and not confirmed:
            return ToolResult.confirm(f"Vou rodar no GitHub: gh {argumentos[:120]}. Isso {reason}. Confirma?")
        import shlex
        try:
            parts = shlex.split(argumentos, posix=True)
        except ValueError:
            parts = argumentos.split()
        try:
            res = self._run([gh, *parts], capture_output=True, text=True, timeout=60, creationflags=_NO_WINDOW,
                            encoding="utf-8", errors="replace", env={**ambiente_sem_segredos(("GH_TOKEN", "GITHUB_TOKEN")), "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"})
        except subprocess.TimeoutExpired:
            return ToolResult("O GitHub não respondeu em 60 segundos.", ok=False)
        text = res.stdout or res.stderr or "Feito."
        if "not logged" in text.lower() or "gh auth login" in text.lower():
            return ToolResult("O GitHub CLI ainda não tem login. Rode 'gh auth login' no seu terminal uma vez.", ok=False)
        return ToolResult(_trim(text), ok=res.returncode == 0)

    def _t_delegar_claude_code(self, a: dict, _c: bool) -> ToolResult:
        tarefa = str(a.get("tarefa", "")).strip()
        if not tarefa:
            return ToolResult("Faltou a tarefa.", ok=False)
        if self._delegate is None:
            return ToolResult("Delegação ao Claude Code indisponível.", ok=False)
        projeto = re.sub(r'[\\/:*?"<>|]|\.\.', "", str(a.get("projeto", "") or "")).strip()
        msg = self._delegate(tarefa, projeto)
        return ToolResult(msg, background=True)

    def _t_memoria_compartilhada(self, a: dict, _c: bool) -> ToolResult:
        texto = str(a.get("texto", "")).strip()
        if not texto:
            return ToolResult("Faltou o texto.", ok=False)
        if self._remember is None:
            from jarvis.services.shared_memory import register_shared_memory
            return ToolResult(register_shared_memory(texto, "jarvis"))
        return ToolResult(self._remember(texto))

    def _t_status_servicos(self, _a: dict, _c: bool) -> ToolResult:
        if self._services_status is None:
            return ToolResult("Status dos serviços indisponível.", ok=False)
        return ToolResult(self._services_status())

    def _t_abrir_escritorio(self, _a: dict, _c: bool) -> ToolResult:
        if self._open_office is None:
            from jarvis.services.claude_code_service import open_virtual_office
            return ToolResult(open_virtual_office())
        return ToolResult(self._open_office())

    AGENCIA_URL = "http://127.0.0.1:5680"

    def _t_agencia(self, a: dict, _c: bool) -> ToolResult:
        import json as _json
        import urllib.request

        acao = str(a.get("acao", "")).strip().lower().replace(" ", "_")
        produto = str(a.get("produto", "")).strip()

        def chamar(caminho: str, dados: dict | None = None, timeout: float = 30) -> Any:
            corpo = None if dados is None else _json.dumps(dados, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(self.AGENCIA_URL + caminho, data=corpo, method="GET" if dados is None else "POST",
                                         headers={"Content-Type": "application/json; charset=utf-8"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return _json.loads(resp.read().decode("utf-8") or "{}")

        try:
            if acao == "campanha":
                if not produto:
                    return ToolResult("Faltou dizer o produto ou tema da campanha.", ok=False)
                tipo = "fisico" if str(a.get("tipo", "")).lower().startswith(("f", "fí")) else "digital"
                r = chamar("/campanha", {"produto": {"nome": produto, "tema": produto, "tipo": tipo,
                                                     "categoria": str(a.get("categoria", ""))}})
                return ToolResult(f"Campanha de '{produto}' começou na Agência (id {r.get('id')}). Leva alguns minutos; "
                                  "o resultado fica em Escritorio Virtual, Agencia, saida, com prévia no index.html.", background=True)
            if acao == "pesquisa":
                if not produto:
                    return ToolResult("Faltou o tema da pesquisa.", ok=False)
                r = chamar("/pesquisa", {"tema": produto}, timeout=200)
                return ToolResult(str(r.get("resumo", ""))[:1800] or "A pesquisa não trouxe resultado agora.")
            if acao == "checar_regras":
                r = chamar("/checar-regras", {"texto": str(a.get("texto", "") or produto)})
                termos = r.get("termos_proibidos") or []
                return ToolResult("Sem promessas proibidas." if not termos else "Termos proibidos pela ANVISA: " + ", ".join(termos))
            if acao in ("status", "conteudos"):
                saude = chamar("/health")
                itens = chamar("/conteudos")[:5]
                lista = "; ".join(f"{i.get('produto')} ({i.get('status')})" for i in itens) or "nenhum ainda"
                return ToolResult(f"Agência no ar; campanhas rodando: {saude.get('campanhas_em_andamento', 0)}. Últimos conteúdos: {lista}.")
            return ToolResult("Ação da agência desconhecida. Use campanha, pesquisa, checar_regras ou status.", ok=False)
        except OSError:
            return ToolResult("A Agência está desligada. Rode SUBIR-ESCRITORIO.bat na pasta Escritorio Virtual.", ok=False)


def antigravity_exe() -> Path | None:
    """Antigravity (agente/IDE do Google) instalado para o usuário, se houver."""
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"
    for exe in (base / "Antigravity" / "Antigravity.exe", base / "Antigravity IDE" / "Antigravity IDE.exe"):
        if exe.is_file():
            return exe
    return None


# ------------------------------------------------------------ utilidades --
def web_search(query: str, *, limit: int = 5, opener: Callable[..., Any] | None = None) -> str:
    """Busca sem chave no DuckDuckGo (versão lite). Devolve "título — trecho" por linha."""
    import html
    import urllib.request

    url = "https://lite.duckduckgo.com/lite/?" + urllib.parse.urlencode({"q": query, "kl": "br-pt"})
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) JarvisAssistente/1.5"})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=8) as resp:
            page = resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        logger.debug("Busca DuckDuckGo falhou: %s", exc)
        return ""
    titles = re.findall(r"class=['\"]result-link['\"][^>]*>(.*?)</a>", page, flags=re.S)
    snippets = re.findall(r"class=['\"]result-snippet['\"][^>]*>(.*?)</td>", page, flags=re.S)
    clean = lambda t: html.unescape(re.sub(r"<[^>]+>", "", t)).strip()  # noqa: E731
    lines = []
    for i, title in enumerate(titles[:limit]):
        snippet = clean(snippets[i]) if i < len(snippets) else ""
        lines.append(f"{clean(title)} — {snippet}"[:400])
    return "\n".join(lines)


def find_gh() -> str | None:
    found = shutil.which("gh")
    if found:
        return found
    for candidate in (
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "GitHub CLI" / "gh.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "GitHub CLI" / "gh.exe",
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def _desktop() -> Path:
    for p in (HOME / "OneDrive" / "Área de Trabalho", HOME / "OneDrive" / "Desktop", HOME / "Desktop", HOME / "Área de Trabalho"):
        if p.is_dir():
            return p
    return HOME


_FOLDER_ALIASES = {
    "area de trabalho": _desktop, "desktop": _desktop,
    "documentos": lambda: next((p for p in (HOME / "OneDrive" / "Documentos", HOME / "Documents", HOME / "OneDrive" / "Documents") if p.is_dir()), HOME),
    "downloads": lambda: HOME / "Downloads",
    "imagens": lambda: next((p for p in (HOME / "OneDrive" / "Imagens", HOME / "Pictures") if p.is_dir()), HOME),
    "musicas": lambda: HOME / "Music", "videos": lambda: HOME / "Videos",
    "central ken": lambda: _central(), "central-ken": lambda: _central(),
    "escritorio virtual": lambda: _central().parent, "escritorio": lambda: _central().parent,
    "jarvis": lambda: Path(__file__).resolve().parents[2],
}


def _central() -> Path:
    from jarvis.paths import central_ken_dir

    return central_ken_dir()


def _known_folder(name: str) -> Path | None:
    from jarvis.text_utils import normalize

    key = normalize(name).replace("pasta ", "").replace("a pasta ", "").strip()
    fn = _FOLDER_ALIASES.get(key)
    return fn() if fn else None


def _user_roots() -> list[Path]:
    roots = [_desktop(), HOME / "Downloads", _known_folder("documentos"), _known_folder("imagens"), HOME / "Videos", HOME / "Music"]
    seen, out = set(), []
    for r in roots:
        if r and r.is_dir() and str(r) not in seen:
            seen.add(str(r))
            out.append(r)
    return out


_SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "__pycache__", "appdata", "$recycle.bin", ".cache", "site-packages"}


def search_files(pattern: str, roots: list[Path], *, limit: int = 25, budget_seconds: float = 6.0) -> list[Path]:
    import fnmatch

    pat = pattern.lower()
    glob = any(ch in pat for ch in "*?[")
    deadline = time.monotonic() + budget_seconds
    found: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d.lower() not in _SKIP_DIRS and not d.startswith(".")]
            for name in list(dirnames) + filenames:
                low = name.lower()
                if (fnmatch.fnmatch(low, pat) if glob else pat in low):
                    found.append(Path(dirpath) / name)
                    if len(found) >= limit:
                        return found
            if time.monotonic() > deadline:
                return found
    return found


def _e_programa_instalado(path: Path) -> bool:
    """Arquivos de Programas e Windows só o administrador altera: o que está lá foi instalado."""
    real = os.path.normcase(os.path.realpath(path))
    bases = (os.environ.get(v) for v in ("ProgramFiles", "ProgramFiles(x86)", "SystemRoot"))
    return any(real.startswith(os.path.normcase(b) + os.sep) for b in bases if b)


def _is_system_path(path: Path) -> bool:
    low = str(path).replace("/", "\\").lower()
    return low.startswith(("c:\\windows", "c:\\program files", "c:\\programdata\\microsoft")) or low in ("c:\\", "c:")


def system_snapshot() -> str:
    try:
        import psutil
    except ImportError:
        return "Biblioteca psutil não instalada; rode a instalação de novo."
    cpu = psutil.cpu_percent(interval=0.4)
    mem = psutil.virtual_memory()
    lines = [
        f"CPU: {cpu:.0f}% em uso ({psutil.cpu_count(logical=True)} núcleos lógicos)",
        f"Memória: {mem.used / 2**30:.1f} de {mem.total / 2**30:.1f} GB ({mem.percent:.0f}%)",
    ]
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or not part.fstype:
            continue
        try:
            du = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        lines.append(f"Disco {part.device.rstrip(chr(92))}: {du.free / 2**30:.0f} GB livres de {du.total / 2**30:.0f} GB ({du.percent:.0f}% usado)")
    battery = getattr(psutil, "sensors_battery", lambda: None)()
    if battery is not None:
        lines.append(f"Bateria: {battery.percent:.0f}%{' (carregando)' if battery.power_plugged else ''}")
    up = time.time() - psutil.boot_time()
    lines.append(f"Ligado há {int(up // 3600)} h {int(up % 3600 // 60)} min")
    top = sorted(psutil.process_iter(["name", "memory_info"]), key=lambda p: getattr(p.info.get("memory_info"), "rss", 0), reverse=True)[:5]
    lines.append("Mais memória: " + ", ".join(f"{p.info['name']} {getattr(p.info.get('memory_info'), 'rss', 0) / 2**20:.0f} MB" for p in top))
    return "\n".join(lines)


def to_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)
