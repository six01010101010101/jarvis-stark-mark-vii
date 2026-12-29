"""Publica o Jarvis no GitHub SEM dados pessoais nem chaves (v1.7.0, 16/12).

O repositório é público. A pasta do PC guarda os dados reais do dono (perfil, e-mails, WhatsApp, Supabase). Este
script monta um commit à parte com os arquivos que o .gitignore deixa passar, troca esses dados por exemplos e
confere que nada pessoal ou de acesso sobrou. Não mexe em nenhum arquivo do PC, nem no índice, nem nos branches,
e nunca roda sozinho (o envio automático ao abrir o Jarvis continua desligado).

Uso, na pasta do Jarvis:
    .venv\\Scripts\\python tools\\publicar_github.py                   monta e confere (não envia nada)
    .venv\\Scripts\\python tools\\publicar_github.py --extrair PASTA   também extrai a versão pública em PASTA, para testar
    .venv\\Scripts\\python tools\\publicar_github.py --enviar          monta, confere e envia como novo commit do main

Saída: 0 = pronto (ou enviado), 1 = achou dado pessoal/chave ou falhou, 2 = o GitHub já tem esta versão.
"""

from __future__ import annotations

import argparse
import io
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
INDICE = RAIZ / ".git" / "index-publicar"
RAMO = "refs/heads/main"
AMBIENTE_GIT = {**os.environ, "GCM_INTERACTIVE": "never", "GIT_TERMINAL_PROMPT": "0"}

PODE_TER_SUPABASE = {"painel-admin/config.js"}   # o painel no ar lê daqui o endereço e a chave pública (anon)
NUNCA_PUBLICAR = re.compile(r"(^|/)(\.env|configuracoes\.json|config\.escritorio\.json)$|\.(db|sqlite|log)$"
                            r"|^(logs|cerebro|amostras-voz|\.esfera-perfil)/|^vozes/.*\.(?:onnx|wav)$|^biblioteca/(?!LEIA-ME\.txt$).+")
# Regra do Ken (17/12): no GitHub vai só o código e o passo a passo de instalar e entrar em cada coisa. Arquivo
# novo fora desta lista faz o script parar: entra aqui só depois de conferido.
CODIGO = re.compile(r"""(?xi)^(?:
      (?:README|INSTALAR|CREDITOS)\.md | LEIA-ME[^/]*\.txt | requirements[^/]*\.txt | config\.escritorio\.example\.json
    | [^/]+\.(?:py|pyw|bat|cmd|ps1|spec) | pytest\.ini | update\.json | Jarvis\.exe | \.env\.example | \.gitignore
    | biblioteca/LEIA-ME\.txt
    | jarvis/.+\.(?:py|css|html|js|svg|json)
    | tests/.+\.(?:py|json|txt)
    | web/.+\.(?:css|html|js|svg|png|ico|json)
    | painel-admin/.+\.(?:css|html|js|md|sql|ya?ml|json|svg|png|ico)
    | tools/.+\.(?:bat|cs|csproj|ps1|py|json)
    | assets/[^/]+\.(?:mp3|wav|png|ico|svg|jpg)
    | jarvis_sounds/[^/]+\.wav
    | vozes/[^/]+\.onnx\.json
    | integrations/.+
)$""")
DOMINIOS_PESSOAIS = r"(?:gmail|googlemail|hotmail|outlook|live|yahoo|icloud|bol|uol|terra)\.com(?:\.br)?"
EMAIL_PESSOAL = re.compile(rf"[A-Za-z0-9._%+-]+@{DOMINIOS_PESSOAIS}", re.IGNORECASE)
SUPABASE = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}|https://[a-z0-9]{15,}\.supabase\.co")
SEGREDOS = {
    "celular": re.compile(r"(?<!\d)55\d{2}9\d{8}(?!\d)"),
    "chave do Google": re.compile(r"AIza[0-9A-Za-z\-_]{35}"),
    "chave sk-": re.compile(r"\bsk-(?:ant-|or-)?[A-Za-z0-9_\-]{20,}"),
    "chave sk_": re.compile(r"\bsk_[A-Za-z0-9]{30,}"),
    "token do GitHub": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,})"),
    "token do Hugging Face": re.compile(r"\bhf_[A-Za-z0-9]{30,}"),
    "chave do Groq": re.compile(r"\bgsk_[A-Za-z0-9]{40,}"),
    "chave da AWS": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "token do Slack": re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    "chave privada": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}


