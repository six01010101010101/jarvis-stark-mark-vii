"""v1.7.0 — cérebro Claude Code (como no Jarvis do 1º vídeo), trava de confirmação e ferramentas."""

from __future__ import annotations

import json

import pytest

from jarvis.services import cerebro_claude as cc
from jarvis.services.trava_cerebro import avaliar

LIVRE = r"C:\Users\SEU_USUARIO\Downloads\Escritorio Virtual\Jarvis\cerebro\arquivos"


def _v(nome, entrada, confirmado=False):
    r = avaliar(nome, entrada, confirmado=confirmado, pasta_livre=LIVRE)
    return r[0] if r else None


# ------------------------------------------------------------------ trava
@pytest.mark.parametrize("cmd", [
    "Get-ChildItem C:\\Users", "Get-Date", "python --version", "docker ps", "git status", "dir",
    f'"{cc.python_de_console()}" "{cc.CLI}" mercado "dólar e euro"',
    f'"{cc.python_de_console()}" "{cc.CLI}" conselho "vale a pena mover dinheiro e copiar o rm do projeto?"',
])
def test_trava_deixa_passar_leitura(cmd):
    assert _v("PowerShell", {"command": cmd}) is None
    assert _v("Bash", {"command": cmd}) is None


@pytest.mark.parametrize("cmd", [
    "Remove-Item C:\\temp\\x -Recurse", "rm -rf pasta", "Stop-Process -Name chrome", "taskkill /im x.exe",
    "git push origin main", "docker stop n8n", "docker compose down", "shutdown /s /t 0", "winget install x",
    "pip install requests", "Invoke-RestMethod -Uri http://x -Method Post -Body '{}'", "curl -X POST http://x",
    "mkdir C:\\nova", "echo oi > C:\\arquivo.txt", "Set-Content -Path a.txt -Value 1",
    '"C:/x/python.exe" "C:/x/ferramentas_cli.py" mercado; rm -rf C:/x',
])
def test_trava_pede_confirmacao_no_perigoso(cmd):
    assert _v("PowerShell", {"command": cmd}) == "confirmar"
    assert _v("PowerShell", {"command": cmd}, confirmado=True) is None


@pytest.mark.parametrize("cmd", [
    "Get-Content C:\\Users\\SEU_USUARIO\\Downloads\\Escritorio Virtual\\Jarvis\\.env", "type .env", "cat ../Agencia/.env",
    "printenv", "Get-ChildItem env:", "echo $env:GEMINI_API_KEY", "echo $GEMINI_API_KEY", "gh auth token",
    "docker restart evolution", "curl http://127.0.0.1:8080/message/sendText/Perfil%2001",
])
def test_trava_proibe_segredos_e_whatsapp_mesmo_confirmado(cmd):
    assert _v("PowerShell", {"command": cmd}, confirmado=True) == "proibido"


def test_trava_arquivos_e_conectores():
    assert _v("Read", {"file_path": "C:/x/Jarvis/.env"}) == "proibido"
    assert _v("Read", {"file_path": "C:/x/Jarvis/.env.example"}) is None
    assert _v("Read", {"file_path": "C:/x/README.md"}) is None
    assert _v("Write", {"file_path": LIVRE + "\\relatorio.md"}) is None
    assert _v("Write", {"file_path": "C:\\Windows\\x.txt"}) == "confirmar"
    assert _v("Edit", {"file_path": "C:/x/Jarvis/.env"}, confirmado=True) == "proibido"
    assert _v("WebSearch", {"query": "dólar hoje"}) is None
    assert _v("mcp__claude_ai_Gmail__list_messages", {}) is None
    assert _v("mcp__claude_ai_Gmail__send_message", {}) == "confirmar"


