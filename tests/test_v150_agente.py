"""v1.5.0 — agente com ações no PC, confirmação, roteador de modelos, serviços e UI."""

from __future__ import annotations

import subprocess
import types as pytypes

import pytest

from jarvis.services import pc_tools
from jarvis.services.model_router import ModelRouter, classify_failure, is_deep_request
from jarvis.services.pc_agent import PCAgent, classify_confirmation
from jarvis.services.pc_tools import BLOCKED, CONFIRM, SAFE, PCToolbox, classify_command, is_secret_path


# ------------------------------------------------------------ classificação --
@pytest.mark.parametrize("cmd", [
    "Get-Process | Sort-Object CPU -Descending | Select-Object -First 5",
    "ipconfig /all", "git status; git log -3", "docker ps", "gh repo list", "winget search vlc",
    "Get-ChildItem $HOME\\Downloads | Measure-Object", "Get-Service | Out-Null 2>$null",
])
def test_comando_so_de_leitura_roda_direto(cmd):
    assert classify_command(cmd)[0] == SAFE


@pytest.mark.parametrize("cmd", [
    "Remove-Item C:\\temp\\x.txt", "winget install vlc", "Stop-Computer", "taskkill /IM chrome.exe",
    "git push origin main", "docker stop n8n", "echo oi > a.txt", "npm run build",
    "Set-ItemProperty HKCU:\\x -Name a -Value 1", "Move-Item a b", "pip install requests",
])
def test_comando_que_altera_pede_confirmacao(cmd):
    assert classify_command(cmd)[0] == CONFIRM


@pytest.mark.parametrize("cmd", [
    "Get-Content .env", "type C:\\proj\\.env", "docker stop evolution", "Set-MpPreference -DisableRealtimeMonitoring $true",
    "format C:", "gh auth token", "Get-Content ~/.pixel-agents/standalone-token", "echo $env:GEMINI_API_KEY",
    "vssadmin delete shadows /all", "Remove-Item C:\\Windows\\System32 -Recurse",
])
def test_comando_proibido_nunca_roda(cmd):
    assert classify_command(cmd)[0] == BLOCKED


def test_arquivos_de_segredo_reconhecidos():
    assert is_secret_path("C:/proj/.env")
    assert is_secret_path("C:/Users/x/.ssh/id_rsa")
    assert is_secret_path("C:/Users/x/.pixel-agents/standalone-token")
    assert not is_secret_path("C:/Users/x/Documentos/notas.txt")


# ------------------------------------------------------------------ toolbox --
class _Proc:
    def __init__(self, out="", code=0):
        self.stdout, self.stderr, self.returncode = out, "", code


def test_executar_comando_seguro_roda_e_perigoso_espera_sim(tmp_path):
    calls = []
    box = PCToolbox(run=lambda args, **k: calls.append(args) or _Proc("saida ok"))
    ok = box.call("executar_comando", {"comando": "Get-Date", "explicacao": "ver a data"})
    assert ok.ok and "saida ok" in ok.text and len(calls) == 1

    pend = box.call("executar_comando", {"comando": "Remove-Item C:\\x", "explicacao": "apagar x"})
    assert pend.needs_confirmation and "Confirma" in pend.confirm_prompt and len(calls) == 1

    done = box.call("executar_comando", {"comando": "Remove-Item C:\\x", "explicacao": "apagar x"}, confirmed=True)
    assert done.ok and len(calls) == 2


def test_saida_de_comando_tem_segredo_apagado():
    box = PCToolbox(run=lambda args, **k: _Proc("GEMINI_API_KEY=AIzaSyA1234567890abcdefghijklmnopqrstu"))
    res = box.call("executar_comando", {"comando": "Get-Date", "explicacao": "x"})
    assert "AIzaSyA1234567890abcdefghijklmnopqrstu" not in res.text


def test_ler_arquivo_recusa_segredo_e_le_texto(tmp_path):
    secret = tmp_path / ".env"
    secret.write_text("GEMINI_API_KEY=abc", encoding="utf-8")
    note = tmp_path / "nota.txt"
    note.write_text("lista de compras", encoding="utf-8")
    box = PCToolbox()
    assert box.call("ler_arquivo", {"caminho": str(secret)}).blocked
    assert "lista de compras" in box.call("ler_arquivo", {"caminho": str(note)}).text