def git(*args: str, entrada: bytes | None = None, indice: bool = False, checar: bool = True) -> str:
    env = {**AMBIENTE_GIT, "GIT_INDEX_FILE": str(INDICE)} if indice else AMBIENTE_GIT
    r = subprocess.run(["git", *args], cwd=RAIZ, input=entrada, capture_output=True, env=env)
    if checar and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:2])} falhou: {r.stderr.decode('utf-8', 'ignore').strip()[:300]}")
    return r.stdout.decode("utf-8", "ignore").strip()


def eh_texto(dados: bytes) -> bool:
    if b"\0" in dados[:8192]:
        return False
    try:
        dados.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def cara_de_teste(valor: str) -> bool:
    digitos = re.sub(r"\D", "", valor)
    return bool(re.search(r"(?i)test|fake|exempl|example|dummy|xxx|abc|0000|1234|5678|9999|(\w)\1{3}", valor)) or (
        len(digitos) > 6 and len(set(digitos)) <= 3)


def ler_blobs(shas: list[str]) -> dict[str, bytes]:
    """O conteúdo como o git guarda (já com as quebras de linha normalizadas), num processo só."""
    unicos = list(dict.fromkeys(shas))
    saida = subprocess.run(["git", "cat-file", "--batch"], cwd=RAIZ, input=("\n".join(unicos) + "\n").encode(),
                           capture_output=True, env=AMBIENTE_GIT, check=True).stdout
    blobs, pos = {}, 0
    for _ in unicos:
        fim = saida.index(b"\n", pos)
        sha, _tipo, tamanho = saida[pos:fim].decode().split()
        blobs[sha] = saida[fim + 1:fim + 1 + int(tamanho)]
        pos = fim + 1 + int(tamanho) + 1
    return blobs


# ------------------------------------------------------------------ o que é dado pessoal
def dados_do_dono() -> tuple[list[tuple[re.Pattern[str], str]], list[str]]:
    """Valores reais lidos da pasta do PC (nunca escritos aqui): a troca de cada um e a lista do que não pode sobrar."""
    perfil = (RAIZ / "jarvis" / "services" / "user_profile.py").read_text(encoding="utf-8")

    def campo(nome: str) -> str:
        m = re.search(rf'^\s*{nome}:\s*str\s*=\s*"([^"]*)"', perfil, re.M)
        return m[1].strip() if m else ""

    exemplos = {"youtube_email": "seu-email-do-youtube@exemplo.com", "google_email": "seu-email-do-google@exemplo.com",
                "whatsapp_number": "5511900000000", "instagram_handle": "seu_instagram", "name": "Seu Nome"}
    regras: list[tuple[re.Pattern[str], str]] = []
    proibidos: list[str] = []
    for nome, exemplo in exemplos.items():
        valor = campo(nome)
        if len(valor) >= 4 and valor.lower() != exemplo.lower():
            regras.append((re.compile(re.escape(valor), re.IGNORECASE), exemplo))
            proibidos.append(valor)
    partes = campo("name").split()
    if len(partes) > 1 and len(partes[-1]) >= 4 and partes[-1].lower() not in ("nome", "sobrenome"):
        regras.append((re.compile(rf"\b{re.escape(partes[-1])}\b", re.IGNORECASE), "Sobrenome"))
        proibidos.append(partes[-1])
    for usuario in {Path.home().name, os.environ.get("USERNAME", "")}:
        if len(usuario) < 3 or usuario.lower() == "seu_usuario":
            continue
        regras.append((re.compile(rf"([A-Za-z]:[\\/]+Users[\\/]+){re.escape(usuario)}(?![\w.-])", re.IGNORECASE),
                       r"\1SEU_USUARIO"))
        if re.search(r"\d", usuario):   # nome de usuário com número (apelido único): troca também solto no texto
            regras.append((re.compile(rf"\b{re.escape(usuario)}\b", re.IGNORECASE), "seu_usuario"))
            proibidos.append(usuario)
        else:
            proibidos.append(f"Users\\{usuario}\\")
    return regras, proibidos


