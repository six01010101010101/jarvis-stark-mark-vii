"""Gerenciador de sessão de conversa contínua, Ciclo de Paciência (120s) e Intuição de Raciocínio.

v1.3.4 — conversa de amigo: depois do wake "Jarvis" a sessão fica ATIVA por
``DEFAULT_PATIENCE_SECONDS`` (120s), renovada a cada fala do Ken e a cada
resposta do Jarvis; só encerra por silêncio longo, frase de fechamento
("tchau", "encerrar conversa") ou botão. A sessão guarda ainda o histórico
das últimas trocas, para o Jarvis responder com contexto da conversa atual.
"""

from __future__ import annotations

import threading
import time
from typing import Callable, ClassVar

from jarvis.text_utils import matches_trigger_phrase, normalize

def _matches_whole_phrase(norm: str, triggers: tuple[str, ...], extra_allowed: tuple[str, ...] = ()) -> bool:
    """Alias local de :func:`jarvis.text_utils.matches_trigger_phrase`."""
    return matches_trigger_phrase(norm, triggers, extra_allowed)


# Conversa contínua encerra após 10 segundos sem resposta (ou imediatamente no "Jarvis Stop").
DEFAULT_PATIENCE_SECONDS = 10.0
MAX_PATIENCE_SECONDS = 300.0
MAX_TURNS = 12


