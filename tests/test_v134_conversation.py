"""Testes v1.3.4: conversa contínua como amigo.

Wake "Jarvis" abre uma sessão ATIVA de 120s, renovada a cada turno; qualquer
fala dentro da sessão é respondida sem repetir o wake; fala vaga gera
pergunta de clarificação (nunca "não entendi" seco); aprendizado novo é
guardado e confirmado; a sessão só fecha por silêncio longo, "tchau" ou botão.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path

import pytest

from jarvis.assistant import CLOSE_REPLY, Assistant
from jarvis.commands import Outcome, build_registry
from jarvis.database.connection import DatabaseConnection
from jarvis.database.migrations import run_migrations
from jarvis.repositories.memory_repository import MemoryRepository
from jarvis.services.conversation_session import (
    DEFAULT_PATIENCE_SECONDS,
    ConversationSession,
)
from jarvis.services.conversational_engine import ConversationalEngine
from jarvis.settings import DEFAULT_SETTINGS, JarvisSettings
from tests.fakes import make_context

BANNED_DRY_REPLIES = ("não entendi", "nao entendi", "não compreendi", "nao compreendi")


@pytest.fixture
def repo(tmp_path: Path) -> MemoryRepository:
    db = DatabaseConnection(tmp_path / "test_v134.db")
    run_migrations(db.get_connection())
    return MemoryRepository(db)


def _assistant(
    ctx, session: ConversationSession, **overrides: object
) -> Assistant:
    return Assistant(
        ctx=ctx,
        wake_listener=ctx.listener,
        registry=build_registry(),
        user_name="Ken",
        wake_word="jarvis",
        stop_event=threading.Event(),
        session=session,
        **overrides,  # type: ignore[arg-type]
    )


def _spoken(ctx) -> list[str]:
    return list(ctx.speaker.spoken)  # type: ignore[attr-defined]


def _assert_no_dry_reply(spoken: list[str]) -> None:
    for line in spoken:
        lowered = line.lower()
        assert not any(banned in lowered for banned in BANNED_DRY_REPLIES), line


# (a) wake abre sessão de 120s ------------------------------------------------

def test_default_patience_is_120_seconds() -> None:
    assert DEFAULT_PATIENCE_SECONDS == 120.0
    assert ConversationSession().patience_seconds == 120.0
    assert ConversationSession().remaining_patience() == 0.0  # inativa até o wake


def test_patience_configurable_in_settings_with_120_default() -> None:
    assert DEFAULT_SETTINGS["audio_e_microfone"]["ciclo_de_paciencia_segundos"] == 5  # v1.7.0: a conversa espera 5 s e fecha sozinha
    assert JarvisSettings().get_int("audio_e_microfone.ciclo_de_paciencia_segundos") == 5  # v1.7.0: a conversa espera 5 s e fecha sozinha
    session = ConversationSession()
    session.set_patience_seconds(120.0)
    assert session.patience_seconds == 120.0
    session.set_patience_seconds(999.0)  # teto configurável: 300s
    assert session.patience_seconds == 300.0
    session.set_patience_seconds(1.0)  # piso: 2s
    assert session.patience_seconds == 2.0


def test_wake_opens_120s_session_and_shows_active_mode() -> None:
    session = ConversationSession()
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")

    assert session.is_active() is True
    assert session.patience_seconds == 120.0
    assert session.remaining_patience() >= 115.0
    status = ctx.view.statuses[-1]  # type: ignore[attr-defined]
    assert re.match(r"🟢 CONVERSA ATIVA \(\d+s\) // PODE FALAR SEU PEDIDO", status), status


# (b) follow-up sem wake dentro da paciência é respondido ---------------------

def test_follow_up_without_wake_is_answered() -> None:
    session = ConversationSession()
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    assert session.is_active() is True

    assert ast.handle_phrase("me dá um conselho") is Outcome.CONTINUE
    assert session.is_active() is True
    assert len(_spoken(ctx)) >= 2

    # Papo aberto, desabafo e pergunta — tudo é respondido, sem "Jarvis".
    assert ast.handle_phrase("e aí?") is Outcome.CONTINUE
    assert ast.handle_phrase("tô cansado do trabalho") is Outcome.CONTINUE
    assert session.is_active() is True
    _assert_no_dry_reply(_spoken(ctx))


def test_command_after_wake_keeps_conversation_open() -> None:
    """v1.3.4: executar um comando NÃO encerra mais a conversa (antes fechava)."""
    session = ConversationSession()
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    ast.handle_phrase("abrir bloco de notas")
    assert ctx.launcher.launched == ["notepad.exe"]  # type: ignore[attr-defined]
    assert session.is_active() is True
    # E o próximo turno continua sem wake.
    ast.handle_phrase("e agora abre a calculadora")
    assert ctx.launcher.launched == ["notepad.exe", "calc.exe"]  # type: ignore[attr-defined]
    assert session.is_active() is True


# (c) cada turno renova a paciência -------------------------------------------

def test_each_turn_renews_patience() -> None:
    session = ConversationSession(patience_seconds=1.0)
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    assert session.is_active() is True

    # Sem renovação, o wake (aguardando resposta: 1.4x) expiraria em 1.4s.
    time.sleep(0.8)
    ast.handle_phrase("me dá um conselho")  # turno renova a contagem
    assert session.is_active() is True

    time.sleep(0.8)  # 1.6s após o wake: só está vivo porque o turno renovou
    assert session.is_active() is True

    time.sleep(0.5)  # 1.3s após o último turno: paciência de 1s expirou
    assert session.is_active() is False


def test_jarvis_reply_renews_patience() -> None:
    session = ConversationSession(patience_seconds=1.0)
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    time.sleep(0.8)
    # A resposta do Jarvis (via ctx.reply) renova a paciência sozinha.
    ctx.reply("Claro, Ken! Pode falar.")
    time.sleep(0.8)  # 1.6s após o wake, 0.8s após a resposta
    assert session.is_active() is True


# (d) após silêncio além da paciência a sessão fecha e exige wake de novo -----

def test_session_closes_after_silence_and_requires_wake_again() -> None:
    session = ConversationSession(patience_seconds=0.5)
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    assert session.is_active() is True

    time.sleep(0.8)  # silêncio além da paciência (0.5s, 0.7s aguardando)
    assert session.is_active() is False

    # Sem wake, a fala em espera é ignorada (modo estrito).
    spoken_before = len(_spoken(ctx))
    assert ast.handle_phrase("abrir calculadora") is Outcome.CONTINUE
    assert ctx.launcher.launched == []  # type: ignore[attr-defined]
    assert len(_spoken(ctx)) == spoken_before

    # A tela volta para EM ESPERA.
    ast._refresh_mode()
    assert ctx.view.statuses[-1] == 'EM ESPERA // DIGA "JARVIS" PARA ATIVAR'  # type: ignore[attr-defined]

    # Dizer "Jarvis" de novo reabre a conversa.
    ast.handle_phrase("jarvis")
    assert session.is_active() is True
    ast.handle_phrase("abrir calculadora")
    assert ctx.launcher.launched == ["calc.exe"]  # type: ignore[attr-defined]


def test_refresh_mode_updates_countdown_without_spamming() -> None:
    session = ConversationSession(patience_seconds=120.0)
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    ast._refresh_mode()  # primeira sincronização: registra o modo ativo
    statuses_before = len(ctx.view.statuses)  # type: ignore[attr-defined]
    ast._refresh_mode()  # mesmo segundo: não duplica o status
    assert len(ctx.view.statuses) == statuses_before  # type: ignore[attr-defined]
    assert "🟢 CONVERSA ATIVA (" in ctx.view.statuses[-1]  # type: ignore[attr-defined]


# (e) fala vaga/ambígua gera pergunta de clarificação --------------------------

def test_vague_music_request_asks_clarification() -> None:
    session = ConversationSession()
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    ast.handle_phrase("toca aquela música")

    reply = _spoken(ctx)[-1]
    assert "qual música" in reply.lower()
    assert "preferida" in reply.lower()
    assert "?" in reply  # é uma pergunta de volta, não uma afirmação
    _assert_no_dry_reply(_spoken(ctx))
    assert session.is_active() is True
    assert session.get_pending_intent() == "play_media"

    # A resposta isolada vira o complemento do pedido e toca a música.
    ast.handle_phrase("Garota de Ipanema")
    assert any("youtube.com" in url and "Garota" in url for url in ctx.launcher.urls)  # type: ignore[attr-defined]


def test_vague_music_request_mentions_known_favorite(repo: MemoryRepository) -> None:
    session = ConversationSession()
    ctx = make_context(session=session, memory=repo)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    ast.handle_phrase("minha música preferida é Garota de Ipanema")
    assert repo.get_preference("musica_preferida") == "Garota de Ipanema"

    ast.handle_phrase("toca aquela música")
    reply = _spoken(ctx)[-1]
    assert "Garota de Ipanema" in reply
    assert "qual música" in reply.lower()


def test_vague_utterance_asks_clarification_not_dry_reply() -> None:
    session = ConversationSession()
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    for vague in ("isso", "sei lá", "o que"):
        ast.handle_phrase(vague)
        reply = _spoken(ctx)[-1]
        assert "?" in reply, reply  # pergunta de volta, não "não entendi"
        assert session.is_active() is True
    _assert_no_dry_reply(_spoken(ctx))


def test_clarification_for_and_friendly_fallback() -> None:
    question, pending = ConversationalEngine.clarification_for("toca aquela música")
    assert question is not None and "qual música" in question.lower()
    assert pending == "play_media"

    question, _ = ConversationalEngine.clarification_for("toca aquela música no spotify")
    assert question is not None and "qual música" in question.lower()

    # Pedido com título explícito não é ambíguo: sem clarificação.
    assert ConversationalEngine.clarification_for("toca Garota de Ipanema") is None
    assert ConversationalEngine.clarification_for("qual é minha música preferida?") is None

    # O fallback amigável nunca é vazio nem "não entendi" seco.
    for utterance in ("isso", "e aí?", "toca aquela música", "blá blá blá"):
        reply = ConversationalEngine.friendly_fallback(utterance)
        assert reply.strip()
        assert not any(b in reply.lower() for b in BANNED_DRY_REPLIES)


def test_empty_ai_reply_becomes_friendly_fallback() -> None:
    """Se a IA devolver resposta vazia, o registry clarifica em vez de calar."""
    from tests.fakes import FakeAnswers

    class EmptyAnswers(FakeAnswers):
        def interpret_intent(self, utterance: str) -> dict[str, str]:
            return {"action": "chat", "target": "", "reply": ""}

    session = ConversationSession()
    ctx = make_context(session=session, answers=EmptyAnswers())
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    ast.handle_phrase("me conta uma coisa interessante")
    assert _spoken(ctx)[-1].strip()
    _assert_no_dry_reply(_spoken(ctx))
    assert session.is_active() is True


# (f) "tchau" encerra com despedida --------------------------------------------

def test_goodbye_ends_session_with_farewell() -> None:
    session = ConversationSession()
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    assert session.is_active() is True

    assert ast.handle_phrase("tchau") is Outcome.CONTINUE
    assert session.is_active() is False
    assert any(k in _spoken(ctx)[-1].lower() for k in ("combinado", "beleza", "até", "fechado"))

    # Depois do tchau, follow-up sem wake é ignorado.
    spoken_before = len(_spoken(ctx))
    ast.handle_phrase("abrir calculadora")
    assert len(_spoken(ctx)) == spoken_before


def test_explicit_end_conversation_phrase_closes_session() -> None:
    session = ConversationSession()
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    ast.handle_phrase("encerrar conversa")
    assert session.is_active() is False
    assert any(k in _spoken(ctx)[-1].lower() for k in ("combinado", "beleza", "até", "fechado"))


# (g) aprendizado novo é guardado e confirmado ---------------------------------

def test_learning_favorite_song_is_saved_and_confirmed(repo: MemoryRepository) -> None:
    session = ConversationSession()
    ctx = make_context(session=session, memory=repo)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    ast.handle_phrase("minha música preferida é Garota de Ipanema")

    assert repo.get_preference("musica_preferida") == "Garota de Ipanema"
    assert any("Memorizado" in line for line in _spoken(ctx))
    assert session.is_active() is True

    # Dias depois, o Jarvis lembra: a memória persistente responde.
    ast.handle_phrase("qual é minha música preferida?")
    assert "Garota de Ipanema" in _spoken(ctx)[-1]


def test_learning_new_fact_is_saved_and_confirmed(repo: MemoryRepository) -> None:
    session = ConversationSession()
    ctx = make_context(session=session, memory=repo)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    ast.handle_phrase("eu gosto de rock")

    assert any("eu gosto de rock" in fact for fact in repo.get_learned_facts())
    assert any("Anotei" in line for line in _spoken(ctx)), _spoken(ctx)
    _assert_no_dry_reply(_spoken(ctx))


def test_absorb_returns_newly_learned_items(repo: MemoryRepository) -> None:
    learned = repo.absorb_utterance("minha música preferida é Garota de Ipanema")
    assert learned["preferences"] == {"musica_preferida": "Garota de Ipanema"}

    # Repetir o mesmo aprendizado não é "novo": sem confirmação duplicada.
    learned_again = repo.absorb_utterance("minha música preferida é Garota de Ipanema")
    assert learned_again["preferences"] == {}


# (h) roteiro de 5 turnos end-to-end -------------------------------------------

def test_five_turn_conversation_without_repeating_wake() -> None:
    session = ConversationSession()
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    turns = [
        "jarvis",                    # 1. wake
        "me dá um conselho",        # 2. pergunta do Ken
        "tô cansado do trabalho",   # 3. resposta do Ken
        "conta uma piada",          # 4. pedido do Ken
        "e aí?",                     # 5. papo do Ken
    ]
    for turn in turns:
        assert ast.handle_phrase(turn) is Outcome.CONTINUE
        assert session.is_active() is True, turn

    # Um reply por turno, sem repetir "Jarvis" depois do wake.
    assert len(_spoken(ctx)) == 5
    _assert_no_dry_reply(_spoken(ctx))
    # A tela segue mostrando conversa ativa com a contagem.
    assert "🟢 CONVERSA ATIVA (" in ctx.view.statuses[-1]  # type: ignore[attr-defined]


# contexto: histórico da sessão + memória persistente --------------------------

def test_session_history_records_turns_and_feeds_replies() -> None:
    session = ConversationSession()
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    ast.handle_phrase("me dá um conselho")

    history = session.recent_history()
    assert any(t["role"] == "user" and "conselho" in t["content"] for t in history)
    assert any(t["role"] == "assistant" for t in history)
    assert "conselho" in session.history_text()

    # Nova conversa começa com o histórico limpo.
    session.close_dialogue()
    assert session.recent_history() == []
    assert session.history_text() == ""


def test_pending_spotify_intents_resolve_isolated_answer(repo: MemoryRepository) -> None:
    """v1.3.4: 'play_spotify'/'spotify_favorite_song' pendentes resolvem a resposta isolada."""
    session = ConversationSession()
    assert session.resolve_utterance_with_pending("Garota de Ipanema") == "Garota de Ipanema"

    session.mark_interaction(awaiting_answer=True, pending_intent="play_spotify")
    assert session.resolve_utterance_with_pending("Garota de Ipanema") == (
        "tocar Garota de Ipanema no spotify"
    )

    session.mark_interaction(awaiting_answer=True, pending_intent="spotify_favorite_song")
    assert session.resolve_utterance_with_pending("Garota de Ipanema") == (
        "minha música preferida é Garota de Ipanema"
    )
