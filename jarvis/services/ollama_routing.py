"""Roteamento local de modelos e filtro dinâmico de ferramentas para o Ollama."""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.request
from collections.abc import Callable, Collection, Sequence
from typing import Any

from jarvis.text_utils import normalize

logger = logging.getLogger(__name__)

FAST_MODEL = "llama3.2:3b"
CODE_MODEL = "qwen2.5-coder:7b"
REASONING_MODEL = "deepseek-r1:7b"
LOCAL_MODEL_CHOICES: tuple[str, ...] = ("auto", FAST_MODEL, CODE_MODEL, REASONING_MODEL)

_TAGS_CACHE_TTL_S = 120.0
_tags_cache: dict[str, tuple[float, tuple[str, ...]]] = {}

_CODE_RE = re.compile(
    r"\b(codigo|python|javascript|typescript|script|programa|funcao|bug|erro|api|sql|html|css|regex|git|docker|json|refator\w*)\b"
)
_REASON_RE = re.compile(
    r"\b(analis\w*|compar\w*|estrateg\w*|vale a pena|pros e contras|melhor opcao|planej\w*|decid\w*|risco|arquitetura|calcul\w*)\b"
)

_TOOL_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("abrir", ("abri", "abra", "abre", "inicia", "site", "youtube", "spotify", "chrome", "edge", "vscode", "pasta", "antigravity", "jogo")),
    ("pesquisar_internet", ("pesquis", "busc", "notici", "lancamento", "hoje", "atual", "preco", "quanto custa", "previsao", "clima")),
    ("abrir_pesquisa", ("google", "youtube", "pesquis")),
    ("info_sistema", ("cpu", "ram", "memoria", "disco", "bateria", "pc", "maquina", "sistema", "espaco", "desempenho")),
    ("listar_processos", ("processo", "pesando", "travando", "lento", "aberto", "rodando")),
    ("encerrar_processo", ("fech", "encerr", "matar", "mata", "finaliz", "processo")),
    ("procurar_arquivos", ("procur", "encontr", "achar", "arquivo", "pdf", "downloads", "documentos", "pasta")),
    ("ler_arquivo", ("ler ", "leia", "conteudo", "arquivo", "resum")),
    ("escrever_arquivo", ("criar arquivo", "cria arquivo", "escrev", "salvar", "gravar", "substitu")),
    ("executar_comando", ("comando", "powershell", "terminal", "cmd", "ipconfig", "ping", "rede", "porta", "instal", "desinstal", "apag", "delet", "remov", "mov", "renome", "execut", "rodar", "roda ", "script", "limp", "organiz", "ativ", "desativ", "winget", "servico")),
    ("controle_sistema", ("volume", "som ", "mudo", "silenci", "paus", "musica", "proxima", "anterior", "print", "screenshot", "captur", "bloque", "tranc", "deslig", "reinici", "suspend")),
    ("gerenciar_janelas", ("janela", "minimiza", "maximiza", "foca", "alterna", "troca pra", "trocar para", "esquerda", "direita", "area de trabalho", "desktop")),
    ("operar_arquivos", ("pasta", "copi", "mover", "move ", "renome", "apag", "lixeira", "zip", "descompact", "extrai", "explorador", "explorer")),
    ("biblioteca_conhecimento", ("listar biblioteca", "atualizar biblioteca", "ler livros novos", "quais livros voce leu")),
    ("navegadores_perfis", ("adspower", "ads power", "dolphin", "anty", "perfil", "perfis", "navegadores", "multiperfil", "trafego", "fluxo em equipe")),
    ("orquestrar_ecossistema", ("ecossistema", "muse", "estudio", "canva", "gpt", "hub de ia", "supabase", "n8n", "whatsapp comercial", "todos os agentes", "manda os agentes")),
    ("docker", ("docker", "container", "n8n", "litellm", "ollama", "webui", "postgres", "redis", "portainer")),
    ("github", ("github", "repositorio", "repo", "issue", "pull request", "pr ", "branch", "commit", "push")),
    ("delegar_claude_code", ("claude", "programar", "criar projeto", "editar projeto", "refator")),
    ("memoria_compartilhada", ("memoria compartilhada", "anota na memoria", "guarda na memoria", "registra na memoria")),
    ("status_servicos", ("servico", "no ar", "fora do ar", "status", "escritorio", "ligado")),
    ("abrir_escritorio", ("escritorio", "pixel")),
    ("agencia", ("agencia", "campanha", "anvisa", "marketing", "produto")),
    ("cotacoes", ("dolar", "euro", "bitcoin", "bolsa", "ibovespa", "nasdaq", "cotacao", "cotacoes", "mercado")),
    ("leads_funil", ("lead", "leads", "funil", "vendas")),
    ("consultar_ias", ("conselho", "varias ias", "outras ias", "segunda opiniao", "deepseek", "qwen")),
    ("briefing_diario", ("agenda", "briefing", "reuniao", "compromisso", "horario livre", "reservado", "pagamento", "vence", "squad", "etc", "projeto")),
    ("plano_viagem", ("viagem", "viajar", "passagem", "passagens", "voo", "voos", "aviao", "aviacao", "onibus", "aeroporto", "companhia aerea", "rodoviaria", "clickbus", "buser", "roteiro", "bagagem", "visto", "passaporte", "melhor data")),
    ("ambiente_dev", ("ambiente de trabalho", "ambiente de estudos", "ambiente de testes", "modo trabalho", "modo estudos", "modo testes", "suite de testes", "rodar testes", "pytest", "rotina diaria")),
    ("executar_agente_codigo", ("antigravity", "anti gravity", "antigravidade", "agy", "claude code", "vs code", "vscode", "cursor", "codex", "criar um site", "criar site", "cria um site", "landing page", "codar")),
    ("auditoria_qa", ("benchmark", "auditoria qa", "relatorio qa", "latencia", "fallback", "travas de seguranca", "allowlist")),
)


