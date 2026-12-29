"""Trava do cérebro Claude do Jarvis (v1.8.0 — Allowlist-first + risco proporcional).

Roda ANTES de cada ferramenta que o Claude Code usa (hook PreToolUse, saída 2 = barrado):
- PROIBIDO sempre (nem com "sim"): segredos (.env, chaves, tokens), WhatsApp/evolution, danos ao sistema.
- PERMITIDO direto (Allowlist explícita): leitura de arquivos não sigilosos, ferramentas de busca/leitura,
  escrita na pasta de arquivos do Jarvis e comandos de terminal somente leitura listados em command_policy.py.
- CONFIRMAÇÃO proporcional ao risco (risco baixo ou alto): qualquer comando fora da allowlist ou escrita externa.

Revisão de segurança (29/12/2026):
- na dúvida, barra: pedido ilegível ou erro dentro da trava viram "barrado" (antes, qualquer erro deixava passar);
- o "sim" do Ken vale para o que foi perguntado: ação de risco alto que não foi a pergunta pede outra confirmação;
- Grep e Glob também não alcançam arquivos de segredo, e página da rede interna do PC pede confirmação;
- os arquivos da própria trava não podem ser alterados pelo cérebro.
"""

from __future__ import annotations

import json
import ipaddress
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

_DIR = Path(__file__).resolve().parent
if str(_DIR) not in sys.path:
    sys.path.insert(0, str(_DIR))

try:
    import command_policy as _policy  # noqa: E402
except Exception:  # sem a política não dá para julgar: barra tudo
    if __name__ == "__main__":
        sys.stderr.write("TRAVA DO JARVIS: a lista de regras não abriu. Não execute nada.")
        sys.exit(2)
    raise

LIVRES = {
    "Glob", "Grep", "LS", "WebSearch", "WebFetch", "TodoWrite", "Skill", "Task", "Agent", "ToolSearch",
    "ListMcpResourcesTool", "ReadMcpResourceTool", "BashOutput", "KillShell", "TaskOutput", "TaskStop",
}
TERMINAIS = {"Bash", "PowerShell"}
ESCRITA = {"Write", "Edit", "MultiEdit", "NotebookEdit"}

_WHATSAPP = re.compile(
    r"evolution|perfil\s*0?1\b|sendText|sendMedia|sendWhatsApp|/message/send|whatsapp.*(send|enviar)|"
    r"(send|enviar).*whatsapp",
    re.I,
)
_MCP_ARRISCADO = re.compile(
    r"(send|enviar|envio|criar|create|salvar|save|update|atualizar|anotar|delete|excluir|trash|apagar|publicar|publish|"
    r"arquivar|cancelar|editar|edit|upload|move|mover|share|reply|forward|draft|label|spam|respond|transfer|provision|"
    r"set_|add_|remove|apply|duplicate|generate|schedule|rename|enable|disable|finish|start_|import|write|copy|merge|"
    r"comment|resolve|post_|book|pay|buy|order)",
    re.I,
)
_MCP_LEITURA = re.compile(r"(list|listar|get|ver|buscar|search|read|status|show|preview|find|info|help|query|fetch|count)", re.I)


_CACA_SEGREDO = re.compile(r"api[_-]?key|token|secret|segredo|senha|passw|credential|private\s*key|bearer|AIza|sk-", re.I)
_DA_TRAVA = re.compile(r"trava_cerebro|command_policy|[\\/]\.estado([\\/]|$)|[\\/]\.claude[\\/]settings", re.I)
VALIDADE_DO_SIM_S = 600        # o "sim" não vale para sempre se o Jarvis fechar no meio
URL_LONGA = 300                # endereço enorme pode estar levando dados para fora


def _host_interno(host: str) -> bool:
    host = (host or "").strip("[]").rstrip(".").lower()
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan")) or "." not in host and ":" not in host:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return not ip.is_global


def _avaliar_endereco(url: str) -> tuple[str, str, str] | None:
    try:
        partes = urlsplit(url if "://" in url else "https://" + url)
        host, usuario = partes.hostname or "", partes.username
    except ValueError:
        return ("confirmar", "abrir um endereço estranho", "alto")
    if partes.scheme not in ("http", "https"):
        return ("confirmar", "abrir um endereço que não é de site", "alto")
    if _host_interno(host):
        return ("confirmar", "acessar um serviço da rede interna do PC", "alto")
    if usuario or len(url) > URL_LONGA:
        return ("confirmar", "abrir um endereço que pode levar dados para fora", "alto")
    return None