def test_escrever_arquivo_novo_direto_e_sobrescrever_pede_confirmacao(tmp_path):
    box = PCToolbox()
    target = tmp_path / "teste.txt"
    assert box.call("escrever_arquivo", {"caminho": str(target), "conteudo": "um"}).ok
    pend = box.call("escrever_arquivo", {"caminho": str(target), "conteudo": "dois", "modo": "substituir"})
    assert pend.needs_confirmation and target.read_text(encoding="utf-8") == "um"
    assert box.call("escrever_arquivo", {"caminho": str(target), "conteudo": "tres", "modo": "anexar"}).ok
    assert "tres" in target.read_text(encoding="utf-8")


def test_docker_nunca_mexe_no_evolution(monkeypatch):
    monkeypatch.setattr(pc_tools.shutil, "which", lambda _n: "docker")
    box = PCToolbox(run=lambda args, **k: _Proc("n8n: Up\nevolution: Up\n"))
    assert box.call("docker", {"acao": "parar", "container": "evolution"}, confirmed=True).blocked
    listing = box.call("docker", {"acao": "listar"})
    assert "evolution: Up" not in listing.text and "n8n" in listing.text
    assert box.call("docker", {"acao": "parar", "container": "n8n"}).needs_confirmation


def test_github_leitura_direto_escrita_confirma_credencial_bloqueia():
    calls = []
    box = PCToolbox(run=lambda args, **k: calls.append(args) or _Proc("repo1\nrepo2"), gh_path="gh")
    assert box.call("github", {"argumentos": "repo list"}).ok
    assert box.call("github", {"argumentos": "pr merge 3"}).needs_confirmation
    assert box.call("github", {"argumentos": "auth token"}).blocked
    assert len(calls) == 1


def test_github_sem_login_explica_o_que_fazer():
    box = PCToolbox(run=lambda args, **k: _Proc("You are not logged into any GitHub hosts. To log in, run: gh auth login", 1), gh_path="gh")
    res = box.call("github", {"argumentos": "repo list"})
    assert not res.ok and "gh auth login" in res.text


def test_encerrar_processo_do_sistema_bloqueado():
    box = PCToolbox(run=lambda *a, **k: _Proc())
    assert box.call("encerrar_processo", {"alvo": "lsass.exe"}, confirmed=True).blocked
    assert box.call("encerrar_processo", {"alvo": "chrome"}).needs_confirmation


def test_delegar_claude_code_usa_callback():
    seen = []
    box = PCToolbox(delegate=lambda tarefa, projeto: seen.append((tarefa, projeto)) or "entregue")
    res = box.call("delegar_claude_code", {"tarefa": "criar site", "projeto": "../site"})
    assert res.background and seen == [("criar site", "site")]


def test_declaracoes_tem_todas_as_ferramentas():
    names = {d["name"] for d in PCToolbox().declarations()}
    for expected in ("abrir", "executar_comando", "docker", "github", "delegar_claude_code", "pesquisar_internet", "info_sistema"):
        assert expected in names


# ------------------------------------------------------------------- router --
def test_pedido_dificil_vai_para_modelo_forte_e_cai_no_rapido():
    t = [0.0]
    router = ModelRouter("rapido", ("forte1", "forte2"), clock=lambda: t[0])
    assert router.candidates("que horas sao") == ["rapido"]
    assert router.candidates("me ajuda a planejar minha semana de estudos") == ["forte1", "forte2", "rapido"]
    router.mark_failure("forte1", "429 RESOURCE_EXHAUSTED quota")
    assert router.candidates("analise esse codigo") == ["forte2", "rapido"]
    t[0] += 16 * 60
    assert "forte1" in router.candidates("analise esse codigo")


def test_classificacao_de_falha_do_modelo():
    assert classify_failure("429 RESOURCE_EXHAUSTED") == "quota"
    assert classify_failure("503 UNAVAILABLE high demand") == "busy"
    assert classify_failure("404 no longer available to new users") == "gone"
    assert is_deep_request("compare os pros e contras de alugar ou comprar")
    assert not is_deep_request("abre o spotify")


# -------------------------------------------------------------- confirmação --
@pytest.mark.parametrize("text,expected", [
    ("sim", True), ("pode fazer", True), ("Jarvis, confirmo", True), ("manda ver", True),
    ("não", False), ("cancela", False), ("deixa pra lá", False),
    ("que horas são", None), ("sim, mas antes abre o chrome", None),
])
def test_classifica_confirmacao(text, expected):
    assert classify_confirmation(text) is expected


