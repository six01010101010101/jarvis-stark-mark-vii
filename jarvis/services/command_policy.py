"""Política Allowlist-first com classificação de risco proporcional (trava_cerebro + pc_tools).

Somente comandos explicitamente listados como somente leitura passam direto (SAFE).
Qualquer comando fora da allowlist pede confirmação (CONFIRM_LOW / CONFIRM_HIGH).
Segredos (.env, chaves, tokens), WhatsApp/evolution e danos ao sistema são bloqueados (BLOCKED).

Revisão de segurança (29/12/2026) — "só leitura" virou só leitura de verdade:
- bloco de código, subexpressão, "&" e chamada .NET dentro de um comando da lista não passam mais direto
  (``Where-Object { ... }`` só passa se for uma comparação simples);
- abrir programa por caminho, caminho de rede (\\\\servidor), Format-Volume e opções que rodam outro programa
  (git --upload-pack, rg --pre) saíram da lista livre;
- curinga que alcança o .env, a unidade env: e o ``docker inspect`` contam como segredo;
- só o ferramentas_cli.py verdadeiro é atalho livre (um arquivo com o mesmo nome em outra pasta não é).
"""

from __future__ import annotations

import fnmatch
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

SAFE, CONFIRM_LOW, CONFIRM_HIGH, BLOCKED = "safe", "confirm_low", "confirm_high", "blocked"
_RISK_LABELS = {SAFE: "seguro", CONFIRM_LOW: "baixo", CONFIRM_HIGH: "alto", BLOCKED: "proibido"}


@dataclass(frozen=True)
class PolicyDecision:
    """Resultado tipado da avaliação de segurança de um comando."""

    level: str
    reason: str
    risk_label: str = "baixo"

    @property
    def needs_confirmation(self) -> bool:
        return self.level in (CONFIRM_LOW, CONFIRM_HIGH)


