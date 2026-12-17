"""Testes v1.3.3 — FRENTE B: wake "Jarvis" entendido de qualquer jeito.

Matriz de pronúncias/transcrições (todas disparam wake) e negativas (não
disparam), mais a visibilidade ouvir x entender (linha ``Ouvi: ...`` na
tela/log) e a transcrição do botão "Testar microfone".

Decisões de falso positivo documentadas (ver também jarvis/text_utils.py):
- "java" NÃO é wake: palavra comum (linguagem/café), ratio 0.60 p/ "jarvis"
  e sem /v/ — saiu de WAKE_WORDS.
- "jardim" NÃO é wake: ratio 0.67 passaria no fuzzy 0.65, mas não tem /v/
  (o som central de "Jar-VIS") — o fuzzy 0.65 exige /v/ no token.
- "serviço"/"service" SÓ é wake com gatilho de comando depois dele
  ("serviço abrir calculadora" vale; "serviço de quarto" sozinho, não).
- "já"/"ja" no corretor: só viram "jarvis" com comando junto ("já fechar
  navegador" vale, teste existente; "já cheguei", não).
- "artes"/"árvores"/"jovens"/"larvas" saíram das variantes do corretor:
  "os jovens chegaram" virava wake antes.
- "chave"/"chaves" CONTINUAM wake: é a renderização dominante do STT
  pt-BR para "Jarvis" e os testes existentes exigem — o custo conhecido é
  "pega a chave" disparar; fora do escopo desta frente mudar isso.
"""

from __future__ import annotations

import threading
from unittest.mock import patch

import pytest

from jarvis.assistant import Assistant
from jarvis.commands import Outcome, build_registry
from jarvis.services.conversation_session import ConversationSession
from jarvis.services.speech_corrector import SpeechCorrector
from jarvis.text_utils import (
    diagnose_wake,
    extract_wake_and_command,
    format_heard_line,
    is_wake_word,
)
from tests.fakes import make_context
from tests.test_v130_microphone import _factory, _raw_dgm


# ---------------------------------------------------------------------------
# (1) Matriz de pronúncias/transcrições — todas disparam wake
# ---------------------------------------------------------------------------

WAKE_MATRIX = [
    # (transcrição, comando esperado)
    ("jarvis", ""),
    ("jarviz", ""),
    ("javis", ""),
    ("jar vis", ""),
    ("ja vis", ""),
    ("xavis", ""),
    ("charles", ""),
    ("jarbas", ""),
    ("iarvis", ""),
    ("jharvis", ""),
    ("jarvix", ""),
    ("djarvis", ""),
    ("jarvis abrir calculadora", "abrir calculadora"),
    ("ja vis abrir calculadora", "abrir calculadora"),
    ("jar vis abrir calculadora", "abrir calculadora"),
    ("xa vis abrir calculadora", "abrir calculadora"),
    ("j arvis", ""),
    ("x a vis", ""),
    ("oi jarvis", ""),
    ("oi jarvis abrir calculadora", "abrir calculadora"),
    ("e ai chaves", ""),
    ("já vi", ""),
    ("ja vi abrir youtube", "abrir youtube"),
    ("serviço abrir calculadora", "abrir calculadora"),
]


@pytest.mark.parametrize("utterance,expected_command", WAKE_MATRIX)
def test_wake_matrix_all_fire(utterance: str, expected_command: str) -> None:
    has_wake, cmd = extract_wake_and_command(utterance)
    assert has_wake is True, utterance
    assert cmd == expected_command, utterance


@pytest.mark.parametrize(
    "token",
    ["jarvis", "jarviz", "javis", "xavis", "charles", "jarbas", "iarvis",
     "jharvis", "jarvix", "djarvis"],
)
def test_is_wake_word_matrix(token: str) -> None:
    assert is_wake_word(token) is True


# ---------------------------------------------------------------------------
# (2) Negativas — NÃO disparam wake
# ---------------------------------------------------------------------------

NO_WAKE_MATRIX = [
    "serviço de quarto",
    "servico de quarto",
    "serviço",
    "java",
    "java abrir calculadora",
    "jardim",
    "jardim bonito",
    "abrir calculadora sem wake",
    "oi tudo bem",
]


@pytest.mark.parametrize("utterance", NO_WAKE_MATRIX)
def test_no_wake_matrix(utterance: str) -> None:
    has_wake, cmd = extract_wake_and_command(utterance)
    assert has_wake is False, utterance
    assert cmd == ""


@pytest.mark.parametrize("token", ["java", "jardim", "servico"])
def test_is_wake_word_rejects_common_words(token: str) -> None:
    assert is_wake_word(token) is False


# ---------------------------------------------------------------------------
# (3) Linha "Ouvi:" — formato e motivo
# ---------------------------------------------------------------------------

def test_heard_line_exact_wake() -> None:
    assert format_heard_line("jarvis abrir calculadora") == (
        'Ouvi: "jarvis abrir calculadora" (wake: sim — exato)'
    )


def test_heard_line_approximation() -> None:
    assert format_heard_line("javis") == 'Ouvi "javis" → entendi Jarvis ✓'
    assert format_heard_line("ja vis abrir calculadora") == (
        'Ouvi "ja vis" → entendi Jarvis ✓'
    )
    assert format_heard_line("jar vis") == 'Ouvi "jar vis" → entendi Jarvis ✓'


def test_heard_line_no_wake_with_reason() -> None:
    line = format_heard_line("serviço de quarto")
    assert line.startswith('Ouvi: "serviço de quarto" (wake: não — ')
    assert "servico" in line
    assert format_heard_line("java") == 'Ouvi: "java" (wake: não — sem "jarvis" na frase)'


