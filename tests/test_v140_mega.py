"""Regressões da MEGA ATUALIZAÇÃO v1.4.0.

Cada teste trava uma causa raiz corrigida nesta versão:
(1) gatilhos de comando por substring ("parece bom" parava o Jarvis);
(2) "jarvis" no meio da frase virava wake e cortava o pedido;
(3) Claude Code: variações do STT, nome de arquivo falado, n8n desligado;
(4) memória compartilhada: fallback local sem n8n e filtro de segredos;
(5) microfone preferido (DGM) e padrão virtual/mixagem ignorado;
(6) reservas locais de IA e espera do Gemini após falha de rede;
(7) log com rotação; listener fecha o microfone; "Jarvis" de novo na
    conversa não apaga o histórico.
"""

from __future__ import annotations

import io
import json
import threading
import urllib.error
from pathlib import Path

import pytest

from jarvis.assistant import Assistant
from jarvis.commands import build_registry
from jarvis.commands.claude_commands import extrair_tarefa, reconstruir_nome_arquivo
from jarvis.commands.shared_memory_commands import extrair_memoria
from jarvis.services.ai_providers import FreeAIProviders
from jarvis.services.claude_code_service import (
    BRIDGE_OFF_MESSAGE,
    N8N_OFF_MESSAGE,
    ClaudeCodeService,
    open_virtual_office,
)
from jarvis.services.conversation_session import ConversationSession
from jarvis.services import shared_memory
from jarvis.speech.audio_stream import AudioDeviceInfo, resolve_startup_device
from jarvis.text_utils import diagnose_wake
from tests.fakes import FakeView, make_context


def _find(text: str) -> str | None:
    cmd = build_registry().find(text)
    return cmd.name if cmd else None


# (1) gatilhos por palavra inteira --------------------------------------------

@pytest.mark.parametrize("phrase", ["parece bom", "parabens pelo jogo", "manda para o claude code criar um site"])
def test_stop_never_fires_inside_other_words_or_sentences(phrase: str) -> None:
    assert _find(phrase) != "stop_speech"


@pytest.mark.parametrize("phrase", ["pare", "jarvis pare", "para de falar", "cala a boca", "pare jarvis por favor"])
def test_stop_still_fires_for_the_whole_stop_phrase(phrase: str) -> None:
    assert _find(phrase) == "stop_speech"


def test_media_pause_instead_of_youtube() -> None:
    assert _find("para de tocar a musica") == "media_play_pause"
    assert _find("pausa a musica") == "media_play_pause"


def test_math_needs_numbers() -> None:
    assert _find("as vezes fico triste") != "matematica"
    assert _find("quanto esta o dolar") != "matematica"
    assert _find("quanto e 2 vezes 3") == "matematica"


def test_date_and_office_variants() -> None:
    assert _find("qual a data de hoje") == "data"
    assert _find("abrir escritorio virtual") == "abrir_escritorio_virtual"


# (2) "jarvis" no meio da frase ------------------------------------------------

def test_mid_phrase_wake_keeps_the_whole_request() -> None:
    diag = diagnose_wake("manda pro claude code criar um arquivo teste jarvis txt")
    assert diag.has_wake is True
    assert diag.leading is False
    assert diag.command.startswith("manda pro claude code criar um arquivo teste")


def test_leading_wake_still_strips_the_name() -> None:
    diag = diagnose_wake("jarvis que horas sao")
    assert diag.leading is True
    assert diag.command == "que horas sao"


def _assistant(ctx, session: ConversationSession) -> Assistant:
    return Assistant(
        ctx=ctx, wake_listener=ctx.listener, registry=build_registry(), user_name="Ken",
        wake_word="jarvis", stop_event=threading.Event(), session=session,
    )


def test_in_conversation_jarvis_inside_filename_goes_to_claude_code(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(ClaudeCodeService, "diagnose", lambda self: None)
    monkeypatch.setattr(ClaudeCodeService, "delegar", lambda self, tarefa, projeto="x": calls.append(tarefa) or "ok")
    session = ConversationSession()
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)
    ast.handle_phrase("jarvis")
    ast.handle_phrase("manda pro claude code criar um arquivo teste jarvis txt")
    for thread in threading.enumerate():
        if thread.name == "jarvis-claude-code":
            thread.join(timeout=2)
    assert calls == ["criar um arquivo teste-jarvis.txt"]


def test_saying_jarvis_again_keeps_conversation_history() -> None:
    session = ConversationSession()
    ctx = make_context(session=session)
    ast = _assistant(ctx, session)
    ast.handle_phrase("jarvis")
    ast.handle_phrase("me conta uma piada")
    before = [t["content"] for t in session.recent_history(limit=12) if t["role"] == "user"]
    ast.handle_phrase("jarvis")
    after = [t["content"] for t in session.recent_history(limit=12) if t["role"] == "user"]
    assert before and after[: len(before)] == before


# (3) Claude Code ----------------------------------------------------------------

