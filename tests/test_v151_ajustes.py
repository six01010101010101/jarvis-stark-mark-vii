"""v1.5.1 — ajustes do check-up de 16/12/2026."""

from __future__ import annotations

import logging
from pathlib import Path

import speech_recognition as sr

from jarvis.speech.transcriber import MultiEngineTranscriber


class _RecognizerNoWords:
    operation_timeout = None

    def recognize_google(self, *a, **k):
        raise sr.UnknownValueError()


class _RecognizerOffline:
    operation_timeout = None

    def recognize_google(self, *a, **k):
        raise sr.RequestError("sem internet")


def _audio() -> sr.AudioData:
    return sr.AudioData(b"\x00\x01" * 8000, 16000, 2)


def test_ruido_sem_palavra_e_vazio_nao_erro(monkeypatch):
    t = MultiEngineTranscriber(_RecognizerNoWords())  # type: ignore[arg-type]
    monkeypatch.setattr(t, "_transcribe_https_l16", lambda a: None)
    text, _ = t.transcribe(_audio())
    assert text is None
    assert t.last_failure_kind == "vazio"


def test_falha_de_conexao_continua_erro(monkeypatch):
    t = MultiEngineTranscriber(_RecognizerOffline())  # type: ignore[arg-type]
    monkeypatch.setattr(t, "_transcribe_https_l16", lambda a: None)
    t.transcribe(_audio())
    assert t.last_failure_kind == "erro"


def _bare_listener(statuses, unheard):
    from jarvis.speech.listener import GoogleSpeechListener as SpeechListener

    lst = SpeechListener.__new__(SpeechListener)
    lst._on_status = statuses.append
    lst._on_unheard = lambda r, m: unheard.append(r)
    return lst


def test_em_espera_nao_pede_repeticao():
    statuses, unheard = [], []
    lst = _bare_listener(statuses, unheard)
    lst.prompt_allowed = lambda: False
    lst._prompt_unheard("vazio")
    assert unheard == []
    assert statuses == ["🟢 Ouvindo // Pode falar..."]


def test_na_conversa_pede_repeticao():
    statuses, unheard = [], []
    lst = _bare_listener(statuses, unheard)
    lst.prompt_allowed = lambda: True
    lst._prompt_unheard("vazio")
    assert unheard == ["vazio"]


def test_predicado_quebrado_nao_derruba_e_pede():
    statuses, unheard = [], []
    lst = _bare_listener(statuses, unheard)

    def boom():
        raise RuntimeError("x")

    lst.prompt_allowed = boom
    lst._prompt_unheard("erro")
    assert unheard == ["erro"]


def test_agente_registra_ferramenta_no_log(caplog):
    from jarvis.services.pc_agent import PCAgent
    from jarvis.services.pc_tools import ToolResult

    class Tools:
        def describe(self, name, args):
            return f"abrir {args.get('alvo')}"

        def call(self, name, args, confirmed=False):
            return ToolResult("Abrindo fortnite.")

    agent = PCAgent.__new__(PCAgent)
    agent._tools = Tools()
    agent._on_activity = lambda *a: None
    agent._on_event = lambda *a: None
    with caplog.at_level(logging.INFO, logger="jarvis.services.pc_agent"):
        agent._run_tool("abrir", {"alvo": "fortnite"})
    assert any("Ferramenta abrir [ok]: abrir fortnite" in r.getMessage() for r in caplog.records)


def test_caminhos_do_escritorio_virtual():
    from jarvis.paths import JARVIS_DIR, central_ken_dir, escritorio_root

    assert JARVIS_DIR == Path(__file__).resolve().parents[1]
    assert escritorio_root() == JARVIS_DIR.parent
    assert central_ken_dir().name == "Central-Ken"


def test_raiz_configuravel(monkeypatch, tmp_path):
    from jarvis.paths import central_ken_dir, escritorio_root

    (tmp_path / "Central-Ken").mkdir()
    monkeypatch.setenv("ESCRITORIO_VIRTUAL", str(tmp_path))
    assert escritorio_root() == tmp_path
    assert central_ken_dir() == tmp_path / "Central-Ken"


def test_reserva_local_nao_duplica_o_que_a_bridge_gravou(tmp_path):
    from datetime import datetime

    from jarvis.services.shared_memory import save_locally

    ctx = tmp_path / "CONTEXTO.md"
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ctx.write_text(f"# Memoria\n- [{agora}] [jarvis] guardar teste\n", encoding="utf-8")
    assert save_locally("guardar teste", "jarvis", path=ctx) is True
    assert ctx.read_text(encoding="utf-8").count("guardar teste") == 1


