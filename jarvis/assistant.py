"""Orquestração de voz: ciclo de conversa ativa (120s), parada imediata por voz e ajuda ao chefe."""

from __future__ import annotations

from datetime import datetime
import logging
import random
import threading
from typing import TYPE_CHECKING, Callable

from jarvis.commands import CommandContext, CommandRegistry, Outcome
from jarvis.contracts import Listener
from jarvis.services.barge_in_listener import BargeInListener
from jarvis.services.conversation_session import DEFAULT_PATIENCE_SECONDS, ConversationSession
from jarvis.services.conversational_engine import ConversationalEngine
from jarvis.services.preferences import PREFERENCE_LABELS
from jarvis.services.sleep_mode import (
    OPEN_CONFIRM_REPLY,
    SLEEP_CONFIRM_REPLY,
    SleepModeController,
    is_open_command,
    is_sleep_command,
)
from jarvis.services.stark_personality import (
    ASSISTANCE_OPENERS,
    FIRST_WAKE_RESPONSE,
    SUBSEQUENT_WAKE_RESPONSES,
    TONY_STARK_GREETINGS,
    greeting_for,
)
from jarvis.services.telemetry_recorder import async_persist_user_message, record_initial_telemetry
from jarvis.services.telemetry_state_machine import AssistantState, GLOBAL_STATE_MACHINE
from jarvis.services.voice_pipeline import RobustVoicePipeline
from jarvis.services.wake_feedback import WakeFeedback
from jarvis.speech.listener import MicrophoneError
from jarvis.speech.transcriber import unpack_transcription
from jarvis.text_utils import diagnose_wake, extract_wake_and_command, format_heard_line, normalize, split_compound_commands

if TYPE_CHECKING:
    from jarvis.services.audio_effects import StarkSoundPlayer
    from jarvis.services.speech_corrector import SpeechCorrector

logger = logging.getLogger(__name__)

CLOSE_REPLY = "Combinado. Quando precisar, é só chamar."
STOP_WORDS = (
    "jarvis pare", "pare jarvis", "pare de falar jarvis", "jarvis pare de falar",
    "jarvis para", "para jarvis", "para de falar jarvis", "silencio jarvis", "jarvis silencio",
    "stop jarvis", "jarvis stop", "pare", "parar", "para", "silencio", "silêncio", "cala a boca",
    "para de falar", "chega", "cancela",
)



class _FalaEmFila:
    """Voz do turno com várias perguntas: say() só entra na fila (a fala sai na ordem, sem esperar)."""

    def __init__(self, speaker: object) -> None:
        self._speaker = speaker

    def say(self, text: str) -> None:
        getattr(self._speaker, "falar_em_fila")(text)

    def __getattr__(self, nome: str):  # type: ignore[no-untyped-def]
        return getattr(self._speaker, nome)