def _tratamento() -> str:
    return (os.environ.get("JARVIS_TRATAMENTO", "") or "Chefe").strip()[:30] or "Chefe"


def _proibido(motivo: str) -> None:
    sys.stderr.write(
        f"PROIBIDO pelas regras do Ken: {motivo}. Isso não é feito nem com confirmação. Não tente outro caminho "
        "para a mesma coisa. Diga em uma frase curta que isso não é permitido."
    )
    sys.exit(2)


def _barrar(oque: str, risco: str = "baixo") -> None:
    trat = _tratamento()
    nivel = "risco alto" if risco == "alto" else "confirmação de segurança"
    sys.stderr.write(
        f"TRAVA DO JARVIS ({nivel}): {oque} precisa da confirmação do Ken por voz. Não execute agora e não tente "
        f"outro caminho. Responda em uma frase explicando exatamente o que vai fazer e termine com 'Confirma, {trat}?'."
    )
    sys.exit(2)


def _dentro(caminho: str, pasta: str) -> bool:
    if not caminho or not pasta:
        return False
    real = os.path.normcase(os.path.realpath(os.path.expanduser(caminho)))
    base = os.path.normcase(os.path.realpath(pasta))
    return real == base or real.startswith(base + os.sep)


def avaliar_detalhado(nome: str, entrada: dict, *, confirmado: bool, pasta_livre: str,
                      motivos: frozenset[str] | None = None) -> tuple[str, str, str] | None:
    """Devolve None (passa) ou (tipo, motivo, risco). Testável sem subprocesso.

    ``motivos``: o que o Ken ouviu na pergunta. Com o "sim", risco baixo passa e risco alto só passa se o
    motivo estava na pergunta. ``None`` = sem esse controle."""
    veredito = _avaliar(nome, entrada, confirmado=confirmado and motivos is None, pasta_livre=pasta_livre)
    if veredito is None or veredito[0] == "proibido" or not confirmado:
        return veredito
    return veredito if veredito[2] == "alto" and veredito[1] not in (motivos or ()) else None


def _avaliar(nome: str, entrada: dict, *, confirmado: bool, pasta_livre: str) -> tuple[str, str, str] | None:
    texto_entrada = json.dumps(entrada or {}, ensure_ascii=False)

    # 1) Proibido sempre: segredos e WhatsApp/evolution — vale para qualquer ferramenta.
    if nome in TERMINAIS:
        cmd = str((entrada or {}).get("command", ""))
        dec = _policy.evaluate_shell_command(cmd)
        if dec.level == _policy.BLOCKED:
            return ("proibido", dec.reason, dec.risk_label)
        if confirmado:
            return None
        if dec.level == _policy.SAFE:
            return None
        return ("confirmar", dec.reason, dec.risk_label)

    if nome in ("Read", "NotebookRead") or nome in ESCRITA:
        caminho = str((entrada or {}).get("file_path") or (entrada or {}).get("notebook_path") or "")
        if _policy.is_secret_file(caminho):
            return ("proibido", "abrir arquivos de senhas, chaves ou o .env", "proibido")
        if nome in ESCRITA and _DA_TRAVA.search(os.path.realpath(caminho)):
            return ("proibido", "alterar a própria trava de segurança", "proibido")
    elif nome in ("Grep", "Glob"):
        alvos = [str((entrada or {}).get(k) or "") for k in ("path", "glob", *(("pattern",) if nome == "Glob" else ()))]
        if any(_policy.is_secret_file(a) or _policy.curinga_alcanca_segredo(a) and a.strip("*./\\") for a in alvos if a):
            return ("proibido", "procurar dentro de arquivos de senhas, chaves ou do .env", "proibido")
        if (nome == "Grep" and not confirmado and (entrada or {}).get("output_mode") == "content"
                and _CACA_SEGREDO.search(str((entrada or {}).get("pattern") or ""))):
            return ("confirmar", "procurar senhas ou chaves dentro dos arquivos", "alto")
    elif nome == "WebFetch" and _WHATSAPP.search(texto_entrada):
        return ("proibido", "mexer no WhatsApp ou no container evolution", "proibido")
    elif nome.startswith("mcp__") and _WHATSAPP.search(nome + " " + texto_entrada):
        return ("proibido", "enviar mensagem de WhatsApp", "proibido")
    elif nome.startswith("mcp__") and _policy.is_secret_reference(texto_entrada):
        return ("proibido", "mexer em arquivos de senhas ou chaves", "proibido")

    if nome == "WebFetch" and not confirmado:
        return _avaliar_endereco(str((entrada or {}).get("url") or ""))
    if nome in LIVRES or nome in ("Read", "NotebookRead") or confirmado:
        return None

    # 2) Fora da allowlist: pede confirmação proporcional ao risco.
    if nome.startswith("mcp__"):
        acao = nome.split("__")[-1]
        if _MCP_ARRISCADO.search(acao) or not _MCP_LEITURA.search(acao):
            return ("confirmar", f"a ação externa '{acao}'", "alto")
        return None
    if nome in ESCRITA:
        caminho = str((entrada or {}).get("file_path") or (entrada or {}).get("notebook_path") or "")
        if not _dentro(caminho, pasta_livre):
            return ("confirmar", "escrever fora da pasta de arquivos do Jarvis", "baixo")
        return None
    return ("confirmar", f"a ferramenta '{nome}' fora da lista de leitura", "baixo")


