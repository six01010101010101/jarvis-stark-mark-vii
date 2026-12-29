"""Estruturas centrais de comandos: contexto protegido, resultado e registro seguro."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass, field
from enum import Enum, auto
from functools import lru_cache
import logging
import re
import threading
from typing import TYPE_CHECKING, Callable

from jarvis.contracts import (
    AnswerProvider,
    CognitiveService,
    Listener,
    MessageStore,
    ProcessController,
    ProgramLauncher,
    Speaker,
    StatusView,
)
from jarvis.security.security_guard import SecurityGuard
from jarvis.services.conversation_session import ConversationSession
from jarvis.text_utils import normalize

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from jarvis.repositories.artifact_repository import ArtifactRepository
    from jarvis.repositories.memory_repository import MemoryRepository
    from jarvis.services.intent_cache import IntentCache


class Outcome(Enum):
    """Resultado da execução de um comando."""

    CONTINUE = auto()
    SHUTDOWN = auto()


# v1.5.0: comandos "abridores" simples que cedem a vez ao agente quando o
# pedido é mais que abrir (procurar, listar, criar, apagar, analisar...).
AGENT_YIELDING_COMMANDS = frozenset({
    "downloads", "redes sociais", "internet", "explorador", "open_explorer_folder", "abrir app generico",
    "chrome", "edge", "vs code", "cmd", "excel", "word", "paint", "calculadora", "bloco de notas",
    "pesquisar", "youtube", "my_youtube", "my_instagram", "gerenciador", "configuracoes",
    "select_system_file", "switch_to_application", "status_geral", "espaco_disco", "memoria_ram",
    "otimizar_maquina", "status_maquina_mutua", "open_task_manager_screen", "noticias", "previsao_tempo",
    "clima_atual", "anotar", "record_note",
})
_AGENT_VERBS = re.compile(
    r"^(?:jarvis\s+)?(?:por favor\s+)?(?:me\s+)?(?:(?:voce\s+)?(?:pode|consegue|poderia)\s+)?(?:"
    r"procur\w*|encontr\w*|ach\w*|localiz\w*|list\w*|quais|quantos|quantas|mostr\w* (?:os|as|todos|todas|quais)|"
    r"cri\w*|apag\w*|delet\w*|exclu\w*|organiz\w*|analis\w*|verific\w*|compar\w*|resum\w*|instal\w*|"
    r"desinstal\w*|mov\w*|copi\w*|renome\w*|baix\w*|escrev\w*|configur\w*|consert\w*|corrig\w*|"
    r"descobr\w*|monta|planej\w*|limp\w*|libera|liberar|otimiz\w* (?:o|a|meu|minha)|o que (?:esta|ta) "
    r"(?:pesando|ocupando|deixando))\b"
)


def prefer_agent(command_name: str, utterance: str) -> bool:
    """Pedido de verdade (procurar, listar, criar...) num comando que só abre algo."""
    if command_name not in AGENT_YIELDING_COMMANDS:
        return False
    text = normalize(utterance or "")
    if _AGENT_VERBS.search(text):
        return True
    # "...e o que você recomenda?" / pedidos longos: mais que um atalho resolve.
    return len(text.split()) >= 9


@dataclass(frozen=True)
class CommandContext:
    """Dependências disponíveis para os comandos com proteção cibernética integrada."""

    speaker: Speaker
    listener: Listener
    view: StatusView
    answers: AnswerProvider
    messages: MessageStore
    launcher: ProgramLauncher
    processes: ProcessController
    memory: MemoryRepository | None = None
    artifacts: ArtifactRepository | None = None
    cognitive: CognitiveService | None = None
    session: object | None = None
    agent: object | None = None  # v1.5.0: PCAgent (respostas + ações no PC)

    def _persist_reply_async(self, text: str) -> None:
        try:
            if self.memory:
                if hasattr(self.memory, "record_message_async"):
                    self.memory.record_message_async("assistant", text)
                else:
                    self.memory.record_message("assistant", text)
        except Exception as exc:
            # v1.3.4 (Frente C): a resposta já foi falada; a falha é só na
            # persistência — registra e segue, sem engolir.
            logger.debug("Não foi possível persistir a resposta: %s", exc)

    def absorb(self, text: str | None) -> None:
        """Guarda uma fala do Ken na memória (episódio + fatos/preferências)."""
        if text and self.memory is not None and hasattr(self.memory, "absorb_utterance"):
            try:
                self.memory.absorb_utterance(text)
            except Exception as exc:
                logger.debug("Não foi possível absorver a fala na memória: %s", exc)

    def reply(self, text: str, pending_intent: str | None = None) -> None:
        """Dispara áudio higienizado no ms 0 sem vazar dados sigilosos e abre ciclo de paciência."""
        from jarvis.services import communication_flow
        from jarvis.services.rolling_transcript import GLOBAL_TRANSCRIPT
        from jarvis.services.telemetry_state_machine import AssistantState, GLOBAL_STATE_MACHINE

        safe_text = communication_flow.adapt_treatment(SecurityGuard.redact_secrets(text))
        GLOBAL_STATE_MACHINE.transition_to(AssistantState.SPEAKING, "replying")
        GLOBAL_TRANSCRIPT.add_turn("assistant", safe_text)
        print(f"📋 [LOG CMD 4/4 - RESPOSTA] 🤖 J.A.R.V.I.S.: \"{safe_text}\"", flush=True)
        self.view.show_status(safe_text)
        if hasattr(self.view, "append_chat"):
            self.view.append_chat("assistant", safe_text)

        if self.session and hasattr(self.session, "mark_interaction"):
            self.session.mark_interaction(awaiting_answer=pending_intent is not None, pending_intent=pending_intent)
        # v1.3.4: a resposta entra no histórico da conversa atual e renova a
        # paciência — o Jarvis responde lembrando do que acabou de dizer.
        if self.session and hasattr(self.session, "add_turn"):
            try:
                self.session.add_turn("assistant", safe_text)
            except Exception as exc:
                logger.debug("Resposta não entrou no histórico da sessão: %s", exc)

        # v1.3.4 (Frente C): a thread de persistência nunca pode matar a
        # resposta — se a criação da thread falhar, a fala já foi feita.
        try:
            threading.Thread(target=self._persist_reply_async, args=(safe_text,), name="reply-db-async", daemon=True).start()
        except Exception as exc:
            logger.debug("Persistência da resposta não iniciada: %s", exc)
        self.speaker.say(safe_text)

        if pending_intent is not None and self.session and hasattr(self.session, "activate_patience_window"):
            self.session.activate_patience_window()
            GLOBAL_STATE_MACHINE.transition_to(AssistantState.PATIENCE_WAIT, "patience_cycle")
        else:
            GLOBAL_STATE_MACHINE.transition_to(AssistantState.LISTENING, "turn_completed")


Handler = Callable[[CommandContext, str], Outcome]


@lru_cache(maxsize=4096)
def _trigger_pattern(trigger: str) -> re.Pattern[str]:
    """Gatilho -> regex por PALAVRA INTEIRA (v1.4.0).

    Antes o casamento era ``trigger in frase`` (substring): "pare" disparava
    em "parece bom", "tocar" em "para de tocar", "quanto e" em "quanto esta".
    Agora o gatilho precisa aparecer como palavras inteiras. Gatilhos que
    começam com ``re:`` são expressões regulares sobre a frase normalizada
    (sem acento, minúscula) — para casos como "2 vezes 3".
    """
    if trigger.startswith("re:"):
        return re.compile(trigger[3:])
    return re.compile(rf"(?<!\w){re.escape(normalize(trigger))}(?!\w)")


@dataclass(frozen=True)
class Command:
    """Um comando de voz: frases-gatilho + função que o executa."""

    name: str
    triggers: tuple[str, ...]
    handler: Handler

    def match_length(self, utterance: str) -> int:
        """Tamanho do maior gatilho casado (0 = não casou)."""
        spoken = normalize(utterance)
        best = 0
        for trigger in self.triggers:
            found = _trigger_pattern(trigger).search(spoken)
            if found:
                best = max(best, len(found.group(0)) or 1)
        return best

    def matches(self, utterance: str) -> bool:
        return self.match_length(utterance) > 0


@dataclass
class CommandRegistry:
    """Coleção de comandos com cache preditivo e inspeção defensiva de injeção."""

    commands: list[Command] = field(default_factory=list)
    cache: IntentCache | None = None

    def register(self, *commands: Command) -> None:
        self.commands.extend(commands)

    def find(self, utterance: str) -> Command | None:
        """Primeiro comando (na ordem de registro) com gatilho casado.

        A ordem é proposital (específicos antes dos genéricos); o casamento
        agora é por palavra inteira (ver ``_trigger_pattern``).
        """
        return next((cmd for cmd in self.commands if cmd.matches(utterance)), None)

    def _execute_intent(self, ctx: CommandContext, intent: dict[str, str]) -> None:
        action = intent.get("action", "chat")
        target = intent.get("target", "")
        reply = intent.get("reply", "")

        if not SecurityGuard.is_safe_shell_input(target):
            ctx.reply("Comando bloqueado pelo protocolo de cibersegurança do Stark Shield.")
            return

        safe_target = SecurityGuard.sanitize_command_argument(target)
        if action == "open_url" and safe_target:
            if reply:
                ctx.reply(reply)
            ctx.launcher.open_url(safe_target)
            return

        if action == "open_app" and safe_target:
            if reply:
                ctx.reply(reply)
            ctx.launcher.launch(safe_target)
            return

        if action == "close_tab":
            ctypes.windll.user32.keybd_event(0x11, 0, 0, 0)
            ctypes.windll.user32.keybd_event(0x57, 0, 0, 0)
            ctypes.windll.user32.keybd_event(0x57, 0, 0x0002, 0)
            ctypes.windll.user32.keybd_event(0x11, 0, 0x0002, 0)
            ctx.reply(reply or "Aba do navegador encerrada, senhor.")
            return

        if action == "close_window":
            ctypes.windll.user32.keybd_event(0x12, 0, 0, 0)
            ctypes.windll.user32.keybd_event(0x73, 0, 0, 0)
            ctypes.windll.user32.keybd_event(0x73, 0, 0x0002, 0)
            ctypes.windll.user32.keybd_event(0x12, 0, 0x0002, 0)
            ctx.reply(reply or "Janela encerrada, senhor.")
            return

        if action == "close_app" and safe_target:
            ctx.processes.close_app(safe_target)
            if reply:
                ctx.reply(reply)
            return

        # v1.3.4: sem "não entendi" seco — pergunta de volta e mantém a conversa.
        ctx.reply(reply if reply else "Não peguei direito o que você quis dizer, senhor. Pode me dizer de outro jeito?")

    def dispatch(self, ctx: CommandContext, utterance: str) -> Outcome:
        """Executa comando de forma segura, com validação de payload e tratamento inteligente."""
        is_valid, reason = SecurityGuard.validate_chat_input(utterance)
        if not is_valid:
            ctx.reply(f"Comando rejeitado por segurança: {reason}")
            return Outcome.CONTINUE

        # v1.5.0: uma ação perigosa espera "sim"/"não" — resolve antes de tudo.
        agent = getattr(ctx, "agent", None)
        if agent is not None and getattr(agent, "has_pending", lambda: False)():
            from jarvis.services.pc_agent import classify_confirmation

            verdict = classify_confirmation(utterance)
            if verdict is not None:
                ctx.view.show_status("🛠 EXECUTANDO..." if verdict else "CANCELADO")
                ctx.reply(agent.resolve_pending(verdict))
                return Outcome.CONTINUE
            agent.cancel_pending()  # mudou de assunto: a ação antiga não roda

        command = self.find(utterance)
        if command is not None and agent is not None and getattr(agent, "enabled", False) \
                and prefer_agent(command.name, utterance):
            command = None  # v1.5.0: pedido complexo vai para o agente, não para o "abridor"
        if command is not None:
            # v1.3.4 (Frente C): um handler que explode NÃO pode matar o turno
            # com "Alerta no ciclo" — o Jarvis pede desculpas como amigo e a
            # conversa continua. (O caminho da IA já tinha essa proteção.)
            try:
                return command.handler(ctx, utterance)
            except Exception as exc:
                logger.exception("Comando '%s' falhou: %s", command.name, exc)
                try:
                    ctx.reply(
                        "Opa, deu um probleminha ao executar isso, Ken. "
                        "Pode tentar de novo ou me dizer de outro jeito?"
                    )
                except Exception as reply_exc:
                    logger.debug("Não foi possível responder à falha do comando: %s", reply_exc)
                return Outcome.CONTINUE

        if self.cache:
            cached = self.cache.get(utterance)
            if cached and cached.get("action") in ("open_url", "open_app", "close_app"):
                self._execute_intent(ctx, cached)
                return Outcome.CONTINUE

        from jarvis.services import persona
        complexity = ConversationSession.evaluate_query_complexity(utterance)
        # v1.7.0: no estilo Jarvis o cérebro já avisa sozinho se passar de 1,2 s — o "Só um instante."
        # antigo tocava ANTES de cada pergunta longa e atrasava a resposta que já estava pronta.
        if complexity == "DEEP" and not persona.estilo_jarvis() and hasattr(ctx.speaker, "speak_thinking_filler"):
            ctx.view.show_status("🧠 RACIOCINANDO PROFUNDO // CONSULTANDO DADOS...")
            ctx.speaker.speak_thinking_filler()

        try:
            # v1.3.4: a IA responde com o fio da conversa atual (últimas
            # trocas da sessão), não só com a memória persistente.
            if ctx.session is not None and hasattr(ctx.session, "history_text"):
                history = ""
                try:
                    history = str(ctx.session.history_text())
                except Exception as exc:
                    logger.debug("Histórico da sessão indisponível: %s", exc)
                    history = ""
                if history and hasattr(ctx.answers, "set_session_history"):
                    try:
                        ctx.answers.set_session_history(history)
                    except Exception as exc:
                        logger.debug("Não foi possível passar o histórico à IA: %s", exc)
            # v1.5.0: o agente responde qualquer coisa e age no PC; sem Gemini
            # (rede/cota) ele devolve None e segue o caminho antigo abaixo.
            if agent is not None and getattr(agent, "enabled", False):
                ctx.view.show_status("🧠 PENSANDO...")
                agent_reply = agent.handle(utterance)
                if getattr(agent, "ultimo_interrompido", False):
                    return Outcome.CONTINUE   # v1.7.0: ele apertou espaço no meio — não fala nada
                if agent_reply:
                    if hasattr(ctx.answers, "last_provider"):
                        try:
                            ctx.answers.last_provider = f"Agente ({getattr(agent, 'last_model', '') or 'Gemini'})"
                        except Exception:
                            pass
                    ctx.reply(agent_reply)
                    return Outcome.CONTINUE
            intent = ctx.answers.interpret_intent(utterance)
            action = intent.get("action", "chat")
            reply = intent.get("reply", "")
            if action == "chat" and not reply:
                # v1.3.4: a IA não devolveu nada — nunca silêncio nem "não
                # entendi" seco dentro da conversa: clarifica ou responde
                # como amigo, com pergunta de continuação.
                from jarvis.services.conversational_engine import ConversationalEngine

                reply = ConversationalEngine.friendly_fallback(utterance)
                intent = dict(intent, reply=reply)
            if self.cache and action in ("open_url", "open_app", "close_app"):
                self.cache.put(utterance, action, intent.get("target", ""), reply)
            elif ctx.memory and action == "chat" and reply and len(utterance.strip()) >= 8:
                ctx.memory.remember(f"qa:{normalize(utterance)[:80]}", reply, "knowledge")
            self._execute_intent(ctx, intent)
        except Exception as exc:
            # v1.3.4: falha no processamento também vira conversa — pergunta
            # de volta em vez de morrer com "não consegui processar".
            logger.debug("Falha no processamento, usando fallback amigável: %s", exc)
            from jarvis.services.conversational_engine import ConversationalEngine

            ctx.reply(ConversationalEngine.friendly_fallback(utterance))
        return Outcome.CONTINUE