_SECRET_FILE_RE = re.compile(
    r"(^|[\\/\s\"'=])\.env(?![\w.-]*example)\b|\.credentials\.json|credentials?\.json|"
    r"\bid_(rsa|ed25519|ecdsa)\b|[\\/]\.ssh[\\/]|\.pem\b|\.pfx\b|\.p12\b|\.kdbx\b|"
    r"cookies?\.(sqlite|db)\b|login\s+data|standalone-token|\.git-credentials|"
    r"recovery[-_ ]?codes?|backup[-_ ]?codes?|c[oó]digos?[-_ ]de[-_ ]recupera|\benv~\d|\.netrc\b|\.npmrc\b|\.ppk\b|"
    r"\bkey4\.db\b|\blogins\.json\b|\bwallet\.dat\b|\bLocal\s+State\b|"
    r"[\\/]Microsoft[\\/](?:Credentials|Protect|Vault)\b|[\\/]proc[\\/][^\\/\s]+[\\/]environ\b",
    re.I,
)
# Nomes que o curinga de um comando de leitura não pode alcançar (cat .e*, Get-Content *).
_NOMES_DE_SEGREDO = (".env", ".env.local", ".credentials.json", "id_rsa", "id_ed25519", "standalone-token", ".git-credentials")
_LE_CONTEUDO_RE = re.compile(r"^\s*(?:Get-Content|gc|cat|type|Select-String|sls|findstr|grep|rg)\b", re.I)
_BLOCKED_CMD_RE = re.compile(
    r"(\bevolution\b|perfil\s*0?1\b|sendText|sendMedia|sendWhatsApp|/message/send|\bwhatsapp\b|"
    r"\bprintenv\b|\bGet-ChildItem\s+env:|\b(?:ls|dir|gci)\s+env:|^\s*(?:env|set)\s*$|"
    r"(?<![$\w{])env:|\$\{env:\w*(?:KEY|TOKEN|SECRET|PASS|SENHA|CRED)\w*|GetEnvironmentVariable|"
    r"\bdocker\s+(?:container\s+)?inspect\b|\bdocker\s+compose\s+(?:\S+\s+)*config\b|\bGet-Secret\b|"
    r"\$env:\w*(?:KEY|TOKEN|SECRET|PASS|SENHA|CRED)\w*|\$\{?\w*(?:KEY|TOKEN|SECRET|PASS|SENHA)\w*\}?|"
    r"\bcmdkey\b|\bvaultcmd\b|\bgit\s+config\b.*\bcredential|\bgh\s+auth\s+token\b|\bgh\s+secret\b|"
    r"\bclaude\s+auth\b|Get-StoredCredential|ConvertFrom-SecureString|"
    r"(?:Set|Add|Remove)-MpPreference|Disable-?Realtime|-RemoveDefinitions\b|"
    r"\bwevtutil\s+(?:cl|clear-log)\b|\bClear-EventLog\b|(?:Stop-Service|sc(?:\.exe)?\s+(?:stop|config|delete)|net\s+stop)\s+\S*(?:WinDefend|wscsvc|mpssvc)|"
    r"trava_cerebro|command_policy|prompt_shield|audit_chain|security_guard|api_shield|\bJARVIS_ESTADO\b|[\\/]\.estado\b|"
    r"\bmimikatz\b|\bprocdump\b|\bntdsutil\b|\blsass\b|\bcertutil\b.*(?:-urlcache|-decode|-encode)|\bbitsadmin\b.*/transfer|"
    r"netsh\s+(?:adv)?firewall\s+.*(?:off|disable)|Set-NetFirewallProfile.*-Enabled\s+False|"
    r"\bEnableLUA\b|\bConsentPromptBehavior\b|\bFormat-Volume\b|\bformat\s+[a-z]:|\bdiskpart\b|"
    r"\bClear-Disk\b|\bInitialize-Disk\b|\bbcdedit\b|\bvssadmin\s+delete\b|\bwbadmin\s+delete\b|\bcipher\s+/w\b|"
    r"Remove-Item\s+.*(?:c:\\windows|c:\\\s|c:\\\*|c:/windows|system32)|"
    r"\brd\s+/s\s+/q\s+c:\\(?:\s|$|windows)|\bdel\s+/[fsq].*c:\\windows)",
    re.I,
)
_OBFUSCATION_RE = re.compile(
    r"(?:^|\s)-e(?:nc|ncodedcommand)?\s+[A-Za-z0-9+/=]{8,}|\bInvoke-Expression\b|\biex\b|FromBase64String|\$\(|`",
    re.I,
)
_HIGH_RISK_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:rm|del|erase|rd|rmdir|Remove-Item|ri|Clear-RecycleBin|Clear-Content)\b", re.I), "apagar arquivos ou pastas"),
    (re.compile(r"\b(?:kill|killall|pkill|taskkill|Stop-Process|spps)\b", re.I), "encerrar processos à força"),
    (re.compile(r"\b(?:shutdown|Restart-Computer|Stop-Computer|logoff)\b", re.I), "desligar ou reiniciar o PC"),
    (re.compile(r"\breg\s+(?:add|delete|import|copy)\b|\b(?:Set|New|Remove|Rename)-ItemProperty\b|\bSet-(?:ExecutionPolicy|Acl)\b", re.I), "alterar registro ou políticas do Windows"),
    (re.compile(r"\bschtasks\b.*\s/(?:create|delete|change|run)\b|\b(?:Register|Unregister)-ScheduledTask\b", re.I), "alterar tarefas agendadas"),
    (re.compile(r"\bsc(?:\.exe)?\s+(?:stop|delete|config|create)\b|\b(?:Stop|Restart|Suspend|Set)-Service\b|\bnet\s+(?:stop|user|localgroup|share)\b|\bNew-LocalUser\b|\bnetsh\b", re.I), "alterar serviços, usuários ou rede"),
    (re.compile(r"\bgit\s+(?:push|reset|clean|checkout\s+--|rebase|branch\s+-D|stash\s+drop)\b", re.I), "alterar ou enviar histórico no Git"),
    (re.compile(r"\bdocker\b.*\b(?:stop|rm|rmi|kill|restart|down|up|exec|run|prune|update|pause|compose\s+(?:down|rm))\b", re.I), "alterar ou parar containers Docker"),
    (re.compile(r"\b(?:winget|choco|scoop)\s+(?:install|uninstall|upgrade)\b|\bmsiexec\b|\bpip3?\s+(?:install|uninstall)\b|\b(?:npm|pnpm|yarn)\s+(?:publish|install|i|add|remove|uninstall)\b", re.I), "instalar ou remover pacotes"),
    (re.compile(r"\b(?:curl|wget)\b.*\s(?:-X\s*(?:POST|PUT|PATCH|DELETE)|-d|--data\S*|-F|--form|-T|--upload-file|-o\s)|"
                r"\b(?:Invoke-WebRequest|Invoke-RestMethod|iwr|irm)\b.*-(?:Method\s+(?:Post|Put|Patch|Delete)|Body|InFile|OutFile)|\bStart-BitsTransfer\b", re.I), "enviar ou baixar dados pela rede"),
    (re.compile(r"\bgh\s+(?:pr\s+(?:merge|close)|repo\s+(?:delete|create|archive|rename|edit)|release\s+(?:create|delete)|issue\s+(?:close|delete))\b|\bvercel\b|\bsupabase\b.*\b(?:delete|reset|push)\b", re.I), "alterar recursos na nuvem ou GitHub"),
    (re.compile(r"(?:^|[\s\"'=(])\\\\(?![.?]\\|wsl)[\w.-]+(?:@\w+)?\\", re.I), "acessar outro computador pela rede"),
    (re.compile(r"\b(?:mshta|regsvr32|rundll32|wscript|cscript|installutil|msbuild)\b|powershell.*-(?:w|windowstyle)\s+hidden", re.I), "rodar código oculto ou por binário do Windows"),
    (re.compile(r"Start Menu[\\/]Programs[\\/]Startup|shell:(?:common )?startup|CurrentVersion[\\/]Run", re.I), "mexer no que abre junto com o Windows"),
    (re.compile(r"\b(?:New|Set|Remove|Enable|Disable)-NetFirewall\w*", re.I), "alterar o firewall"),
    (re.compile(r"\bGet-Clipboard\b", re.I), "ler o que você copiou (pode ter senha)"),
    (re.compile(r"\bgit\b.*\s(?:--output|--ext-diff|--textconv|--upload-pack|--exec)\b|\bext::|\brg\b.*\s--pre\b", re.I), "usar uma opção que grava arquivo ou roda outro programa"),
    (re.compile(r"\bgrep\b.*\s-\w*[rR]|\brg\b.*\s(?:--hidden|--no-ignore|-u+|-\.)|\bfindstr\b.*\s/s\b|-Recurse\b.*\|\s*(?:Select-String|sls|Get-Content|gc|cat|type)\b", re.I), "ler o conteúdo de muitos arquivos de uma vez"),
    (re.compile(r"\b(?:ping|nslookup|tracert|Resolve-DnsName)\b.*[\w-]{45,}", re.I), "mandar dados escondidos num endereço"),
    (re.compile(r"\bStart-Process\b.*-Verb\s+RunAs|\bsudo\b|\bchmod\b|\bchown\b|\bdd\b", re.I), "executar com privilégio elevado"),
)
_SAFE_CLI_RE = re.compile(r'^\s*(?:&\s*)?"?[^"\n]*python(?:w)?(?:\.exe)?"?\s+"?[^"\n]*ferramentas_cli\.py"?\s+([\w-]+)', re.I)
_SAFE_CLI_SUBCOMMANDS = frozenset({"mercado", "leads", "conselho", "servicos", "memoria", "agencia-pesquisa", "checar", "imagem", "briefing", "viagem", "ambiente", "qa", "biblioteca", "navegadores", "ecossistema"})
_CONFIRM_CLI_SUBCOMMANDS = frozenset({"delegar", "agencia-campanha"})
_SAFE_SEGMENT_RE = re.compile(
    r"^\s*(?:Get-(?!Credential)[A-Za-z]+|Test-(?:Path|Connection|NetConnection)|Measure-Object|Select-(?:Object|String)|Where-Object|Where|Sort-Object|Sort|"
    r"Format-(?:Table|List|Wide|Custom|Hex)|Resolve-(?:Path|DnsName)|Find-[A-Za-z]+|Out-String|Out-Null|ConvertTo-Json|ConvertFrom-Json|Write-Output|"
    r"ipconfig|ping|tracert|nslookup|systeminfo|hostname|whoami|where(?:\.exe)?|tasklist|netstat|"
    r"dir|ls|tree|pwd|echo|date|time|ver|type|cat|findstr|rg|grep|"
    r"git\s+(?:status|log|diff|branch(?!\s+-[dDmM])|remote(?!\s+(?:add|remove|set-url))|show|fetch|rev-parse)|"
    r"docker\s+(?:ps|images|logs|stats(?:\s+--no-stream)?|version|info|compose\s+(?:ps|ls|logs))|"
    r"gh\s+(?:repo\s+(?:list|view)|issue\s+(?:list|view|status)|pr\s+(?:list|view|status|checks)|run\s+(?:list|view)|auth\s+status|search)|"
    r"winget\s+(?:list|search|show)|(?:python|python3|py|node|npm|pytest)\s+(?:--version|-V)|"
    r"Start-Process\s+['\"]?https?://|start\s+(?:https?://))(?:\s|$)",
    re.I,
)


