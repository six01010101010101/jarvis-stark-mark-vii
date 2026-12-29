"""v1.6.0: redução de ruído, leitura natural, ajustes de voz, Painel local e identidade visual."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest

from jarvis.speech import voice_tuning as v
from jarvis.services.painel_local import PainelLocal, _local


@pytest.fixture(autouse=True)
def config_padrao():
    antes = dict(v.CONFIG)
    yield
    v.CONFIG.clear(); v.CONFIG.update(antes)


def _sinal(taxa=16000, seg=3.0):
    t = np.arange(int(taxa * seg)) / taxa
    fala = np.zeros_like(t)
    for ini in (0.5, 1.6):
        m = (t > ini) & (t < ini + 0.8)
        fala[m] = 0.3 * np.sin(2 * np.pi * 220 * t[m]) + 0.2 * np.sin(2 * np.pi * 660 * t[m])
    ruido = 0.05 * np.random.default_rng(1).standard_normal(t.size) + 0.08 * np.sin(2 * np.pi * 50 * t)
    return fala * 12000, ((fala + ruido) * 12000).astype(np.int16)


def _snr(sinal, ref):
    g = (sinal @ ref) / (ref @ ref)
    erro = sinal - g * ref
    return 10 * np.log10((g * ref) @ (g * ref) / (erro @ erro))


def test_reducao_de_ruido_melhora_o_sinal_e_mantem_tamanho():
    ref, x = _sinal()
    y = np.frombuffer(v.reduzir_ruido(x.tobytes(), 16000, 0.5, 90), np.int16).astype(float)
    assert y.size == x.size
    assert _snr(y, ref) > _snr(x.astype(float), ref) + 6


def test_reducao_de_ruido_audio_curto_volta_igual():
    curto = (np.ones(1000) * 100).astype(np.int16).tobytes()
    assert v.reduzir_ruido(curto, 16000) == curto


def test_limpar_audio_desligado_ou_com_erro_devolve_o_original():
    v.CONFIG["reducao_de_ruido"] = False
    obj = object()
    assert v.limpar_audio(obj) is obj
    v.CONFIG["reducao_de_ruido"] = True
    assert v.limpar_audio(obj) is obj  # objeto inválido: não derruba a escuta


def test_limpar_audio_com_audiodata_real():
    import speech_recognition as sr
    _, x = _sinal()
    saida = v.limpar_audio(sr.AudioData(x.tobytes(), 16000, 2))
    assert isinstance(saida, sr.AudioData) and len(saida.get_raw_data()) == x.nbytes


@pytest.mark.parametrize("entrada,esperado", [
    ("**Pronto!** 🎉 O preço é R$ 1.249,90 e o frete R$ 15.", "Pronto! O preço é 1249 reais e 90 centavos e o frete 15 reais."),
    ("Reunião às 14h30, cresceu 15%.", "Reunião às 14 e 30, cresceu 15 por cento."),
    ("- Temperatura: 24°C\n- Veja https://exemplo.com/x", "Temperatura: 24 graus. Veja o link."),
    ("vc pode ver tb o [site](https://a.b)?", "você pode ver também o site?"),
    ("Custa R$ 1", "Custa 1 real."),
])
def test_leitura_natural(entrada, esperado):
    assert v.texto_para_fala(entrada) == esperado


def test_leitura_natural_desligada_nao_mexe():
    v.CONFIG["leitura_natural"] = False
    assert v.texto_para_fala("**oi** 🎉") == "**oi** 🎉"


def test_parametros_edge_e_configurar_com_limites():
    class Cfg(dict):
        def get(self, k, d=None):
            return super().get(k, d)
    v.configurar(Cfg({"voz_do_jarvis.velocidade": 999, "voz_do_jarvis.tom_hz": -80, "voz_do_jarvis.volume": 0.5,
                      "audio_e_microfone.forca_da_reducao_de_ruido": "abc"}))
    assert v.CONFIG["velocidade"] == 300 and v.CONFIG["tom_hz"] == -30 and v.CONFIG["forca"] == 0.5
    assert v.parametros_edge() == {"rate": "+79%", "pitch": "-30Hz", "volume": "-50%"}
    v.CONFIG.update(velocidade=175, tom_hz=0, volume=1.0)
    assert v.parametros_edge() == {"rate": "+8%", "pitch": "+0Hz", "volume": "+0%"}


def test_voz_escolhida_so_troca_as_vozes_em_portugues():
    from jarvis.services.neural_speaker import NeuralSpeaker
    sp = NeuralSpeaker.__new__(NeuralSpeaker)
    sp._voice = "pt-BR-AntonioNeural"
    v.CONFIG["voz_neural"] = "pt-BR-ThalitaMultilingualNeural"
    assert sp._voz_efetiva() == "pt-BR-ThalitaMultilingualNeural"
    sp._voice = "en-GB-RyanNeural"
    assert sp._voz_efetiva() == "en-GB-RyanNeural"


def test_painel_local_so_aceita_este_pc():
    assert _local("http://127.0.0.1:5691/") == "http://127.0.0.1:5691"
    assert _local("http://192.168.15.6:5690") == "http://127.0.0.1:5691"
    assert _local("https://exemplo.com") == "http://127.0.0.1:5691"


def test_painel_local_status_comando_e_evento():
    recebidos = {"status": [], "resultado": [], "evento": []}
    fila = [[{"id": 7, "comando": "que horas são"}]]

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _ok(self, corpo):
            dados = json.dumps(corpo).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(dados))); self.end_headers()
            self.wfile.write(dados)

        def do_GET(self):
            assert self.headers.get("X-EV") == "1"
            self._ok(fila.pop() if fila else [])

        def do_POST(self):
            corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/interno/jarvis/status":
                recebidos["status"].append(corpo)
            elif self.path.startswith("/interno/jarvis/comandos/"):
                recebidos["resultado"].append((self.path, corpo))
            elif self.path == "/interno/evento":
                recebidos["evento"].append(corpo)
            self._ok({"ok": True})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        painel = PainelLocal(status=lambda: {"versao": "1.6.0"}, executar=lambda c: f"feito: {c}",
                             endereco=f"http://127.0.0.1:{srv.server_address[1]}", intervalo_comandos=1)
        painel.iniciar()
        painel.evento("jarvis_acao", "teste")
        fim = time.time() + 5
        while time.time() < fim and not (recebidos["resultado"] and recebidos["evento"]):
            time.sleep(0.05)
        painel.parar()
        assert recebidos["status"][0] == {"versao": "1.6.0"}
        assert recebidos["resultado"][0] == ("/interno/jarvis/comandos/7", {"ok": True, "resultado": "feito: que horas são"})
        assert recebidos["evento"][0]["tipo"] == "jarvis_acao" and recebidos["evento"][0]["origem"] == "jarvis"
        assert painel.online
    finally:
        srv.shutdown()


def test_painel_fechado_nao_trava():
    painel = PainelLocal(status=lambda: {}, executar=lambda c: "", endereco="http://127.0.0.1:9")
    inicio = time.time()
    painel.iniciar(); time.sleep(0.3); painel.parar()
    assert time.time() - inicio < 2 and not painel.online


def test_identidade_visual_sem_cara_de_ia():
    from pathlib import Path
    from jarvis.ui import theme
    assert "STARK" not in theme.WINDOW_TITLE.upper() and "J.A.R.V.I.S" not in theme.WINDOW_TITLE
    assert theme.DARK_THEME["accent"] == "#6DBF96" and theme.LIGHT_THEME["accent"] == "#1E5B45"
    pasta = Path(theme.__file__).parent
    for nome in ("app_window.py", "audio_meter.py", "hud_top_bar.py", "settings_dialog.py", "theme.py"):
        texto = (pasta / nome).read_text(encoding="utf-8")
        assert "Consolas" not in texto and "J.A.R.V.I.S." not in texto and "#00F0FF" not in texto.upper()


def test_padroes_novos_de_configuracao():
    from jarvis.settings import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["audio_e_microfone"]["reducao_de_ruido"] is True
    assert DEFAULT_SETTINGS["voz_do_jarvis"]["tom_hz"] == -12  # v1.7.0: estilo "Jarvis grave"
    assert DEFAULT_SETTINGS["painel_local"]["endereco"] == "http://127.0.0.1:5691"
    assert DEFAULT_SETTINGS["interface"]["tema"] == "sobrio"
