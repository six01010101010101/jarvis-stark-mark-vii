"""Testes TDD do modo silencioso por voz ('Jarvis Stop' pausa e 'Jarvis Open' reativa)."""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.assistant import Assistant
from jarvis.commands import Outcome, build_registry
from jarvis.services import esfera_ponte, persona, sleep_mode as sm
from jarvis.services.conversation_session import ConversationSession
from jarvis.services.speech_corrector import SpeechCorrector
from tests.fakes import make_context


@pytest.mark.parametrize("phrase", [
    "Jarvis Stop",
    "jarvis, stop!",
    "stop jarvis",
    "oi jarvis stop",
    "Javis stop",
    "jarvis estop",
    "jarvis parar de ouvir",
    "jarvis modo silêncio",
])
def test_is_sleep_command_recognizes_stop_and_variants(phrase: str) -> None:
    assert sm.is_sleep_command(phrase) is True


@pytest.mark.parametrize("phrase", [
    "Jarvis, o que é stop loss?",
    "Jarvis pare",
    "pare de falar",
    "eu disse stop para o cachorro",
    "Jarvis abre o spotify",
    "Jarvis Open",
])
def test_is_sleep_command_rejects_unrelated_phrases(phrase: str) -> None:
    assert sm.is_sleep_command(phrase) is False


@pytest.mark.parametrize("phrase", [
    "Jarvis Open",
    "jarvis, open!",
    "open jarvis",
    "oi jarvis open",
    "Javis open",
    "jarvis Javis open",
    "jarvis opem",
    "jarvis voltar a ouvir",
    "jarvis pode ouvir",
])
def test_is_open_command_recognizes_open_and_variants(phrase: str) -> None:
    assert sm.is_open_command(phrase) is True


@pytest.mark.parametrize("phrase", [
    "Jarvis",
    "Jarvis que horas são",
    "Jarvis abre o Open WebUI",
    "open the door",
    "Jarvis Stop",
])
def test_is_open_command_rejects_unrelated_phrases(phrase: str) -> None:
    assert sm.is_open_command(phrase) is False


def test_assistant_stop_silences_everything_until_open() -> None:
    session = ConversationSession(timeout_seconds=30.0)
    ctx = make_context(session=session)
    ast = Assistant(
        ctx=ctx,
        wake_listener=ctx.listener,
        registry=build_registry(),
        user_name="Ken",
        wake_word="jarvis",
        stop_event=threading.Event(),
        corrector=SpeechCorrector(),
        session=session,
    )

    # 1. Ativa conversa e depois manda 'Jarvis Stop' -> confirma uma vez e entra em pausa.
    ast.handle_phrase("Jarvis")
    assert ast.is_sleeping is False
    before_count = len(ctx.speaker.spoken)  # type: ignore[attr-defined]
    assert ast.handle_phrase("Jarvis Stop") is Outcome.CONTINUE
    assert ast.is_sleeping is True
    assert session.is_active() is False
    assert len(ctx.speaker.spoken) == before_count + 1  # type: ignore[attr-defined]
    assert "Jarvis Open" in ctx.speaker.spoken[-1]  # type: ignore[attr-defined]

    # 2. Enquanto pausado, ignora 100% de conversas, comandos e até "Jarvis"!
    paused_spoken_count = len(ctx.speaker.spoken)  # type: ignore[attr-defined]
    for ignored in (
        "oi amigo tudo bem com você",
        "Jarvis",
        "Jarvis abrir calculadora",
        "Jarvis que horas são",
        "Jarvis Stop",
    ):
        assert ast.handle_phrase(ignored) is Outcome.CONTINUE
    assert ast.is_sleeping is True
    assert len(ctx.speaker.spoken) == paused_spoken_count  # type: ignore[attr-defined]
    assert ctx.launcher.launched == []  # type: ignore[attr-defined]

    # 3. 'Jarvis Open' desperta e volta a executar comandos normalmente!
    assert ast.handle_phrase("Jarvis Open") is Outcome.CONTINUE
    assert ast.is_sleeping is False
    assert session.is_active() is True
    assert "escuta" in ctx.speaker.spoken[-1].lower()  # type: ignore[attr-defined]

    assert ast.handle_phrase("abrir calculadora") is Outcome.CONTINUE
    assert ctx.launcher.launched == ["calc.exe"]  # type: ignore[attr-defined]


def test_jarvis_pare_still_interrupts_without_sleeping() -> None:
    session = ConversationSession(timeout_seconds=30.0)
    ctx = make_context(session=session)
    ast = Assistant(
        ctx=ctx,
        wake_listener=ctx.listener,
        registry=build_registry(),
        user_name="Ken",
        wake_word="jarvis",
        stop_event=threading.Event(),
        session=session,
    )
    ast.handle_phrase("Jarvis")
    ast.handle_phrase("Jarvis pare")
    assert ast.is_sleeping is False
    assert session.is_active() is False


def test_esfera_ponte_and_cache_reflect_paused_mode() -> None:
    cached = set(persona.frases_prontas())
    assert sm.SLEEP_CONFIRM_REPLY in cached
    assert sm.OPEN_CONFIRM_REPLY in cached

    fake_assistant = SimpleNamespace(is_sleeping=True)
    app = SimpleNamespace(
        _window=SimpleNamespace(is_speaking=False),
        _assistant=fake_assistant,
        _thread=None,
        _session=None,
        _speaker=None,
    )
    ponte = esfera_ponte.EsferaPonte(app)
    assert ponte._calcular_estado() == "pausado"
    fake_assistant.is_sleeping = False
    assert ponte._calcular_estado() == "espera"

    js = (Path(__file__).resolve().parents[1] / "jarvis" / "web_esfera" / "app.js").read_text(encoding="utf-8")
    assert "pausado" in js and "Jarvis Open" in js