def is_secret_reference(text: str) -> bool:
    """True se o caminho ou texto aponta para arquivo de credenciais ou .env."""
    return bool(_SECRET_FILE_RE.search(text or ""))


def is_secret_file(caminho: str | os.PathLike[str]) -> bool:
    """Caminho de arquivo: confere o nome pedido e o arquivo real (atalho, nome curto 8.3, ``.env::$DATA``, ``.env ``)."""
    bruto = str(caminho or "").strip().strip("\"'")
    if not bruto:
        return False
    if is_secret_reference(bruto):
        return True
    unidade, resto = os.path.splitdrive(bruto)
    limpo = unidade + resto.split(":", 1)[0].rstrip(" .")
    try:
        real = os.path.realpath(os.path.expandvars(os.path.expanduser(limpo)))
    except (OSError, ValueError):
        return True   # caminho que nem o Windows entende: não abre
    return is_secret_reference(limpo) or is_secret_reference(real)


def curinga_alcanca_segredo(padrao: str) -> bool:
    """True se um curinga (``*``, ``.e*``) casaria com um arquivo de segredo."""
    nome = re.split(r"[\\/]", (padrao or "").strip("\"'"))[-1].lower()
    if not any(c in nome for c in "*?["):
        return False
    return any(fnmatch.fnmatch(segredo, nome) for segredo in _NOMES_DE_SEGREDO)