# -------------------------------------------------------------------- agente --
class _FakeTypes:
    """Imita o mínimo de google.genai.types usado pelo agente."""

    class Content:
        def __init__(self, role, parts):
            self.role, self.parts = role, parts

    class Part:
        def __init__(self, text=None, function_call=None):
            self.text, self.function_call = text, function_call

        @staticmethod
        def from_function_response(name, response):
            return pytypes.SimpleNamespace(fn_response=(name, response), function_call=None)

    class _Any:
        def __init__(self, *a, **k):
            self.__dict__.update(k)

    GenerateContentConfig = Tool = AutomaticFunctionCallingConfig = HttpOptions = _Any


def _call_response(name, args):
    fc = pytypes.SimpleNamespace(name=name, args=args)
    part = _FakeTypes.Part(function_call=fc)
    return pytypes.SimpleNamespace(function_calls=[fc], text=None,
                                   candidates=[pytypes.SimpleNamespace(content=_FakeTypes.Content("model", [part]))])


def _text_response(text):
    return pytypes.SimpleNamespace(function_calls=None, text=text, candidates=[])


class _FakeClient:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.models = self

    def generate_content(self, model, contents, config):
        self.calls.append(model)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _agent(script, toolbox=None, **kw):
    client = _FakeClient(script)
    agent = PCAgent(client, toolbox or PCToolbox(run=lambda *a, **k: _Proc("ok")), ModelRouter("rapido", ("forte",)), **kw)
    agent._types = _FakeTypes
    return agent, client


def test_agente_responde_conversa_em_texto_sem_markdown():
    agent, _ = _agent([_text_response("**Oi Ken!** Tudo certo por aqui.")])
    assert agent.handle("e aí, tudo bem?") == "Oi Ken! Tudo certo por aqui."


def test_agente_usa_ferramenta_segura_e_resume():
    activity = []
    agent, client = _agent(
        [_call_response("executar_comando", {"comando": "Get-Date", "explicacao": "ver a data"}), _text_response("Hoje é terça.")],
        on_activity=lambda k, t: activity.append(k),
    )
    assert agent.handle("que dia é hoje no sistema?") == "Hoje é terça."
    assert activity == ["ok"] and len(client.calls) == 2


def test_agente_para_em_acao_perigosa_e_executa_so_depois_do_sim():
    ran = []
    box = PCToolbox(run=lambda args, **k: ran.append(args) or _Proc("apagado"))
    agent, _ = _agent(
        [_call_response("executar_comando", {"comando": "Remove-Item C:\\temp\\x", "explicacao": "apagar o x"}),
         _text_response("Pronto, apaguei o x.")],
        toolbox=box,
    )
    reply = agent.handle("apaga o arquivo x da temp")
    assert "Confirma" in reply and agent.has_pending() and ran == []
    assert agent.resolve_pending(True) == "Pronto, apaguei o x."
    assert len(ran) == 1 and not agent.has_pending()


def test_agente_nao_executa_quando_ken_cancela_ou_muda_de_assunto():
    ran = []
    box = PCToolbox(run=lambda args, **k: ran.append(args) or _Proc("x"))
    agent, _ = _agent(
        [_call_response("executar_comando", {"comando": "Stop-Computer", "explicacao": "desligar o PC"}),
         _text_response("São 10h.")],
        toolbox=box,
    )
    agent.handle("desliga o pc")
    assert "cancelei" in agent.resolve_pending(False).lower()
    assert ran == []


def test_pendencia_expira():
    t = [0.0]
    box = PCToolbox(run=lambda *a, **k: _Proc())
    client = _FakeClient([_call_response("encerrar_processo", {"alvo": "chrome"})])
    agent = PCAgent(client, box, ModelRouter("rapido", ()), clock=lambda: t[0])
    agent._types = _FakeTypes
    agent.handle("fecha o chrome")
    assert agent.has_pending()
    t[0] += 200
    assert not agent.has_pending()


def test_agente_pula_modelo_sem_cota_e_devolve_none_sem_rede():
    agent, client = _agent([RuntimeError("429 RESOURCE_EXHAUSTED"), _text_response("Plano pronto.")])
    assert agent.handle("me ajuda a planejar a semana") == "Plano pronto."
    assert client.calls == ["forte", "rapido"]

    agent2, _ = _agent([ConnectionError("getaddrinfo failed")])
    assert agent2.handle("oi") is None


