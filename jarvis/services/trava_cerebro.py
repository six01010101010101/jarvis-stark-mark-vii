"""Trava do cérebro Claude do Jarvis (v1.7.0): roda ANTES de cada ferramenta que o Claude Code usa.

Baseada na trava do Jarvis do Matheus Tilli (MIT), adaptada ao Windows e às regras do Ken:
- Ler, buscar, pesquisar e consultar passa direto.
- Apagar, mover, encerrar processo, instalar, git push, docker, enviar dados para a internet, mudar o
  sistema ou escrever fora da pasta de arquivos do Jarvis: só passa se o Ken confirmou por voz
  (o Jarvis cria o arquivo <JARVIS_ESTADO>/confirmado durante aquele pedido).
- PROIBIDO mesmo com confirmação: ler segredos (.env, chaves, variáveis de senha), mexer no WhatsApp/
  Evolution ou enviar mensagem de WhatsApp.

Uso: o Claude Code chama este arquivo como hook PreToolUse (JSON no stdin). Saída 2 = barrado.
Não é uma caixa de areia: é uma lista de proteção. Não importa nada do Jarvis (precisa ser rápido).
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

LIVRES = {
    "Glob", "Grep", "LS", "WebSearch", "WebFetch", "TodoWrite", "Skill", "Task", "Agent", "ToolSearch",
    "ListMcpResourcesTool", "ReadMcpResourceTool", "BashOutput", "KillShell", "TaskOutput", "TaskStop",
}
TERMINAIS = {"Bash", "PowerShell"}
ESCRITA = {"Write", "Edit", "MultiEdit", "NotebookEdit"}

# ---------------------------------------------------------------- proibido (nem com "sim")
_SEGREDO_ARQUIVO = re.compile(
    r"(^|[\\/\s\"'=])\.env(?![\w.-]*example)\b|\.credentials\.json|credentials?\.json|\bid_(rsa|ed25519)\b|"
    r"[\\/]\.ssh[\\/]|\.pem\b|\.pfx\b|\.kdbx\b|cookies?\.(sqlite|db)\b|Login Data", re.I)
_SEGREDO_COMANDO = re.compile(
    r"\bprintenv\b|\bGet-ChildItem\s+env:|\b(ls|dir|gci)\s+env:|\$env:\w*(KEY|TOKEN|SECRET|PASS|SENHA|CRED)\w*|"
    r"\$\{?\w*(KEY|TOKEN|SECRET|PASS|SENHA)\w*\}?|^\s*(env|set)\s*$|\bcmdkey\b|\bvaultcmd\b|"
    r"\bgit\s+config\s+.*credential|\bgh\s+auth\s+token\b|\bclaude\s+auth\b|Get-StoredCredential|ConvertFrom-SecureString",
    re.I)
_WHATSAPP = re.compile(r"evolution|perfil\s*0?1\b|sendText|sendMedia|sendWhatsApp|/message/send|whatsapp.*(send|enviar)|"
                       r"(send|enviar).*whatsapp", re.I)

# ---------------------------------------------------------------- precisa de "sim"
_COMANDO_ARRISCADO = [
    r"\b(rm|del|erase|rd|rmdir|Remove-Item|ri)\b", r"\b(mv|move|Move-Item|mi|ren|rename|Rename-Item)\b",
    r"\b(kill|killall|pkill|taskkill|Stop-Process|spps)\b", r"\b(shutdown|Restart-Computer|Stop-Computer|logoff)\b",
    r"\b(format|diskpart|bcdedit|cipher\s+/w)\b", r"\breg\s+(add|delete|import|copy)\b",
    r"\b(Set|New|Remove|Rename)-ItemProperty\b", r"\bschtasks\b.*\s/(create|delete|change|run)\b",
    r"\bsc(\.exe)?\s+(stop|delete|config|create)\b", r"\bnet\s+(stop|user|localgroup|share)\b", r"\bnetsh\b",
    r"\bSet-(ExecutionPolicy|MpPreference|Service|Acl)\b", r"\b(Stop|Restart|Suspend)-Service\b",
    r"\bDisable-|\bEnable-|\bUninstall-|\bInstall-(Module|Package)\b",
    r"\bgit\s+(push|reset|clean|checkout|rebase|commit|merge|branch\s+-D|stash\s+drop)\b",
    r"\bdocker\b.*\b(stop|rm|rmi|kill|restart|down|up|exec|run|prune|update|pause|compose)\b",
    r"\b(curl|wget)\b.*\s-X\s*(POST|PUT|PATCH|DELETE)\b", r"\b(curl|wget)\b.*\s(-d|--data\S*|-F|--form|-T|--upload-file)\b",
    r"\b(Invoke-WebRequest|Invoke-RestMethod|iwr|irm)\b.*-(Method\s+(Post|Put|Patch|Delete)|Body|InFile)\b",
    r"\b(npm|pnpm|yarn)\s+(publish|install|i|add|remove|uninstall)\b", r"\bpip3?\s+(install|uninstall)\b",
    r"\b(winget|choco|scoop)\s+(install|uninstall|upgrade)\b", r"\bvercel\b", r"\bsupabase\b.*\b(delete|reset|push)\b",
    r"\bgh\s+\w+\s+(create|delete|merge|edit|close|comment|archive|transfer)\b", r"\bgh\s+repo\s+(edit|delete|rename)\b",
    r"\b(Set-Content|Add-Content|Out-File|Clear-Content|New-Item|ni|mkdir|md|Copy-Item|cp|copy|xcopy|robocopy)\b",
    r"\bStart-Process\b.*-Verb\s+RunAs", r"\bsudo\b|\bchmod\b|\bchown\b|\bdd\b|\btee\b",
    r"ferramentas_cli\.py\"?\s+(delegar|agencia-campanha)\b",
]
_COMANDO_ARRISCADO_RE = [re.compile(p, re.I) for p in _COMANDO_ARRISCADO]

_MCP_ARRISCADO = re.compile(
    r"(send|enviar|envio|criar|create|salvar|save|update|atualizar|anotar|delete|excluir|trash|apagar|publicar|publish|"
    r"arquivar|cancelar|editar|edit|upload|move|mover|share|reply|forward|draft|label|spam|respond|transfer|provision|"
    r"set_|add_|remove|apply|duplicate|generate|schedule|rename|enable|disable|finish|start_|import|write|copy|merge|"
    r"comment|resolve|post_|book|pay|buy|order)", re.I)
_MCP_LEITURA = re.compile(r"(list|listar|get|ver|buscar|search|read|status|show|preview|find|info|help|query|fetch|count)", re.I)


def _proibido(motivo: str) -> None:
    sys.stderr.write(
        f"PROIBIDO pelas regras do Ken: {motivo}. Isso não é feito nem com confirmação. Não tente outro caminho "
        "para a mesma coisa. Diga em uma frase curta que isso não é permitido.")
    sys.exit(2)


def _barrar(oque: str) -> None:
    sys.stderr.write(
        f"TRAVA DO JARVIS: {oque} precisa da confirmação do Ken por voz. Não execute agora e não tente outro "
        "caminho para fazer a mesma coisa. Responda em uma frase dizendo exatamente o que vai fazer e termine "
        "com 'Confirma, Senhor?'.")
    sys.exit(2)


def _redireciona_para_arquivo(cmd: str) -> bool:
    for alvo in re.findall(r"(?<![0-9&<2])>{1,2}\s*([^\s;&|]+)", cmd):
        if alvo.lower() not in ("/dev/null", "$null", "nul", "&1", "&2"):
            return True
    return False


def _dentro(caminho: str, pasta: str) -> bool:
    if not caminho or not pasta:
        return False
    real = os.path.normcase(os.path.realpath(os.path.expanduser(caminho)))
    base = os.path.normcase(os.path.realpath(pasta))
    return real == base or real.startswith(base + os.sep)


def avaliar(nome: str, entrada: dict, *, confirmado: bool, pasta_livre: str) -> tuple[str, str] | None:
    """Devolve None (passa), ("proibido", motivo) ou ("confirmar", o_que). Testável sem processo."""
    texto_entrada = json.dumps(entrada or {}, ensure_ascii=False)

    # 1) Proibido sempre: segredos e WhatsApp — vale para qualquer ferramenta.
    if nome in TERMINAIS:
        cmd = str((entrada or {}).get("command", ""))
        if _SEGREDO_COMANDO.search(cmd) or _SEGREDO_ARQUIVO.search(cmd):
            return ("proibido", "ler ou mostrar senhas, chaves, tokens ou o arquivo .env")
        if _WHATSAPP.search(cmd):
            return ("proibido", "mexer no WhatsApp ou no container evolution")
    elif nome in ("Read", "NotebookRead") or nome in ESCRITA:
        caminho = str((entrada or {}).get("file_path") or (entrada or {}).get("notebook_path") or "")
        if _SEGREDO_ARQUIVO.search(caminho):
            return ("proibido", "abrir arquivos de senhas, chaves ou o .env")
    elif nome == "WebFetch" and _WHATSAPP.search(texto_entrada):
        return ("proibido", "mexer no WhatsApp ou no container evolution")
    elif nome.startswith("mcp__") and _WHATSAPP.search(nome + " " + texto_entrada):
        return ("proibido", "enviar mensagem de WhatsApp")

    if nome in LIVRES or nome in ("Read", "NotebookRead") or confirmado:
        return None

    # 2) Precisa de "sim".
    if nome.startswith("mcp__"):
        acao = nome.split("__")[-1]
        if _MCP_ARRISCADO.search(acao) or not _MCP_LEITURA.search(acao):
            return ("confirmar", f"a ação '{acao}'")
        return None
    if nome in ESCRITA:
        caminho = str((entrada or {}).get("file_path") or (entrada or {}).get("notebook_path") or "")
        if not _dentro(caminho, pasta_livre):
            return ("confirmar", "escrever fora da pasta de arquivos do Jarvis")
        return None
    if nome in TERMINAIS:
        cmd = str((entrada or {}).get("command", ""))
        atalho = _ATALHO_DO_JARVIS.match(cmd)
        if atalho and not re.search(r"[;&|<>`]|\$\(", re.sub(r"^\s*&\s*", "", cmd)):
            # Ferramenta do próprio Jarvis: o texto livre (a pergunta) não é comando.
            return ("confirmar", "esse atalho") if atalho.group(1) in _ATALHOS_COM_CONFIRMACAO else None
        if any(p.search(cmd) for p in _COMANDO_ARRISCADO_RE) or _redireciona_para_arquivo(cmd):
            return ("confirmar", "esse comando de terminal")
        return None
    return None


_ATALHO_DO_JARVIS = re.compile(r'^\s*(?:&\s*)?"?[^"\n]*python(?:w)?(?:\.exe)?"?\s+"?[^"\n]*ferramentas_cli\.py"?\s+([\w-]+)', re.I)
_ATALHOS_COM_CONFIRMACAO = {"delegar", "agencia-campanha"}


def main() -> None:
    try:
        dados = json.load(sys.stdin)
    except ValueError:
        return
    estado = os.environ.get("JARVIS_ESTADO", "")
    confirmado = bool(estado) and (Path(estado) / "confirmado").exists()
    veredito = avaliar(str(dados.get("tool_name", "")), dados.get("tool_input") or {},
                       confirmado=confirmado, pasta_livre=os.environ.get("JARVIS_PASTA_LIVRE", ""))
    if veredito is None:
        return
    tipo, motivo = veredito
    if estado:   # registro só do que foi barrado (nome da ferramenta e motivo; nunca o conteúdo)
        try:
            from datetime import datetime
            with open(Path(estado) / "trava.log", "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {tipo}: {dados.get('tool_name')} ({motivo})\n")
        except OSError:
            pass
    (_proibido if tipo == "proibido" else _barrar)(motivo)


if __name__ == "__main__":
    main()