# Bloco simples de Where-Object: { $_.CPU -gt 10 } ou { $_.Name -like '*jarvis*' } — sem chamada, parêntese nem atribuição.
_COMPARACAO = r"(?:-not\s+|!\s*)?\$_(?:\.\w+)*(?:\s+-\w+\s+(?:''|\d[\w.]*|\$(?:true|false|null)|\$_(?:\.\w+)*))?"
_BLOCO_SIMPLES_RE = re.compile(r"\{\s*" + _COMPARACAO + r"(?:\s+-(?:and|or)\s+" + _COMPARACAO + r")*\s*\}", re.I)
_VARIAVEL_LIVRE_RE = re.compile(r"\$(?:_(?:\.\w+)*|null|true|false|HOME|PWD|env:(?:USERPROFILE|TEMP|TMP|APPDATA|LOCALAPPDATA|ProgramFiles|PATH|COMPUTERNAME|USERNAME)|PSVersionTable(?:\.\w+)*)(?!\w)", re.I)


def tem_codigo_embutido(segmento: str) -> bool:
    """True se um comando "de leitura" carrega código dentro (bloco, subexpressão, &, chamada .NET, variável)."""
    s = re.sub(r"\d?>&\d", " ", segmento)
    s = re.sub(r"'[^']*'", "''", s)
    s = re.sub(r'"([^"]*)"', lambda m: "''" if "$" not in _VARIAVEL_LIVRE_RE.sub("", m.group(1)) else m.group(1), s)
    if re.match(r"^\s*(?:Where-Object|Where)\b", s, re.I):
        s = _BLOCO_SIMPLES_RE.sub(" ", s)
    s = _VARIAVEL_LIVRE_RE.sub(" ", s)
    return bool(re.search(r"[(){}&$]|::|@", s))


def _e_a_cli_do_jarvis(cmd: str) -> bool:
    """O atalho só é livre se for ``python <ferramentas_cli.py do Jarvis>`` e mais nada."""
    m = re.match(r'^\s*(?:&\s*)?(?:"([^"]+)"|(\S+))\s+(?:"([^"]+)"|(\S+))\s', cmd)
    if not m:
        return False
    programa, alvo = m.group(1) or m.group(2), m.group(3) or m.group(4)
    if not re.fullmatch(r"python(?:w|3)?(?:\.exe)?", re.split(r"[\\/]", programa)[-1], re.I):
        return False
    if re.search(r"[\\/]", programa) and not any(_mesmo_arquivo(programa, p) for p in (_PYTHON_DO_JARVIS, sys.executable)):
        return False
    return _mesmo_arquivo(alvo, _CLI_DO_JARVIS)


_CLI_DO_JARVIS = Path(__file__).resolve().parents[1] / "ferramentas_cli.py"
_PYTHON_DO_JARVIS = Path(__file__).resolve().parents[2] / ".venv" / "Scripts" / "python.exe"