def avaliar(nome: str, entrada: dict, *, confirmado: bool, pasta_livre: str) -> tuple[str, str] | None:
    """Compatibilidade: devolve None, ('proibido', motivo) ou ('confirmar', motivo)."""
    res = avaliar_detalhado(nome, entrada, confirmado=confirmado, pasta_livre=pasta_livre)
    return (res[0], res[1]) if res is not None else None


def motivos_do_sim(estado: str) -> frozenset[str] | None:
    """O que o "sim" cobre. None = não há "sim" valendo."""
    if not estado:
        return None
    arquivo = Path(estado) / "confirmado"
    try:
        if not 0 <= time.time() - arquivo.stat().st_mtime + 5 <= VALIDADE_DO_SIM_S:
            return None
        dados = json.loads(arquivo.read_text(encoding="utf-8") or "[]")
    except OSError:
        return None
    except ValueError:
        dados = []
    return frozenset(str(m) for m in dados) if isinstance(dados, list) else frozenset()


def _anotar_pergunta(estado: str, motivo: str) -> None:
    """Guarda o motivo do que foi barrado: é isso que o próximo "sim" autoriza."""
    arquivo = Path(estado) / "pendente.json"
    try:
        try:
            motivos = json.loads(arquivo.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            motivos = []
        motivos = [m for m in motivos if isinstance(m, str)] if isinstance(motivos, list) else []
        if motivo not in motivos:
            arquivo.write_text(json.dumps([*motivos, motivo][-10:], ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _julgar() -> None:
    dados = json.loads(sys.stdin.buffer.read().decode("utf-8") if hasattr(sys.stdin, "buffer") else sys.stdin.read())
    nome, entrada = str(dados.get("tool_name", "")), dados.get("tool_input") or {}
    if not nome or not isinstance(entrada, dict):
        raise ValueError("pedido sem ferramenta")
    estado = os.environ.get("JARVIS_ESTADO", "")
    motivos = motivos_do_sim(estado)
    veredito = avaliar_detalhado(nome, entrada, confirmado=motivos is not None,
                                 pasta_livre=os.environ.get("JARVIS_PASTA_LIVRE", ""), motivos=motivos)
    if veredito is None:
        return
    tipo, motivo, risco = veredito
    if estado:  # auditoria só de metadados (ferramenta, risco e motivo; nunca o conteúdo)
        try:
            from datetime import datetime
            with open(Path(estado) / "trava.log", "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {tipo} [{risco}]: {nome} ({motivo})\n")
        except OSError:
            pass
    if tipo == "proibido":
        _proibido(motivo)
    if estado:
        _anotar_pergunta(estado, motivo)
    _barrar(motivo, risco)


def main() -> None:
    """Só a saída 2 barra no Claude Code: qualquer erro aqui dentro também precisa sair com 2."""
    try:
        _julgar()
    except Exception as exc:
        sys.stderr.write(f"TRAVA DO JARVIS: não consegui conferir esta ação ({type(exc).__name__}). Não execute e não tente de novo.")
        sys.exit(2)


if __name__ == "__main__":
    main()