# ------------------------------------------------- registro + confirmação --
def test_registro_resolve_sim_antes_dos_comandos():
    from jarvis.commands import build_registry

    replies = []

    class _Agent:
        enabled = True
        pending = True

        def has_pending(self):
            return self.pending

        def resolve_pending(self, ok):
            self.pending = False
            return "executado" if ok else "cancelado"

        def cancel_pending(self):
            self.pending = False

    ctx = pytypes.SimpleNamespace(
        agent=_Agent(), reply=lambda t, **k: replies.append(t),
        view=pytypes.SimpleNamespace(show_status=lambda *_: None),
    )
    registry = build_registry()
    registry.dispatch(ctx, "sim")
    assert replies == ["executado"]


# ----------------------------------------------------------------- serviços --
def test_monitor_de_servicos_monta_estados_sem_rede(monkeypatch):
    from jarvis.services import service_status as ss

    monkeypatch.setattr(ss, "_docker_running", lambda *a, **k: (True, "3 containers no ar"))
    monkeypatch.setattr(ss, "_gh_status", lambda *a, **k: (False, "falta 'gh auth login'"))
    mon = ss.ServiceMonitor(gemini_ok=lambda: True, supabase_ok=lambda: None, probe=lambda url: "5678" in url)
    states = {s.key: s for s in mon.refresh()}
    assert states["gemini"].ok and states["n8n"].ok and states["claude"].ok is False
    assert "bridge" in states["claude"].detail
    assert states["github"].ok is False and states["supabase"].ok is None
    assert "Gemini: ligado" in mon.summary_text()


# ---------------------------------------------------------- escritório auto --
def test_escritorio_abre_sozinho_no_maximo_uma_vez_a_cada_20_min(monkeypatch):
    from jarvis.services import claude_code_service as ccs

    monkeypatch.setattr(ccs, "AUTO_OPEN_OFFICE", True)
    monkeypatch.setattr(ccs, "_last_office_open", 0.0)
    opened = []
    t = [1000.0]
    assert ccs.maybe_open_office(opener=lambda: opened.append(1), clock=lambda: t[0])
    t[0] += 60
    assert not ccs.maybe_open_office(opener=lambda: opened.append(1), clock=lambda: t[0])
    t[0] += 21 * 60
    assert ccs.maybe_open_office(opener=lambda: opened.append(1), clock=lambda: t[0])


def test_escritorio_nao_abre_quando_desligado(monkeypatch):
    from jarvis.services import claude_code_service as ccs

    monkeypatch.setattr(ccs, "AUTO_OPEN_OFFICE", False)
    assert not ccs.maybe_open_office(opener=lambda: None)


# ----------------------------------------------------------------------- UI --
def test_janela_nova_tem_servicos_confirmacao_e_atividade():
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("sem display")
    root.withdraw()
    try:
        from jarvis.services.service_status import ServiceState
        from jarvis.ui.app_window import JarvisWindow

        confirmed = []
        w = JarvisWindow(root, on_start=lambda: None, actions={"tarefa": lambda: None},
                         on_confirm=confirmed.append)
        w.set_services([ServiceState("github", "GitHub", False, "falta login")])
        assert w._service_widgets["github"][0].cget("fg") == "#E58A82"
        w.show_confirmation("Vou apagar x. Confirma?")
        root.update_idletasks()
        assert w._confirm_bar.winfo_manager() == "pack"
        w._confirm(True)
        assert confirmed == [True]
        w.hide_confirmation()
        w._append_activity_now("ok", "teste")
        assert "teste" in w._activity.get("1.0", "end")
    finally:
        root.destroy()


# ------------------------------------------- regressões do teste real v1.5.0 --
def test_caminho_com_6x12_no_nome_nao_vira_conta():
    from jarvis.commands import build_registry

    r = build_registry()
    assert r.find("apaga a pasta c users ana6x12 appdata local temp") is None
    assert r.find("quanto e 6 x 12").name == "matematica"


@pytest.mark.parametrize("name,text,expected", [
    ("downloads", "procura arquivos pdf na minha pasta downloads", True),
    ("downloads", "abre downloads", False),
    ("redes sociais", "lista meus repositorios no github", True),
    ("redes sociais", "abre o github", False),
    ("espaco_disco", "quanto espaco livre tem no meu disco e o que voce me recomenda", True),
    ("hora", "procura a hora", False),
])
def test_abridor_simples_cede_pedido_complexo_ao_agente(name, text, expected):
    from jarvis.commands.registry import prefer_agent

    assert prefer_agent(name, text) is expected


def test_agente_recebe_texto_original_com_caminho():
    agent, client = _agent([_text_response("ok")])
    seen = []
    orig = client.generate_content
    client.generate_content = lambda model, contents, config: (seen.append(contents[0].parts[0].text), orig(model, contents, config))[1]
    agent.set_raw_utterance(r"Jarvis, apaga a pasta C:\temp\x")
    agent.handle("apaga a pasta c temp x")
    assert seen == [r"apaga a pasta C:\temp\x"]


