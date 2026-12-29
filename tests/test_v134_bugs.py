"""Testes v1.3.4 (Frente C) — caça a bugs no caminho principal + melhorias.

Cobre cada bug corrigido pela Frente C e cada melhoria implementada por ela:

- gatilhos por substring ("cancela o timer" fechava a conversa; "parece
  bom"/"parabéns" paravam o Jarvis) — fechar, retomar e interromper agora
  exigem a frase inteira;
- "Jarvis, continua" reabre a conversa expirada, com o histórico;
- resumo da conversa guardado na memória (e no painel, via Supabase);
- memória vazando no motor compartilhado do LocalStarkBrain;
- conta gigante derrubando o turno (limite de dígitos do int);
- handler de comando que explode matando o turno;
- transcriber: dict com None virando "None" e modo de idioma inválido;
- `except: pass` silencioso no caminho principal agora logado (tela que
  falha, callback de volume que falha, thread que não sobe).
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

import pytest

from jarvis.assistant import CLOSE_REPLY, Assistant
from jarvis.commands import Command, CommandContext, CommandRegistry, Outcome, build_registry
from jarvis.database.connection import DatabaseConnection
from jarvis.database.migrations import run_migrations
from jarvis.repositories.memory_repository import MemoryRepository
from jarvis.services.barge_in_listener import BargeInListener
from jarvis.services.conversation_session import ConversationSession
from jarvis.services.local_brain import LocalStarkBrain
from jarvis.services import local_brain as local_brain_module
from jarvis.speech.listener import GoogleSpeechListener
from jarvis.speech.transcriber import MultiEngineTranscriber, unpack_transcription
from jarvis.text_utils import matches_trigger_phrase
from tests.fakes import FakeView, make_context

import speech_recognition as sr


@pytest.fixture
def repo(tmp_path: Path) -> MemoryRepository:
    db = DatabaseConnection(tmp_path / "test_v134_bugs.db")
    run_migrations(db.get_connection())
    return MemoryRepository(db)


def _assistant(ctx, session: ConversationSession, **overrides: object) -> Assistant:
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


# (1) Gatilhos por substring --------------------------------------------------

def test_close_phrase_needs_whole_phrase() -> None:
    session = ConversationSession()
    assert session.is_close_phrase("tchau")
    assert session.is_close_phrase("cancela")
    assert session.is_close_phrase("é só isso")
    assert session.is_close_phrase("jarvis, tchau")
    # Comando, não despedida: não pode fechar a conversa.
    assert not session.is_close_phrase("cancela o timer")
    assert not session.is_close_phrase("cancela o alarme")
    assert not session.is_close_phrase("encerrar o chrome")


def test_cancel_timer_does_not_close_active_session() -> None:
    session = ConversationSession()
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    assert session.is_active() is True

    ast.handle_phrase("cancela o timer")
    assert session.is_active() is True
    assert CLOSE_REPLY not in _spoken(ctx)


def test_stop_phrase_needs_whole_phrase() -> None:
    barge = BargeInListener()
    assert barge.is_stop_phrase("pare")
    assert barge.is_stop_phrase("pare de falar")
    assert barge.is_stop_phrase("jarvis pare")
    assert barge.is_stop_phrase("cancela")
    # Palavras que CONTÊM o gatilho não param o Jarvis.
    assert not barge.is_stop_phrase("parece bom")
    assert not barge.is_stop_phrase("parabéns")
    assert not barge.is_stop_phrase("cancela o timer")
    assert not barge.is_stop_phrase("para o carro")
    assert not barge.is_stop_phrase("chegada")


def test_matches_trigger_phrase_helper() -> None:
    assert matches_trigger_phrase("tchau", ("tchau", "obrigado"))
    assert not matches_trigger_phrase("tchauzinho", ("tchau",))
    assert not matches_trigger_phrase("", ("tchau",))


def test_resume_phrase_needs_whole_phrase() -> None:
    assert ConversationSession.is_resume_phrase("continua")
    assert ConversationSession.is_resume_phrase("jarvis continua")
    assert ConversationSession.is_resume_phrase("ainda estou aqui")
    assert not ConversationSession.is_resume_phrase("continua o download")
    assert not ConversationSession.is_resume_phrase("continua a música")


# (2) "Jarvis, continua" ------------------------------------------------------

def test_session_resume_restores_history_after_expiry() -> None:
    session = ConversationSession(patience_seconds=0.5)
    session.start_dialogue(awaiting_answer=True)
    session.add_turn("user", "me dá um conselho")
    session.add_turn("assistant", "Claro, Ken.")

    time.sleep(0.8)
    assert session.is_active() is False
    assert session.recent_history() == []
    assert session.has_previous_conversation() is True
    assert session.last_topic() == "me dá um conselho"

    assert session.resume() is True
    assert session.is_active() is True
    assert any(t["content"] == "me dá um conselho" for t in session.recent_history())


def test_session_resume_without_previous_conversation_is_false() -> None:
    session = ConversationSession()
    assert session.has_previous_conversation() is False
    assert session.resume() is False
    assert session.is_active() is False


def test_close_dialogue_keeps_snapshot_for_resume() -> None:
    session = ConversationSession()
    session.start_dialogue(awaiting_answer=True)
    session.add_turn("user", "oi")
    session.close_dialogue()
    assert session.recent_history() == []
    assert session.has_previous_conversation() is True
    assert session.resume() is True


def test_assistant_resume_after_expiry_keeps_context() -> None:
    session = ConversationSession(patience_seconds=0.5)
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    ast.handle_phrase("me dá um conselho")
    assert session.is_active() is True

    time.sleep(0.8)
    assert session.is_active() is False

    ast.handle_phrase("continua")
    assert session.is_active() is True
    assert "Voltei" in _spoken(ctx)[-1]
    assert "conselho" in _spoken(ctx)[-1]
    assert any(t["content"] == "me dá um conselho" for t in session.recent_history())


def test_assistant_resume_with_wake_word() -> None:
    session = ConversationSession(patience_seconds=0.5)
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    ast.handle_phrase("me dá um conselho")
    time.sleep(0.8)

    ast.handle_phrase("jarvis continua")
    assert session.is_active() is True
    assert "Voltei" in _spoken(ctx)[-1]


def test_continua_without_previous_conversation_is_ignored() -> None:
    session = ConversationSession()
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    spoken_before = len(_spoken(ctx))
    ast.handle_phrase("continua")
    assert session.is_active() is False
    assert len(_spoken(ctx)) == spoken_before


def test_continua_download_after_expiry_is_ignored() -> None:
    session = ConversationSession(patience_seconds=0.5)
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    ast.handle_phrase("me dá um conselho")
    time.sleep(0.8)

    spoken_before = len(_spoken(ctx))
    ast.handle_phrase("continua o download")
    assert session.is_active() is False
    assert len(_spoken(ctx)) == spoken_before


def test_continua_inside_active_session_is_just_a_follow_up() -> None:
    session = ConversationSession()
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    ast.handle_phrase("continua")
    assert session.is_active() is True
    assert "Voltei" not in _spoken(ctx)[-1]


# (3) Resumo da conversa no painel -------------------------------------------

def test_goodbye_publishes_conversation_summary(repo: MemoryRepository) -> None:
    session = ConversationSession()
    ctx = make_context(session=session, memory=repo)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    ast.handle_phrase("minha música preferida é Garota de Ipanema")
    ast.handle_phrase("tchau")

    assert any(k in _spoken(ctx)[-1].lower() for k in ("combinado", "beleza", "até", "fechado"))
    summary = repo.get_memory("resumo_ultima_conversa")
    assert summary is not None
    assert "Garota de Ipanema" in summary
    assert "trocas" in summary


def test_silence_expiry_publishes_summary(repo: MemoryRepository) -> None:
    session = ConversationSession(patience_seconds=0.5)
    ctx = make_context(session=session, memory=repo)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    ast.handle_phrase("me dá um conselho")
    ast._refresh_mode()  # marca o modo ativo
    assert session.is_active() is True

    time.sleep(0.8)
    ast._refresh_mode()  # transição ativo -> espera publica o resumo

    summary = repo.get_memory("resumo_ultima_conversa")
    assert summary is not None
    assert "conselho" in summary


def test_summary_not_published_twice_for_same_conversation(repo: MemoryRepository) -> None:
    calls: list[tuple[str, str, str]] = []

    class FakeSync:
        def sync_memory_async(self, key: str, value: str, category: str = "general") -> None:
            calls.append((key, value, category))

        def push_event_async(self, tipo: str, texto: str = "") -> None:
            calls.append(("__event__", tipo, texto))

    db_repo = MemoryRepository(repo._db, cloud_sync=FakeSync())
    session = ConversationSession(patience_seconds=0.5)
    ctx = make_context(session=session, memory=db_repo)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    ast.handle_phrase("me dá um conselho")
    ast._refresh_mode()
    ast.handle_phrase("tchau")
    time.sleep(0.8)
    ast._refresh_mode()

    summaries = [c for c in calls if c[0] == "resumo_ultima_conversa"]
    assert len(summaries) == 1
    assert summaries[0][2] == "resumo_conversa"


def test_save_conversation_summary_uses_supabase_contract(repo: MemoryRepository) -> None:
    memories: list[tuple[str, str, str]] = []
    events: list[tuple[str, str]] = []

    class FakeSync:
        def sync_memory_async(self, key: str, value: str, category: str = "general") -> None:
            memories.append((key, value, category))

        def push_event_async(self, tipo: str, texto: str = "") -> None:
            events.append((tipo, texto))

    db_repo = MemoryRepository(repo._db, cloud_sync=FakeSync())
    db_repo.save_conversation_summary("Conversa com 2 trocas.")
    assert memories == [("resumo_ultima_conversa", "Conversa com 2 trocas.", "resumo_conversa")]
    assert events == [("resumo_conversa", "Conversa com 2 trocas.")]
    # Resumo vazio não faz nada.
    db_repo.save_conversation_summary("   ")
    assert len(memories) == 1


def test_summary_without_memory_is_noop() -> None:
    session = ConversationSession()
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)
    ast.handle_phrase("jarvis")
    ast.handle_phrase("tchau")
    assert any(k in _spoken(ctx)[-1].lower() for k in ("combinado", "beleza", "até", "fechado"))


# (4) Memória vazando no motor compartilhado -----------------------------------

def test_local_brain_does_not_leak_memory_into_shared_engine(repo: MemoryRepository) -> None:
    repo.set_preference("musica_preferida", "Garota de Ipanema")
    assert local_brain_module._conversational._memory is None

    result = LocalStarkBrain.resolve_intent("qual é a minha música preferida?", memory=repo)
    assert result["action"] == "chat"

    # A chamada com memória não pode grudar a memória no motor compartilhado.
    assert local_brain_module._conversational._memory is None
    assert local_brain_module._conversational.memory_context() == ""


def test_local_brain_giant_number_does_not_kill_turn() -> None:
    huge = "9" * 5000
    result = LocalStarkBrain.resolve_intent(f"quanto é {huge} mais 1")
    assert result["action"] == "chat"
    assert isinstance(result["reply"], str) and result["reply"]


def test_local_brain_small_math_still_works() -> None:
    result = LocalStarkBrain.resolve_intent("quanto é 40 mais 2")
    assert result["reply"] == "O resultado é 42, Ken."


# (5) Handler de comando que explode -------------------------------------------

def test_dispatch_handler_error_becomes_friendly_reply() -> None:
    def _boom(ctx: CommandContext, _utterance: str) -> Outcome:
        raise RuntimeError("pane no handler")

    registry = CommandRegistry()
    registry.register(Command(name="boom", triggers=("explode",), handler=_boom))
    ctx = make_context()

    outcome = registry.dispatch(ctx, "explode")
    assert outcome is Outcome.CONTINUE
    assert "probleminha" in _spoken(ctx)[-1]


# (6) Transcriber ---------------------------------------------------------------

def test_unpack_transcription_dict_with_none_values() -> None:
    assert unpack_transcription({"text": None, "lang": None}) == ("", "pt")
    assert unpack_transcription({"text": "oi jarvis"}) == ("oi jarvis", "pt")
    assert unpack_transcription({"text": "oi", "lang": None}) == ("oi", "pt")
    assert unpack_transcription((None, None)) == ("", "pt")
    assert unpack_transcription(None) == ("", "pt")


def test_set_language_mode_invalid_code_is_ignored() -> None:
    transcriber = MultiEngineTranscriber(sr.Recognizer())
    assert transcriber.selected_lang_mode == "pt"
    transcriber.set_language_mode(None)  # type: ignore[arg-type]
    transcriber.set_language_mode("")
    assert transcriber.selected_lang_mode == "pt"
    transcriber.set_language_mode("en-US")
    assert transcriber.selected_lang_mode == "en"


# (7) `except: pass` silencioso agora logado ------------------------------------

class _RaisingView(FakeView):
    """Tela que falha ao mostrar o 'Ouvi:' — a conversa não pode morrer."""

    def show_heard(self, line: str) -> None:
        raise RuntimeError("tela fora do ar")


def test_heard_line_failure_is_logged_not_swallowed(caplog: pytest.LogCaptureFixture) -> None:
    session = ConversationSession()
    ctx = make_context(session=session, view=_RaisingView())
    ast = _assistant(ctx, session)
    with caplog.at_level(logging.DEBUG, logger="jarvis.assistant"):
        outcome = ast.handle_phrase("jarvis")
    assert outcome is Outcome.CONTINUE
    assert "Falha ao mostrar 'Ouvi:'" in caplog.text


def test_volume_callback_failure_is_logged_not_swallowed(caplog: pytest.LogCaptureFixture) -> None:
    def _boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("callback de volume quebrou")

    listener = GoogleSpeechListener(language="pt-BR", on_volume=_boom)
    try:
        with caplog.at_level(logging.DEBUG, logger="jarvis.speech.listener"):
            listener._publish_volume(0.5, 100, 10, 50, True)
            listener._publish_volume_throttled(0.5)
        assert "Callback de volume" in caplog.text
    finally:
        listener.close()


class _BoomThread:
    """threading.Thread que nunca sobe — a persistência não pode matar o turno."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        pass

    def start(self) -> None:
        raise RuntimeError("sem threads")


def test_thread_start_failure_does_not_kill_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    session = ConversationSession()
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)
    monkeypatch.setattr(threading, "Thread", _BoomThread)

    outcome = ast.handle_phrase("jarvis")
    assert outcome is Outcome.CONTINUE
    assert _spoken(ctx)
