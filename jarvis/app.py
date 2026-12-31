"""Composição da aplicação: inicializa dependências, interface única (sem duplicação) e assistente."""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox

from jarvis import __version__
from jarvis.assistant import Assistant
from jarvis.commands import CommandContext, build_registry
from jarvis.config import ConfigError, Settings, load_settings
from jarvis.settings import JarvisSettings, load_app_settings
from jarvis.database.connection import DatabaseConnection
from jarvis.database.migrations import run_migrations
from jarvis.repositories.artifact_repository import ArtifactRepository
from jarvis.repositories.memory_repository import MemoryRepository
from jarvis.services.audio_effects import StarkSoundPlayer
from jarvis.services.autostart import disable_autostart
from jarvis.services.cognitive_engine import CognitiveEngine
from jarvis.services.collective_mind import JarvisCollectiveMind
from jarvis.services.conversation_session import ConversationSession
from jarvis.services.esfera_bus import ptt_ativo as _ptt_ativo
from jarvis.services.gemini_service import GeminiAnswerService
from jarvis.services.github_sync import sync_project_async
from jarvis.services.intent_cache import IntentCache
from jarvis.services.jarvis_api_server import JarvisLiveAPIServer
from jarvis.services.launcher import WindowsLauncher
from jarvis.services.message_store import TextFileMessageStore
from jarvis.services.process_manager import WindowsProcessManager
from jarvis.services.speech_corrector import SpeechCorrector
from jarvis.services.supabase_sync import SupabaseSyncService
from jarvis.services.terminal_bridge import TerminalBridge
from jarvis.services.wake_feedback import WakeFeedback
from jarvis.speech.audio_stream import MicLevelMonitor, list_input_devices, resolve_startup_device
from jarvis.speech.listener import GoogleSpeechListener
from jarvis.speech.tts import build_speaker
from jarvis.ui.app_window import JarvisWindow

logger = logging.getLogger(__name__)

DIALOGUE_FOLLOW_UP_SECONDS = 120.0
_SINGLE_INSTANCE_MUTEX = None