def test_diagnose_wake_reports_matched_and_reason() -> None:
    diag = diagnose_wake("ja vis abrir calculadora")
    assert diag.has_wake is True
    assert diag.matched == "ja vis"
    assert diag.command == "abrir calculadora"
    assert "juncao" in diag.reason


# ---------------------------------------------------------------------------
# (4) Corretor: condicionais não viram falso positivo
# ---------------------------------------------------------------------------

def test_corrector_conditional_variants() -> None:
    corrector = SpeechCorrector()
    # Teste existente: "já" + comando vale.
    assert corrector.repair_wake_word("já fechar navegador").startswith("jarvis")
    assert corrector.repair_wake_word("serviço abrir calculadora").startswith("jarvis")
    # Mas sozinhos / em frase comum, NÃO viram wake.
    assert "jarvis" not in corrector.repair_wake_word("já cheguei")
    assert "jarvis" not in corrector.repair_wake_word("serviço de quarto")
    assert "jarvis" not in corrector.repair_wake_word("os jovens chegaram")
    assert "jarvis" not in corrector.repair_wake_word("as árvores caíram")


def test_corrector_full_pipeline_keeps_no_wake() -> None:
    corrector = SpeechCorrector()
    assert "jarvis" not in corrector.correct("serviço de quarto")
    assert "jarvis" not in corrector.correct("java é legal")


# ---------------------------------------------------------------------------
# (5) Assistant: toda transcrição aparece na tela/log, com ou sem wake
# ---------------------------------------------------------------------------

def _assistant(**overrides: object) -> tuple[Assistant, object, ConversationSession]:
    session = ConversationSession(timeout_seconds=30.0)
    ctx = make_context(session=session, **overrides)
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
    return ast, ctx, session


def test_assistant_shows_heard_line_for_approximate_wake() -> None:
    ast, ctx, session = _assistant()
    assert ast.handle_phrase("javis") is Outcome.CONTINUE
    assert ctx.view.heard == ['Ouvi "javis" → entendi Jarvis ✓']
    assert session.is_active() is True


def test_assistant_shows_heard_line_without_wake_in_standby() -> None:
    ast, ctx, session = _assistant()
    assert ast.handle_phrase("serviço de quarto") is Outcome.CONTINUE
    assert len(ctx.view.heard) == 1
    assert ctx.view.heard[0].startswith('Ouvi: "serviço de quarto" (wake: não — ')
    assert session.is_active() is False


def test_assistant_rejects_common_words_end_to_end() -> None:
    # "jardim" furava o negativo pelo fuzzy do PhoneticEngine ("jardim" ~
    # "jardis" -> "jarvis"); o fuzzy p/ "jarvis" foi desligado (v1.3.3).
    ast, ctx, session = _assistant()
    assert ast.handle_phrase("jardim bonito") is Outcome.CONTINUE
    assert session.is_active() is False
    assert ctx.view.heard[0].startswith('Ouvi: "jardim bonito" (wake: não — ')
    ast2, _ctx2, session2 = _assistant()
    assert ast2.handle_phrase("java é legal") is Outcome.CONTINUE
    assert session2.is_active() is False


def test_assistant_shows_heard_line_for_split_wake_with_command() -> None:
    ast, ctx, session = _assistant()
    assert ast.handle_phrase("ja vis") is Outcome.CONTINUE
    assert ctx.view.heard == ['Ouvi "ja vis" → entendi Jarvis ✓']
    assert session.is_active() is True


def test_assistant_heard_line_logged(caplog: pytest.LogCaptureFixture) -> None:
    import logging

    ast, _ctx, _session = _assistant()
    with caplog.at_level(logging.INFO, logger="jarvis.assistant"):
        ast.handle_phrase("jardim bonito")
    assert any('Ouvi: "jardim bonito" (wake: não' in rec.message for rec in caplog.records)


# ---------------------------------------------------------------------------
# (6) Botão "Testar microfone": mostra a transcrição do que foi falado
# ---------------------------------------------------------------------------

def _listener(**kwargs: object):
    from jarvis.speech.listener import GoogleSpeechListener

    with patch("jarvis.speech.listener.list_input_devices", return_value=_raw_dgm()):
        return GoogleSpeechListener(language="pt-BR", **kwargs)


def test_mic_speech_test_transcribes_what_was_said(monkeypatch: pytest.MonkeyPatch) -> None:
    listener = _listener(
        device_index=2,
        pa_factory=_factory(amplitude=6000),
        on_volume=lambda *a: None,
    )
    try:
        # Dublê do transcriber: sem rede, devolve o que "foi falado".
        monkeypatch.setattr(
            listener._transcriber, "transcribe", lambda audio: ("jarvis", "pt")
        )
        heard, _peak, verdict = listener.mic_speech_test(seconds=0.5, transcribe=True)
        assert heard is True
        assert 'Você disse: "jarvis"' in verdict
        assert listener.last_mic_test_transcription == "jarvis"
        assert verdict.startswith("Ouvindo você")
    finally:
        listener.close()


def test_mic_speech_test_without_transcribe_unchanged() -> None:
    listener = _listener(
        device_index=2,
        pa_factory=_factory(amplitude=6000),
        on_volume=lambda *a: None,
    )
    try:
        heard, _peak, verdict = listener.mic_speech_test(seconds=0.5)
        assert heard is True
        assert "Você disse:" not in verdict
        assert listener.last_mic_test_transcription is None
    finally:
        listener.close()


def test_mic_speech_test_silence_transcribes_nothing() -> None:
    listener = _listener(device_index=2, pa_factory=_factory(amplitude=0))
    try:
        heard, _peak, verdict = listener.mic_speech_test(seconds=0.5, transcribe=True)
        assert heard is False
        assert "Você disse:" not in verdict
        assert listener.last_mic_test_transcription is None
    finally:
        listener.close()