class _FakeBackend:
    name, model, label = "Ollama", "llama", "Ollama (llama)"

    def __init__(self, script):
        self.script = list(script)

    def alive(self):
        return True

    def chat(self, messages, tools):
        return self.script.pop(0)


def test_reserva_local_age_quando_gemini_sem_cota_e_respeita_confirmacao():
    ran = []
    box = PCToolbox(run=lambda args, **k: ran.append(args) or _Proc("feito"))
    backend = _FakeBackend([
        {"content": "", "tool_calls": [{"id": "c1", "function": {"name": "executar_comando",
                                                                 "arguments": '{"comando": "Remove-Item C:\\\\x", "explicacao": "apagar x"}'}}]},
        {"content": "Apaguei o x, senhor."},
    ])
    client = _FakeClient([RuntimeError("429 RESOURCE_EXHAUSTED")])
    agent = PCAgent(client, box, ModelRouter("rapido", ()), backends=[backend])
    agent._types = _FakeTypes
    reply = agent.handle("apaga o x")
    assert "Confirma" in reply and ran == []
    assert agent.resolve_pending(True) == "Apaguei o x, senhor."
    assert len(ran) == 1 and agent.last_model == "Ollama (llama)"


def test_agente_so_com_reserva_local_fica_ligado():
    agent = PCAgent(None, PCToolbox(), ModelRouter(), backends=[_FakeBackend([{"content": "Oi!"}])])
    assert agent.enabled and agent.handle("oi") == "Oi!"


def test_pesquisa_cai_no_duckduckgo_sem_gemini(monkeypatch):
    monkeypatch.setattr(pc_tools, "web_search", lambda q, **k: "Dólar hoje — 5,78 reais")
    box = PCToolbox(knowledge=lambda q: None)
    res = box.call("pesquisar_internet", {"pergunta": "dolar hoje"})
    assert res.ok and "5,78" in res.text


def test_web_search_le_resultados_da_pagina_lite():
    page = ("<a rel='nofollow' href='x' class='result-link'>Dólar <b>hoje</b></a>"
            "<td class='result-snippet'>Cotação 5,78 reais</td>").encode("utf-8")

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return page

    assert pc_tools.web_search("dolar", opener=lambda req, timeout: _Resp()) == "Dólar hoje — Cotação 5,78 reais"


def test_procurar_arquivos_entende_nome_da_pasta(monkeypatch, tmp_path):
    (tmp_path / "boleto.pdf").write_text("x", encoding="utf-8")
    monkeypatch.setitem(pc_tools._FOLDER_ALIASES, "downloads", lambda: tmp_path)
    res = PCToolbox().call("procurar_arquivos", {"nome": "*.pdf", "pasta": "Downloads"})
    assert "boleto.pdf" in res.text


def test_frase_de_confirmacao_e_natural():
    box = PCToolbox(run=lambda *a, **k: _Proc())
    res = box.call("executar_comando", {"comando": "Remove-Item C:\\x", "explicacao": "Apagar a pasta x a pedido do Ken."})
    assert res.confirm_prompt == "Vou apagar a pasta x. Confirma?"


# --------------------------------------------- espera silenciosa (v1.5.0) --
def test_em_espera_barulho_nao_vai_para_o_gemini():
    from jarvis.speech.transcriber import MultiEngineTranscriber

    class _Gem:
        calls = 0

        def transcribe_audio(self, wav):
            _Gem.calls += 1
            return "oi"

    class _Audio:
        def get_wav_data(self, **k):
            return b"x"

    t = MultiEngineTranscriber.__new__(MultiEngineTranscriber)
    t._gemini, t._layer_error = _Gem(), False
    t.gemini_allowed = lambda: False
    assert t._transcribe_gemini(_Audio()) is None and _Gem.calls == 0
    t.gemini_allowed = lambda: True
    assert t._transcribe_gemini(_Audio()) == "oi"


def test_em_espera_nao_pede_para_repetir_em_voz_alta():
    from jarvis.app import JarvisApplication as JarvisApp

    said = []
    app = JarvisApp.__new__(JarvisApp)
    app._speaker = pytypes.SimpleNamespace(say=lambda m: said.append(m))
    app._supabase = None
    app._session = pytypes.SimpleNamespace(should_listen_without_wake_word=lambda: False)
    app._on_listener_unheard("erro", "Não entendi, repete?")
    assert said == []