class JarvisApplication:
    """Controla o ciclo de vida da aplicação e a thread única do assistente."""

    def __init__(self, root: tk.Tk, settings: Settings, app_settings: JarvisSettings | None = None) -> None:
        self._settings = settings
        self._app_settings = app_settings or load_app_settings()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._speaker, self._listener, self._session = None, None, None
        self._gemini, self._assistant = None, None
        self._tier_text = "Gemini: plano não verificado"
        self._update_text = ""
        self._patience_seconds = self._app_settings.get_float(
            "audio_e_microfone.ciclo_de_paciencia_segundos", DIALOGUE_FOLLOW_UP_SECONDS
        )
        # --- Fonte única do microfone de abertura (v1.2.1) -----------------
        # Resolve UMA vez: salvo por nome -> padrão do Windows -> heurística.
        # O mesmo aparelho vai para o seletor da tela, para o medidor ao vivo
        # e para o listener. Antes, tela e listener escolhiam separados e a
        # heurística por palavra-chave vencia o microfone padrão do Ken.
        try:
            self._mic_devices = list_input_devices()
        except Exception as exc:
            # v1.3.4 (Frente C): sem lista, o seletor abre vazio — registra.
            logger.warning("Lista de microfones indisponível na abertura: %s", exc)
            self._mic_devices = []
        saved_index = self._app_settings.get("audio_e_microfone.microfone_indice")
        self._mic_selection = resolve_startup_device(
            self._mic_devices,
            saved_name=self._app_settings.get_str("audio_e_microfone.microfone_nome", ""),
            saved_index=saved_index if isinstance(saved_index, int) else None,
            preferred=self._app_settings.get_str("audio_e_microfone.microfone_preferido", "DGM"),
        )
        self._selected_mic_index = self._mic_selection.index
        self._selected_mic_name = (
            self._mic_selection.device.display_name if self._mic_selection.device else ""
        )
        self._mic_monitor: MicLevelMonitor | None = None
        # Estado p/ diagnóstico + Painel Admin (Supabase), v1.3.0.
        self._started_at = time.time()
        self._last_command = ""
        self._last_reply = ""
        self._last_error = ""
        self._mic_signal_state = "desconhecido"
        self._mic_detail = ""
        self._supabase = None
        self._root_ref = root
        try:
            from jarvis import diagnostics as _diag
            _diag.setup_diagnostics()
            _diag.log_device_enumeration(
                list_input_devices(dedupe=False), deduped=self._mic_devices,
                selection_source=self._mic_selection.source,
                chosen=self._mic_selection.device,
            )
        except Exception as exc:
            logger.debug("Diagnóstico de abertura indisponível: %s", exc)
        try:
            from jarvis.ui import theme as _theme
            _theme.set_accent_color(self._app_settings.get_str("interface.cor_de_destaque", "#E0162B"))
        except Exception as exc:
            logger.debug("Cor de destaque não aplicada: %s", exc)
        try:  # v1.6.0: velocidade/tom/volume/voz, leitura natural e redução de ruído
            from jarvis.speech import voice_tuning
            voice_tuning.configurar(self._app_settings)
        except Exception as exc:
            logger.debug("Ajustes de voz não aplicados: %s", exc)
        self._painel = None
        self._esfera = None
        self._settings_mtime: float | None = None  # marcado no 1º ciclo do vigia
        # v1.5.0: painel de serviços ao vivo (Gemini, Claude Code, escritório,
        # n8n, Hub, Ollama, Docker, GitHub, Supabase) — sonda em segundo plano.
        from jarvis.services.service_status import ServiceMonitor

        self._agent = None
        self._ctx = None
        self._services = ServiceMonitor(
            gemini_ok=lambda: bool(self._gemini is not None and self._gemini.gemini_available()
                                   and getattr(self._gemini, "_client", None) is not None),
            supabase_ok=lambda: (bool(getattr(self._supabase, "is_configured", False)) or None)
            if self._supabase is not None else None,
        )
        self._window = JarvisWindow(
            root, on_start=self.start, on_voice_change=self._handle_voice_change,
            on_device_selected=self._handle_device_change, on_sensitivity_change=self._handle_sensitivity_change,
            on_patience_change=self._handle_patience_change, on_language_change=self._handle_language_change,
            on_text_command=self._handle_text_command, on_interrupt=self._handle_interrupt,
            on_settings_click=self._open_settings, on_test_microphone=self._test_microphone,
            on_detect_microphone=self._detect_microphone,
            on_copy_diagnostic=self._copy_diagnostic, on_open_logs=self._open_logs,
            mic_devices=self._mic_devices, selected_mic_index=self._selected_mic_index,
            mic_sensitivity=self._app_settings.get_float("audio_e_microfone.sensibilidade", 3.0),
            actions={
                "esfera": self._abrir_esfera,
                "conversar": lambda: self._handle_text_command("jarvis"),
                "escritorio": lambda: self._handle_text_command("abrir escritorio virtual"),
                "claude": self._ask_and_delegate_to_claude,
                "memoria": self._ask_and_save_shared_memory,
                "sistema": lambda: self._handle_text_command("como está o meu pc agora? cpu, memória e disco"),
                "docker": lambda: self._handle_text_command("quais containers do docker estão rodando?"),
                "github": self._ask_and_run_github,
                "tarefa": self._ask_and_run_task,
            },
            on_confirm=self._handle_confirm,
            on_service_click=self._handle_service_click,
        )
        self._services.on_change(lambda states: root.after(0, lambda: self._window.set_services(states)))
        self._services.start()
        self._refresh_info_line()
        root.after(500, self._tick_state_line)
        if self._mic_selection.notice:
            self._window.show_mic_health("fallback", self._mic_selection.notice)
        self._start_mic_monitor()
        root.protocol("WM_DELETE_WINDOW", lambda: self._close(root))
        # Primeira vez (sem microfone salvo): oferece detectar pelo sinal real.
        if not self._app_settings.get_str("audio_e_microfone.microfone_nome", "") and not self._app_settings.get_bool("audio_e_microfone.deteccao_oferecida", False):
            root.after(2500, self._offer_mic_detection)
        self._start_painel_local()
        self._start_esfera()
        root.after(3000, self._watch_settings_file)

    # -- v1.6.0: Painel local + configurações editadas por fora -----------------
    def _mtime_settings(self) -> float:
        try:
            return self._app_settings.path.stat().st_mtime
        except Exception:
            return 0.0

    def _watch_settings_file(self) -> None:
        """Se o configuracoes.json mudar (Painel Admin, editor), aplica sem reiniciar."""
        try:
            atual = self._mtime_settings()
            if self._settings_mtime is None:  # 1º ciclo: só marca (os salvamentos da abertura são nossos)
                self._settings_mtime = atual
            elif atual and atual != self._settings_mtime:
                self._settings_mtime = atual
                novo = JarvisSettings.load(self._app_settings.path)
                self._settings_mtime = self._mtime_settings()
                perfil_antes = self._app_settings.get_str("voz_do_jarvis.perfil", "masculina")
                self._apply_app_settings(novo)
                perfil = novo.get_str("voz_do_jarvis.perfil", "masculina")
                if perfil != perfil_antes:
                    self._handle_voice_change(perfil)
                logger.info("Configurações recarregadas (arquivo alterado por fora).")
                self._window.show_status("Configurações atualizadas.")
        except Exception as exc:
            logger.debug("Recarga de configurações falhou: %s", exc)
        if not self._stop.is_set():
            self._root_ref.after(3000, self._watch_settings_file)

    def _start_painel_local(self) -> None:
        if not self._app_settings.get_bool("painel_local.ativo", True):
            return
        try:
            from jarvis.services.painel_local import PainelLocal
            self._painel = PainelLocal(
                status=self._status_painel,
                executar=lambda cmd: self._handle_remote_command(cmd, origem="painel_local"),
                endereco=self._app_settings.get_str("painel_local.endereco", "http://127.0.0.1:5691"),
            )
            self._painel.iniciar()
        except Exception as exc:
            logger.debug("Painel local não iniciado: %s", exc)

    # -- v1.7.0: Esfera (a cara nova: partículas, segure espaço para falar) ------
    def _start_esfera(self) -> None:
        try:
            from jarvis.services.esfera_ponte import EsferaPonte
            self._esfera = EsferaPonte(self)
            if not self._esfera.iniciar():
                self._esfera = None
                return
            if self._app_settings.get_bool("esfera.abrir_ao_iniciar", True):
                if self._app_settings.get_bool("esfera.esconder_janela_classica", True):
                    self._root_ref.withdraw()  # a esfera é a janela; a antiga só volta se a esfera não abrir
                    self._root_ref.after(15000, self._classica_se_esfera_nao_abriu)
                self._root_ref.after(600, self._abrir_esfera)
        except Exception as exc:
            logger.warning("Esfera não iniciada: %s", exc)
            self._esfera = None

    def _classica_se_esfera_nao_abriu(self) -> None:
        if self._esfera is None or not self._esfera.tela_conectada():
            logger.warning("Esfera não conectou em 15 s: mostrando a janela antiga.")
            self._root_ref.deiconify()

    def _abrir_esfera(self) -> None:
        if self._esfera is None:
            self._window.show_status("A esfera está desligada (configurações > esfera).")
            return
        self._esfera.abrir_janela()

    def _status_painel(self) -> dict:
        """Só o resumo: nada de chaves, e o comando vai cortado."""
        speaker = getattr(self, "_speaker", None)
        voz = ""
        try:
            voz = speaker.get_voice() if speaker is not None and hasattr(speaker, "get_voice") else ""
        except Exception:
            voz = ""
        rodando = bool(getattr(self, "_thread", None) and self._thread.is_alive())
        return {
            "versao": __version__,
            "estado": "ouvindo" if rodando else "parado",
            "microfone": str(getattr(self, "_selected_mic_name", "") or "")[:80],
            "ultimo_comando": str(getattr(self, "_last_command", "") or "")[:80],
            "voz": voz[:60],
            "agente": (self._agent.status_text() if hasattr(getattr(self, "_agent", None), "status_text")
                       else ("ligado" if getattr(self, "_agent", None) is not None else "desligado")),
            "erros": str(getattr(self, "_last_error", "") or "")[:120],
        }

    def _painel_evento(self, tipo: str, titulo: str) -> None:
        if self._painel is not None:
            self._painel.evento(tipo, titulo)

    # -- configurações / microfone / atualizações ------------------------------
    def _refresh_info_line(self) -> None:
        parts = [f"v{__version__}", self._tier_text]
        if self._update_text:
            parts.append(self._update_text)
        mode = self._app_settings.get_str("atualizacoes.modo", "automatico")
        parts.append(f"Atualizações: {mode}")
        self._window.set_info_line(" • ".join(parts))

    # -- medidor ao vivo antes/sem o assistente capturando ------------------
    def _start_mic_monitor(self) -> None:
        """Liga o medidor ao vivo no aparelho selecionado (um fluxo por vez)."""
        if self._thread and self._thread.is_alive():
            return  # o listener está capturando: o medidor vem dele
        if self._mic_monitor is None:
            self._mic_monitor = MicLevelMonitor(
                on_level=lambda *args: self._window.update_mic_level(*args),
                sensitivity=self._app_settings.get_float("audio_e_microfone.sensibilidade", 3.0),
            )
        self._mic_monitor.start(self._selected_mic_index, self._selected_mic_name)
        if self._selected_mic_name:
            self._window.set_mic_device(self._selected_mic_name, self._selected_mic_index)
            self._window.show_mic_health(
                "info",
                f"medindo o nível de '{self._selected_mic_name}' ao vivo — fale para testar.",
            )

    def _stop_mic_monitor(self) -> None:
        if self._mic_monitor is not None:
            self._mic_monitor.stop()

    def _test_microphone(self) -> object:
        if self._listener and hasattr(self._listener, "mic_speech_test"):
            # Teste de FALA (3 s, v1.3.2): prova que o Jarvis OUVE voz, não
            # só que o microfone abre. O teste instantâneo (self_test) fica
            # só para a verificação ao abrir, sem pedir fala ao usuário.
            # v1.3.3: transcribe=True — o veredito traz "Você disse: ..."
            # com a transcrição do que foi falado (o botão Testar mostra).
            try:
                try:
                    heard, _peak, verdict = self._listener.mic_speech_test(transcribe=True)
                except TypeError:
                    heard, _peak, verdict = self._listener.mic_speech_test()
                return (heard, verdict)
            except Exception as exc:
                # v1.3.4 (Frente C): o teste de fala falhou — cai para o
                # teste instantâneo, com registro em vez de silêncio.
                logger.debug("Teste de fala falhou, usando self_test: %s", exc)
        if self._listener and hasattr(self._listener, "self_test"):
            return self._listener.self_test()
        monitor = self._mic_monitor
        name = self._selected_mic_name or "Microfone Padrão"
        if monitor is not None and monitor.is_running and not monitor.error:
            if monitor.signal_seen:
                return (True, f"Microfone '{name}' captando sua voz (medidor ao vivo reagindo).")
            return (
                True,
                f"Microfone '{name}' aberto e medindo ao vivo. "
                "Fale perto dele e veja o medidor se mexer.",
            )
        return (
            False,
            f"O microfone '{name}' não abriu para o teste. Verifique a conexão, "
            "o botão de mudo e a permissão de microfone do Windows "
            "(Configurações > Privacidade e segurança > Microfone).",
        )


    # -- v1.3.0: detectar microfone, diagnóstico, painel admin -------------
    def _offer_mic_detection(self) -> None:
        self._app_settings.set("audio_e_microfone.deteccao_oferecida", True)
        self._app_settings.save()
        try:
            yes = messagebox.askyesno(
                "J.A.R.V.I.S. - Microfone",
                "Quer que eu detecte seu microfone agora pelo sinal real?\n\n"
                "Ao clicar Sim, fale alguma coisa por uns 3 segundos "
                "(ex.: 'Jarvis, estou aqui') perto do microfone que você usa. "
                "Eu testo cada aparelho, escolho o que capta sua voz e guardo a escolha.",
            )
        except Exception as exc:
            logger.debug("Pergunta de detecção não exibida: %s", exc)
            yes = False
        if yes:
            self._detect_microphone()

    def _detect_microphone(self) -> None:
        """Assistente 'Detectar meu microfone': sonda pelo sinal real da voz."""
        def _work() -> None:
            try:
                from jarvis.speech.audio_stream import detect_microphone, list_input_devices as _list
                self._stop_mic_monitor()
                self._window.show_mic_health(
                    "info", "Detectando seu microfone: fale alguma coisa agora, por uns 3 segundos...")
                self._window.show_status("🔎 Detectando microfone — fale agora...")
                devices = _list()
                self._mic_devices = devices
                result = detect_microphone(devices)
                try:
                    from jarvis import diagnostics as _diag
                    _diag.diag_log(f"Detecção de microfone: {result.message}")
                except Exception as exc:
                    logger.debug("Detecção não registrada no diagnóstico: %s", exc)
                if result.device is not None:
                    self._apply_device_selection(result.device.index, result.device.display_name)
                    self._window.show_mic_health("teste_ok", result.message + " Escolha guardada pelo nome.")
                    self._window.show_status(f"🎙️ {result.message}")
                    self._push_event("microfone", result.message)
                else:
                    self._window.show_mic_health("teste_falhou", result.message)
                    self._window.show_status("⚠️ Não detectei sinal de voz em nenhum microfone.")
                    if not (self._thread and self._thread.is_alive()):
                        self._start_mic_monitor()
            except Exception as exc:
                logger.warning("Detecção de microfone falhou: %s", exc)
                self._window.show_mic_health(
                    "teste_falhou",
                    "A detecção falhou. Aperte 'Copiar diagnóstico' e cole na conversa com o Dog.")
                if not (self._thread and self._thread.is_alive()):
                    self._start_mic_monitor()
        threading.Thread(target=_work, name="jarvis-detect-mic", daemon=True).start()

    def _copy_diagnostic(self) -> str:
        try:
            from jarvis import diagnostics as _diag
            text = _diag.diagnostic_text()
            root = self._root_ref
            root.clipboard_clear()
            root.clipboard_append(text)
            root.update()
            return "Diagnóstico copiado! Cole na conversa com o Dog para ele analisar."
        except Exception:
            return "Não consegui copiar. Aperte o botão Logs e abra diagnostico-jarvis.txt."

    def _open_logs(self) -> None:
        try:
            from jarvis import diagnostics as _diag
            _diag.open_logs_folder()
        except Exception as exc:
            logger.debug("Não foi possível abrir a pasta de logs: %s", exc)

    def _on_mic_health(self, state: str, message: str) -> None:
        self._mic_signal_state = state
        if state in ("sem_sinal", "dispositivo_falhou", "teste_falhou"):
            self._last_error = message
        self._window.show_mic_health(state, message)
        try:
            from jarvis import diagnostics as _diag
            _diag.diag_log(f"Saúde do microfone [{state}]: {message}")
        except Exception as exc:
            logger.debug("Saúde do microfone não registrada: %s", exc)
        self._push_event("microfone" if state not in ("sem_sinal", "dispositivo_falhou") else "erro", message)

    def _on_device_applied(self, device_index, name, host_api="", native_rate=0) -> None:
        detail = " • ".join(x for x in [str(host_api or ""), f"{int(native_rate)} Hz" if native_rate else ""] if x)
        self._mic_detail = detail
        if isinstance(device_index, int):
            self._selected_mic_index = device_index
        if name:
            self._selected_mic_name = str(name)
        self._window.set_mic_devices(self._mic_devices, device_index if isinstance(device_index, int) else None)
        self._window.set_mic_device(self._selected_mic_name, device_index, detail)
        self._push_event("microfone", f"Microfone ativo: {self._selected_mic_name} ({detail or 'padrão'})")

    def _push_event(self, tipo: str, texto: str) -> None:
        supa = self._supabase
        if supa is not None and getattr(supa, "is_configured", False):
            threading.Thread(target=lambda: supa.push_event(tipo, texto), daemon=True).start()

    def _status_provider(self) -> dict:
        from datetime import datetime, timezone
        return {
            "online": True,
            "versao": __version__,
            "microfone_nome": self._selected_mic_name,
            "microfone_sinal": self._mic_signal_state,
            "plano_gemini": self._tier_text,
            "ultimo_comando": self._last_command,
            "ultima_resposta": self._last_reply,
            "ultimo_erro": self._last_error,
            "iniciado_em": datetime.fromtimestamp(self._started_at, tz=timezone.utc).isoformat(),
        }

    def _apply_remote_config(self, cfg: dict) -> None:
        """Ajustes vindos do Painel Admin, já validados pelo serviço."""
        try:
            if "sensibilidade" in cfg:
                value = float(cfg["sensibilidade"])
                self._handle_sensitivity_change(value)
                self._app_settings.set("audio_e_microfone.sensibilidade", value)
            if "tolerancia_silencio_segundos" in cfg:
                # v1.3.4 — aplica na hora, como a sensibilidade.
                value = float(cfg["tolerancia_silencio_segundos"])
                self._app_settings.set("audio_e_microfone.tolerancia_silencio_segundos", value)
                if self._listener and hasattr(self._listener, "set_silence_duration"):
                    self._listener.set_silence_duration(value)
            if cfg.get("microfone_nome") and cfg["microfone_nome"] != self._selected_mic_name:
                from jarvis.speech.audio_stream import find_device_by_name
                found = find_device_by_name(self._mic_devices, cfg["microfone_nome"])
                if found is not None:
                    self._apply_device_selection(found.index, found.display_name)
            if "modo_amigo" in cfg:
                self._app_settings.set("conversa.modo_amigo", bool(cfg["modo_amigo"]))
            if cfg.get("palavra_ativacao"):
                word = str(cfg["palavra_ativacao"]).strip().lower()
                self._app_settings.set("geral.palavra_de_ativacao", word)
                if self._listener and hasattr(self._listener, "set_wake_word"):
                    self._listener.set_wake_word(word)
                if self._assistant is not None:
                    from jarvis.text_utils import normalize as _norm
                    self._assistant._wake_word = _norm(word)
            # --- v1.3.2 (Painel Admin v2): demais abas de configurações ----
            # "Aplica na hora" = muda o comportamento sem reiniciar.
            # "Só guarda" = fica salvo em configuracoes.json e vale na
            # próxima abertura (ou na próxima verificação, no caso do modo
            # de atualização). O painel mostra isso campo a campo.
            if cfg.get("nome_usuario"):
                self._app_settings.set("geral.nome_do_usuario", str(cfg["nome_usuario"]))
            if cfg.get("idioma"):
                self._app_settings.set("geral.idioma", str(cfg["idioma"]))
                try:
                    self._handle_language_change(str(cfg["idioma"]))
                except Exception as exc:
                    # idioma fica guardado; vale na próxima abertura
                    logger.debug("Idioma remoto não aplicado na hora: %s", exc)
            if "ganho_automatico" in cfg:
                self._app_settings.set(
                    "audio_e_microfone.ganho_automatico_microfone_baixo", bool(cfg["ganho_automatico"]))
                if self._listener and hasattr(self._listener, "set_agc_enabled"):
                    self._listener.set_agc_enabled(bool(cfg["ganho_automatico"]))
            if "avisar_sem_sinal" in cfg:
                self._app_settings.set(
                    "audio_e_microfone.avisar_se_microfone_sem_sinal", bool(cfg["avisar_sem_sinal"]))
            if cfg.get("voz_perfil"):
                self._app_settings.set("voz_do_jarvis.perfil", str(cfg["voz_perfil"]))
                try:
                    self._handle_voice_change(str(cfg["voz_perfil"]))
                except Exception as exc:
                    logger.debug("Voz remota não aplicada na hora: %s", exc)
            # Velocidade/volume da voz: guardados, mas a voz neural atual
            # (Edge-TTS) usa velocidade fixa — só valem quando o Jarvis
            # passar a usar estes ajustes. O painel avisa isso.
            if "voz_velocidade" in cfg:
                self._app_settings.set("voz_do_jarvis.velocidade", int(cfg["voz_velocidade"]))
            if "voz_volume" in cfg:
                self._app_settings.set("voz_do_jarvis.volume", float(cfg["voz_volume"]))
            if "responder_em_voz_alta" in cfg:
                self._app_settings.set(
                    "voz_do_jarvis.responder_em_voz_alta", bool(cfg["responder_em_voz_alta"]))
            if cfg.get("plano_gemini"):
                # Força o plano na próxima detecção (que roda na abertura).
                self._app_settings.set("inteligencia_artificial.gemini.plano", str(cfg["plano_gemini"]))
            if "usar_reserva" in cfg:
                self._app_settings.set(
                    "inteligencia_artificial.outras_ias_gratuitas.usar_como_reserva",
                    bool(cfg["usar_reserva"]))
            if cfg.get("modo_atualizacoes"):
                # O verificador é remontado a cada verificação, então vale
                # já na próxima verificação de atualização.
                self._app_settings.set("atualizacoes.modo", str(cfg["modo_atualizacoes"]))
            if "verificar_ao_abrir" in cfg:
                self._app_settings.set("atualizacoes.verificar_ao_abrir", bool(cfg["verificar_ao_abrir"]))
            if cfg.get("tema"):
                self._app_settings.set("interface.modo", str(cfg["tema"]))
            if cfg.get("cor_destaque") and self._app_settings.get_str("interface.tema", "sobrio") != "sobrio":
                self._app_settings.set("interface.cor_de_destaque", str(cfg["cor_destaque"]))
                try:
                    from jarvis.ui import theme as _theme
                    _theme.set_accent_color(str(cfg["cor_destaque"]))
                except Exception as exc:
                    logger.debug("Cor de destaque remota não aplicada: %s", exc)
            if "sync_supabase" in cfg:
                # Vale na próxima abertura. ATENÇÃO: desligar aqui corta o
                # contato painel <-> Jarvis até ligar de novo no PC.
                self._app_settings.set("monitoramento.supabase_ativado", bool(cfg["sync_supabase"]))
            if "sync_conversas" in cfg:
                self._app_settings.set(
                    "monitoramento.sincronizar_texto_da_conversa", bool(cfg["sync_conversas"]))
            if "modo_desenvolvedor" in cfg:
                self._app_settings.set("desenvolvedor.modo_desenvolvedor", bool(cfg["modo_desenvolvedor"]))
            self._app_settings.save()
            self._push_event("config", f"Configuração remota aplicada: {cfg}")
        except Exception as exc:
            logger.warning("Config remota não aplicada: %s", exc)

    _DESTRUCTIVE_REMOTE = ("apagar", "deletar", "excluir", "formatar", "desligar o pc",
                           "desligar o computador", "reiniciar o pc", "reiniciar o computador",
                           "limpar o disco", "apaga tudo")

    def _handle_remote_command(self, comando: str, origem: str = "nuvem") -> str:
        """Comando da fila do Painel Admin. Destrutivo NUNCA roda remoto.

        origem "painel_local" = Painel do escritório (só neste PC/Wi-Fi, com senha):
        aceita frases livres. Da nuvem (chave pública), só os comandos básicos.
        """
        cmd = str(comando or "").strip()
        low = cmd.lower()
        if any(term in low for term in self._DESTRUCTIVE_REMOTE):
            return ("Recusado: comandos destrutivos só com confirmação local, "
                    "falando com o Jarvis no próprio PC.")
        if low in ("verificar_atualizacao", "verificar atualização", "atualizar"):
            return self._run_update_check()
        if low in ("testar_microfone", "testar microfone"):
            result = self._test_microphone()
            return str(result[1]) if isinstance(result, tuple) else str(result)
        if low in ("detectar_microfone", "detectar microfone"):
            self._detect_microphone()
            return "Detecção iniciada: fale perto do microfone por uns 3 segundos."
        if low in ("copiar_diagnostico", "diagnostico", "diagnóstico"):
            from jarvis.diagnostics import diagnostic_text
            texto = diagnostic_text(max_lines=120)[:4000]
            return texto or "Diagnóstico vazio (nenhum evento registrado ainda)."
        if origem != "painel_local" and not self._app_settings.get_bool("monitoramento.comandos_remotos_livres", False):
            logger.warning("Comando livre vindo da nuvem recusado (segurança): %s", cmd[:80])
            return ("Recusado por segurança: da nuvem só valem verificar atualização, testar/detectar "
                    "microfone e diagnóstico. Use o Painel Admin local para comandos completos.")
        if self._assistant is None:
            return "Jarvis ainda iniciando; tente de novo em alguns segundos."
        self._last_command = cmd
        wake = self._app_settings.get_str("geral.palavra_de_ativacao", "jarvis") or "jarvis"
        phrase = cmd if low.startswith(wake) else f"{wake} {cmd}"
        threading.Thread(target=self._assistant.handle_phrase, args=(phrase,), daemon=True).start()
        self._painel_evento("jarvis_comando", "Comando pelo Painel")
        return f"Comando enviado ao Jarvis: {cmd}"

    def _open_settings(self) -> None:
        from jarvis.ui.settings_dialog import JarvisSettingsDialog
        devices: list = []
        try:
            devices = list_input_devices()
            self._mic_devices = devices
        except Exception as exc:
            logger.debug("Lista de microfones indisponível nas Configurações: %s", exc)
            devices = []
        JarvisSettingsDialog(
            self._window._root, self._app_settings,
            on_save=self._apply_app_settings, on_test_microphone=self._test_microphone,
            on_update_now=self._update_now, devices=devices,
            detected_tier_text=self._tier_text,
        )

    def _apply_app_settings(self, app_settings: JarvisSettings) -> None:
        """Aplica na hora o que dá para aplicar sem reiniciar."""
        self._app_settings = app_settings
        sessao_claude = getattr(getattr(self, "_agent", None), "sessao", None)
        if sessao_claude is not None:
            modelo = app_settings.get_str("agente.claude_modelo", "sonnet")
            esforco = app_settings.get_str("agente.claude_esforco", "low")
            if (modelo, esforco) != (sessao_claude.modelo, sessao_claude.esforco):
                sessao_claude.modelo, sessao_claude.esforco = modelo, esforco
                threading.Thread(target=sessao_claude.parar, daemon=True).start()
        try:
            from jarvis.ui import theme as _theme
            _theme.set_accent_color(app_settings.get_str("interface.cor_de_destaque", "#E0162B"))
        except Exception as exc:
            logger.debug("Cor de destaque não aplicada: %s", exc)
        try:
            from jarvis.speech import voice_tuning
            voice_tuning.configurar(app_settings)
        except Exception as exc:
            logger.debug("Ajustes de voz não aplicados: %s", exc)
        if self._listener:
            if hasattr(self._listener, "set_sensitivity"):
                self._listener.set_sensitivity(app_settings.get_float("audio_e_microfone.sensibilidade", 3.0))
            if hasattr(self._listener, "set_silence_duration"):
                self._listener.set_silence_duration(
                    app_settings.get_float("audio_e_microfone.tolerancia_silencio_segundos", 1.2))
            if hasattr(self._listener, "set_agc_enabled"):
                self._listener.set_agc_enabled(app_settings.get_bool("audio_e_microfone.ganho_automatico_microfone_baixo", True))
            if hasattr(self._listener, "set_local_whisper"):
                self._listener.set_local_whisper(app_settings.get_bool("audio_e_microfone.transcricao_local_whisper", True))
        try:
            self._aplicar_conversa(app_settings)
        except Exception as exc:
            logger.debug("Ajustes da conversa não aplicados: %s", exc)
        if self._mic_monitor is not None:
            self._mic_monitor.set_sensitivity(
                app_settings.get_float("audio_e_microfone.sensibilidade", 3.0)
            )
        # Microfone escolhido nas Configurações: aplica já (e já ficou salvo
        # por nome pelo diálogo).
        saved_name = app_settings.get_str("audio_e_microfone.microfone_nome", "")
        saved_index = app_settings.get("audio_e_microfone.microfone_indice")
        if saved_name and saved_name != self._selected_mic_name:
            from jarvis.speech.audio_stream import find_device_by_name
            found = find_device_by_name(self._mic_devices, saved_name)
            if found is not None:
                self._apply_device_selection(found.index, found.display_name, save=False)
        elif isinstance(saved_index, int) and saved_index != self._selected_mic_index:
            dev = next((d for d in self._mic_devices if d.index == saved_index), None)
            if dev is not None:
                self._apply_device_selection(dev.index, dev.display_name, save=False)
        self._refresh_info_line()

    def _build_update_checker(self):
        from jarvis.services.updater import UpdateChecker
        preserve = tuple(self._app_settings.get_list(
            "atualizacoes.manter_na_atualizacao", [".env", "jarvis_memory.db", "configuracoes.json"],
        )) + (".venv", "logs")
        return UpdateChecker(
            current_version=__version__,
            manifest_url=self._app_settings.get_str("atualizacoes.endereco_do_manifesto", ""),
            mode=self._app_settings.get_str("atualizacoes.modo", "automatico"),
            preserve=tuple(dict.fromkeys(preserve)),
        )

    def _run_update_check(self) -> str:
        """Verifica (e, no modo automático, prepara) uma atualização."""
        from jarvis.services.updater import decide_action
        checker = self._build_update_checker()
        info = checker.check()
        if info is None:
            message = f"Você já está na versão mais recente (v{__version__})."
            self._update_text = "Atualizado"
            self._refresh_info_line()
            return message
        action = decide_action(checker.mode, info)
        if action == "baixar_e_agendar":
            try:
                checker.download_and_stage(info)
                message = (
                    f"Atualização v{info.version} baixada e preparada. "
                    "Ela será aplicada ao fechar e reabrir o Jarvis."
                )
                self._update_text = f"v{info.version} preparada"
            except Exception as exc:
                logger.warning("Falha ao preparar a atualização: %s", exc)
                message = f"A versão v{info.version} existe, mas o download falhou. Tente pelo botão Atualizar."
                self._update_text = f"v{info.version} disponível"
        else:
            message = f"Nova versão disponível: v{info.version}. Aperte 'Atualizar agora' nas Configurações."
            self._update_text = f"v{info.version} disponível"
        self._window.show_status(message)
        self._refresh_info_line()
        return message

    def _update_now(self) -> str:
        threading.Thread(target=self._run_update_check, name="jarvis-update-check", daemon=True).start()
        return "Verificando atualizações... o resultado aparece na barra de status e no topo da janela."

    def _on_listener_status(self, message: str) -> None:
        if message.startswith("Você disse:"):
            self._last_command = message.removeprefix("Você disse:").strip().strip("'")
            self._push_event("comando", self._last_command)
            self._painel_evento("jarvis_comando", "Comando de voz")
        self._window.show_status(message)

    def _on_listener_unheard(self, reason: str, message: str) -> None:
        """v1.3.4 — o Jarvis ouviu som mas não entendeu (ou o STT falhou):
        FALA o pedido de repetição em vez de ficar em silêncio. Roda em
        thread (o speaker bloqueia até terminar de falar) e nunca derruba
        a escuta. A tela já mostra a frase via on_status do listener."""
        self._last_reply = message
        # v1.5.0: em espera ninguém falou com o Jarvis — barulho do ambiente
        # não vira "repete?" em voz alta a cada 10 s. Só na conversa ativa.
        # v1.7.0: e mesmo na conversa, só pede para repetir quando o Jarvis
        # fez uma pergunta e está esperando a resposta — uma vez só. Barulho
        # depois de uma resposta comum é ignorado em silêncio.
        if not self._pode_pedir_repeticao():
            return
        self._ultimo_pedido_repeticao = time.monotonic()
        if self._speaker and hasattr(self._speaker, "say"):
            threading.Thread(target=self._speaker.say, args=(message,),
                             name="jarvis-retry-prompt", daemon=True).start()
        self._push_event("nao_entendi", f"{reason}: {message}")

    def _ligar_cerebro_claude(self, cfg: JarvisSettings, reserva):  # type: ignore[no-untyped-def]
        if cfg.get_str("agente.cerebro", "claude_code") != "claude_code":
            return reserva
        try:
            from jarvis.services import persona
            from jarvis.services.cerebro_claude import AgenteClaude, SessaoClaude
            sessao = SessaoClaude(modelo=cfg.get_str("agente.claude_modelo", "sonnet"),
                                  esforco=cfg.get_str("agente.claude_esforco", "low"),
                                  ao_ferramenta=self._ferramenta_do_cerebro)
            if not sessao.disponivel():
                logger.info("Claude Code não encontrado: o agente Gemini responde.")
                return reserva
            agente = AgenteClaude(sessao, reserva, ao_avisar=self._falar_frase, ao_antecipar=self._antecipar_fala,
                                  ao_atividade=self._on_agent_activity, tratamento=persona.tratamento)
            threading.Thread(target=sessao.aquecer, name="jarvis-cerebro-aquecer", daemon=True).start()
            logger.info("Cérebro Claude Code ligado (%s, esforço %s); Gemini de reserva.", sessao.modelo, sessao.esforco)
            return agente
        except Exception as exc:
            logger.warning("Cérebro Claude não ligou: %s", exc)
            return reserva

    def _ferramenta_do_cerebro(self, _nome: str, rotulo: str) -> None:
        """O que o Claude está usando agora: aparece na esfera e no histórico de atividades."""
        from jarvis.services import esfera_bus
        esfera_bus.publicar("ferramenta", rotulo=rotulo)
        self._on_agent_activity("trabalhando", rotulo)

    def _falar_frase(self, frase: str) -> None:
        speaker = self._speaker
        if not frase or speaker is None:
            return
        if hasattr(speaker, "dizer_sem_esperar"):
            speaker.dizer_sem_esperar(frase)   # v1.7.0: pega a vez na fala já, antes da resposta
        elif hasattr(speaker, "say"):
            threading.Thread(target=speaker.say, args=(frase,), name="jarvis-aviso", daemon=True).start()

    def _antecipar_fala(self, frase: str) -> None:
        """v1.7.0: a 1ª frase do Claude sai na voz enquanto ele ainda escreve o resto."""
        from jarvis.security.security_guard import SecurityGuard
        speaker = self._speaker
        if frase and speaker is not None and hasattr(speaker, "antecipar"):
            speaker.antecipar(SecurityGuard.redact_secrets(frase))

    def _falar_espera(self) -> None:
        """'Só um instante.' antes de uma tarefa demorada (a resposta entra na fila depois)."""
        from jarvis.services import persona
        self._falar_frase(persona.frase_de_espera())

    def _pode_pedir_repeticao(self) -> bool:
        if getattr(getattr(self, "_assistant", None), "is_sleeping", False):
            return False
        session = self._session
        try:
            esperando = bool(session is not None and session.should_listen_without_wake_word()
                             and session.jarvis_perguntou())
        except Exception:
            esperando = False
        return esperando and time.monotonic() - getattr(self, "_ultimo_pedido_repeticao", -1e9) > 60.0

    def _aplicar_conversa(self, cfg: JarvisSettings) -> None:
        """v1.7.0: janela da conversa, modo de continuar, filtro de som ambiente e jeito de falar."""
        from jarvis.services import conselho, persona
        persona.configurar(cfg)
        speaker = getattr(self, "_speaker", None)
        if speaker is not None and hasattr(speaker, "aquecer_frases"):
            threading.Thread(target=lambda: logger.info("Falas curtas prontas no cache: %d.",
                                                        speaker.aquecer_frases(persona.frases_prontas())),
                             name="jarvis-aquecer-falas", daemon=True).start()
        conselho.configurar(pagas=cfg.get_bool("inteligencia_artificial.ias_pagas_no_conselho", False))
        if self._session is not None:
            self._session.modo_continuacao = cfg.get_str("conversa.continuar_conversa", "inteligente")
            self._session.set_patience_seconds(cfg.get_float("audio_e_microfone.ciclo_de_paciencia_segundos", 5))
        if self._listener is not None and hasattr(self._listener, "set_ambient_filter"):
            self._listener.set_ambient_filter(cfg.get_str("audio_e_microfone.filtro_de_ambiente", "normal"))

    def _handle_interrupt(self) -> None:
        if self._speaker and hasattr(self._speaker, "stop"):
            self._speaker.stop()
        if self._session and hasattr(self._session, "close_dialogue"):
            self._session.close_dialogue()
        if self._assistant and hasattr(self._assistant, "stop"):
            self._assistant.stop()

    def _handle_text_command(self, text: str) -> None:
        if not self._assistant:
            self._window.show_status("Jarvis ainda ligando... tente de novo em alguns segundos.")
            if not (self._thread and self._thread.is_alive()):
                self.start()
            return
        # v1.4.0: só não prefixa quando a frase JÁ COMEÇA com "jarvis" — um
        # "jarvis" no meio ("teste-jarvis.txt") não é chamado.
        phrase = text if text.lower().lstrip().startswith("jarvis") else f"jarvis {text}"
        threading.Thread(target=self._assistant.handle_phrase, args=(phrase,), daemon=True).start()

    def _handle_voice_change(self, profile: str) -> None:
        if self._speaker and hasattr(self._speaker, "set_voice"):
            self._speaker.set_voice(profile)

    def _apply_device_selection(self, device_index: int, device_name: str, *, save: bool = True) -> None:
        """Aplica a troca de microfone em tudo: memória, tela, medidor e listener."""
        self._selected_mic_index = device_index
        self._selected_mic_name = device_name
        if save:
            # Salva NA HORA, pelo nome (índice é só compatibilidade).
            self._app_settings.set("audio_e_microfone.microfone_nome", device_name)
            self._app_settings.set("audio_e_microfone.microfone_indice", device_index)
            self._app_settings.save()
        self._window.set_mic_devices(self._mic_devices, device_index)
        self._window.set_mic_device(device_name, device_index)
        if self._thread and self._thread.is_alive():
            # Assistente capturando (ou abrindo): quem manda no medidor é o
            # listener; o monitor nunca abre um segundo fluxo no aparelho.
            self._stop_mic_monitor()
            if not self._listener:
                return  # a seleção vale quando o listener nascer
            applied = self._listener.set_device(device_index)
            if not applied:
                active = getattr(self._listener, "active_device_index", None)
                self._window.set_mic_devices(self._mic_devices, active)
                self._window.set_mic_device(
                    getattr(self._listener, "device_name", device_name), active
                )
        else:
            # Assistente parado: o medidor ao vivo troca na hora.
            self._start_mic_monitor()

    def _handle_device_change(self, device_index: int, device_name: str = "") -> None:
        if not device_name:
            dev = next((d for d in self._mic_devices if d.index == device_index), None)
            device_name = dev.display_name if dev is not None else f"Microfone {device_index}"
        self._apply_device_selection(device_index, device_name)

    def _handle_sensitivity_change(self, value: float) -> None:
        if self._listener and hasattr(self._listener, "set_sensitivity"):
            self._listener.set_sensitivity(value)
        if self._mic_monitor is not None:
            self._mic_monitor.set_sensitivity(value)
        self._app_settings.set("audio_e_microfone.sensibilidade", float(value))

    def _handle_patience_change(self, seconds: float) -> None:
        self._patience_seconds = float(seconds)
        self._app_settings.set("audio_e_microfone.ciclo_de_paciencia_segundos", int(seconds))
        if self._session:
            self._session.set_patience_seconds(seconds)

    def _handle_language_change(self, lang_code: str) -> None:
        if self._listener and hasattr(self._listener, "set_language"):
            self._listener.set_language(lang_code)
        if lang_code != "auto":
            self._apply_detected_language(lang_code)

    def _detect_and_apply_tier(self, gemini: GeminiAnswerService) -> None:
        """Detecta o plano do Gemini (sondagem com cache de 24h) e libera os recursos.

        A API não expõe o plano: a detecção sonda o modelo Pro. Qualquer
        falha aqui NUNCA impede o Jarvis de abrir — ele segue no gratuito.
        """
        import time as _time

        from jarvis.services.ai_providers import GeminiTierDetector, TierPolicy

        app_cfg = self._app_settings
        try:
            policy = TierPolicy(
                free_model=app_cfg.get_str("inteligencia_artificial.gemini.modelo_plano_gratuito", "gemini-3.5-flash-lite"),
                pro_model=app_cfg.get_str("inteligencia_artificial.gemini.modelo_plano_pro", "gemini-3.5-pro"),
                unlock_pro=app_cfg.get_bool("inteligencia_artificial.gemini.liberar_recursos_pro_automaticamente", True),
                collective_free=app_cfg.get_bool("inteligencia_artificial.outras_ias_gratuitas.mente_coletiva.ativa_no_plano_gratuito", False),
                collective_pro=app_cfg.get_bool("inteligencia_artificial.outras_ias_gratuitas.mente_coletiva.ativa_no_plano_pro", True),
            )
            cached_tier = app_cfg.get_str("inteligencia_artificial.gemini.plano_detectado", "")
            cached_at = app_cfg.get_float("inteligencia_artificial.gemini.plano_detectado_em", 0.0)
            cache_valid = bool(cached_tier) and (_time.time() - cached_at) < 24 * 3600
            detector = GeminiTierDetector(client=gemini._client)
            detection = detector.detect(
                free_model=policy.free_model, pro_model=policy.pro_model,
                forced=app_cfg.get_str("inteligencia_artificial.gemini.plano", "auto"),
                cached_tier=cached_tier or None, cache_valid=cache_valid,
            )
            gemini.apply_tier(
                policy.effective_tier(detection.tier),
                model=policy.model_for(detection.tier),
                collective_enabled=policy.collective_mind_enabled(detection.tier),
            )
            if detection.source == "sondagem":
                app_cfg.set("inteligencia_artificial.gemini.plano_detectado", detection.tier)
                app_cfg.set("inteligencia_artificial.gemini.plano_detectado_em", _time.time())
                app_cfg.save()
            label = "Pro" if policy.effective_tier(detection.tier) == "pro" else "gratuito"
            self._tier_text = f"Gemini: plano {label} detectado"
            logger.info("Plano do Gemini: %s (%s). %s", detection.tier, detection.source, detection.detail)
        except Exception as exc:
            logger.warning("Não foi possível detectar o plano do Gemini: %s", exc)
            self._tier_text = "Gemini: plano não verificado"
        self._refresh_info_line()

    def _apply_detected_language(self, lang_code: str) -> None:
        if self._gemini and hasattr(self._gemini, "set_language"):
            self._gemini.set_language(lang_code)
        agent = getattr(self, "_agent", None)
        if agent is not None:
            if hasattr(agent, "set_language"):
                agent.set_language(lang_code)
            reserva = getattr(agent, "reserva", None)
            if reserva is not None and hasattr(reserva, "set_language"):
                reserva.set_language(lang_code)
        if self._speaker and hasattr(self._speaker, "set_language_voice"):
            self._speaker.set_language_voice(lang_code)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._stop_mic_monitor()  # um fluxo PyAudio por vez no aparelho
        self._thread = threading.Thread(target=self._run_assistant, name="jarvis-assistant", daemon=True)
        self._thread.start()

    def _run_assistant(self) -> None:
        settings = self._settings
        try:
            disable_autostart()
            # v1.6.0 (segurança): o envio automático ao GitHub público fica DESLIGADO por padrão
            # (mandava logs, configurações e o banco de memória junto). Ligue só se quiser.
            if self._app_settings.get_bool("atualizacoes.enviar_projeto_ao_github_ao_abrir", False):
                sync_project_async()

            db = DatabaseConnection()
            run_migrations(db.get_connection())
            supabase = SupabaseSyncService(
                settings.supabase_url, settings.supabase_key,
                enabled=self._app_settings.get_bool("monitoramento.supabase_ativado", True),
                sync_conversation_text=self._app_settings.get_bool("monitoramento.sincronizar_texto_da_conversa", True),
            )
            self._supabase = supabase
            if supabase.is_configured:
                supabase.start_background(
                    self._status_provider,
                    command_handler=self._handle_remote_command,
                    config_handler=self._apply_remote_config,
                    interval_seconds=self._app_settings.get_float("monitoramento.intervalo_de_envio_segundos", 15.0),
                )
                logger.info("Monitoramento Supabase/Painel Admin ativo.")
            elif settings.supabase_url and settings.supabase_key:
                logger.info("Supabase configurado no .env, mas monitoramento desligado em configuracoes.json.")
            memory_repo = MemoryRepository(db, cloud_sync=supabase)
            artifact_repo = ArtifactRepository(db)
            intent_cache = IntentCache(memory_repo)
            corrector = SpeechCorrector()
            sounds = StarkSoundPlayer()
            session = ConversationSession(patience_seconds=self._patience_seconds, silence_tolerance=2.2)
            self._session = session
            terminal = TerminalBridge()
            feedback = WakeFeedback(signal=self._window, sounds=sounds)

            from jarvis.services.user_profile import KEN_PROFILE
            KEN_PROFILE.sync_to_database(memory_repo)

            self._speaker = build_speaker(
                on_start=lambda: self._window.set_speaking(True),
                on_end=lambda: self._window.set_speaking(False),
            )
            app_cfg = self._app_settings
            gemini = GeminiAnswerService(
                settings.gemini_api_key, settings.gemini_model,
                fallback_enabled=app_cfg.get_bool("inteligencia_artificial.outras_ias_gratuitas.usar_como_reserva", True),
                fallback_order=app_cfg.get_list("inteligencia_artificial.outras_ias_gratuitas.ordem_de_reserva") or None,
            )
            # v1.4.0: o banco de memória nunca era ligado à IA — o Jarvis não
            # lembrava do Ken nem da memória compartilhada nas respostas.
            gemini.set_memory(memory_repo)
            self._gemini = gemini
            self._detect_and_apply_tier(gemini)
            cognitive = CognitiveEngine(gemini, artifact_repo)
            mind = JarvisCollectiveMind(repo=memory_repo, gemini_service=gemini)
            JarvisLiveAPIServer(mind=mind, port=8765).start_in_background()

            # Mesmo aparelho resolvido na abertura (fonte única): a tela, o
            # medidor e o listener enxergam o MESMO microfone.
            self._listener = GoogleSpeechListener(
                language=settings.language, is_speaking=lambda: self._window.is_speaking or _ptt_ativo(),
                on_volume=self._window.update_mic_level, on_status=self._on_listener_status,
                on_language_detected=self._apply_detected_language, on_interrupt=self._handle_interrupt,
                terminal=terminal, gemini=gemini,
                device_index=self._selected_mic_index,
                user_selected=self._mic_selection.source == "salvo",
                on_mic_health=self._on_mic_health,
                on_device_applied=self._on_device_applied,
                agc_enabled=app_cfg.get_bool("audio_e_microfone.ganho_automatico_microfone_baixo", True),
                warn_on_silence=app_cfg.get_bool("audio_e_microfone.avisar_se_microfone_sem_sinal", True),
                wake_word=app_cfg.get_str("geral.palavra_de_ativacao", "jarvis"),
                on_unheard=self._on_listener_unheard,
                prefer_local_whisper=app_cfg.get_bool("audio_e_microfone.transcricao_local_whisper", True),
            )
            transcriber = getattr(self._listener, "_transcriber", None)
            in_dialogue = (
                lambda: bool(self._session is not None and self._session.should_listen_without_wake_word()))
            if transcriber is not None:
                transcriber.gemini_allowed = in_dialogue
            self._listener.prompt_allowed = self._pode_pedir_repeticao
            # A janela curta não fecha enquanto o Jarvis fala, o Ken fala ou a
            # frase ainda está sendo transcrita.
            self._session.ocupado = lambda: bool(self._window.is_speaking or _ptt_ativo())
            self._session.ouvindo_fala = lambda: bool(getattr(self._listener, "capturando_fala", False))
            self._aplicar_conversa(app_cfg)
            self._listener.set_sensitivity(app_cfg.get_float("audio_e_microfone.sensibilidade", 3.0))
            self._listener.set_silence_duration(
                app_cfg.get_float("audio_e_microfone.tolerancia_silencio_segundos", 1.2))
            self._window.set_mic_devices(self._mic_devices, self._listener.active_device_index)
            self._window.set_mic_device(self._listener.device_name, self._listener.active_device_index)
            if app_cfg.get_bool("audio_e_microfone.testar_microfone_ao_abrir", True):
                self._listener.self_test()
            if app_cfg.get_bool("atualizacoes.verificar_ao_abrir", True):
                threading.Thread(target=self._run_update_check, name="jarvis-update-startup", daemon=True).start()
            ctx = CommandContext(
                speaker=self._speaker, listener=self._listener, view=self._window, answers=gemini,
                messages=TextFileMessageStore(settings.transcription_file), launcher=WindowsLauncher(),
                processes=WindowsProcessManager(), memory=memory_repo, artifacts=artifact_repo,
                cognitive=cognitive, session=session,
            )
            agent = self._build_agent(gemini, ctx)
            self._agent = agent
            if agent is not None:
                import dataclasses

                ctx = dataclasses.replace(ctx, agent=agent)
            from jarvis.pc_control.action_announcer import set_action_announcer
            set_action_announcer(getattr(self._speaker, "dizer_sem_esperar", None))
            self._ctx = ctx
            self._assistant = Assistant(
                ctx=ctx, wake_listener=self._listener, registry=build_registry(cache=intent_cache),
                user_name=settings.user_name, wake_word=settings.wake_word, stop_event=self._stop,
                corrector=corrector, sounds=sounds, session=session, terminal=terminal, feedback=feedback,
                services=self._services,
            )
            self._assistant.run()
        except Exception as exc:
            logger.exception("Falha ao inicializar o assistente: %s", exc)
            self._last_error = str(exc)
            try:
                from jarvis import diagnostics as _diag
                _diag.diag_log(f"ERRO ao iniciar o assistente: {exc!r}")
            except Exception as diag_exc:
                logger.debug("Erro de início não registrado no diagnóstico: %s", diag_exc)
            self._push_event("erro", f"Falha ao iniciar: {exc}")
            self._window.mark_stopped(
                error_message="Algo deu errado ao iniciar. Verifique o microfone e a conexão e tente de novo."
            )
        else:
            self._window.mark_stopped()
        finally:
            self._listener = None
            self._thread = None
            self._start_mic_monitor()

    def _close(self, root: tk.Tk) -> None:
        """Fecha de verdade: para fala, escuta, medidor e threads, sem travar a tela.

        v1.4.0: antes o status "offline" ia para o Supabase NA thread da tela
        (sem internet, a janela congelava ao fechar) e o listener só recebia
        um sinal, sem fechar o microfone nem esperar a thread.
        """
        self._stop.set()
        assistant = self._assistant
        if assistant is not None and hasattr(assistant, "_publish_conversation_summary"):
            try:
                assistant._publish_conversation_summary()
            except Exception as exc:
                logger.debug("Resumo não salvo ao fechar: %s", exc)
        speaker_ref = self._speaker
        if speaker_ref is not None and assistant is not None and hasattr(speaker_ref, "say"):
            try:
                from datetime import datetime as _dt
                from jarvis.services import communication_flow as _cf

                despedida = _cf.build_shutdown_farewell(_dt.now().hour)
                t_bye = threading.Thread(target=speaker_ref.say, args=(despedida,), name="jarvis-despedida", daemon=True)
                t_bye.start()
                t_bye.join(timeout=2.5)
            except Exception as exc:
                logger.debug("Despedida ao fechar falhou: %s", exc)
        sessao_claude = getattr(self._agent, "sessao", None)
        if sessao_claude is not None and hasattr(sessao_claude, "parar"):
            threading.Thread(target=sessao_claude.parar, name="jarvis-cerebro-parar", daemon=True).start()
        if self._painel is not None:
            self._painel.parar()
        if self._esfera is not None:
            try:
                self._esfera.parar()
            except Exception as exc:
                logger.debug("Esfera não fechou limpa: %s", exc)
        supa = self._supabase
        if supa is not None and getattr(supa, "is_configured", False):
            def _offline() -> None:
                try:
                    status = self._status_provider(); status["online"] = False
                    supa.push_status(status)
                    supa.stop_background()
                except Exception as exc:
                    logger.debug("Status offline não enviado ao fechar: %s", exc)
            sender = threading.Thread(target=_offline, name="jarvis-close-supabase", daemon=True)
            sender.start()
            sender.join(timeout=2.0)
        if self._speaker is not None and hasattr(self._speaker, "stop"):
            try:
                self._speaker.stop()
            except Exception as exc:
                logger.debug("Fala não parada ao fechar: %s", exc)
        self._stop_mic_monitor()
        try:
            self._services.stop()
        except Exception:
            pass
        listener = self._listener
        if listener is not None and hasattr(listener, "close"):
            try:
                listener.close()
            except Exception as exc:
                logger.debug("Microfone não fechado ao fechar: %s", exc)
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        try:
            from jarvis import diagnostics as _diag
            _diag.diag_log("Jarvis fechado pelo usuário.")
        except Exception:
            pass
        root.destroy()

    # -- v1.4.0: linha de estado ao vivo + botões de ação ---------------------
    _STATE_LABELS = {
        "IDLE": "Em espera",
        "LISTENING": "Ouvindo",
        "PATIENCE_WAIT": "Conversa ativa",
        "PROCESSING": "Pensando",
        "SPEAKING": "Falando",
        "ALERT": "Atenção",
        "ERROR": "Erro",
    }

    def state_line_text(self) -> str:
        """Estado real: escuta/conversa (com contagem)/pensando/falando, microfone, IA e erro."""
        try:
            from jarvis.services.telemetry_state_machine import GLOBAL_STATE_MACHINE
            state = GLOBAL_STATE_MACHINE.current_state.value
        except Exception:
            state = "IDLE"
        running = bool(self._thread and self._thread.is_alive())
        if not running:
            label = "Parado"
        elif self._window.is_speaking:
            label = "Falando"
        elif getattr(self._assistant, "is_sleeping", False):
            label = "Pausado · diga “Jarvis Open”"
        else:
            label = self._STATE_LABELS.get(state, state)
        session = self._session
        if running and session is not None and label not in ("Falando", "Pensando") and not getattr(self._assistant, "is_sleeping", False):
            try:
                if session.should_listen_without_wake_word():
                    label = f"Conversa ativa · {int(session.remaining_patience())}s"
                else:
                    label = "Ouvindo · diga “Jarvis”"
            except Exception:
                pass
        mic = self._selected_mic_name or "microfone padrão"
        listener = self._listener
        if listener is not None:
            mic = getattr(listener, "device_name", mic) or mic
        provider = getattr(self._gemini, "last_provider", "") if self._gemini is not None else ""
        parts = [label, f"{mic[:34]}", f"IA: {provider or 'aguardando'}"]
        if self._last_error and self._mic_signal_state in ("sem_sinal", "dispositivo_falhou", "teste_falhou", "captura_erro"):
            parts.append(f"⚠ {self._last_error[:60]}")
        return "  |  ".join(parts)

    def _tick_state_line(self) -> None:
        try:
            self._window.set_state_line(self.state_line_text())
        except Exception as exc:
            logger.debug("Linha de estado não atualizada: %s", exc)
        try:
            self._root_ref.after(500, self._tick_state_line)
        except Exception:
            pass  # janela já fechada

    def _ask_text(self, title: str, prompt: str) -> str:
        from tkinter import simpledialog
        try:
            value = simpledialog.askstring(title, prompt, parent=self._root_ref)
        except Exception as exc:
            logger.debug("Pergunta não exibida: %s", exc)
            return ""
        return " ".join(str(value or "").split())

    def _ask_and_delegate_to_claude(self) -> None:
        task = self._ask_text("Delegar ao Claude Code", "O que o Claude Code deve fazer?")
        if task:
            self._handle_text_command(f"manda pro claude code {task}")

    # -- v1.5.0: agente (ações no PC), confirmação, escritório e serviços ------
    def _build_agent(self, gemini: GeminiAnswerService, ctx: CommandContext):
        cfg = self._app_settings
        if not cfg.get_bool("agente.ativado", True):
            logger.info("Agente de ações desligado nas configurações.")
            return None
        try:
            import os as _os

            from jarvis.services import claude_code_service as ccs
            from jarvis.services.model_router import DEFAULT_DEEP_MODELS, ModelRouter
            from jarvis.services.pc_agent import OpenAICompatBackend, PCAgent
            from jarvis.services.pc_tools import PCToolbox
            from jarvis.services.shared_memory import register_shared_memory

            ccs.AUTO_OPEN_OFFICE = cfg.get_bool("agente.abrir_escritorio_ao_delegar", True)
            router = ModelRouter(
                fast_model=getattr(gemini, "_model", "") or "gemini-3.5-flash-lite",
                deep_models=cfg.get_list("inteligencia_artificial.gemini.modelos_para_pedidos_dificeis") or DEFAULT_DEEP_MODELS,
                deep_enabled=cfg.get_bool("inteligencia_artificial.gemini.usar_modelo_forte_no_dificil", True),
            )
            supplier = getattr(gemini, "_supplier", None)
            toolbox = PCToolbox(
                launcher=ctx.launcher,
                knowledge=(lambda q: supplier.query_knowledge(
                    q, system_instruction="Responda em português do Brasil, direto, com fatos atuais e números quando houver."))
                if supplier is not None else None,
                delegate=lambda tarefa, projeto: self._delegate_work(ctx, tarefa, projeto),
                remember=lambda texto: register_shared_memory(texto, "jarvis"),
                services_status=self._services.summary_text,
                open_office=ccs.open_virtual_office,
            )
            # Reservas que agem no PC quando o Gemini fica sem cota/sem rede.
            backends = []
            if cfg.get_bool("agente.reserva_local_ollama", True):
                backends.append(OpenAICompatBackend(
                    "Ollama", _os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/v1/chat/completions"),
                    cfg.get_str("agente.modelo_ollama", "auto"), timeout=120))
            if _os.getenv("HUB_LOCAL_API_KEY", "").strip():
                backends.append(OpenAICompatBackend(
                    "Hub local", _os.getenv("HUB_LOCAL_URL", "http://127.0.0.1:4000/v1/chat/completions"),
                    _os.getenv("HUB_LOCAL_MODEL", "conversa"), _os.getenv("HUB_LOCAL_API_KEY", "").strip(), timeout=60))
            local_first = cfg.get_str("agente.cerebro", "claude_code") == "ollama"
            agent = PCAgent(
                getattr(gemini, "_client", None), toolbox, router,
                system_prompt=gemini._build_system_prompt,
                on_activity=self._on_agent_activity,
                on_event=self._push_event,
                backends=backends,
                on_espera=self._falar_espera,
                on_antecipar=self._antecipar_fala,
                local_first=local_first,
            )
            # Conselho de IAs: o Gemini entra pelo mesmo fornecedor das respostas.
            from jarvis.services import conselho
            supplier = getattr(gemini, "_supplier", None)
            if supplier is not None:
                conselho.configurar(gemini=lambda q, s: supplier.query_knowledge(q, system_instruction=s))
            # v1.7.0: cérebro Claude Code (como no Jarvis do 1º vídeo); o agente Gemini fica de reserva.
            agent = self._ligar_cerebro_claude(cfg, agent)
            self._agent = agent
            for backend in backends:
                threading.Thread(target=lambda b=backend: b.alive() and b.warm_up(),
                                 name="jarvis-warmup", daemon=True).start()
            logger.info("Agente de ações ligado (%s).", router.status_text())
            return agent
        except Exception as exc:
            logger.warning("Agente de ações não iniciou: %s", exc)
            return None

    def _delegate_work(self, ctx: CommandContext, tarefa: str, projeto: str) -> str:
        """Trabalho para o Claude Code: aparece no escritório virtual (Pixel Agents)."""
        from jarvis.commands.claude_commands import _SERVICE
        from jarvis.services.claude_code_service import maybe_open_office

        problem = _SERVICE.diagnose()
        if problem:
            return problem
        self._on_agent_activity("trabalhando", f"Claude Code: {tarefa[:90]}")
        maybe_open_office()
        self._push_event("claude_code", f"delegado: {tarefa[:200]}")

        def work() -> None:
            result = _SERVICE.delegar(tarefa, projeto or "teste-escritorio")
            done = result.startswith("Claude Code terminou")
            self._on_agent_activity("ok" if done else "erro", f"Claude Code {'terminou' if done else 'parou'}: {tarefa[:70]}")
            self._push_event("claude_code", f"{'concluído' if done else 'falhou'}: {tarefa[:200]}")
            ctx.reply(result)

        threading.Thread(target=work, name="jarvis-claude-code", daemon=True).start()
        return ("Tarefa entregue ao Claude Code. Ele está trabalhando agora no escritório virtual "
                "e o Jarvis avisa o Ken quando terminar.")

    def _on_agent_activity(self, kind: str, text: str) -> None:
        try:
            self._window.add_activity(kind, text)
            if kind == "executando":
                self._painel_evento("jarvis_acao", f"Jarvis agiu no PC: {str(text)[:80]}")
            if kind == "confirmar" and self._agent is not None:
                prompt = self._agent.pending_prompt()
                self._root_ref.after(0, lambda: self._window.show_confirmation(prompt))
            elif kind in ("executando", "cancelado"):
                self._root_ref.after(0, self._window.hide_confirmation)
        except Exception as exc:
            logger.debug("Atividade do agente não mostrada: %s", exc)

    def _handle_confirm(self, approved: bool) -> None:
        agent, ctx = self._agent, self._ctx
        self._window.hide_confirmation()
        if agent is None or ctx is None or not agent.has_pending():
            self._window.show_status("Nada esperando confirmação.")
            return
        self._window.append_chat("user", "✔ Confirmado" if approved else "✖ Cancelado")

        def run() -> None:
            ctx.reply(agent.resolve_pending(approved))

        threading.Thread(target=run, name="jarvis-confirm", daemon=True).start()

    def _handle_service_click(self, key: str) -> None:
        import webbrowser

        for state in self._services.snapshot():
            if state.key != key:
                continue
            if key == "pixel":
                self._handle_text_command("abrir escritorio virtual")
            elif key == "claude" and not state.ok:
                self._window.show_status(state.detail)
            elif state.url:
                webbrowser.open(state.url)
            else:
                self._window.show_status(f"{state.label}: {state.detail}")
            return

    def _ask_and_run_github(self) -> None:
        text = self._ask_text("GitHub", "O que fazer no GitHub? (ex.: listar meus repositórios, ver issues abertas do repo X)")
        if text:
            self._handle_text_command(f"no github: {text}")

    def _ask_and_run_task(self) -> None:
        text = self._ask_text("Pedir ao Jarvis", "O que você quer que o Jarvis faça ou responda?")
        if text:
            self._handle_text_command(text)

    def _ask_and_save_shared_memory(self) -> None:
        text = self._ask_text("Memória compartilhada", "O que guardar na memória compartilhada das IAs?")
        if text:
            self._handle_text_command(f"guarda na memoria compartilhada que {text}")


