"""v1.7.0: Esfera (servidor fechado, canal de eventos, ponte), atalhos e fala por frases."""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from jarvis.services import atalhos, esfera_bus
from jarvis.services.esfera_server import EsferaServidor


def _porta_livre() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture()
def servidor():
    esfera_bus.limpar()
    chamadas: list = []
    acoes = {
        "texto": lambda c: chamadas.append(("texto", c)) or {"ok": True},
        "voz": lambda a, t: chamadas.append(("voz", len(a), t)) or {"ok": True, "texto": "oi"},
        "parar": lambda c: chamadas.append(("parar",)) or {"ok": True},
        "nova": lambda c: {"ok": True}, "gravando": lambda c: {"ok": True},
        "config": lambda: {"secoes": []}, "status": lambda: {"versao": "x"}, "saude": lambda: {"ok": True, "telas": 0},
        "salvar_config": lambda c: chamadas.append(("config", c)) or {"ok": True}, "acao": lambda c: {"ok": True},
        "ouvir_voz": lambda c: {"ok": True},
    }
    srv = EsferaServidor(acoes, porta=_porta_livre())
    assert srv.iniciar()
    yield srv, chamadas
    srv.parar()
    esfera_bus.limpar()


def _pedir(srv, rota, corpo=None, cab=None, metodo=None):
    dados = None if corpo is None else (corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode())
    req = urllib.request.Request(f"http://127.0.0.1:{srv.porta}{rota}", data=dados, method=metodo, headers=cab or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_pagina_leva_token_e_cabecalhos_de_seguranca(servidor):
    srv, _ = servidor
    with urllib.request.urlopen(srv.endereco, timeout=5) as r:
        html = r.read().decode()
        assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
        assert r.headers["X-Frame-Options"] == "DENY"
    assert srv.token in html and "__TOKEN__" not in html


def test_acao_sem_token_e_recusada(servidor):
    srv, chamadas = servidor
    codigo, _ = _pedir(srv, "/texto", {"texto": "oi"}, {"Content-Type": "application/json"})
    assert codigo == 401 and not chamadas


def test_site_de_fora_nao_manda_no_jarvis(servidor):
    srv, chamadas = servidor
    cab = {"Content-Type": "application/json", "X-Jarvis-Token": srv.token, "Origin": "https://site-malicioso.com"}
    codigo, _ = _pedir(srv, "/texto", {"texto": "apaga tudo"}, cab)
    assert codigo == 403 and not chamadas


def test_host_estranho_barra_dns_rebinding(servidor):
    srv, _ = servidor
    codigo, _ = _pedir(srv, "/", cab={"Host": f"evil.com:{srv.porta}"})
    assert codigo == 403


def test_texto_com_token_chega_ao_jarvis(servidor):
    srv, chamadas = servidor
    cab = {"Content-Type": "application/json", "X-Jarvis-Token": srv.token, "Origin": f"http://127.0.0.1:{srv.porta}"}
    codigo, corpo = _pedir(srv, "/texto", {"texto": "dólar hoje"}, cab)
    assert codigo == 200 and json.loads(corpo)["ok"] and chamadas == [("texto", {"texto": "dólar hoje"})]


def test_voz_exige_audio_e_tamanho(servidor):
    srv, chamadas = servidor
    base = {"X-Jarvis-Token": srv.token}
    assert _pedir(srv, "/voz", b"x" * 10, {**base, "Content-Type": "text/plain"})[0] == 400
    codigo, _ = _pedir(srv, "/voz", b"x" * 5000, {**base, "Content-Type": "audio/webm"})
    assert codigo == 200 and chamadas[-1] == ("voz", 5000, "audio/webm")


def test_json_grande_demais_e_recusado(servidor):
    srv, _ = servidor
    cab = {"Content-Type": "application/json", "X-Jarvis-Token": srv.token}
    assert _pedir(srv, "/texto", b"{" + b" " * 70000 + b"}", cab)[0] == 415


def test_eventos_ao_vivo_com_ultimo_estado(servidor):
    srv, _ = servidor
    esfera_bus.publicar("estado", estado="pensando")
    linhas: list[str] = []
    def ler():
        with urllib.request.urlopen(f"{srv.endereco}eventos?t={srv.token}", timeout=5) as r:
            for _ in range(4):
                linha = r.readline().decode().strip()
                if linha.startswith("data:"):
                    linhas.append(linha)
                    if len(linhas) == 2:
                        return
    t = threading.Thread(target=ler, daemon=True)
    t.start()
    time.sleep(0.4)
    esfera_bus.publicar("pergunta", texto="Post mais comentado?")
    t.join(5)
    assert '"pensando"' in linhas[0] and "Post mais comentado?" in linhas[1]


def test_porta_exclusiva(servidor):
    srv, _ = servidor
    outro = EsferaServidor({}, porta=srv.porta)
    assert outro.iniciar() is False


def test_ptt_silencia_e_expira():
    esfera_bus.marcar_ptt(True, segundos=0.2)
    assert esfera_bus.ptt_ativo()
    time.sleep(0.25)
    assert not esfera_bus.ptt_ativo()


def test_atalho_reconhece_ativos():
    assert atalhos.quais_ativos("qual o preço do dólar e do bitcoin hoje?") == ["dolar", "bitcoin"]
    assert atalhos.quais_ativos("como está o S&P 500?") == ["sp500"]
    assert atalhos.quais_ativos("como está o mercado") == ["dolar", "ibovespa", "bitcoin"]
    assert atalhos.quais_ativos("bom dia") == []


def test_atalho_mercado_fala_e_cartao(monkeypatch):
    monkeypatch.setattr(atalhos, "_moedas", lambda: {"USDBRL": {"preco": 5.4321, "variacao": 0.5}})
    fala, cartoes = atalhos.responder_mercado("dólar")
    assert fala == "O dólar está em R$ 5,43, subindo 0,50% hoje."
    assert cartoes[0]["valor"] == "R$ 5,43" and cartoes[0]["detalhe"].startswith("▲")


def test_atalho_sem_internet_nao_quebra(monkeypatch):
    def falha():
        raise OSError("sem rede")
    monkeypatch.setattr(atalhos, "_moedas", falha)
    fala, cartoes = atalhos.responder_mercado("euro")
    assert "Não consegui" in fala and cartoes == []


def test_comando_mercado_registrado():
    from jarvis.commands import build_registry
    reg = build_registry()
    for frase, nome in (("jarvis qual a cotação do dólar", "mercado"), ("jarvis como está a bolsa hoje", "mercado"),
                        ("jarvis quantos leads eu tenho", "leads_funil")):
        achado = reg.find(frase)
        assert achado is not None and achado.name == nome, (frase, achado and achado.name)


def test_fala_por_frases_divide_bem():
    from jarvis.services.neural_speaker import NeuralSpeaker
    from jarvis.speech import voice_tuning
    voice_tuning.CONFIG["fala_por_frases"] = True
    texto = "Claro. O dólar subiu hoje. " + "Isso aconteceu por causa de juros lá fora e aqui dentro. " * 6
    blocos = NeuralSpeaker._pedacos(texto.strip())
    assert blocos[0] == "Claro. O dólar subiu hoje."
    assert all(len(b) <= 240 for b in blocos[1:]) and len(blocos) >= 3
    assert NeuralSpeaker._pedacos("Só uma frase.") == ["Só uma frase."]


def test_elevenlabs_desligado_por_padrao(monkeypatch):
    from jarvis.speech import elevenlabs_tts, voice_tuning
    monkeypatch.setenv("ELEVENLABS_API_KEY", "x")
    voice_tuning.CONFIG.update(provedor="elevenlabs", elevenlabs_voz_id="abc", elevenlabs_teto_caracteres_mes=0)
    assert elevenlabs_tts.disponivel(10) is False  # teto 0 = desligado, mesmo com chave
    voice_tuning.CONFIG.update(provedor="edge", elevenlabs_voz_id="", elevenlabs_teto_caracteres_mes=0)
    assert elevenlabs_tts.estado()["ativo"] is False


def test_ponte_estado_e_tempo(monkeypatch, tmp_path):
    from jarvis.services import esfera_ponte
    esfera_bus.limpar()
    monkeypatch.setattr(esfera_ponte, "LOG_TEMPOS", tmp_path / "t.jsonl")
    janela = SimpleNamespace(is_speaking=False)
    app = SimpleNamespace(_window=janela, _thread=None, _session=None, _speaker=None)
    ponte = esfera_ponte.EsferaPonte(app)
    esfera_bus.observar(ponte._observar)
    assert ponte._calcular_estado() == "espera"
    ponte._comecar("digitado")
    assert ponte._calcular_estado() == "pensando"
    janela.is_speaking = True
    assert ponte._calcular_estado() == "falando"
    esfera_bus.publicar("estado", estado="falando")
    time.sleep(0.2)
    linha = json.loads((tmp_path / "t.jsonl").read_text(encoding="utf-8").strip())
    assert linha["origem"] == "digitado" and linha["ate_falar_s"] >= 0
    esfera_bus.limpar()


def test_saude_sem_token_e_config_com_token(servidor):
    srv, _ = servidor
    assert _pedir(srv, "/saude")[0] == 200
    assert _pedir(srv, "/config")[0] == 401
    codigo, corpo = _pedir(srv, f"/config?t={srv.token}")
    assert codigo == 200 and "secoes" in json.loads(corpo)


def _app_falso(tmp_path):
    from jarvis.settings import JarvisSettings
    cfg = JarvisSettings(path=tmp_path / "c.json")
    feitos = []
    root = SimpleNamespace(after=lambda _ms, f: feitos.append(f))
    app = SimpleNamespace(_app_settings=cfg, _root_ref=root, _settings_mtime=0, _mtime_settings=lambda: 1,
                          _apply_app_settings=lambda c: None, _mic_devices=[SimpleNamespace(index=25, display_name="DGM20")],
                          _handle_device_change=lambda i: feitos.append(("mic", i)), _window=SimpleNamespace(is_speaking=False),
                          _thread=None, _session=None, _speaker=None)
    return app, cfg, feitos


def test_engrenagem_valida_e_aplica_estilo(tmp_path):
    from jarvis.services.esfera_ponte import EsferaPonte
    app, cfg, _ = _app_falso(tmp_path)
    ponte = EsferaPonte(app)
    r = ponte._salvar_config({"chave": "voz_do_jarvis.estilo", "valor": "grave"})
    assert r["ok"] and cfg.get("voz_do_jarvis.tom_hz") == -12 and cfg.get("voz_do_jarvis.voz_neural") == "pt-BR-AntonioNeural"
    r = ponte._salvar_config({"chave": "voz_do_jarvis.tom_hz", "valor": 99})
    assert r["ok"] and cfg.get("voz_do_jarvis.tom_hz") == 30 and cfg.get("voz_do_jarvis.estilo") == "personalizado"


def test_engrenagem_recusa_o_que_nao_pode(tmp_path):
    from jarvis.services.esfera_ponte import EsferaPonte
    app, cfg, feitos = _app_falso(tmp_path)
    ponte = EsferaPonte(app)
    for chave, valor in (("geral.pedir_confirmacao_antes_de_acoes_destrutivas", False), ("geral.palavra_de_ativacao", "x"),
                         ("privacidade_e_permissoes.acesso_total_ao_windows", True), ("voz_do_jarvis.voz_neural", "xx-Hacker"),
                         ("interface.cor_de_destaque", "red;}"), ("audio_e_microfone.microfone_indice", 99)):
        assert ponte._salvar_config({"chave": chave, "valor": valor})["ok"] is False, chave
    assert cfg.get("geral.pedir_confirmacao_antes_de_acoes_destrutivas") is True
    assert ponte._salvar_config({"chave": "audio_e_microfone.microfone_indice", "valor": 25})["ok"]


def test_config_nao_expoe_segredos(tmp_path):
    from jarvis.services.esfera_ponte import EsferaPonte
    app, _, _ = _app_falso(tmp_path)
    dados = EsferaPonte(app)._config()
    from jarvis.services.esfera_ponte import _PROIBIDO
    assert not any(_PROIBIDO.search(k) for k in dados["valores"])
    assert "elevenlabs" not in json.dumps(dados["valores"]).lower()
    assert "grave" in dados["estilos"] and dados["microfones"][0]["indice"] == 25


def test_estilos_jarvis_sao_graves_e_validos():
    from jarvis.speech.voice_tuning import ESTILOS_JARVIS, ESTILO_PADRAO, VOZES_NEURAIS_PT, parametros_edge
    assert ESTILO_PADRAO == "grave" and ESTILOS_JARVIS["grave"]["tom_hz"] < 0
    for e in ESTILOS_JARVIS.values():
        assert e["voz"] in VOZES_NEURAIS_PT and -30 <= e["tom_hz"] <= 30 and 100 <= e["velocidade"] <= 300
    assert parametros_edge({"tom_hz": -12, "velocidade": 166})["pitch"] == "-12Hz"


# ---------------------------------------------------------------- conversa curta (v1.7.0)
def test_janela_curta_fecha_em_silencio_e_nao_fecha_enquanto_fala(monkeypatch):
    import time as _t
    from jarvis.services.conversation_session import ConversationSession
    agora = [1000.0]
    monkeypatch.setattr(_t, "monotonic", lambda: agora[0])
    s = ConversationSession(patience_seconds=5)
    s.start_dialogue()
    s.activate_patience_window()
    agora[0] += 4
    assert s.should_listen_without_wake_word()
    falando = [True]
    s.ocupado = lambda: falando[0]
    agora[0] += 30                      # Ken (ou o Jarvis) ainda falando: não fecha
    assert s.should_listen_without_wake_word()
    falando[0] = False
    agora[0] += 6                       # 6 s de silêncio: fecha sozinho
    assert not s.should_listen_without_wake_word()


def test_barulho_da_sala_nao_segura_a_conversa_para_sempre(monkeypatch):
    import time as _t
    from jarvis.services.conversation_session import ConversationSession
    agora = [1000.0]
    monkeypatch.setattr(_t, "monotonic", lambda: agora[0])
    s = ConversationSession(patience_seconds=5)
    s.start_dialogue()
    s.activate_patience_window()
    s.ouvindo_fala = lambda: True       # "fala" sem parar (ruído)
    agora[0] += 10
    assert s.should_listen_without_wake_word()      # segura um pouco
    agora[0] += 10
    assert not s.should_listen_without_wake_word()  # mas não para sempre


def test_jarvis_perguntou_ganha_mais_tempo():
    from types import SimpleNamespace
    from jarvis.assistant import Assistant
    from jarvis.services.conversation_session import ConversationSession
    s = ConversationSession(patience_seconds=5)
    s.start_dialogue()
    s.add_turn("assistant", "O dólar está em R$ 5,43.")
    a = SimpleNamespace(_session=s)
    janela = Assistant._janela_depois_da_resposta
    assert janela(a) == 0.0
    s.add_turn("assistant", "Quer que eu anote isso?")
    assert s.jarvis_perguntou() and janela(a) == 5.0
    s.modo_continuacao = "nunca"
    assert janela(a) is None
    s.modo_continuacao = "so_quando_pergunta"
    assert janela(a) == 5.0
    s.add_turn("assistant", "Pronto.")
    assert janela(a) is None


def _ruido_e_tom():
    import math, random, struct
    rnd = random.Random(7)
    ruido = lambda amp=40: b"".join(struct.pack("<h", rnd.randint(-amp, amp)) for _ in range(1024))
    tom = lambda amp: b"".join(struct.pack("<h", int(amp * math.sin(i / 4))) for i in range(1024))
    return ruido, tom


class _Fluxo:
    def __init__(self, blocos):
        self.blocos = list(blocos)

    def read(self, n, exception_on_overflow=False):
        if not self.blocos:
            raise SystemExit("acabou")
        return self.blocos.pop(0)


def test_ruido_constante_da_sala_nao_vira_voz():
    from jarvis.speech.audio_stream import compute_rms
    from jarvis.speech.level import LevelTracker
    ruido, tom = _ruido_e_tom()
    t = LevelTracker(sensitivity=3.0, adaptar_ao_fundo=True)
    for _ in range(200):            # ~13 s de ventilador/PC ligado
        t.update(compute_rms(ruido(120)))
    assert not t.is_voice and t.noise_floor > 40
    assert t.update(compute_rms(tom(6000)))[1]   # fala de verdade continua passando


def test_filtro_de_ambiente_descarta_estalo_e_aceita_fala():
    from jarvis.speech.audio_stream import compute_rms
    from jarvis.speech.vad_recorder import AdaptiveVadRecorder
    ruido, tom = _ruido_e_tom()
    vad = AdaptiveVadRecorder(silence_duration=0.35)
    vad.set_ambient_filter("normal")
    for _ in range(150):
        vad._tracker.update(compute_rms(ruido(120)))
    try:   # um estalo de ~64 ms: não vira frase
        vad.record_phrase(_Fluxo([ruido(120) for _ in range(10)] + [tom(9000)] + [ruido(120) for _ in range(30)]), 16000, 2, 1024)
    except SystemExit:
        pass
    assert vad.fim_da_ultima_frase == 0.0
    audio, _, dur, _ = vad.record_phrase(   # ~1 s de fala: passa
        _Fluxo([ruido(120) for _ in range(10)] + [tom(9000)] * 16 + [ruido(120) for _ in range(30)]), 16000, 2, 1024)
    assert audio is not None and dur > 0.5 and vad.fim_da_ultima_frase > 0


# ---------------------------------------------------- estilo do Jarvis, conselho e memória curta
def test_persona_jarvis_e_amigo():
    from jarvis.services import persona
    from jarvis.settings import JarvisSettings
    import tempfile, pathlib
    cfg = JarvisSettings(path=pathlib.Path(tempfile.mkdtemp()) / "c.json")
    persona.configurar(cfg)
    assert persona.estilo_jarvis() and persona.tratamento() == "Senhor"
    # 16/12: o tratamento sai só quando faz sentido; a fala de espera nunca o repete (a resposta vem logo depois)
    assert not any("Senhor" in persona.frase_de_espera() for _ in range(30))
    assert any("Senhor" in persona.frase_de_ativacao() for _ in range(60))
    base = persona.prompt_base()
    assert "duas frases" in base and '"Confirma?"' in base and "Nunca invente" in base
    assert 'Chame-o de "Senhor" só quando for natural' in base and "Trate o usuário" not in base
    cfg.set("conversa.tratamento", "Chefe")
    persona.configurar(cfg)
    assert any("Chefe" in persona.frase_de_ativacao() for _ in range(60))
    cfg.set("conversa.estilo_de_resposta", "amigo"); persona.configurar(cfg)
    assert not persona.estilo_jarvis()
    cfg.set("conversa.estilo_de_resposta", "jarvis"); cfg.set("conversa.tratamento", "Senhor"); persona.configurar(cfg)


def test_conselho_junta_respostas_e_escolhe_modelo_local(monkeypatch):
    from jarvis.services import conselho
    assert conselho.modelo_local_para("tem um bug nesse código python") == "qwen2.5-coder:7b"
    assert conselho.modelo_local_para("vale a pena comprar dólar agora? analise") == "deepseek-r1:7b"
    assert conselho.modelo_local_para("me conta uma curiosidade") == "llama3.2:3b"
    assert conselho._limpar("<think>pensando...</think> Resposta.") == "Resposta."
    chamadas = []
    monkeypatch.setattr(conselho, "_ollama", lambda m, q, t: chamadas.append(m) or "Local diz B.")
    conselho.configurar(gemini=lambda q, s: "Síntese final." if "Respostas de IAs" in q else "Gemini diz A.", pagas=False)
    r = conselho.consultar("qual a capital da Austrália?")
    assert r["texto"] == "Síntese final." and r["sintese_por"] == "Gemini"
    assert {x["nome"] for x in r["respostas"] if x["ok"]} == {"Gemini", "Llama (local)"}
    assert len(conselho.cartoes(r)) == 2
    nomes = [n for n, _ in conselho.membros("x")]
    assert "Claude" not in nomes and "DeepSeek (nuvem)" not in nomes      # pagas desligadas


def test_conselho_sem_ninguem_respondendo(monkeypatch):
    from jarvis.services import conselho
    def falha(*_a):
        raise OSError("fora")
    monkeypatch.setattr(conselho, "_ollama", falha)
    conselho.configurar(gemini=lambda q, s: None)
    r = conselho.consultar("teste")
    assert r["texto"] == "" and all(not x["ok"] for x in r["respostas"])


def test_memoria_curta_ao_chamar_de_novo_e_conversa_nova_esquece():
    from jarvis.services.conversation_session import ConversationSession
    s = ConversationSession(patience_seconds=5)
    s.start_dialogue()
    s.add_turn("user", "quanto está o dólar?")
    s.add_turn("assistant", "Senhor, o dólar está em cinco reais e quarenta.")
    s.close_dialogue()
    s.start_dialogue()                       # "Jarvis, e o euro?" ou espaço: mesmo assunto
    assert any("dólar" in t["content"] for t in s.recent_history(6))
    s.close_dialogue(); s.esquecer(); s.start_dialogue()
    assert s.recent_history(6) == []


def test_ferramentas_novas_do_agente_e_comando_do_conselho():
    from jarvis.services.pc_tools import PCToolbox
    nomes = {spec.name for spec in PCToolbox.SPECS}
    assert {"cotacoes", "leads_funil", "consultar_ias"} <= nomes
    from jarvis.commands import build_registry
    reg = build_registry()
    cmd = reg.find("jarvis consulte as ias sobre qual o melhor horário para postar")
    assert cmd is not None and cmd.name == "conselho_ias"


# ---------------------------------------------------- fala breve e natural (sem legendas)
def test_legendas_desligadas_por_padrao():
    from pathlib import Path
    from jarvis.settings import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["esfera"]["legendas"] is False
    js = (Path(__file__).resolve().parents[1] / "jarvis" / "web_esfera" / "app.js").read_text(encoding="utf-8")
    assert "legendasLigadas = false" in js and "recente(ev) && legendasLigadas) mostrarPergunta" in js


def test_recepcao_e_despedida_curtas():
    from jarvis.services import persona
    for chave in ("inicio", "tchau", "desligar", "presenca", "ajuda"):
        falas = {persona.curta(chave, hora=21) for _ in range(40)}
        assert all(len(f.split()) <= 6 for f in falas), falas
    # 16/12: a recepção chama pelo tratamento (é quando faz sentido); o resto varia, nem sempre com ele
    assert all("Senhor" in persona.curta("inicio", hora=21) for _ in range(10))
    assert persona.curta("inicio", hora=8).startswith("Bom dia")
    assert persona.curta("inicio", hora=22).startswith("Boa noite")
    regras = persona.prompt_base()
    assert "SÓ o que foi perguntado" in regras and "pessoa de verdade" in regras


def test_papo_de_comeco_responde_curto_e_conversa():
    from jarvis.commands import build_registry
    reg = build_registry()
    for frase in ("boa noite jarvis", "jarvis tudo bem com você"):
        cmd = reg.find(frase)
        if cmd is None:
            continue
        falas = []
        class Ctx:
            def reply(self, texto): falas.append(texto)
        cmd.handler(Ctx(), frase)
        assert falas and len(falas[0].split()) <= 10, falas   # 16/12: o "Senhor" vem só às vezes, como uma pessoa


# ---------------------------------------------------- várias perguntas numa fala só
def test_varias_perguntas_sao_separadas_na_ordem():
    from jarvis.commands import build_registry
    from jarvis.services.perguntas import dividir
    reg = build_registry()
    nomes = lambda frase: [getattr(reg.find(p), "name", None) for p in dividir(frase, reg.find)]
    assert nomes("quanto esta o dolar e a hora exata") == ["mercado", "hora"]
    assert nomes("quanto está o dólar, que horas são, qual a data de hoje, como está o tempo e quantos leads eu tenho") \
        == ["mercado", "hora", "data", "clima_atual", "leads_funil"]
    assert nomes("quanto está o dólar? que horas são? qual a data de hoje?") == ["mercado", "hora", "data"]
    assert nomes("me conta uma piada e que horas são") == ["tell_funny_joke", "hora"]


def test_perguntas_que_nao_devem_ser_separadas():
    from jarvis.commands import build_registry
    from jarvis.services.perguntas import dividir
    reg = build_registry()
    for frase in ("quanto está o dólar e o euro", "estou cansado e triste", "eu gosto de café e de chá",
                  "qual a capital da frança e quantos habitantes ela tem", "abrir calculadora"):
        assert dividir(frase, reg.find) == [frase], frase


def test_assistente_responde_cada_pergunta_uma_de_cada_vez():
    from tests.fakes import make_context
    from tests.test_assistant import _assistant
    ctx = make_context()
    _assistant(ctx, []).handle_phrase("Jarvis, que horas são e qual a data de hoje")
    falas = ctx.speaker.spoken
    i_hora = next(i for i, s in enumerate(falas) if s.startswith("São "))
    i_data = next(i for i, s in enumerate(falas) if s.startswith("Hoje é "))
    assert i_hora < i_data and "Senhor" in falas[i_hora]


def test_falas_curtas_ficam_prontas_no_cache():
    from jarvis.services import persona
    frases = persona.frases_prontas()
    assert "Pois não, Senhor?" in frases and "Pois não?" in frases and "Até logo, Senhor." in frases
    assert "Até logo." in frases and "Um instante." in frases
    assert len(frases) == len(set(frases))