class ConversationSession:
    """Controla o Ciclo de Paciência pós-fala (120s) e avalia a complexidade das perguntas."""

    CLOSE_TRIGGERS: ClassVar[tuple[str, ...]] = (
        "obrigado", "obrigada", "valeu", "era isso", "era so isso", "era só isso",
        # v1.4.0: despedidas comuns que não fechavam a conversa.
        "ate mais", "ate logo", "falou", "desligar conversa",
        "cancela", "cancelar", "pode descansar", "tchau", "nada nao", "nada não",
        "nao precisa", "não precisa", "so isso", "só isso", "dispensado",
        "encerrar conversa", "encerrar a conversa", "finalizar conversa",
        "finalizar a conversa", "encerrar o papo", "chega por hoje",
    )

    # v1.3.4 (Frente C): "Jarvis, continua" reabre a conversa mesmo depois
    # de a paciência expirar — o Ken não precisa recomeçar do zero.
    RESUME_TRIGGERS: ClassVar[tuple[str, ...]] = (
        "continua", "continuar", "continua ai", "continua a conversa",
        "continuar a conversa", "continua falando", "pode continuar",
        "volta", "voltar", "ainda estou aqui", "estou aqui", "segue",
        "prossiga", "continua por favor",
    )

    DEEP_KEYWORDS: ClassVar[tuple[str, ...]] = (
        "explique", "analise", "codigo", "código", "arquitetura", "banco", "comparar",
        "pesquise", "relatorio", "relatório", "por que", "como funciona", "otimize",
        "debug", "historia", "história", "quem descobriu", "quem foi", "previsao", "clima",
    )

    def __init__(
        self,
        timeout_seconds: float = DEFAULT_PATIENCE_SECONDS,
        patience_seconds: float | None = None,
        silence_tolerance: float = 2.2,
    ) -> None:
        base_patience = patience_seconds if patience_seconds is not None else timeout_seconds
        self.patience_seconds = float(base_patience)
        self.silence_tolerance = float(silence_tolerance)
        self._default_timeout = float(base_patience)
        self._lock = threading.Lock()
        self._active = False
        self._awaiting_answer = False
        self._pending_intent: str | None = None
        self._last_activity = 0.0
        self.active_until = 0.0
        self.is_in_patience_cycle = False
        self._last_interrupted_speech: str | None = None
        # Histórico da conversa atual (turnos user/assistant), para o Jarvis
        # responder com contexto sem depender só da memória persistente.
        self._turns: list[dict[str, str]] = []
        # v1.3.4 (Frente C): retrato da última conversa, guardado quando ela
        # expira ou fecha — é o que "continua" restaura e o que o resumo da
        # despedida descreve. `recent_history()` continua vazio após fechar.
        self._last_turns: list[dict[str, str]] = []

    def set_patience_seconds(self, seconds: float) -> None:
        """Ajusta o tempo do Ciclo de Paciência em tempo real pelo slider da HUD."""
        with self._lock:
            self.patience_seconds = max(2.0, min(MAX_PATIENCE_SECONDS, float(seconds)))
            self._default_timeout = self.patience_seconds
            if self._active:
                self.active_until = time.time() + self.patience_seconds

    # -- histórico da conversa atual ---------------------------------------
    def add_turn(self, role: str, text: str) -> None:
        """Registra um turno da conversa atual e renova a paciência."""
        text = (text or "").strip()
        if not text:
            return
        with self._lock:
            self._turns.append({"role": role, "content": text})
            del self._turns[: max(0, len(self._turns) - MAX_TURNS)]
            self._last_activity = time.monotonic()
            if self._active:
                self.active_until = time.time() + self.patience_seconds

    def recent_history(self, limit: int = 6) -> list[dict[str, str]]:
        """Últimas trocas da conversa atual, na ordem em que aconteceram."""
        with self._lock:
            return [dict(turn) for turn in self._turns[-max(1, limit):]]

    def history_text(self, limit: int = 6) -> str:
        """Histórico recente formatado para entrar no prompt da IA."""
        lines = [
            f"{'Ken' if turn['role'] == 'user' else 'Jarvis'}: {turn['content']}"
            for turn in self.recent_history(limit)
        ]
        return "\n".join(lines)

    # v1.7.0: o app diz quando a conversa está "ocupada" (Jarvis falando, Ken
    # falando ou a frase sendo transcrita): nesse tempo a janela não fecha.
    ocupado: Callable[[], bool] | None = None
    # Alguém parece estar falando (frase sendo gravada/transcrita): segura a
    # janela só um pouco — no máximo 12 s além do prazo, para barulho da sala
    # não manter a conversa aberta para sempre.
    ouvindo_fala: Callable[[], bool] | None = None
    # "inteligente" | "so_quando_pergunta" | "nunca" (ver assistant)
    modo_continuacao: str = "inteligente"

    def jarvis_perguntou(self) -> bool:
        """A última fala do Jarvis terminou com pergunta (ou ele espera resposta)?"""
        with self._lock:
            if self._awaiting_answer:
                return True
            for turn in reversed(self._turns):
                if turn["role"] == "assistant":
                    return turn["content"].rstrip(" .!…\"'”)").endswith("?")
            return False

    def activate_patience_window(self, extra_seconds: float = 0.0) -> None:
        """Acionado assim que o Jarvis termina de falar uma resposta (120s de escuta contínua).

        Renova a paciência a cada turno: cada fala do Ken e cada resposta do
        Jarvis reiniciam a contagem, para a conversa não morrer no meio.
        """
        with self._lock:
            now_mono = time.monotonic()
            self._active = True
            self._last_activity = now_mono + max(0.0, float(extra_seconds))
            self.active_until = time.time() + self.patience_seconds + max(0.0, float(extra_seconds))
            self.is_in_patience_cycle = True

    def should_listen_without_wake_word(self) -> bool:
        """Retorna True se ainda estiver dentro da janela do Ciclo de Paciência ou diálogo ativo."""
        with self._lock:
            return self._is_active_unlocked()

    def remaining_patience(self) -> float:
        with self._lock:
            if not self._is_active_unlocked():
                return 0.0
            elapsed = time.monotonic() - self._last_activity
            return round(max(0.0, self._default_timeout - elapsed), 1)

    @classmethod
    def evaluate_query_complexity(cls, query: str) -> str:
        """
        Define a intuição do Jarvis:
        - 'FAST': Perguntas curtas/comandos (< 12 palavras) -> Resposta imediata (< 1.5s)
        - 'DEEP': Perguntas complexas/web/história -> Emite frase curta de raciocínio e elabora
        """
        words = query.strip().split()
        lower_q = query.lower()
        if len(words) < 12 and not any(k in lower_q for k in cls.DEEP_KEYWORDS):
            return "FAST"
        return "DEEP"

    # v1.7.0: a conversa que acabou de fechar continua valendo por 3 min — chamar
    # "Jarvis" de novo ou segurar o espaço segue o mesmo assunto. "Conversa nova" esquece.
    MEMORIA_CURTA_S: ClassVar[float] = 180.0

    def esquecer(self) -> None:
        with self._lock:
            self._turns = []
            self._last_turns = []
            self._fechada_em = 0.0

    def start_dialogue(self, awaiting_answer: bool = False, pending_intent: str | None = None) -> None:
        with self._lock:
            recente = time.monotonic() - getattr(self, "_fechada_em", 0.0) < self.MEMORIA_CURTA_S
            anteriores = list(getattr(self, "_last_turns", []) or []) if recente else []
            self._active = True
            self._awaiting_answer = awaiting_answer
            self._pending_intent = pending_intent
            self._last_activity = time.monotonic()
            self.active_until = time.time() + self.patience_seconds
            self.is_in_patience_cycle = True
            self._turns = anteriores

    def mark_interaction(self, awaiting_answer: bool = False, pending_intent: str | None = None) -> None:
        with self._lock:
            self._active = True
            self._awaiting_answer = awaiting_answer
            if pending_intent is not None or not awaiting_answer:
                self._pending_intent = pending_intent
            self._last_activity = time.monotonic()
            self.active_until = time.time() + self.patience_seconds
            self.is_in_patience_cycle = True

    def close_dialogue(self) -> None:
        with self._lock:
            # Só guarda o retrato quando há ao menos um turno DO USUÁRIO:
            # o "tchau" fecha duas vezes (stop + ramo de fechar) e a segunda
            # chegaria com só o turno da despedida — sem isso, o retrato
            # (e o resumo, e o "continua") seria só a despedida.
            if any(turn["role"] == "user" for turn in self._turns):
                self._last_turns = list(self._turns)
                self._fechada_em = time.monotonic()
            self._active = False
            self._awaiting_answer = False
            self._pending_intent = None
            self.is_in_patience_cycle = False
            self.active_until = 0.0
            self._turns = []

    def is_active(self) -> bool:
        with self._lock:
            return self._is_active_unlocked()

    def _is_active_unlocked(self) -> bool:
        if not self._active:
            return False
        ocupado = self.ocupado
        if ocupado is not None:
            try:
                if ocupado():
                    self._last_activity = max(self._last_activity, time.monotonic())
                    return True
            except Exception:
                pass
        timeout = self._default_timeout * 1.4 if self._awaiting_answer else self._default_timeout
        parado = time.monotonic() - self._last_activity
        ouvindo = self.ouvindo_fala
        if ouvindo is not None and timeout < parado < timeout + 12.0:
            try:
                if ouvindo():
                    return True
            except Exception:
                pass
        if parado > timeout:
            # Mesmo guarda do close_dialogue: expirou sem turno do usuário
            # (só a saudação, ou só resíduo do "tchau") — não apaga o
            # retrato da conversa anterior.
            if any(turn["role"] == "user" for turn in self._turns):
                self._last_turns = list(self._turns)
            self._active = False
            self._awaiting_answer = False
            self._pending_intent = None
            self.is_in_patience_cycle = False
            self._turns = []
            return False
        return True

    # -- retomar a conversa ("Jarvis, continua") ---------------------------
    def has_previous_conversation(self) -> bool:
        """True se existe uma conversa anterior para retomar."""
        with self._lock:
            return bool(self._last_turns)

    def last_turns_snapshot(self) -> list[dict[str, str]]:
        """Retrato da última conversa (expirada ou fechada), na ordem."""
        with self._lock:
            return [dict(turn) for turn in self._last_turns]

    def last_topic(self) -> str:
        """Último assunto do Ken na conversa anterior ("" se não houve)."""
        with self._lock:
            for turn in reversed(self._last_turns):
                if turn["role"] == "user":
                    return turn["content"]
        return ""

    def resume(self) -> bool:
        """Reabre a conversa anterior, com o histórico restaurado.

        Usado por "Jarvis, continua" depois de a paciência expirar (ou de
        um "tchau" repensado). Retorna False quando nunca houve conversa —
        nesse caso o fluxo normal de wake assume.
        """
        with self._lock:
            if not self._last_turns:
                return False
            self._turns = list(self._last_turns)
            self._active = True
            self._awaiting_answer = False
            self._pending_intent = None
            self._last_activity = time.monotonic()
            self.active_until = time.time() + self.patience_seconds
            self.is_in_patience_cycle = True
            return True

    def is_awaiting_answer(self) -> bool:
        with self._lock:
            return self._is_active_unlocked() and self._awaiting_answer

    def get_pending_intent(self) -> str | None:
        with self._lock:
            return self._pending_intent

    def resolve_utterance_with_pending(self, utterance: str) -> str:
        with self._lock:
            intent = self._pending_intent
            self._pending_intent = None
            self._awaiting_answer = False
        if not intent:
            return utterance
        norm = normalize(utterance)
        if intent == "open_app":
            if any(s in norm for s in ("youtube", "instagram", "whatsapp", "zap", "insta", "google", "spotify", "netflix", "tiktok")):
                return utterance
            if not any(norm.startswith(v) for v in ("abra", "abrir", "abre", "iniciar", "inicia", "executar", "executa")):
                return f"abrir {utterance}"
        elif intent == "close_app":
            if not any(norm.startswith(v) for v in ("feche", "fechar", "fecha", "encerrar", "encerra", "finalizar", "mata")):
                return f"fechar {utterance}"
        elif intent == "open_url":
            if not any(norm.startswith(v) for v in ("abrir", "site", "acessar", "http")):
                return f"abrir site {utterance}"
        elif intent == "play_media":
            if not any(norm.startswith(v) for v in ("tocar", "colocar", "ouvir", "video", "youtube")):
                return f"tocar {utterance}"
        elif intent == "play_spotify":
            # v1.3.4: a resposta isolada à pergunta "qual música?" vira um
            # pedido no Spotify — antes o intent ficava pendente sem resolver.
            if not any(norm.startswith(v) for v in ("tocar", "colocar", "ouvir")):
                return f"tocar {utterance} no spotify"
            if "spotify" not in norm:
                return f"{utterance} no spotify"
        elif intent == "spotify_favorite_song":
            # v1.3.4: a resposta isolada ("Garota de Ipanema") vira o
            # aprendizado da preferida — antes caía em papo genérico.
            if "musica preferida" not in norm and "musica favorita" not in norm:
                return f"minha música preferida é {utterance}"
        elif intent == "claude_code":
            # v1.4.0: resposta à pergunta "o que o Claude Code deve fazer?".
            if "claude code" not in norm:
                return f"manda pro claude code {utterance}"
        elif intent == "record_note":
            if not any(norm.startswith(v) for v in ("anotar", "anote", "criar nota", "salvar nota")):
                return f"anotar {utterance}"
        return utterance

    def is_close_phrase(self, utterance: str) -> bool:
        # v1.3.4 (Frente C): a frase tem que SER (quase) só o fechamento —
        # o substring antigo fechava a conversa em "cancela o timer".
        return _matches_whole_phrase(
            normalize(utterance), self.CLOSE_TRIGGERS,
            extra_allowed=("por", "favor", "e", "eh", "ja", "ok", "entao", "beleza"),
        )

    @classmethod
    def is_resume_phrase(cls, utterance: str) -> bool:
        """"Continua" / "volta" / "ainda estou aqui": pedido de retomar a
        conversa anterior — só vale como frase inteira (nunca "continua o
        download")."""
        return _matches_whole_phrase(
            normalize(utterance), cls.RESUME_TRIGGERS,
            extra_allowed=("por", "favor", "ai", "aqui"),
        )

    @staticmethod
    def is_assistance_trigger(utterance: str) -> bool:
        norm = normalize(utterance)
        return any(t in norm for t in ("me ajude", "me ajuda", "preciso de ajuda", "me auxilie", "socorro"))

    def set_interrupted_speech(self, text: str) -> None:
        """Armazena o texto que estava sendo falado quando o usuário pediu para parar."""
        with self._lock:
            self._last_interrupted_speech = text.strip()

    def get_interrupted_speech(self) -> str | None:
        """Recupera o texto da fala interrompida para retomada posterior."""
        with self._lock:
            return self._last_interrupted_speech

    def clear_interrupted_speech(self) -> None:
        """Limpa o registro de fala interrompida."""
        with self._lock:
            self._last_interrupted_speech = None