def _trazer_jarvis_aberto() -> None:
    """Segunda abertura do atalho: nada de 2ª janela — traz a esfera (ou a janela antiga) para a frente."""
    try:
        import json as _json
        import subprocess as _sp
        import urllib.request as _url

        from jarvis.services import esfera_ponte as _ponte
        porta = load_app_settings().get_int("esfera.porta", 8790)
        with _url.urlopen(f"http://127.0.0.1:{porta}/saude", timeout=2) as r:
            telas = int(_json.loads(r.read().decode("utf-8")).get("telas", 0))
        if telas > 0 and _ponte.focar_janela_esfera():
            return
        if telas == 0:
            edge = _ponte._achar_edge()
            if edge:
                _sp.Popen(_ponte.argumentos_edge(edge, f"http://127.0.0.1:{porta}/"))
                return
    except Exception:
        pass
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, "Jarvis · Escritório Virtual")
        if hwnd:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def main() -> None:
    """Garante instância única e inicializa a interface gráfica."""
    global _SINGLE_INSTANCE_MUTEX
    # v1.4.0: sem console (pythonw / atalho / Jarvis.exe) stdout e stderr são
    # None — qualquer .write() neles derrubava threads (era a causa do
    # "Reconectando o microfone" infinito). Aponta para o nulo do sistema.
    import os as _os
    if sys.stdout is None:
        sys.stdout = open(_os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(_os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass  # sem reconfiguração, segue com o padrão do console
    try:
        # v1.4.0: identidade própria na barra de tarefas (ícone do Jarvis, não
        # o do Python) e no Menu Iniciar.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("StarkIndustries.Jarvis.MarkVII")
    except Exception:
        pass
    try:
        _SINGLE_INSTANCE_MUTEX = ctypes.windll.kernel32.CreateMutexW(None, False, "JarvisStarkMarkVII_SingleInstance")
        if ctypes.windll.kernel32.GetLastError() == 183:
            _trazer_jarvis_aberto()  # v1.7.0: o atalho com o Jarvis já aberto mostra a esfera e a janela
            raise SystemExit(0)
    except SystemExit:
        raise
    except Exception:
        pass  # sem mutex (ex.: Linux): instância única só vale no Windows
    try:
        from jarvis import diagnostics as _diag
        _diag.setup_diagnostics()
        _diag.install_excepthook()
        _diag.diag_log(f"Jarvis v{__version__} abrindo.")
    except Exception:
        pass  # sem diagnóstico em arquivo, o app segue normalmente
    app_cfg = load_app_settings()
    log_level = getattr(logging, app_cfg.get_str("desenvolvedor.nivel_de_log", "INFO").upper(), logging.INFO)
    logging.basicConfig(level=log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = tk.Tk()
    try:
        settings = load_settings()
    except ConfigError as exc:
        root.withdraw()
        messagebox.showerror("J.A.R.V.I.S. - Configuração", str(exc))
        root.destroy()
        raise SystemExit(1) from exc
    JarvisApplication(root, settings, app_settings=app_cfg)
    root.mainloop()