def ollama_base_url(url: str) -> str:
    """Extrai a base http://host:porta de uma URL OpenAI-compat ou nativa do Ollama."""
    return re.sub(r"/(?:v1/chat/completions|api/(?:chat|generate|tags)).*$", "", (url or "").strip().rstrip("/"))


def list_installed_models(
    base_url: str,
    *,
    opener: Callable[..., Any] = urllib.request.urlopen,
    timeout: float = 1.5,
    force: bool = False,
) -> tuple[str, ...]:
    """Lista os modelos instalados no Ollama com cache curto para não atrasar pedidos."""
    base = ollama_base_url(base_url)
    use_cache = opener is urllib.request.urlopen
    now = time.monotonic()
    cached = _tags_cache.get(base) if use_cache else None
    if use_cache and not force and cached and now - cached[0] < _TAGS_CACHE_TTL_S:
        return cached[1]
    try:
        with opener(f"{base}/api/tags", timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8") or "{}")
        names = tuple(str(m.get("name") or "") for m in data.get("models", []) if m.get("name"))
        if use_cache:
            _tags_cache[base] = (now, names)
        return names
    except Exception as exc:
        logger.debug("Falha ao listar modelos do Ollama: %s", exc)
        return cached[1] if cached else ()


def choose_ollama_model(
    utterance: str,
    configured: str = "auto",
    installed: Collection[str] | None = None,
) -> str:
    """Escolhe o modelo local ideal: 3B para voz rápida, 7B especializado para código/raciocínio."""
    pref = (configured or "auto").strip()
    installed_set = {m for m in (installed or ()) if m}
    if pref and pref.lower() != "auto":
        if not installed_set or pref in installed_set:
            return pref
        return FAST_MODEL if FAST_MODEL in installed_set else next(iter(installed_set))

    norm = normalize(utterance or "")
    if _CODE_RE.search(norm):
        target = CODE_MODEL
    elif _REASON_RE.search(norm):
        target = REASONING_MODEL
    else:
        from jarvis.services.domain_intelligence import classify_domain

        pref_kind = classify_domain(utterance).prefer_local_model
        target = CODE_MODEL if pref_kind == "code" else (REASONING_MODEL if pref_kind == "reasoning" else FAST_MODEL)

    if installed_set and target not in installed_set:
        return FAST_MODEL if FAST_MODEL in installed_set else next(iter(installed_set))
    return target


def select_tools_for_utterance(
    utterance: str,
    tools: Sequence[dict[str, Any]],
    *,
    max_tools: int = 6,
) -> list[dict[str, Any]]:
    """Filtra só as ferramentas relevantes para o pedido (evita inflar contexto no 3B)."""
    if not tools:
        return []
    norm = f" {normalize(utterance or '')} "
    matched = [name for name, hints in _TOOL_HINTS if any(h in norm for h in hints)]
    if not matched:
        return []
    allowed = set(matched[:max_tools])
    selected: list[dict[str, Any]] = []
    for tool in tools:
        fn = tool.get("function") or {}
        if fn.get("name") in allowed:
            compact_fn = dict(fn)
            desc = str(compact_fn.get("description") or "")
            if len(desc) > 160:
                compact_fn["description"] = desc[:157].rstrip() + "..."
            selected.append({"type": "function", "function": compact_fn})
    return selected