def test_reserva_local_grava_registro_novo_ou_antigo(tmp_path):
    from jarvis.services.shared_memory import save_locally

    ctx = tmp_path / "CONTEXTO.md"
    ctx.write_text("# Memoria\n- [2020-01-01 10:00:00] [jarvis] guardar teste\n", encoding="utf-8")
    assert save_locally("guardar teste", "jarvis", path=ctx) is True
    assert ctx.read_text(encoding="utf-8").count("guardar teste") == 2
    assert save_locally("outro registro", "jarvis", path=ctx) is True
    assert "outro registro" in ctx.read_text(encoding="utf-8")


# ---- v1.5.2: Agência de agentes e Antigravity --------------------------
class _Resp:
    def __init__(self, dados):
        import json as _j
        self._b = _j.dumps(dados).encode()

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _toolbox():
    from jarvis.services.pc_tools import PCToolbox
    return PCToolbox()


def test_agencia_campanha_dispara_em_segundo_plano(monkeypatch):
    import json as _j
    import urllib.request
    chamadas = []

    def falso(req, timeout=0):
        chamadas.append((req.full_url, _j.loads(req.data.decode()) if req.data else None))
        return _Resp({"ok": True, "id": "abc123"})
    monkeypatch.setattr(urllib.request, "urlopen", falso)
    r = _toolbox().call("agencia", {"acao": "campanha", "produto": "Magnésio", "tipo": "físico"})
    assert r.ok and r.background and "abc123" in r.text
    url, corpo = chamadas[0]
    assert url.endswith("/campanha") and corpo["produto"]["tipo"] == "fisico"


def test_agencia_checar_regras(monkeypatch):
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=0: _Resp({"termos_proibidos": ["cura"]}))
    r = _toolbox().call("agencia", {"acao": "checar_regras", "texto": "cura tudo"})
    assert "cura" in r.text


def test_agencia_desligada_explica(monkeypatch):
    import urllib.request

    def caiu(*a, **k):
        raise OSError("recusado")
    monkeypatch.setattr(urllib.request, "urlopen", caiu)
    r = _toolbox().call("agencia", {"acao": "status"})
    assert not r.ok and "SUBIR-ESCRITORIO" in r.text


def test_agencia_esta_nas_declaracoes():
    nomes = [d["name"] for d in _toolbox().declarations()]
    assert "agencia" in nomes


def test_abrir_antigravity_na_pasta_do_escritorio(monkeypatch, tmp_path):
    import subprocess

    from jarvis.services import pc_tools
    exe = tmp_path / "Antigravity.exe"
    exe.write_text("x")
    abertos = []
    monkeypatch.setattr(pc_tools, "antigravity_exe", lambda: exe)
    monkeypatch.setattr(subprocess, "Popen", lambda args, **k: abertos.append(args))
    escritorio = tmp_path / "Escritorio Virtual"   # vale em qualquer pasta (clone novo do GitHub também)
    escritorio.mkdir()
    monkeypatch.setenv("ESCRITORIO_VIRTUAL", str(escritorio))
    r = _toolbox().call("abrir", {"alvo": "Antigravity"})
    assert r.ok and abertos and abertos[0][0] == str(exe)
    assert abertos[0][1].endswith("Escritorio Virtual")


# ---- v1.6.0: segurança dos comandos remotos (chave anon do Supabase é pública) ----
class _Cfg:
    def __init__(self, livres):
        self.livres = livres

    def get_bool(self, chave, padrao=False):
        return self.livres if chave == "monitoramento.comandos_remotos_livres" else padrao

    def get_str(self, chave, padrao=""):
        return padrao


def _app_remoto(livres):
    from jarvis.app import JarvisApplication
    app = object.__new__(JarvisApplication)
    app._app_settings = _Cfg(livres)
    app._assistant = None
    return app


def test_comando_livre_da_nuvem_e_recusado_por_padrao():
    from jarvis.app import JarvisApplication
    r = JarvisApplication._handle_remote_command(_app_remoto(False), "delegar ao claude code: apague a pasta x")
    assert r.startswith("Recusado")
    r = JarvisApplication._handle_remote_command(_app_remoto(False), "abrir https://site-malicioso.exemplo")
    assert r.startswith("Recusado por segurança")


def test_comando_livre_so_com_opcao_ligada():
    from jarvis.app import JarvisApplication
    r = JarvisApplication._handle_remote_command(_app_remoto(True), "que horas são")
    assert "iniciando" in r  # passou da trava; o assistente ainda não existe no teste


def test_padroes_de_privacidade_da_nuvem():
    from jarvis.settings import DEFAULT_SETTINGS
    mon = DEFAULT_SETTINGS["monitoramento"]
    assert mon["sincronizar_texto_da_conversa"] is False
    assert mon["comandos_remotos_livres"] is False