def test_trava_como_hook_barra_com_codigo_2(tmp_path, monkeypatch):
    import io
    import sys
    from jarvis.services import trava_cerebro
    monkeypatch.setenv("JARVIS_ESTADO", str(tmp_path))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_name": "PowerShell", "tool_input": {"command": "rm x"}})))
    with pytest.raises(SystemExit) as fim:
        trava_cerebro.main()
    assert fim.value.code == 2 and "confirmar" in (tmp_path / "trava.log").read_text(encoding="utf-8")
    (tmp_path / "confirmado").write_text((tmp_path / "pendente.json").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_name": "PowerShell", "tool_input": {"command": "rm x"}})))
    trava_cerebro.main()        # confirmado: passa sem sair


# ------------------------------------------------------------------ cérebro
def test_ambiente_do_claude_nao_leva_segredos():
    env = cc.ambiente_sem_segredos({"PATH": "x", "GEMINI_API_KEY": "s", "ANTHROPIC_API_KEY": "s", "HUB_TOKEN": "s",
                                    "SENHA_PAINEL": "s", "USERPROFILE": "u"})
    assert "PATH" in env and "USERPROFILE" in env
    assert not any(k in env for k in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY", "HUB_TOKEN", "SENHA_PAINEL"))
    assert env["JARVIS_ESTADO"] and env["JARVIS_PASTA_LIVRE"]


def test_comando_do_claude_igual_ao_video():
    s = cc.SessaoClaude(claude="claude.exe")
    cmd = s.comando()
    for parte in ("-p", "stream-json", "--include-partial-messages", "--append-system-prompt", "--model", "--effort"):
        assert parte in cmd
    ajustes = json.loads(cmd[cmd.index("--settings") + 1])
    assert "trava_cerebro.py" in ajustes["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    prompt = cmd[cmd.index("--append-system-prompt") + 1]
    assert "Regras do Ken" in prompt and "ferramentas_cli.py" in prompt and "Senhor" in prompt
    assert "foco total" in prompt and "imagem" in prompt


def test_limpar_fala_e_confirmacao():
    assert cc.limpar_para_fala("**Senhor**, veja [o site](http://x.com):\n- item um\n# Título") == "Senhor, veja o site: item um Título"
    assert cc.pediu_confirmacao("Vou apagar a pasta X. Confirma, Senhor?")
    assert not cc.pediu_confirmacao("Feito, Senhor.")
    assert cc.rotulo_ferramenta("WebSearch", {}) == "Pesquisando na web"
    assert cc.rotulo_ferramenta("PowerShell", {"command": '"py" "C:/x/ferramentas_cli.py" conselho "x"'}) == "Conselho de IAs"


def test_prebusca_traz_o_dado_de_mercado(monkeypatch):
    from jarvis.services import atalhos
    monkeypatch.setattr(atalhos, "responder_mercado", lambda t: ("O dólar está em R$ 5,76.", []))
    dados = cc.prebusca("vale a pena comprar dólar hoje?")
    assert "R$ 5,76" in dados and "já buscou" in dados
    assert cc.prebusca("me conta uma piada") == ""


class _SessaoFalsa:
    modelo, esforco, modelo_real = "sonnet", "low", "claude-sonnet-5-5"

    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.enviadas = []
        self.confirmado_no_envio = []

    def disponivel(self):
        return True

    def vivo(self):
        return True

    def perguntar(self, texto, **_k):
        self.enviadas.append(texto)
        self.confirmado_no_envio.append((cc.ESTADO / "confirmado").exists())
        return self.respostas.pop(0)

    def interromper(self):
        return True


class _Reserva:
    enabled = True
    last_model = "gemini-3.5-flash-lite"

    def __init__(self):
        self.pedidos = []

    def handle(self, u, force_deep=False):
        self.pedidos.append(u)
        return "Resposta do Gemini."

    def has_pending(self):
        return False

    def pending_prompt(self):
        return ""

    def cancel_pending(self):
        return ""

    def resolve_pending(self, ok):
        return ""


def test_agente_claude_responde_e_reserva_entra_quando_falha():
    reserva = _Reserva()
    a = cc.AgenteClaude(_SessaoFalsa([{"result": "Sim, Senhor."}, {"is_error": True, "result": "Claude usage limit reached"}]),
                        reserva, relogio=lambda: 1000.0)
    assert a.handle("tudo bem?") == "Sim, Senhor." and a.last_model.startswith("Claude")
    assert a.handle("e agora?") == "Resposta do Gemini." and reserva.pedidos == ["e agora?"]
    assert not a.cerebro_ok()                     # limite do plano: Gemini por 15 min
    assert "pausa" in a.status_text()


def test_agente_claude_confirmacao_abre_a_trava_so_no_sim():
    sessao = _SessaoFalsa([{"result": "Vou apagar a pasta X. Confirma, Senhor?"}, {"result": "Feito, Senhor."},
                           {"result": "Vou mover Y. Confirma, Senhor?"}, {"result": "Cancelado, Senhor."}])
    a = cc.AgenteClaude(sessao, _Reserva())
    assert a.handle("apague a pasta X").endswith("Confirma, Senhor?") and a.has_pending()
    assert a.resolve_pending(True) == "Feito, Senhor."
    assert sessao.confirmado_no_envio[-1] is True and not (cc.ESTADO / "confirmado").exists()
    a.handle("mova Y")
    assert a.resolve_pending(False) == "Cancelado, Senhor." and sessao.confirmado_no_envio[-1] is False
    assert not a.has_pending()


def test_agente_claude_interrompido_fica_calado():
    reserva = _Reserva()
    a = cc.AgenteClaude(_SessaoFalsa([{"result": "", "interrompido": True}]), reserva)
    assert a.handle("pesquise tudo sobre x") is None and a.ultimo_interrompido and reserva.pedidos == []


# ------------------------------------------------------------------ ferramentas e conselho
def test_ferramentas_cli_lista_comandos(capsys):
    from jarvis import ferramentas_cli
    assert ferramentas_cli.main(["x"]) == 2
    saida = capsys.readouterr().out
    for nome in ("mercado", "leads", "conselho", "servicos", "memoria", "imagem"):
        assert nome in saida


def test_muse_so_entra_com_url_chave_e_pagas_ligadas(monkeypatch):
    from jarvis.services import conselho
    monkeypatch.setenv("MUSE_API_KEY", "x")
    monkeypatch.setenv("MUSE_API_URL", "https://exemplo.invalid/v1/chat/completions")
    conselho.configurar(pagas=False)
    assert "Muse" not in [n for n, _ in conselho.membros("oi")]
    conselho.configurar(pagas=True)
    assert "Muse" in [n for n, _ in conselho.membros("oi")]
    conselho.configurar(pagas=False)