@pytest.mark.parametrize("phrase,expected", [
    ("manda pro Claude Code criar um site", "criar um site"),
    ("manda pro cloud code criar um site", "criar um site"),
    ("manda pra o clovis code corrigir o login", "corrigir o login"),
    ("pede para o Claude Code: corrigir o login", "corrigir o login"),
])
def test_claude_code_stt_variants(phrase: str, expected: str) -> None:
    assert extrair_tarefa(phrase) == expected


def test_spoken_file_name_is_rebuilt() -> None:
    assert reconstruir_nome_arquivo("criar um arquivo teste jarvis ponto txt") == "criar um arquivo teste-jarvis.txt"
    assert reconstruir_nome_arquivo("criar um arquivo notas md") == "criar um arquivo notas.md"


class _Resp(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_claude_code_reports_n8n_off_quickly() -> None:
    def opener(request, timeout):
        raise urllib.error.URLError("connection refused")

    assert ClaudeCodeService(opener=opener).delegar("criar arquivo") == N8N_OFF_MESSAGE


def test_claude_code_reports_bridge_off() -> None:
    def opener(request, timeout):
        if "5679" in request.full_url:
            raise urllib.error.URLError("connection refused")
        return _Resp(b"{}")

    assert ClaudeCodeService(opener=opener).delegar("criar arquivo") == BRIDGE_OFF_MESSAGE


def test_claude_code_inactive_flow_404() -> None:
    def opener(request, timeout):
        if request.get_method() == "POST":
            raise urllib.error.HTTPError(request.full_url, 404, "nf", {}, None)
        return _Resp(b"{}")

    assert "ative o fluxo" in ClaudeCodeService(opener=opener).delegar("criar arquivo")


def test_virtual_office_uses_launcher_without_reading_token(tmp_path: Path) -> None:
    launcher = tmp_path / "abrir-escritorio.bat"
    launcher.write_text("@echo off", encoding="utf-8")
    started: list[list[str]] = []
    msg = open_virtual_office(launcher=launcher, popen=lambda args, **kw: started.append(args))
    assert started and started[0][-1] == str(launcher)
    assert "escritório" in msg
    opened: list[str] = []
    open_virtual_office(launcher=None, browser_open=opened.append)
    assert opened == ["http://localhost:3100"]


# (4) memória compartilhada -------------------------------------------------------

def test_shared_memory_prefix_tolerates_accents_and_filler() -> None:
    assert extrair_memoria("ok, guarda na memória compartilhada que a mega atualização foi testada") == (
        "a mega atualização foi testada"
    )


def test_shared_memory_falls_back_to_local_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx_file = tmp_path / "memoria-compartilhada" / "CONTEXTO.md"
    monkeypatch.setenv("MEMORIA_COMPARTILHADA_PATH", str(ctx_file))

    def opener(request, timeout):
        raise urllib.error.URLError("n8n off")

    msg = shared_memory.register_shared_memory("teste da mega atualizacao", opener=opener)
    assert "guardei direto" in msg
    assert "[jarvis] teste da mega atualizacao" in ctx_file.read_text(encoding="utf-8")
    events = (ctx_file.parent / "eventos.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert json.loads(events[-1])["texto"] == "teste da mega atualizacao"


def test_shared_memory_never_stores_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx_file = tmp_path / "CONTEXTO.md"
    monkeypatch.setenv("MEMORIA_COMPARTILHADA_PATH", str(ctx_file))
    sent: list[dict] = []

    def opener(request, timeout):
        sent.append(json.loads(request.data.decode("utf-8")))
        return _Resp(b'{"ok": true}')

    shared_memory.register_shared_memory("minha chave AIzaSyA1234567890abcdefghijklmnopqrstuv", opener=opener)
    assert "AIzaSyA1234567890" not in sent[0]["texto"]


# (5) microfone -------------------------------------------------------------------

def _ken_devices() -> list[AudioDeviceInfo]:
    return [
        AudioDeviceInfo(1, "Microfone (Fuxi-H3 )", 48000, 2, host_api="Windows WASAPI", is_default=True),
        AudioDeviceInfo(25, "Microfone (DGM20 USB Microphone)", 48000, 2, host_api="Windows WASAPI"),
        AudioDeviceInfo(27, "Microfone (Realtek(R) Audio)", 48000, 2, host_api="Windows WASAPI"),
    ]


def test_dgm_preferred_over_windows_default() -> None:
    selection = resolve_startup_device(_ken_devices(), windows_default_index=1)
    assert selection.source == "preferido"
    assert selection.index == 25


def test_saved_choice_still_wins_over_preferred() -> None:
    selection = resolve_startup_device(_ken_devices(), saved_name="Microfone (Realtek(R) Audio)", windows_default_index=1)
    assert selection.source == "salvo" and selection.index == 27


def test_preferred_can_be_disabled() -> None:
    selection = resolve_startup_device(_ken_devices(), windows_default_index=1, preferred="")
    assert selection.source == "padrao_windows" and selection.index == 1


def test_virtual_mix_default_is_never_chosen() -> None:
    devices = [
        AudioDeviceInfo(1, "Mixagem estéreo (Realtek)", 44100, 2, is_default=True),
        AudioDeviceInfo(2, "Microfone (Realtek High Definition Audio)", 48000, 1),
    ]
    selection = resolve_startup_device(devices, windows_default_index=1, probe=lambda idx: True)
    assert selection.index == 2


# (6) IA ---------------------------------------------------------------------------

def test_local_ai_fallbacks_come_after_cloud() -> None:
    providers = FreeAIProviders(env={"GROQ_API_KEY": "k", "JARVIS_OLLAMA": "1"})
    assert providers.available() == ["groq", "ollama"]
    providers = FreeAIProviders(env={"GROQ_API_KEY": "k", "HUB_LOCAL_API_KEY": "h", "JARVIS_OLLAMA": "1"})
    assert providers.available(["groq"]) == ["groq", "hub_local", "ollama"]


def test_gemini_cooldown_after_network_error() -> None:
    from jarvis.services.gemini_service import GeminiAnswerService

    class _Models:
        calls = 0

        def generate_content(self, **kwargs):
            _Models.calls += 1
            raise ConnectionError("getaddrinfo failed")

    class _Client:
        models = _Models()

    service = GeminiAnswerService("k", "gemini-3.5-flash-lite", client=_Client(), fallback_enabled=False)
    service.use_shared_context = False
    first = service.interpret_intent("me explica buracos negros com detalhes")
    assert first["action"] == "chat"
    assert service.gemini_available() is False
    calls_after_first = _Models.calls
    service.interpret_intent("e as estrelas de neutrons")
    assert _Models.calls == calls_after_first  # em espera: não martela o Gemini


# (7) log, encerramento ----------------------------------------------------------------

def test_diagnostic_log_rotates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis import diagnostics

    monkeypatch.setenv("JARVIS_LOG_DIR", str(tmp_path))
    monkeypatch.setattr(diagnostics, "MAX_LOG_BYTES", 2000)
    for i in range(200):
        diagnostics.diag_log(f"linha {i:04d} " + "x" * 40)
    assert (tmp_path / "diagnostico-jarvis.txt.1").exists()
    assert (tmp_path / "diagnostico-jarvis.txt").stat().st_size < 4000
    assert not (tmp_path / "diagnostico-jarvis.txt.4").exists()


def test_diagnostic_log_redacts_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis import diagnostics

    monkeypatch.setenv("JARVIS_LOG_DIR", str(tmp_path))
    diagnostics.diag_log("chave AIzaSyA1234567890abcdefghijklmnopqrstuv")
    assert "AIzaSyA1234567890" not in (tmp_path / "diagnostico-jarvis.txt").read_text(encoding="utf-8")


def test_listener_close_joins_thread_and_closes_mic() -> None:
    from jarvis.speech.listener import GoogleSpeechListener

    listener = GoogleSpeechListener.__new__(GoogleSpeechListener)
    listener._stop_event, listener._reopen_event = threading.Event(), threading.Event()
    listener._listening, listener._lock = threading.Event(), threading.Lock()
    closed: list[bool] = []

    class _Mic:
        def close(self) -> None:
            closed.append(True)

    listener._mic = _Mic()
    listener._worker = threading.Thread(target=listener._stop_event.wait, daemon=True)
    listener._worker.start()
    listener.close()
    assert not listener._worker.is_alive()
    assert closed == [True]
    assert listener._mic is None


def test_view_shows_state_line_from_app() -> None:
    from jarvis.app import JarvisApplication

    app = JarvisApplication.__new__(JarvisApplication)
    app._thread = None
    app._window = FakeView()
    app._session = None
    app._listener = None
    app._gemini = None
    app._selected_mic_name = "Microfone (DGM20 USB Microphone)"
    app._last_error = ""
    app._mic_signal_state = "ok"
    line = app.state_line_text()
    assert "Parado" in line and "DGM20" in line and "IA:" in line


def test_capture_survives_without_console(monkeypatch: pytest.MonkeyPatch) -> None:
    """Causa raiz do 'Reconectando o microfone' infinito: aberto pelo atalho
    (pythonw), sys.stdout é None e o medidor de terminal levantava
    AttributeError dentro da captura."""
    import struct
    import sys

    from jarvis.speech import metered_stream, vad_recorder

    monkeypatch.setattr(sys, "stdout", None)
    metered_stream._console_write("medidor")
    vad_recorder._console_write("medidor")

    class _Raw:
        def read(self, size, exception_on_overflow=False):
            return struct.pack("<h", 3000) * size

    stream = metered_stream.MeteredAudioStream(_Raw(), verbose=True)
    for _ in range(5):
        assert stream.read(1024)


def test_resposta_do_claude_code_com_acento_estragado_e_consertada():
    from jarvis.services.claude_code_service import fix_mojibake

    assert fix_mojibake("nÃ£o consegui, memÃ³ria") == "não consegui, memória"
    assert fix_mojibake("não mexe no que já está certo") == "não mexe no que já está certo"
    assert fix_mojibake("Ãrvore sem conserto possível \u00c3") in ("Ãrvore sem conserto possível \u00c3",)
