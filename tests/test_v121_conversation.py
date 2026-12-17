"""Testes v1.2.1: conversa como amigo, memória que absorve e lembra.

Wake -> conversa aberta para follow-up; toda fala (comando incluso) entra
na memória episódica com extração de fatos/preferências; conselho, piada e
sentimento roteiam para conversa; o prompt do Gemini leva o contexto de
memória; offline continua amigo, sem repetir a mesma resposta.
"""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.assistant import Assistant
from jarvis.commands import build_registry
from jarvis.commands.registry import Outcome
from jarvis.database.connection import DatabaseConnection
from jarvis.database.migrations import run_migrations
from jarvis.repositories.memory_repository import MemoryRepository
from jarvis.services.conversation_session import ConversationSession
from jarvis.services.conversational_engine import ConversationalEngine
from jarvis.services.local_brain import LocalStarkBrain
from tests.fakes import make_context


@pytest.fixture
def repo(tmp_path: Path) -> MemoryRepository:
    db = DatabaseConnection(tmp_path / "test_v121.db")
    run_migrations(db.get_connection())
    return MemoryRepository(db)


def _assistant(ctx, session: ConversationSession) -> Assistant:
    return Assistant(
        ctx=ctx,
        wake_listener=ctx.listener,
        registry=build_registry(),
        user_name="Ken",
        wake_word="jarvis",
        stop_event=threading.Event(),
        session=session,
    )


def test_wake_greeting_by_name_and_conversation_stays_open(repo: MemoryRepository) -> None:
    session = ConversationSession(timeout_seconds=30.0)
    ctx = make_context(session=session, memory=repo)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis")
    assert "Ken" in ctx.speaker.spoken[-1]  # type: ignore[attr-defined]
    assert session.is_active()

    # Follow-up sem repetir "Jarvis": conversa continua aberta depois.
    ast.handle_phrase("me dá um conselho")
    assert session.is_active()
    ast.handle_phrase("conta uma piada")
    assert session.is_active()
    assert "piada" not in ctx.speaker.spoken[-1].lower() or "outra" in ctx.speaker.spoken[-1].lower()  # type: ignore[attr-defined]


def test_every_utterance_absorbed_including_commands(repo: MemoryRepository) -> None:
    session = ConversationSession(timeout_seconds=30.0)
    ctx = make_context(session=session, memory=repo)
    ast = _assistant(ctx, session)

    ast.handle_phrase("jarvis, minha música preferida é Chuva de Arroz")
    ast.handle_phrase("jarvis, abrir calculadora")

    episodic = repo.get_recent_episodic_context(limit=20)
    user_texts = [turn["content"] for turn in episodic if turn["role"] == "user"]
    assert any("chuva de arroz" in text.lower() for text in user_texts)
    assert any("calculadora" in text for text in user_texts)  # comando também absorvido
    assert (repo.get_preference("musica_preferida") or "").lower() == "chuva de arroz"
    assert ctx.launcher.launched == ["calc.exe"]  # type: ignore[attr-defined]


def test_advice_and_emotion_route_conversationally() -> None:
    for phrase in (
        "me dá um conselho",
        "o que você acha disso",
        "estou triste hoje",
        "estou cansado",
        "vamos conversar",
    ):
        intent = LocalStarkBrain.resolve_intent(phrase)
        assert intent["action"] == "chat", phrase
        assert intent["reply"].strip(), phrase
        assert "não compreendi" not in intent["reply"].lower()


def test_joke_intent_and_no_repeat() -> None:
    session = ConversationSession(timeout_seconds=30.0)
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)
    ast.handle_phrase("jarvis, conta uma piada")
    first = ctx.speaker.spoken[-1]  # type: ignore[attr-defined]
    ast.handle_phrase("outra piada")
    second = ctx.speaker.spoken[-1]  # type: ignore[attr-defined]
    assert first != second
    assert session.is_active()  # piada não mata a conversa


def test_real_command_still_dispatches_as_command(repo: MemoryRepository) -> None:
    session = ConversationSession(timeout_seconds=30.0)
    ctx = make_context(session=session, memory=repo)
    ast = _assistant(ctx, session)
    assert ast.handle_phrase("jarvis, abrir bloco de notas") is Outcome.CONTINUE
    assert ctx.launcher.launched == ["notepad.exe"]  # type: ignore[attr-defined]


def test_conversational_prompt_includes_memory_context(repo: MemoryRepository) -> None:
    repo.absorb_utterance("minha música preferida é Chuva de Arroz")
    repo.save_episodic_turn("estou trabalhando no Jarvis", "Boa, Ken!")

    prompts: list[str] = []

    class FakeModels:
        def generate_content(self, model, contents, config=None):
            prompts.append(contents)
            return SimpleNamespace(text="Lembro sim, Ken! Quer ouvir Chuva de Arroz?")

    fake_client = SimpleNamespace(models=FakeModels())
    engine = ConversationalEngine(client=fake_client, memory=repo)  # type: ignore[arg-type]
    engine._supplier = SimpleNamespace(query_knowledge=lambda *a, **k: None)  # type: ignore[assignment]

    reply = engine.generate_reply("você lembra da minha música preferida?")
    assert "Chuva de Arroz" in reply
    assert prompts, "Gemini deveria ter sido chamado"
    assert "Chuva de Arroz" in prompts[0]  # preferência no prompt
    assert "trabalhando no Jarvis" in prompts[0]  # conversa recente no prompt


def test_offline_fallback_variety_no_identical_repeat() -> None:
    engine = ConversationalEngine()  # sem cliente: offline
    engine._supplier = SimpleNamespace(query_knowledge=lambda *a, **k: None)  # type: ignore[assignment]

    advice = [engine.generate_reply("me dá um conselho") for _ in range(4)]
    assert all(advice)
    assert all(a != b for a, b in zip(advice, advice[1:]))

    jokes = [engine.generate_reply("conta uma piada") for _ in range(3)]
    assert all(a != b for a, b in zip(jokes, jokes[1:]))

    empathy = [engine.generate_reply("estou triste") for _ in range(3)]
    assert all(empathy)
    assert all(a != b for a, b in zip(empathy, empathy[1:]))


def test_memory_context_builder(repo: MemoryRepository) -> None:
    repo.absorb_utterance("eu gosto de programar de madrugada")
    repo.set_preference("musica_preferida", "Chuva de Arroz")
    context = repo.build_memory_context()
    assert "Chuva de Arroz" in context
    assert "programar de madrugada" in context