def outros_emails(textos: dict[str, str], regras: list[tuple[re.Pattern[str], str]]) -> list[tuple[re.Pattern[str], str]]:
    """E-mails pessoais que sobraram: o mais citado vira seu-email@exemplo.com, os outros seu-email-2, -3..."""
    contagem: dict[str, int] = {}
    for texto in textos.values():
        for regra, troca in regras:
            texto = regra.sub(troca, texto)
        for e in EMAIL_PESSOAL.findall(texto):
            contagem[e.lower()] = contagem.get(e.lower(), 0) + 1
    ordem = sorted(contagem, key=lambda e: (-contagem[e], e))
    return [(re.compile(re.escape(e), re.IGNORECASE), "seu-email@exemplo.com" if i == 0 else f"seu-email-{i + 1}@exemplo.com")
            for i, e in enumerate(ordem)]


# ------------------------------------------------------------------ ajustes só da versão pública
def ajustar_para_publico(caminho: str, texto: str) -> str:
    crlf = "\r\n" in texto
    t = texto.replace("\r\n", "\n")
    if caminho == ".env.example":
        t = re.sub(r"(?ms)^# Monitoramento \+ Painel Admin Supabase.*?(?=^SUPABASE_URL=)",
                   "# Monitoramento + Painel Admin na nuvem (opcional): crie o SEU projeto grátis em supabase.com e cole\n"
                   "# aqui a Project URL e a chave \"anon public\" (Project Settings > API). Passo a passo: INSTALAR.md.\n"
                   "# NUNCA coloque aqui a chave \"service_role\" (ela é secreta e dá acesso total ao banco).\n", t)
        t = re.sub(r"(?m)^([A-Za-z_][A-Za-z0-9_]*)=.*$", r"\1=", t)   # regra do Ken: o .env.example vai só com os nomes
    elif caminho == "abrir_jarvis.ps1":
        t = re.sub(r"(?s)# Monitoramento/Painel Admin \(v1\.3\.1\).*?Set-EnvValue 'SUPABASE_ANON_KEY' '[^']*'\n\}\n",
                   "# Monitoramento/Painel Admin (opcional): preencha SUPABASE_URL e SUPABASE_ANON_KEY no .env com o SEU\n"
                   "# projeto Supabase (veja INSTALAR.md). O Jarvis nao vem conectado ao projeto de ninguem.\n", t)
    elif caminho == "tests/test_v131_preconectado.py":
        t = re.sub(r'(?m)^SUPABASE_URL_ESPERADA = ".*"$', 'SUPABASE_URL_ESPERADA = "https://projeto-teste.supabase.co"', t)
        t = t.replace("pacote já pré-conectado ao Supabase/Painel do Ken.",
                      "monitoramento Supabase/Painel (a versão pública vem sem o projeto de ninguém).")
        t = t.replace("(2) o .env.example já traz SUPABASE_URL/ANON_KEY do\nprojeto real",
                      "(2) o .env.example vem vazio: cada pessoa conecta o\npróprio projeto")
        t = re.sub(r'(?s)def test_env_example_pre_conectado\(\) -> None:.*?assert len\(chave\) > 20 and "COLE" not in chave',
                   lambda _m: 'def test_env_example_sem_projeto_de_ninguem() -> None:\n'
                              '    texto = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")\n'
                              '    valores = {}\n'
                              '    for linha in texto.splitlines():\n'
                              '        if "=" in linha and not linha.lstrip().startswith("#"):\n'
                              '            nome, _, valor = linha.partition("=")\n'
                              '            valores[nome.strip()] = valor.strip()\n'
                              '    assert valores["SUPABASE_URL"] == "" and valores["SUPABASE_ANON_KEY"] == ""\n'
                              '    assert "eyJ" not in texto  # nenhuma chave de projeto no exemplo', t)
        t = t.replace('    cfg = json.loads((PROJECT_ROOT / "configuracoes.json").read_text(encoding="utf-8"))\n'
                      '    assert cfg["monitoramento"]["supabase_ativado"] is True\n',
                      '    arquivo = PROJECT_ROOT / "configuracoes.json"   # só existe depois da 1ª abertura\n'
                      '    if arquivo.exists():\n'
                      '        cfg = json.loads(arquivo.read_text(encoding="utf-8"))\n'
                      '        assert cfg["monitoramento"]["supabase_ativado"] is True\n')
    elif caminho == "tests/test_v150_agente.py":   # o teste é sobre "6x12" dentro do nome de usuário: mantém o formato
        t = t.replace("c users seu_usuario appdata", "c users ana6x12 appdata")
    elif caminho == "tests/test_v130_supabase_panel.py":
        t = re.sub(r'assert "https://[a-z0-9]{15,}\.supabase\.co" in config_js',
                   lambda _m: 'assert ".supabase.co" in config_js  # o painel no ar aponta para um projeto Supabase', t)
    return t.replace("\n", "\r\n") if crlf else t