def _mesmo_arquivo(a: str | Path, b: str | Path) -> bool:
    return os.path.normcase(os.path.realpath(str(a))) == os.path.normcase(os.path.realpath(str(b)))


def has_file_redirection(cmd: str) -> bool:
    """Detecta redirecionamento de saída para arquivo (ignora $null, nul, /dev/null)."""
    without_null = re.sub(r"\d?>>?\s*(?:\$?null|/dev/null|nul)\b|\d>&\d", "", cmd, flags=re.I)
    return bool(re.search(r"(?<![0-9&<2])>{1,2}\s*([^\s;&|]+)", without_null))


def _split_segments(cmd: str) -> list[str]:
    """Divide cadeias de comandos fora de aspas simples ou duplas."""
    segments: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(cmd):
        ch = cmd[i]
        if quote:
            buf.append(ch)
            quote = None if ch == quote else quote
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if cmd[i : i + 2] in ("&&", "||"):
            segments.append("".join(buf).strip())
            buf.clear()
            i += 2
            continue
        if ch in (";", "|", "\n", "\r"):
            segments.append("".join(buf).strip())
            buf.clear()
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        segments.append(tail)
    return [s for s in segments if s]


def _le_segredo_por_curinga(cmd: str) -> bool:
    for seg in _split_segments(cmd):
        if _LE_CONTEUDO_RE.match(seg):
            partes = re.findall(r'"[^"]*"|\'[^\']*\'|\S+', seg)[1:]
            if any(curinga_alcanca_segredo(p) for p in partes):
                return True
    return False


def evaluate_shell_command(command: str) -> PolicyDecision:
    """Avalia um comando de terminal no modelo Allowlist-first com nível de risco."""
    cmd = (command or "").strip()
    if not cmd:
        return PolicyDecision(BLOCKED, "comando vazio", _RISK_LABELS[BLOCKED])
    if _BLOCKED_CMD_RE.search(cmd) or _SECRET_FILE_RE.search(cmd):
        return PolicyDecision(BLOCKED, "mexe em segredo, segurança do Windows, disco do sistema ou WhatsApp", _RISK_LABELS[BLOCKED])

    if _le_segredo_por_curinga(cmd):
        return PolicyDecision(BLOCKED, "o curinga alcança arquivos de senha; diga o nome exato do arquivo", _RISK_LABELS[BLOCKED])

    cli_match = _SAFE_CLI_RE.match(cmd)
    if cli_match and _e_a_cli_do_jarvis(cmd) and not re.search(r"[;&|<>`]|\$\(", re.sub(r"^\s*&\s*", "", cmd)):
        sub = cli_match.group(1).lower()
        if sub in _SAFE_CLI_SUBCOMMANDS:
            return PolicyDecision(SAFE, "atalho de leitura do Jarvis", _RISK_LABELS[SAFE])
        if sub in _CONFIRM_CLI_SUBCOMMANDS:
            return PolicyDecision(CONFIRM_LOW, f"executar o atalho '{sub}'", _RISK_LABELS[CONFIRM_LOW])

    if _OBFUSCATION_RE.search(cmd):
        return PolicyDecision(CONFIRM_HIGH, "comando ofuscado ou com subshell", _RISK_LABELS[CONFIRM_HIGH])
    for pattern, reason in _HIGH_RISK_PATTERNS:
        if pattern.search(cmd):
            return PolicyDecision(CONFIRM_HIGH, reason, _RISK_LABELS[CONFIRM_HIGH])
    if has_file_redirection(cmd):
        return PolicyDecision(CONFIRM_LOW, "grava a saída num arquivo", _RISK_LABELS[CONFIRM_LOW])

    segments = _split_segments(cmd)
    if segments and all(_SAFE_SEGMENT_RE.search(seg) and not tem_codigo_embutido(seg) for seg in segments):
        return PolicyDecision(SAFE, "só leitura (na lista de permitidos)", _RISK_LABELS[SAFE])
    return PolicyDecision(CONFIRM_LOW, "comando fora da lista de permitidos (não reconheço como só leitura)", _RISK_LABELS[CONFIRM_LOW])


def format_risk_prompt(action: str, decision: PolicyDecision, treatment: str = "") -> str:
    """Gera fala clara explicando o risco antes de pedir confirmação."""
    prefix = "Atenção, ação de risco alto: " if decision.level == CONFIRM_HIGH else ""
    t = (treatment or "").strip()
    ending = f"Confirma, {t}?" if t else "Confirma?"
    return f"{prefix}Vou {action.rstrip('.')}. {ending}"