class Assistant:
    """Escuta 'Jarvis', atende com estilo de amigo, suporta conversa ativa (120s) e interrupção por voz."""

    def __init__(
        self,
        ctx: CommandContext,
        wake_listener: Listener,
        registry: CommandRegistry,
        user_name: str,
        wake_word: str,
        stop_event: threading.Event,
        corrector: SpeechCorrector | None = None,
        sounds: StarkSoundPlayer | None = None,
        session: ConversationSession | None = None,
        terminal: object | None = None,
        clock: Callable[[], datetime] = datetime.now,
        choose: Callable[[tuple[str, ...]], str] = random.choice,
        feedback: WakeFeedback | None = None,
        services: object | None = None,
    ) -> None:
        self._ctx, self._wake_listener = ctx, wake_listener
        self._registry, self._user_name = registry, user_name
        self._wake_word, self._stop = normalize(wake_word), stop_event
        self._corrector, self._sounds = corrector, sounds
        self._strict_wake = session is not None
        self._session = session or ConversationSession(
            timeout_seconds=DEFAULT_PATIENCE_SECONDS,
            patience_seconds=DEFAULT_PATIENCE_SECONDS,
            silence_tolerance=2.2,
        )
        self._terminal, self._clock, self._choose = terminal, clock, choose
        self._feedback = feedback or WakeFeedback(sounds=sounds)
        self._services = services
        self._last_mode: bool | None = None
        self._last_remaining_shown: int | None = None
        self._wake_count = 0
        # v1.3.4 (Frente C): último resumo publicado — evita publicar o
        # mesmo resumo duas vezes (no "tchau" e na transição de modo).
        self._last_summary_published: str | None = None
        self._sleep = SleepModeController()
        self.pipeline = RobustVoicePipeline(self)
        self.barge_in = BargeInListener(on_stop_callback=self.stop)

    @property
    def is_sleeping(self) -> bool:
        """True quando o Jarvis está em modo silencioso ('Jarvis Stop') aguardando 'Jarvis Open'."""
        return self._sleep.is_sleeping

    def introduce(self) -> None:
        if self._sounds:
            self._sounds.play_boot()
        if self._terminal and hasattr(self._terminal, "print_hud_banner"):
            self._terminal.print_hud_banner(
                getattr(self._wake_listener, "device_name", "Microfone Padrão"),
                getattr(self._wake_listener, "sample_rate", 16000),
                getattr(self._wake_listener, "_device_index", None),
            )
        threading.Thread(target=record_initial_telemetry, args=(self._ctx.memory,), daemon=True).start()
        from jarvis.services import communication_flow
        intro = communication_flow.build_startup_greeting(
            self._user_name,
            self._clock().hour,
            memory=getattr(self._ctx, "memory", None),
            services=self._services,
            choose=self._choose,
        )
        self._ctx.view.show_status(intro)
        if hasattr(self._ctx.view, "append_chat"):
            self._ctx.view.append_chat("assistant", intro)
        threading.Thread(target=self._ctx.speaker.say, args=(intro,), daemon=True).start()

    def stop(self) -> None:
        """Interrompe a fala atual imediatamente por voz ('Jarvis, pare') e encerra diálogo."""
        if hasattr(self._ctx.speaker, "stop"):
            try:
                self._ctx.speaker.stop()
            except Exception as exc:
                # v1.3.4 (Frente C): nada de `except: pass` silencioso no
                # caminho principal — a falha fica no log, o stop continua.
                logger.debug("Falha ao parar a fala: %s", exc)
        self._session.close_dialogue()
        agent = getattr(self._ctx, "agent", None)
        if agent is not None and getattr(agent, "has_pending", lambda: False)():
            agent.cancel_pending()  # "cancela"/"para" também cancela a ação pendente
        self._ctx.view.show_status("PARADO // SILENCIANDO")
        self._feedback.sync(dialogue_active=False)

    def _announce_heard(self, raw_text: str, corrected: str, is_wake: bool, in_patience: bool) -> None:
        """v1.3.3 — visibilidade ouvir x entender: TODA transcrição que chega
        aparece no log e na tela, mesmo sem wake.

        O diagnóstico usa o texto cru (o que o Ken falou de verdade) para o
        ``matched`` da linha — senão o corretor trocaria "javis" por "jarvis"
        antes e a tela nunca mostraria ``Ouvi "javis" → entendi Jarvis ✓``.
        Se só o texto corrigido tem wake, o diagnóstico dele é usado.
        """
        diag = diagnose_wake(raw_text)
        if not diag.has_wake and is_wake:
            diag = diagnose_wake(corrected)
        line = format_heard_line(raw_text, diag)
        logger.info(line)
        self._feedback.heard_transcription(line, has_wake=is_wake)
        view = self._ctx.view
        if hasattr(view, "show_heard"):
            try:
                view.show_heard(line)  # type: ignore[attr-defined]
                return
            except Exception as exc:
                # v1.3.4 (Frente C): a tela falhou, mas a linha já está no
                # log — registra e segue com o fallback, sem engolir.
                logger.debug("Falha ao mostrar 'Ouvi:' na tela: %s", exc)
        # Views sem show_heard: a frase sem wake em standby nunca chegaria
        # ao chat (o fluxo retorna antes); mostra a linha Ouvi por lá.
        if self._strict_wake and not is_wake and not in_patience:
            if hasattr(view, "append_chat"):
                try:
                    view.append_chat("user", line)  # type: ignore[attr-defined]
                except Exception as exc:
                    logger.debug("Falha ao mostrar 'Ouvi:' no chat: %s", exc)
            elif hasattr(view, "show_status"):
                try:
                    view.show_status(line)
                except Exception as exc:
                    logger.debug("Falha ao mostrar 'Ouvi:' no status: %s", exc)

    def handle_phrase(self, phrase: str | tuple[str, str]) -> Outcome:
        raw_text, _ = unpack_transcription(phrase)
        if not raw_text:
            return Outcome.CONTINUE
        # v1.5.0: o agente recebe o texto ORIGINAL (com pontuação, caminhos
        # como C:\pasta e nomes de arquivo), não só o texto normalizado.
        agent = getattr(self._ctx, "agent", None)
        if agent is not None and hasattr(agent, "set_raw_utterance"):
            agent.set_raw_utterance(raw_text)

        clean_norm = normalize(raw_text)
        corrected = self._corrector.correct(raw_text) if self._corrector else raw_text

        # Modo silencioso ('Jarvis Stop' / 'Jarvis Open'): enquanto pausado, ignora
        # tudo em silêncio (inclusive conversas com terceiros) até ouvir 'Jarvis Open'.
        if self._sleep.is_sleeping:
            if is_open_command(raw_text, self._wake_word) or is_open_command(corrected, self._wake_word):
                self._sleep.exit_sleep()
                self._feedback.wake_heard(corrected)
                self._ctx.reply(OPEN_CONFIRM_REPLY)
                self._session.start_dialogue(awaiting_answer=True)
                self._last_summary_published = None
                self._session.activate_patience_window()
                self._ctx.view.show_status(self._active_status_text())
                self._feedback.dialogue_open()
                try:
                    from jarvis.services import esfera_bus
                    esfera_bus.publicar("estado", estado="ouvindo")
                except Exception:
                    pass
            return Outcome.CONTINUE

        if is_sleep_command(raw_text, self._wake_word) or is_sleep_command(corrected, self._wake_word):
            self.stop()
            self._sleep.enter_sleep()
            self._ctx.view.show_status('PAUSADO // DIGA "JARVIS OPEN" PARA REATIVAR')
            if hasattr(self._ctx.view, "append_chat"):
                self._ctx.view.append_chat("assistant", SLEEP_CONFIRM_REPLY)
            try:
                self._ctx.speaker.say(SLEEP_CONFIRM_REPLY)
            except Exception as exc:
                logger.debug("Confirmação de pausa falhou: %s", exc)
            self._session.close_dialogue()
            try:
                from jarvis.services import esfera_bus
                esfera_bus.publicar("estado", estado="pausado")
            except Exception:
                pass
            return Outcome.CONTINUE

        if self.barge_in.is_stop_phrase(clean_norm) or any(clean_norm == s for s in STOP_WORDS):
            self.stop()
            return Outcome.CONTINUE

        is_wake, inline_cmd = extract_wake_and_command(corrected, self._wake_word)
        in_patience = self._session.should_listen_without_wake_word()
        if is_wake and in_patience and not diagnose_wake(corrected).leading:
            # v1.4.0: dentro da conversa ativa, um "jarvis" no MEIO da frase é
            # conteúdo ("criar o arquivo teste jarvis txt"), não chamado — o
            # pedido é a frase inteira.
            inline_cmd = corrected
        self._announce_heard(raw_text, corrected, is_wake, in_patience)

        # v1.3.4 (Frente C): "Jarvis, continua" reabre a conversa mesmo
        # depois de a paciência expirar — com o histórico restaurado, sem
        # precisar recomeçar do zero. Só vale com sessão inativa E conversa
        # anterior guardada; sem histórico, o fluxo normal de wake assume.
        if ConversationSession.is_resume_phrase(corrected) and not self._session.is_active():
            if self._session.has_previous_conversation() and self._session.resume():
                self._last_summary_published = None  # retomada: novo resumo ao fechar
                self._feedback.wake_heard(corrected)
                topic = self._session.last_topic()
                if topic:
                    resume_reply = (
                        f"Voltei, {self._user_name}! A gente estava falando de "
                        f"\"{topic[:80]}\" — pode continuar, estou ouvindo."
                    )
                else:
                    resume_reply = f"Voltei, {self._user_name}! Pode continuar, estou ouvindo."
                self._ctx.reply(resume_reply)
                self._ctx.view.show_status(self._active_status_text())
                self._feedback.dialogue_open()
                return Outcome.CONTINUE

        if self._strict_wake and not is_wake and not in_patience:
            return Outcome.CONTINUE

        if hasattr(self._ctx.view, "append_chat"):
            self._ctx.view.append_chat("user", corrected)
        try:
            threading.Thread(target=async_persist_user_message, args=(self._ctx, corrected), daemon=True).start()
        except Exception as exc:
            # v1.3.4 (Frente C): persistência assíncrona nunca pode matar o
            # turno — a fala segue para o comando mesmo sem o thread.
            logger.debug("Não foi possível persistir a fala em thread: %s", exc)

        if self._session.is_close_phrase(corrected):
            # O resumo vai para a memória (e para o painel, via Supabase)
            # ANTES de fechar: o stop() abaixo limpa o histórico.
            self._publish_conversation_summary()
            self.stop()
            from jarvis.services import communication_flow
            self._ctx.reply(communication_flow.build_farewell(self._clock().hour, choose=self._choose))
            # O reply() reativa a sessão (mark_interaction renova a
            # paciência a cada resposta) — fecha de novo para o "tchau"
            # valer de verdade. O retrato não é sobrescrito: só há o turno
            # da despedida aqui, sem turno do usuário.
            self._session.close_dialogue()
            return Outcome.CONTINUE

        if is_wake and ConversationSession.is_assistance_trigger(corrected):
            self._wake_count += 1
            self._feedback.wake_heard(corrected)
            from jarvis.services import persona
            self._ctx.reply(persona.curta("ajuda") if persona.estilo_jarvis()
                            else self._choose(ASSISTANCE_OPENERS).format(user=self._user_name))
            self._session.start_dialogue(awaiting_answer=True)
            self._last_summary_published = None  # nova conversa, novo resumo
            self._session.activate_patience_window()
            self._ctx.view.show_status(self._active_status_text())
            self._feedback.dialogue_open()
            return Outcome.CONTINUE

        if is_wake and not inline_cmd:
            self._wake_count += 1
            self._feedback.wake_heard(corrected)
            from jarvis.services import persona
            if persona.estilo_jarvis():
                wake_reply = persona.frase_de_ativacao()
            else:
                wake_reply = FIRST_WAKE_RESPONSE if self._wake_count == 1 else self._choose(SUBSEQUENT_WAKE_RESPONSES)
            if in_patience:
                # v1.4.0: "Jarvis" de novo NO MEIO da conversa só renova a
                # janela — antes o start_dialogue apagava o histórico e o
                # Jarvis "esquecia" o assunto que estava rolando.
                self._ctx.reply(wake_reply)
                self._session.mark_interaction(awaiting_answer=True)
            else:
                self._ctx.reply(wake_reply)
                self._session.start_dialogue(awaiting_answer=True)
                self._last_summary_published = None  # nova conversa, novo resumo
            self._session.activate_patience_window()
            self._ctx.view.show_status(self._active_status_text())
            self._feedback.dialogue_open()
            return Outcome.CONTINUE

        if is_wake:
            self._feedback.wake_heard(corrected)
        # v1.3.4: a sessão estava ativa quando a fala chegou (wake ou dentro
        # da paciência)? Então ela CONTINUA ativa depois deste turno — só
        # encerra por silêncio longo, "tchau" ou botão.
        session_was_active = bool(is_wake or in_patience)
        cmd_text = inline_cmd if (is_wake and inline_cmd) else corrected
        resolved_cmd = self._session.resolve_utterance_with_pending(cmd_text)
        # O banco absorve TUDO que o Ken fala — conversa e comando — com
        # extração de fatos/preferências, para lembrar depois. O retorno diz
        # o que foi aprendido DE NOVO nesta fala (para confirmar na hora).
        learned = self._absorb_utterance(resolved_cmd)
        # A fala entra no histórico da conversa atual (contexto dos próximos
        # turnos); a resposta do Jarvis entra lá via CommandContext.reply.
        self._session.add_turn("user", corrected)
        matched_command = self._registry.find(resolved_cmd)
        if matched_command is None:
            # v1.3.4: fala ambígua/incompleta sem comando conhecido — o Jarvis
            # PERGUNTA de volta (clarificação) em vez de "não entendi" e morrer.
            clarification = ConversationalEngine.clarification_for(
                resolved_cmd, memory=getattr(self._ctx, "memory", None), user_name=self._user_name,
            )
            if clarification is not None:
                question, pending_intent = clarification
                self._ctx.reply(question, pending_intent=pending_intent)
                self._session.activate_patience_window()
                self._ctx.view.show_status(self._active_status_text())
                self._feedback.dialogue_open()
                return Outcome.CONTINUE
        GLOBAL_STATE_MACHINE.transition_to(AssistantState.PROCESSING, "executing_command")
        outcome = Outcome.CONTINUE
        # v1.7.0: várias perguntas numa fala só ("quanto está o dólar e a hora exata") —
        # cada uma é respondida, uma de cada vez, na ordem em que ele falou.
        from jarvis.services.perguntas import dividir
        pedidos = [p for sub in split_compound_commands(resolved_cmd) for p in dividir(sub, self._registry.find)]
        ctx_turno, fila = self._ctx, None
        speaker = getattr(self._ctx, "speaker", None)
        if len(pedidos) > 1 and hasattr(speaker, "iniciar_fila"):
            # v1.7.0: as respostas entram numa fila — a próxima é gerada enquanto a anterior
            # toca, então elas saem uma atrás da outra, sem buraco de silêncio no meio.
            import dataclasses
            try:
                fila = speaker
                fila.iniciar_fila()
                ctx_turno = dataclasses.replace(self._ctx, speaker=_FalaEmFila(speaker))
            except Exception as exc:
                logger.debug("Fila de respostas indisponível: %s", exc)
                ctx_turno, fila = self._ctx, None
        try:
            for sub_cmd in pedidos:
                outcome = self._registry.dispatch(ctx_turno, sub_cmd)
                if outcome is Outcome.SHUTDOWN:
                    self._publish_conversation_summary()
                    break
        finally:
            if fila is not None:
                fila.terminar_fila()
        if self._sounds and outcome is Outcome.CONTINUE:
            self._sounds.play_ping()

        if matched_command is None and learned:
            # v1.3.4: aprendeu algo novo no papo (sem comando próprio que já
            # confirme, como o de preferências) — guarda e confirma na hora.
            from jarvis.services import persona
            # v1.7.0: no estilo Jarvis ele aprende calado — só fala o que foi perguntado.
            confirmation = None if persona.estilo_jarvis() else self._learning_confirmation(learned)
            if confirmation:
                self._ctx.reply(confirmation)

        extra = self._janela_depois_da_resposta() if session_was_active else None
        if extra is not None:
            # v1.7.0: a conversa continua só alguns segundos (padrão 5 s, mais
            # 5 s quando o Jarvis fez uma pergunta) e fecha sozinha em silêncio.
            self._session.activate_patience_window(extra_seconds=extra)
            self._ctx.view.show_status(self._active_status_text())
            self._feedback.dialogue_open()
        else:
            self._session.close_dialogue()
            GLOBAL_STATE_MACHINE.transition_to(AssistantState.LISTENING, "standby_wake_word")
            self._ctx.view.show_status("EM ESPERA // DIGA \"JARVIS\" PARA ATIVAR")
            self._feedback.sync(dialogue_active=False)
        return outcome

    def _janela_depois_da_resposta(self) -> float | None:
        """Quanto tempo a mais ouvir sem "Jarvis" depois da resposta (None = fecha já).

        inteligente: sempre a janela curta; se o Jarvis perguntou algo, +5 s.
        so_quando_pergunta: só abre quando o Jarvis fez uma pergunta.
        nunca: cada pedido começa com "Jarvis".
        """
        modo = getattr(self._session, "modo_continuacao", "inteligente")
        try:
            perguntou = bool(self._session.jarvis_perguntou())
        except Exception:
            perguntou = False
        if modo == "nunca":
            return None
        if modo == "so_quando_pergunta":
            return 5.0 if perguntou else None
        return 5.0 if perguntou else 0.0

    # Comandos cuja resposta é conversa (não tarefa): a janela fica aberta.
    _CONVERSATIONAL_COMMANDS = frozenset({
        "tell_funny_joke", "presenca", "como_vai", "saudacao_noite",
        "saudacao_dia", "saudacao_tarde", "acorda_crianca", "recall_memory",
        "remember",
    })

    def _absorb_utterance(self, text: str) -> dict[str, object]:
        """Absorve a fala na memória; retorna o que foi aprendido de novo."""
        memory = getattr(self._ctx, "memory", None)
        if memory is not None and hasattr(memory, "absorb_utterance"):
            try:
                learned = memory.absorb_utterance(text)
                return learned if isinstance(learned, dict) else {}
            except Exception as exc:  # memória nunca pode travar a conversa
                logger.debug("Falha ao absorver fala na memória: %s", exc)
        return {}

    def _active_status_text(self) -> str:
        """Texto da tela na conversa ativa, sempre com a contagem ao vivo."""
        rem = int(self._session.remaining_patience() or self._session.patience_seconds)
        return f"🟢 CONVERSA ATIVA ({rem}s) // PODE FALAR SEU PEDIDO"

    def _conversation_summary_text(self) -> str | None:
        """Resumo da conversa que acabou, para o painel (via memória/Supabase).

        Usa o histórico ativo ou, se a conversa já expirou, o retrato
        guardado pela sessão. Devolve None quando não há o que resumir.
        """
        if self._session.is_active():
            history = self._session.recent_history(limit=6) or self._session.last_turns_snapshot()
        else:
            # Sessão fechada/expirada: o histórico ativo pode ter só a
            # despedida (o reply do "tchau" entra depois do close) — o
            # retrato guardado é o resumo fiel da conversa.
            history = self._session.last_turns_snapshot() or self._session.recent_history(limit=6)
        if not history:
            return None
        user_lines = [turn["content"] for turn in history if turn["role"] == "user"]
        prefs: dict[str, str] = {}
        memory = getattr(self._ctx, "memory", None)
        if memory is not None and hasattr(memory, "list_preferences"):
            try:
                prefs = dict(memory.list_preferences() or {})
            except Exception as exc:
                logger.debug("Resumo: não foi possível ler preferências: %s", exc)
        parts = [f"Conversa com {len(history)} trocas."]
        if user_lines:
            topics = "; ".join(line[:80] for line in user_lines[-3:])
            parts.append(f"Últimos assuntos: {topics}.")
        if prefs:
            items = "; ".join(
                f"{PREFERENCE_LABELS.get(key, key)}: {value}" for key, value in prefs.items()
            )
            parts.append(f"Preferências guardadas: {items}.")
        return " ".join(parts)

    def _publish_conversation_summary(self) -> None:
        """Guarda o resumo da conversa na memória (e no painel, via Supabase).

        Nunca trava a despedida nem o ciclo: qualquer falha aqui é só
        logada. Sem memória configurada, não faz nada.
        """
        memory = getattr(self._ctx, "memory", None)
        if memory is None or not hasattr(memory, "save_conversation_summary"):
            return
        try:
            text = self._conversation_summary_text()
            if text and text != self._last_summary_published:
                memory.save_conversation_summary(text)
                self._last_summary_published = text
        except Exception as exc:
            logger.debug("Resumo da conversa não publicado: %s", exc)

    def _learning_confirmation(self, learned: dict[str, object]) -> str | None:
        """Confirmação de amigo para algo aprendido de novo ("Anotei que...")."""
        prefs = learned.get("preferences")
        facts = learned.get("facts")
        parts: list[str] = []
        if isinstance(prefs, dict):
            for key, value in prefs.items():
                label = PREFERENCE_LABELS.get(str(key), str(key))
                parts.append(f"sua {label} é {value}")
        if parts:
            return f"Anotei que {'; '.join(parts)}. Vou lembrar disso, {self._user_name}."
        if isinstance(facts, list) and facts:
            return f"Anotei: {facts[0]}. Pode contar comigo para lembrar, {self._user_name}."
        return None

    def _is_conversational(self, text: str) -> bool:
        from jarvis.services.conversational_engine import ConversationalEngine

        norm = normalize(text)
        if ConversationalEngine.is_conversational(norm):
            return True
        command = self._registry.find(text)
        if command is not None:
            return command.name in self._CONVERSATIONAL_COMMANDS
        # Sem comando conhecido: é papo/pergunta para a mente conversacional.
        return ConversationalEngine.is_interrogative_or_conversational(norm) or len(norm.split()) >= 3

    def _refresh_mode(self) -> None:
        if self._sleep.is_sleeping:
            self._feedback.sync(dialogue_active=False)
            self._ctx.view.show_status('PAUSADO // DIGA "JARVIS OPEN" PARA REATIVAR')
            return
        in_dialogue = self._session.should_listen_without_wake_word()
        self._feedback.sync(dialogue_active=in_dialogue)
        # v1.3.4: a tela mostra o modo SEMPRE, com a contagem ao vivo — o
        # contador é atualizado a cada segundo (não só na troca de modo).
        rem = int(self._session.remaining_patience() or self._session.patience_seconds) if in_dialogue else None
        if in_dialogue == self._last_mode and rem == self._last_remaining_shown:
            return
        mode_changed = in_dialogue != self._last_mode
        was_active = self._last_mode is True
        self._last_mode = in_dialogue
        self._last_remaining_shown = rem
        if mode_changed and not in_dialogue and was_active:
            # A conversa morreu por silêncio: registra o resumo agora, com
            # o retrato guardado pela sessão — depois disso a próxima
            # conversa o substituiria.
            self._publish_conversation_summary()
        if in_dialogue:
            if mode_changed:
                GLOBAL_STATE_MACHINE.transition_to(AssistantState.PATIENCE_WAIT, "patience_active")
            self._ctx.view.show_status(f"🟢 CONVERSA ATIVA ({rem}s) // PODE FALAR SEU PEDIDO")
        else:
            if mode_changed:
                GLOBAL_STATE_MACHINE.transition_to(AssistantState.LISTENING, "standby_wake_word")
            self._ctx.view.show_status("EM ESPERA // DIGA \"JARVIS\" PARA ATIVAR")

    def run(self) -> None:
        try:
            self.introduce()
            while not self._stop.is_set():
                self._refresh_mode()
                try:
                    phrase = self._wake_listener.listen()
                    if phrase is None and self._ctx.listener is not self._wake_listener:
                        phrase = self._ctx.listener.listen()
                        if phrase is None:
                            break
                    if phrase and self.handle_phrase(phrase) is Outcome.SHUTDOWN:
                        break
                except MicrophoneError as mic_err:
                    GLOBAL_STATE_MACHINE.transition_to(AssistantState.ERROR, "mic_unavailable")
                    self._ctx.view.show_status(f"Reconectando microfone: {mic_err}")
                except Exception as exc:
                    GLOBAL_STATE_MACHINE.transition_to(AssistantState.ERROR, str(exc))
                    self._ctx.view.show_status(f"Alerta no ciclo: {exc}")
        finally:
            self._stop.set()