# ------------------------------------------------------------------ conferência final
def conferir(conteudo: dict[str, bytes], proibidos: list[str]) -> list[str]:
    problemas: list[str] = []
    for caminho, dados in sorted(conteudo.items()):
        if NUNCA_PUBLICAR.search(caminho):
            problemas.append(f"{caminho}: arquivo pessoal/local não pode ir")
        elif not CODIGO.search(caminho):
            problemas.append(f"{caminho}: fora da lista do que pode ir (só o código e o passo a passo)")
        if caminho == ".env.example":
            problemas += [f"{caminho}:{n}: valor preenchido (o .env.example vai só com os nomes)"
                          for n, linha in enumerate(dados.decode("utf-8", "replace").splitlines(), 1)
                          if re.match(r"\s*[A-Za-z_][A-Za-z0-9_]*\s*=\s*\S", linha)]
        if len(dados) > 50 * 1024 * 1024:
            problemas.append(f"{caminho}: maior que 50 MB")
        if not eh_texto(dados):
            if any(re.search(re.escape(v.encode(cod)), dados, re.IGNORECASE)
                   for v in proibidos for cod in ("utf-8", "utf-16-le")):
                problemas.append(f"{caminho}: dado do dono dentro do arquivo binário")
            continue
        for n, linha in enumerate(dados.decode("utf-8").splitlines(), 1):
            achou = ["dado do dono" for v in proibidos if v.lower() in linha.lower()][:1]
            if EMAIL_PESSOAL.search(linha):
                achou.append("e-mail pessoal")
            achou += [
                nome for nome, padrao in SEGREDOS.items()
                if any(not cara_de_teste(m) and not (caminho.startswith("tests/") and nome == "chave privada")
                       for m in padrao.findall(linha))
            ]
            if caminho not in PODE_TER_SUPABASE and SUPABASE.search(linha):
                achou.append("chave/projeto do Supabase")
            problemas += [f"{caminho}:{n}: {a}" for a in achou]
    return problemas


def extrair(arvore: str, destino: Path) -> None:
    dados = subprocess.run(["git", "archive", "--format=tar", arvore], cwd=RAIZ, capture_output=True,
                           env=AMBIENTE_GIT, check=True).stdout
    destino.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(dados)) as tar:
        tar.extractall(destino, filter="data")


