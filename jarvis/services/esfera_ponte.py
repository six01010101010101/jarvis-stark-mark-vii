"""Ponte Jarvis ↔ Esfera (v1.7.0): a esfera é a janela do Jarvis.

- abre UMA janela própria do Edge (perfil separado) e esconde a janela antiga;
- fechar a esfera fecha o Jarvis (ou deixa em segundo plano, se configurado);
- calcula o estado (em espera, ouvindo, pensando, respondendo) e manda para a tela;
- recebe o "segure espaço" (áudio), o texto digitado, parar e conversa nova;
- a engrenagem lê e grava as configurações (lista fechada, com limites) e mostra o status;
- mede quanto tempo cada pedido leva até o Jarvis começar a falar (logs/esfera-tempos.jsonl).
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import subprocess
import threading
import time
import webbrowser
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis.services import esfera_bus
from jarvis.services.esfera_server import EsferaServidor

logger = logging.getLogger(__name__)
BASE = Path(__file__).resolve().parent.parent.parent
PERFIL = BASE / ".esfera-perfil"
LOG_TEMPOS = BASE / "logs" / "esfera-tempos.jsonl"
FRASE_PREVIA = "Olá. Eu sou o Jarvis. Esta é a minha voz; se preferir, eu mudo."
TITULO_JANELA = "Jarvis"
_PROIBIDO = re.compile(r"chave|token|senha|secret|password|api_?key", re.IGNORECASE)


def _achar_edge() -> str | None:
    for raiz in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", ""), os.environ.get("LOCALAPPDATA", "")):
        caminho = Path(raiz) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if raiz and caminho.exists():
            return str(caminho)
    return None


def argumentos_edge(edge: str, url: str, tela_cheia: bool = False) -> list[str]:
    args = [edge, f"--app={url}", f"--user-data-dir={PERFIL}", "--no-first-run", "--no-default-browser-check",
            "--disable-features=Translate", "--hide-crash-restore-bubble", "--window-size=1200,800"]
    if tela_cheia:
        args.append("--start-fullscreen")
    return args


def focar_janela_esfera() -> bool:
    """Traz a janela da esfera (título "Jarvis", do Edge) para a frente."""
    try:
        user32 = ctypes.windll.user32
        achado: list[int] = []
        buf = ctypes.create_unicode_buffer(256)
        classe = ctypes.create_unicode_buffer(64)

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def _cada(hwnd, _lparam):
            user32.GetWindowTextW(hwnd, buf, 256)
            user32.GetClassNameW(hwnd, classe, 64)
            if buf.value == TITULO_JANELA and classe.value.startswith("Chrome_WidgetWin") and user32.IsWindowVisible(hwnd):
                achado.append(hwnd)
                return False
            return True

        user32.EnumWindows(_cada, 0)
        if achado:
            user32.ShowWindow(achado[0], 9)  # SW_RESTORE
            user32.SetForegroundWindow(achado[0])
            return True
    except Exception as exc:
        logger.debug("Esfera: não deu para focar a janela: %s", exc)
    return False


def _num(valor: Any, minimo: float, maximo: float, padrao: float, inteiro: bool = False) -> float | int:
    try:
        n = max(minimo, min(maximo, float(valor)))
    except (TypeError, ValueError):
        n = padrao
    return int(round(n)) if inteiro else round(n, 3)


# ---------------------------------------------------------------- o que a engrenagem pode mexer
def _f(chave: str, rotulo: str, tipo: str, ajuda: str = "", **extra: Any) -> dict[str, Any]:
    return {"chave": chave, "rotulo": rotulo, "tipo": tipo, "ajuda": ajuda, **extra}


SECOES: list[dict[str, Any]] = [
    {"id": "voz", "titulo": "Voz", "campos": [
        _f("voz_do_jarvis.provedor", "Onde a voz é gerada", "opcoes",
           "No PC a resposta começa na hora e não depende da internet. Os estilos abaixo são da Microsoft.",
           opcoes=[["local", "No PC: rápida, sem internet"], ["edge", "Microsoft (Antônio): pela internet"]]),
        _f("voz_do_jarvis.voz_local", "Voz do PC", "opcoes", "Qwen3-TTS roda na RTX 4060 com voz humana de estúdio em streaming; Piper roda na CPU como reserva.",
           opcoes=[
               ["qwen:jarvis", "Jarvis Humano HD (Qwen3-TTS RTX 4060 · recomendada)"],
               ["pt_BR-faber-medium", "Faber CPU (Piper · natural e leve)"],
               ["pt_BR-cadu-medium", "Cadu CPU (Piper · grave)"],
               ["kokoro:pm_alex", "Alex Neural GPU (Kokoro · rápida)"],
               ["kokoro:pf_dora", "Dora Neural GPU (Kokoro · feminina)"],
           ]),
        _f("voz_do_jarvis.estilo", "Estilo", "estilo", "A variedade Jarvis: escolha e ouça antes."),
        _f("voz_do_jarvis.voz_neural", "Voz da Microsoft", "voz"),
        _f("voz_do_jarvis.tom_hz", "Tom", "faixa", "Para a esquerda fica mais grave.", min=-30, max=30, passo=1, unidade="Hz"),
        _f("voz_do_jarvis.velocidade", "Velocidade", "faixa", "175 = normal.", min=100, max=300, passo=2, unidade="ppm"),
        _f("voz_do_jarvis.volume", "Volume", "faixa", "", min=0.2, max=1.0, passo=0.05, unidade="%"),
        _f("voz_do_jarvis.responder_em_voz_alta", "Responder em voz alta", "liga"),
        _f("voz_do_jarvis.leitura_natural", "Leitura natural", "liga", "Lê R$, %, horas e siglas como gente."),
        _f("voz_do_jarvis.fala_por_frases", "Começar pela primeira frase", "liga", "Resposta longa começa a sair bem antes."),
    ]},
    {"id": "microfone", "titulo": "Microfone", "campos": [
        _f("audio_e_microfone.microfone_indice", "Microfone", "microfone"),
        _f("audio_e_microfone.transcricao_local_whisper", "Transcrição local na GPU (Whisper)", "liga", "Transcreve na RTX 4060 em ~60 ms (fallback automático pro Google)."),
        _f("audio_e_microfone.filtro_de_ambiente", "Filtro de som ambiente", "opcoes", "Joga fora barulho curto ou fraco antes de transcrever.",
           opcoes=[["leve", "Leve"], ["normal", "Normal"], ["forte", "Forte (sala barulhenta)"]]),
        _f("audio_e_microfone.sensibilidade", "Sensibilidade", "faixa", "Mais alto = pega voz mais baixa.", min=1.0, max=6.0, passo=0.1),
        _f("audio_e_microfone.tolerancia_silencio_segundos", "Pausa que encerra a frase", "faixa", "", min=0.35, max=2.5, passo=0.05, unidade="s"),
        _f("audio_e_microfone.reducao_de_ruido", "Redução de ruído", "liga"),
        _f("audio_e_microfone.forca_da_reducao_de_ruido", "Força da redução", "faixa", "", min=0.0, max=1.0, passo=0.05),
        _f("audio_e_microfone.filtro_de_graves_hz", "Corte de graves", "faixa", "Tira ventilador e batida na mesa.", min=0, max=300, passo=10, unidade="Hz"),
        _f("audio_e_microfone.ganho_automatico_microfone_baixo", "Ganho automático", "liga"),
        _f("audio_e_microfone.avisar_se_microfone_sem_sinal", "Avisar se ficar sem sinal", "liga"),
        _f("audio_e_microfone.testar_microfone_ao_abrir", "Testar ao abrir", "liga"),
    ]},
    {"id": "conversa", "titulo": "Conversa", "campos": [
        _f("geral.nome_do_usuario", "Como o Jarvis te chama", "texto", "", max=40),
        _f("conversa.estilo_de_resposta", "Jeito de responder", "opcoes", "",
           opcoes=[["jarvis", "Jarvis do filme: direto, educado, duas frases"], ["amigo", "Amigo: conversa solta, faz perguntas"]]),
        _f("conversa.tratamento", "Como ele te chama", "texto",
           "Ex.: Chefe, Senhor, Ken. Ele chama assim só de vez em quando (no máximo a cada 3 minutos).", max=30),
        _f("conversa.continuar_conversa", "Depois de responder", "opcoes", "Para continuar sem dizer “Jarvis”, segure o espaço.",
           opcoes=[["nunca", "Volta a esperar “Jarvis” (espaço continua)"], ["inteligente", "Ouve mais alguns segundos"],
                   ["so_quando_pergunta", "Ouve só se ele fez uma pergunta"]]),
        _f("audio_e_microfone.ciclo_de_paciencia_segundos", "Espera você continuar por", "faixa", "Depois disso fecha sozinho, sem pedir para repetir.", min=3, max=60, passo=1, unidade="s"),
        _f("conversa.modo_amigo", "Modo amigo", "liga", "Respostas mais calorosas."),
        _f("geral.palavra_de_ativacao", "Palavra de ativação", "leitura", "Muda no arquivo de configurações (pede reiniciar)."),
        _f("geral.pedir_confirmacao_antes_de_acoes_destrutivas", "Confirmar ações perigosas", "leitura", "Fica sempre ligado por segurança."),
    ]},
    {"id": "inteligencia", "titulo": "Inteligência", "campos": [
        _f("inteligencia_artificial.provedor_principal", "IA principal", "leitura"),
        _f("inteligencia_artificial.gemini.plano_detectado", "Plano do Gemini", "leitura"),
        _f("inteligencia_artificial.gemini.usar_modelo_forte_no_dificil", "Modelo forte no pedido difícil", "liga"),
        _f("agente.ativado", "Agente que executa no PC", "liga", "Ações perigosas sempre pedem confirmação."),
        _f("agente.cerebro", "Cérebro", "opcoes", "Claude Code usa o login do seu Claude; Ollama roda 100% local na GPU; Gemini fica de reserva.",
           opcoes=[["claude_code", "Claude Code (como no vídeo)"], ["ollama", "Ollama local (RTX 4060, grátis)"], ["gemini", "Gemini (agente antigo)"]]),
        _f("agente.claude_modelo", "Modelo do Claude", "opcoes", "",
           opcoes=[["sonnet", "Sonnet: rápido"], ["opus", "Opus: mais caprichado"], ["haiku", "Haiku: mais leve"]]),
        _f("agente.claude_esforco", "Quanto ele pensa", "opcoes", "",
           opcoes=[["low", "Pouco: responde mais rápido"], ["medium", "Médio"], ["high", "Muito: mais lento"]]),
        _f("agente.reserva_local_ollama", "Reserva local (Ollama)", "liga", "Se a internet cair, responde com o modelo local."),
        _f("agente.modelo_ollama", "Modelo local (Ollama)", "opcoes", "Automático usa Llama 3B na voz e 7B para código ou análise.",
           opcoes=[["auto", "Automático (3B voz / 7B código e análise)"], ["llama3.2:3b", "Llama 3.2 3B (mais rápido)"],
                   ["qwen2.5-coder:7b", "Qwen 2.5 Coder 7B (código)"], ["deepseek-r1:7b", "DeepSeek R1 7B (raciocínio)"]]),
        _f("inteligencia_artificial.ias_pagas_no_conselho", "IAs pagas no conselho", "leitura",
           "Claude e DeepSeek na nuvem só entram com chave no .env e teto mensal definido pelo Ken."),
    ]},
    {"id": "esfera", "titulo": "Esfera", "campos": [
        _f("interface.cor_de_destaque", "Cor de destaque", "cor"),
        _f("esfera.particulas", "Pontos da esfera", "faixa", "Menos = mais leve.", min=1000, max=4000, passo=100),
        _f("esfera.legendas", "Legendas", "liga", "Mostra sua pergunta e a resposta escritas na tela."),
        _f("esfera.tela_cheia", "Abrir em tela cheia", "liga", "Na hora: tecla F."),
        _f("esfera.abrir_ao_iniciar", "Abrir a esfera ao iniciar", "liga"),
        _f("esfera.esconder_janela_classica", "Esconder a janela antiga", "liga"),
        _f("esfera.ao_fechar_a_esfera", "Ao fechar a esfera", "opcoes", "",
           opcoes=[["encerrar", "Fechar o Jarvis"], ["continuar", "Seguir ouvindo em segundo plano"]]),
    ]},
]
ACOES_SISTEMA = [
    ["testar_microfone", "Testar microfone", "Fale por 3 segundos depois de clicar."],
    ["diagnostico", "Copiar diagnóstico", "Vai para a área de transferência, sem senhas."],
    ["logs", "Abrir pasta de logs", ""],
    ["painel", "Abrir Painel Admin", "http://127.0.0.1:5691"],
    ["classica", "Mostrar janela antiga", "Medidor do microfone, atividade e botões."],
    ["encerrar", "Fechar o Jarvis", ""],
]
_CAMPOS = {c["chave"]: c for s in SECOES for c in s["campos"]}


class EsferaPonte:
    def __init__(self, app: Any) -> None:
        self.app = app
        self.servidor: EsferaServidor | None = None
        self._janela: subprocess.Popen | None = None
        self._parar = threading.Event()
        self._estado = ""
        self._pensando_ate = 0.0
        self._processando_desde = 0.0
        self._pedido: dict[str, Any] | None = None
        self._trava = threading.Lock()
        self._abrindo_ate = 0.0
        self._ja_conectou = False
        self._sem_tela_desde = 0.0
        self._classica_escondida = False
        self._tempos: deque[float] = deque(maxlen=30)

    # ------------------------------------------------------------ ciclo de vida
    def iniciar(self) -> bool:
        cfg = self.app._app_settings
        if not cfg.get_bool("esfera.ativa", True):
            return False
        self.servidor = EsferaServidor(self._acoes(), porta=cfg.get_int("esfera.porta", 8790))
        if not self.servidor.iniciar():
            self.servidor = None
            return False
        esfera_bus.observar(self._observar)
        threading.Thread(target=self._vigiar_estado, name="jarvis-esfera-estado", daemon=True).start()
        return True

    def parar(self) -> None:
        self._parar.set()
        esfera_bus.publicar("fechar")
        janela = self._janela
        if janela is not None and janela.poll() is None:
            time.sleep(0.6)  # a página fecha sozinha; se não fechar, encerra a janela que o Jarvis abriu
            if janela.poll() is None:
                try:
                    janela.terminate()
                except OSError:
                    pass
        if self.servidor is not None:
            self.servidor.parar()

    def abrir_janela(self) -> bool:
        """Uma janela só: se já tem esfera aberta, traz para a frente."""
        if self.servidor is None:
            return False
        if self.tela_conectada():
            focar_janela_esfera()
            return True
        if time.monotonic() < self._abrindo_ate:  # já mandou abrir há pouco
            return True
        self._abrindo_ate = time.monotonic() + 12
        url = self.servidor.endereco
        edge = _achar_edge()
        if not edge:
            webbrowser.open(url)
            return True
        try:
            self._janela = subprocess.Popen(argumentos_edge(edge, url, self.app._app_settings.get_bool("esfera.tela_cheia", False)),
                                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            logger.warning("Esfera: Edge não abriu (%s); usando o navegador padrão.", exc)
            webbrowser.open(url)
        return True

    def tela_conectada(self) -> bool:
        return esfera_bus.ouvintes() > 0

    # ----------------------------------------------------- janela antiga e fechar
    def _cuidar_das_janelas(self) -> None:
        cfg = self.app._app_settings
        conectada = self.tela_conectada()
        agora = time.monotonic()
        if conectada:
            self._sem_tela_desde = 0.0
            if not self._ja_conectou:
                self._ja_conectou = True
                self._abrindo_ate = 0.0
            if cfg.get_bool("esfera.esconder_janela_classica", True) and not self._classica_escondida:
                self._classica_escondida = True
                self._na_tela(self._esconder_classica)
            return
        if not self._ja_conectou:
            return
        self._sem_tela_desde = self._sem_tela_desde or agora
        if agora - self._sem_tela_desde < 6:  # recarregar a página não conta como fechar
            return
        self._ja_conectou = False
        if cfg.get_str("esfera.ao_fechar_a_esfera", "encerrar") == "encerrar":
            logger.info("Esfera fechada: encerrando o Jarvis.")
            self._na_tela(lambda: self.app._close(self.app._root_ref))
        elif self._classica_escondida:
            self._classica_escondida = False

    def _na_tela(self, funcao) -> None:
        try:
            self.app._root_ref.after(0, funcao)
        except Exception as exc:
            logger.debug("Esfera: tela indisponível: %s", exc)

    def _esconder_classica(self) -> None:
        try:
            self.app._root_ref.withdraw()
        except Exception:
            pass

    def mostrar_classica(self) -> None:
        def _mostrar() -> None:
            root = self.app._root_ref
            root.deiconify()
            root.lift()
            root.focus_force()
        self._classica_escondida = True  # não esconde de novo sozinho
        self._na_tela(_mostrar)

    # ----------------------------------------------------------------- estado
    def _calcular_estado(self) -> str:
        app = self.app
        agora = time.monotonic()
        if app._window.is_speaking:
            return "falando"
        if getattr(getattr(app, "_assistant", None), "is_sleeping", False):
            return "pausado"
        try:
            from jarvis.services.telemetry_state_machine import GLOBAL_STATE_MACHINE
            st = GLOBAL_STATE_MACHINE.current_state.value
        except Exception:
            st = "IDLE"
        if st == "PROCESSING":
            self._processando_desde = self._processando_desde or agora
        else:
            self._processando_desde = 0.0
        processando = bool(self._processando_desde) and agora - self._processando_desde < 45
        if processando or agora < self._pensando_ate:
            return "pensando"
        if esfera_bus.ptt_ativo():
            return "ouvindo"
        rodando = bool(app._thread and app._thread.is_alive())
        sessao = app._session
        try:
            if rodando and sessao is not None and sessao.should_listen_without_wake_word():
                return "ouvindo"
        except Exception:
            pass
        return "espera"

    def _vigiar_estado(self) -> None:
        voltas = 0
        while not self._parar.wait(0.04):
            voltas += 1
            try:
                estado = self._calcular_estado()
                if estado != self._estado:
                    if estado == "falando":
                        self._pensando_ate = 0.0
                    self._estado = estado
                    esfera_bus.publicar("estado", estado=estado)
                if voltas % 12 == 0:
                    self._cuidar_das_janelas()
            except Exception as exc:
                logger.debug("Esfera: ciclo falhou: %s", exc)

    # ------------------------------------------------------------------ tempos
    def _comecar(self, origem: str, **extra: Any) -> None:
        with self._trava:
            self._pedido = {"inicio": time.monotonic(), "origem": origem, **extra}
        self._pensando_ate = time.monotonic() + 25

    def _observar(self, evento: dict[str, Any]) -> None:
        tipo = evento.get("tipo")
        if tipo == "pergunta" and self._pedido is None:
            self._comecar("escuta")
        elif tipo == "resposta" and self._pensando_ate:
            self._pensando_ate = time.monotonic() + 10  # sintetizando a voz
        elif tipo == "tempo" and evento.get("origem") == "voz":
            # v1.7.0: pedidos falados são medidos desde o fim da fala (tempo_resposta), não daqui
            total = float(evento.get("segundos") or 0.0)
            self._tempos.append(total)
            threading.Thread(target=self._registrar_tempo, args=({"origem": "voz"}, total), daemon=True).start()
        elif tipo == "estado" and evento.get("estado") == "falando":
            with self._trava:
                pedido, self._pedido = self._pedido, None
            if pedido and pedido.get("origem") in ("escuta", "segurar_espaco"):
                pedido = None                  # o tempo_resposta já mede (e publica) estes
            if pedido:
                total = round(time.monotonic() - pedido.pop("inicio"), 2)
                self._tempos.append(total)
                threading.Thread(target=self._registrar_tempo, args=(pedido, total), daemon=True).start()
                esfera_bus.publicar("tempo", segundos=total, origem=pedido.get("origem", ""))

    def _registrar_tempo(self, pedido: dict[str, Any], total: float) -> None:
        try:
            LOG_TEMPOS.parent.mkdir(parents=True, exist_ok=True)
            if LOG_TEMPOS.exists() and LOG_TEMPOS.stat().st_size > 1_000_000:
                LOG_TEMPOS.replace(LOG_TEMPOS.with_suffix(".jsonl.1"))
            linha = {"quando": datetime.now().isoformat(timespec="seconds"), "ate_falar_s": total, **pedido}
            with LOG_TEMPOS.open("a", encoding="utf-8") as f:
                f.write(json.dumps(linha, ensure_ascii=False) + "\n")
        except OSError as exc:
            logger.debug("Esfera: tempo não registrado: %s", exc)

    # ------------------------------------------------------------------- ações
    def _acoes(self) -> dict[str, Any]:
        from jarvis.coding.esfera_dev_api import get_dev_dashboard, handle_dev_action
        from jarvis.os_pillars import get_os_dashboard, handle_os_action, handle_os_media
        from jarvis.travel.esfera_api import get_travel_dashboard, handle_travel_action

        return {
            "texto": self._texto, "voz": self._voz, "parar": self._parar_fala, "nova": self._nova,
            "gravando": self._gravando, "config": self._config, "salvar_config": self._salvar_config,
            "status": self._status, "acao": self._acao, "ouvir_voz": self._ouvir_voz,
            "viagens": get_travel_dashboard, "viagens_acao": handle_travel_action,
            "dev": get_dev_dashboard, "dev_acao": handle_dev_action,
            "os_pilares": get_os_dashboard, "os_pilares_acao": handle_os_action, "os_midia": handle_os_media,
            "saude": lambda: {"ok": True, "telas": esfera_bus.ouvintes()},
        }

    def _texto(self, corpo: dict) -> dict:
        texto = str(corpo.get("texto") or "").strip()[:1000]
        if not texto:
            return {"ok": False}
        self._comecar("digitado")
        self.app._handle_text_command(texto)
        return {"ok": True}

    def _voz(self, audio: bytes, tipo: str) -> dict:
        from jarvis.services import tempo_resposta
        from jarvis.speech import ptt_transcriber
        esfera_bus.marcar_ptt(False)
        self._pensando_ate = time.monotonic() + 30
        inicio = time.monotonic()
        tempo_resposta.frase_fechada(0.0, agora=inicio)     # segurar espaço: sem pausa para fechar a frase
        r = ptt_transcriber.transcrever(audio, tipo)
        if r.get("ok") and r.get("texto"):
            tempo_resposta.transcricao(inicio)
            self._comecar("segurar_espaco", transcricao_s=r.get("segundos"), motor=r.get("motor"))
            self.app._handle_text_command(r["texto"])
        else:
            self._pensando_ate = 0.0
        return r

    def _gravando(self, corpo: dict) -> dict:
        ativo = bool(corpo.get("ativo"))
        esfera_bus.marcar_ptt(ativo)
        if ativo:
            self._parar_fala({})
            from jarvis.services import tempo_resposta
            tempo_resposta.aquecer_voz()         # a conexão da voz abre enquanto ele fala
        return {"ok": True}

    def _parar_fala(self, _corpo: dict) -> dict:
        agente = getattr(self.app, "_agent", None)
        if agente is not None and hasattr(agente, "interromper"):
            try:
                agente.interromper()          # espaço no meio do trabalho: o Claude para na hora
            except Exception:
                pass
        speaker = self.app._speaker
        if speaker is not None and hasattr(speaker, "stop"):
            speaker.stop()
        self._pensando_ate = 0.0
        return {"ok": True}

    def _nova(self, _corpo: dict) -> dict:
        self._parar_fala({})
        sessao = self.app._session
        if sessao is not None and hasattr(sessao, "close_dialogue"):
            sessao.close_dialogue()
        if sessao is not None and hasattr(sessao, "esquecer"):
            sessao.esquecer()
        with self._trava:
            self._pedido = None
        return {"ok": True}

    # ------------------------------------------------------------ engrenagem
    def _config(self) -> dict:
        from jarvis.speech.voice_tuning import ESTILOS_JARVIS, VOZES_NEURAIS_PT
        cfg = self.app._app_settings
        valores = {chave: cfg.get(chave) for chave in _CAMPOS if not _PROIBIDO.search(chave)}
        microfones = [{"indice": d.index, "nome": getattr(d, "display_name", str(d.index))}
                      for d in (getattr(self.app, "_mic_devices", None) or [])]
        return {"secoes": SECOES, "valores": valores, "acoes": ACOES_SISTEMA, "microfones": microfones,
                "estilos": ESTILOS_JARVIS, "vozes": [{"id": k, "nome": v} for k, v in VOZES_NEURAIS_PT.items()]}

    def _validar(self, chave: str, valor: Any) -> tuple[bool, Any]:
        from jarvis.speech.voice_tuning import ESTILOS_JARVIS, VOZES_NEURAIS_PT
        campo = _CAMPOS.get(chave)
        if campo is None or campo["tipo"] == "leitura" or _PROIBIDO.search(chave):
            return False, None
        tipo = campo["tipo"]
        if tipo == "liga":
            return True, bool(valor)
        if tipo == "faixa":
            inteiro = float(campo.get("passo", 1)).is_integer() and float(campo["min"]).is_integer()
            return True, _num(valor, campo["min"], campo["max"], campo["min"], inteiro)
        if tipo == "texto":
            texto = re.sub(r"[\x00-\x1f<>]", "", str(valor or "")).strip()[: int(campo.get("max", 60))]
            return bool(texto), texto
        if tipo == "cor":
            texto = str(valor or "")
            return bool(re.fullmatch(r"#[0-9a-fA-F]{6}", texto)), texto.upper()
        if tipo == "opcoes":
            return str(valor) in [o[0] for o in campo["opcoes"]], str(valor)
        if tipo == "voz":
            return str(valor) in VOZES_NEURAIS_PT, str(valor)
        if tipo == "estilo":
            return str(valor) in ESTILOS_JARVIS, str(valor)
        if tipo == "microfone":
            indices = {d.index for d in (getattr(self.app, "_mic_devices", None) or [])}
            try:
                return int(valor) in indices, int(valor)
            except (TypeError, ValueError):
                return False, None
        return False, None

    def _salvar_config(self, corpo: dict) -> dict:
        from jarvis.speech.voice_tuning import ESTILOS_JARVIS
        chave = str(corpo.get("chave") or "")
        ok, valor = self._validar(chave, corpo.get("valor"))
        if not ok:
            return {"ok": False, "erro": "não dá para mudar isso por aqui"}
        app, cfg = self.app, self.app._app_settings
        mudou = {chave: valor}
        if chave == "audio_e_microfone.microfone_indice":
            self._na_tela(lambda: app._handle_device_change(valor))
            return {"ok": True, "valores": mudou}
        if chave == "voz_do_jarvis.estilo":
            estilo = ESTILOS_JARVIS[valor]
            mudou = {chave: valor, "voz_do_jarvis.voz_neural": estilo["voz"], "voz_do_jarvis.tom_hz": estilo["tom_hz"],
                     "voz_do_jarvis.velocidade": estilo["velocidade"],
                     "voz_do_jarvis.provedor": "edge"}   # os estilos são vozes da Microsoft
        elif chave in ("voz_do_jarvis.voz_neural", "voz_do_jarvis.tom_hz", "voz_do_jarvis.velocidade"):
            mudou["voz_do_jarvis.estilo"] = "personalizado"
        for k, v in mudou.items():
            cfg.set(k, v)
        if chave == "audio_e_microfone.sensibilidade":
            self._na_tela(lambda: app._handle_sensitivity_change(valor))
        elif chave == "audio_e_microfone.ciclo_de_paciencia_segundos":
            self._na_tela(lambda: app._handle_patience_change(valor))
        if not cfg.save():
            return {"ok": False, "erro": "não consegui salvar"}
        app._settings_mtime = app._mtime_settings()  # o vigia não recarrega à toa
        self._na_tela(lambda: app._apply_app_settings(cfg))
        if chave in ("interface.cor_de_destaque", "esfera.particulas", "esfera.legendas"):
            esfera_bus.publicar("aparencia", **self._aparencia())
        return {"ok": True, "valores": mudou}

    def _aparencia(self) -> dict:
        cfg = self.app._app_settings
        return {"cor": cfg.get_str("interface.cor_de_destaque", "#E0162B"),
                "particulas": int(_num(cfg.get("esfera.particulas", 2600), 1000, 4000, 2600, True)),
                "legendas": cfg.get_bool("esfera.legendas", False)}

    def _status(self) -> dict:
        from jarvis import __version__
        from jarvis.speech import elevenlabs_tts
        app = self.app
        base = app._status_painel() if hasattr(app, "_status_painel") else {}
        servicos = []
        monitor = getattr(app, "_services", None)
        if monitor is not None and hasattr(monitor, "snapshot"):
            servicos = [{"nome": s.label, "ok": s.ok, "detalhe": str(s.detail)[:40]} for s in monitor.snapshot()]
        gemini = getattr(app, "_gemini", None)
        tempos = list(self._tempos)
        return {
            "versao": __version__, "estado": self._estado or "espera", "microfone": base.get("microfone", ""),
            "voz": base.get("voz", ""), "agente": base.get("agente", ""), "ultimo_comando": base.get("ultimo_comando", ""),
            "ia": getattr(gemini, "last_provider", "") if gemini is not None else "",
            "plano": app._app_settings.get_str("inteligencia_artificial.gemini.plano_detectado", ""),
            "erros": base.get("erros", ""), "servicos": servicos,
            "tempo_medio": round(sum(tempos) / len(tempos), 2) if tempos else None,
            "tempo_ultimo": tempos[-1] if tempos else None, "elevenlabs": elevenlabs_tts.estado(),
            "aparencia": self._aparencia(),
        }

    def _acao(self, corpo: dict) -> dict:
        nome = str(corpo.get("nome") or "")
        app = self.app
        if nome == "testar_microfone":
            r = app._test_microphone()
            if isinstance(r, tuple) and len(r) >= 2:
                return {"ok": bool(r[0]), "mensagem": str(r[1])[:300]}
            return {"ok": True, "mensagem": str(r)[:300]}
        if nome == "diagnostico":
            self._na_tela(app._copy_diagnostic)
            return {"ok": True, "mensagem": "Diagnóstico copiado."}
        if nome == "logs":
            self._na_tela(app._open_logs)
            return {"ok": True, "mensagem": "Abrindo a pasta de logs."}
        if nome == "painel":
            webbrowser.open(app._app_settings.get_str("painel_local.endereco", "http://127.0.0.1:5691"))
            return {"ok": True, "mensagem": "Abrindo o Painel Admin."}
        if nome == "classica":
            self.mostrar_classica()
            return {"ok": True, "mensagem": "Janela antiga aberta."}
        if nome == "encerrar":
            self._na_tela(lambda: app._close(app._root_ref))
            return {"ok": True, "mensagem": "Até logo."}
        return {"ok": False, "mensagem": "Ação desconhecida."}

    def _ouvir_voz(self, corpo: dict) -> dict:
        from jarvis.speech import voice_tuning
        speaker = self.app._speaker
        if speaker is None or not hasattr(speaker, "dizer_com_voz"):
            return {"ok": False}
        estilo = voice_tuning.ESTILOS_JARVIS.get(str(corpo.get("estilo") or ""))
        voz = estilo["voz"] if estilo else str(corpo.get("voz") or "")
        if voz not in voice_tuning.VOZES_NEURAIS_PT:
            return {"ok": False}
        speaker.stop()
        ajuste = {"tom_hz": estilo["tom_hz"], "velocidade": estilo["velocidade"]} if estilo else None
        threading.Thread(target=speaker.dizer_com_voz, args=(FRASE_PREVIA, voz, ajuste), daemon=True).start()
        return {"ok": True}