def main() -> int:
    opcoes = argparse.ArgumentParser(description="Publica o Jarvis no GitHub sem dados pessoais nem chaves.")
    opcoes.add_argument("--enviar", action="store_true", help="envia o commit limpo para o main do GitHub")
    opcoes.add_argument("--recomecar", action="store_true",
                        help="troca TODO o histórico do main por este único commit (envio forçado; só se o dono pedir)")
    opcoes.add_argument("--mensagem", default="", help="mensagem do commit")
    opcoes.add_argument("--mensagem-arquivo", default="", help="arquivo com a mensagem do commit")
    opcoes.add_argument("--extrair", default="", help="pasta onde extrair a versão pública, para testar")
    a = opcoes.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    git("fetch", "-q", "origin", "main", checar=False)
    base = git("rev-parse", "--verify", "-q", "refs/remotes/origin/main", checar=False)
    INDICE.unlink(missing_ok=True)
    try:
        git("add", "-A", indice=True)   # tudo o que o .gitignore deixa passar
        entradas = []
        for item in git("ls-files", "-s", "-z", indice=True).split("\0"):
            if item:
                info, caminho = item.split("\t", 1)
                modo, sha, _estagio = info.split()
                entradas.append((modo, sha, caminho))
        blobs = ler_blobs([sha for _, sha, _ in entradas])
        conteudo = {caminho: blobs[sha] for _, sha, caminho in entradas}
        textos = {c: d.decode("utf-8") for c, d in conteudo.items() if eh_texto(d)}
        regras, proibidos = dados_do_dono()
        emails = outros_emails(textos, regras)
        regras += emails
        proibidos += [r.pattern.replace("\\", "") for r, _ in emails]
        novos, trocados = [], []
        for modo, _sha, caminho in entradas:
            if caminho not in textos:
                continue
            novo = textos[caminho]
            for regra, troca in regras:
                novo = regra.sub(troca, novo)
            novo = ajustar_para_publico(caminho, novo)
            if novo != textos[caminho]:
                dados = novo.encode("utf-8")
                novos.append(f"{modo} {git('hash-object', '-w', '--stdin', entrada=dados)}\t{caminho}")
                conteudo[caminho] = dados
                trocados.append(caminho)
        if novos:
            git("update-index", "-z", "--index-info", entrada=("\0".join(novos) + "\0").encode("utf-8"), indice=True)
        arvore = git("write-tree", indice=True)
    finally:
        INDICE.unlink(missing_ok=True)

    print(f"Versão pública: {len(conteudo)} arquivos; {len(trocados)} com dados trocados por exemplos "
          f"({len(emails)} e-mail(s) a mais além do perfil):")
    for c in sorted(trocados):
        print(f"  - {c}")
    problemas = conferir(conteudo, proibidos)
    if problemas:
        print(f"\nPAREI: {len(problemas)} ponto(s) com dado pessoal ou chave (os valores não são mostrados):")
        for p in problemas[:60]:
            print(f"  ! {p}")
        return 1
    print(f"Conferência: nenhum dado pessoal, chave ou arquivo local na versão pública. Árvore {arvore}")
    if a.extrair:
        extrair(arvore, Path(a.extrair))
        print(f"Versão pública extraída em {a.extrair}")
    if base and git("rev-parse", f"{base}^{{tree}}") == arvore:
        print("O GitHub já tem exatamente esta versão: nada novo para enviar.")
        return 2
    if not a.enviar:
        print("Nada foi enviado. Para enviar: .venv\\Scripts\\python tools\\publicar_github.py --enviar")
        return 0

    if a.mensagem_arquivo:
        mensagem = Path(a.mensagem_arquivo).read_text(encoding="utf-8")
    else:
        versao = re.search(r'__version__\s*=\s*"([^"]+)"', (RAIZ / "jarvis" / "__init__.py").read_text(encoding="utf-8"))
        mensagem = a.mensagem or f"Jarvis {versao[1] if versao else ''}: atualização (versão pública, sem dados pessoais)"
    pais = [] if (a.recomecar or not base) else ["-p", base]
    commit = git("commit-tree", arvore, *pais, entrada=mensagem.encode("utf-8"))
    envio = ["push", "origin", f"{commit}:{RAMO}"]
    if a.recomecar and base:
        envio.insert(1, f"--force-with-lease={RAMO}:{base}")
    git(*envio)
    print(f"Enviado: o commit {commit[:7]} é o novo main do GitHub "
          f"({'histórico recomeçado' if a.recomecar else 'em cima do anterior'}).")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, subprocess.CalledProcessError, OSError) as erro:
        print(f"Falhou: {erro}")
        sys.exit(1)
