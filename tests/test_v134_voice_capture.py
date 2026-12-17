"""Frente B v1.3.4 — captar bem a voz.

Cobre o caminho voz → texto → resposta para o caso real do Ken (DGM, pt-BR):

(a) pausa natural no meio da frase não corta a gravação;
(b) STT vazio → pedido de repetição, não silêncio;
(c) erro do STT → mensagem de repetição;
(d) transcrição truncada de 1 palavra → clarificação;
(e) frase completa com pausa longa no fim fecha a frase;
(f) sensibilidade padrão dentro de faixa saneada.

Sem microfone real: o VAD é alimentado por um fluxo roteirizado e o listener
recebe frases prontas na fila, com o transcriber dublado.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
import speech_recognition as sr

from jarvis.services.supabase_sync import SupabaseSyncService
from jarvis.settings import DEFAULT_SETTINGS, JarvisSettings
from jarvis.speech.audio_stream import CaptureStreamError
from jarvis.speech.level import LevelTracker
from jarvis.speech.listener import (
    GoogleSpeechListener,
    is_truncated_utterance,
    retry_prompt_for,
)
from jarvis.speech.transcriber import MultiEngineTranscriber
from jarvis.speech.vad_recorder import AdaptiveVadRecorder

SAMPLE_RATE = 16000
CHUNK = 1024
SEC_PER_CHUNK = CHUNK / SAMPLE_RATE  # 0,064 s

# Chunk de voz: amostras int16 constantes em 1024 (RMS 1024, voz clara);
# chunk de silêncio: zeros.
VOICE_CHUNK = b"\x00\x04" * (CHUNK // 2)
SILENCE_CHUNK = b"\x00\x00" * (CHUNK // 2)


class ScriptedStream:
    """Fluxo de áudio roteirizado; acabou o roteiro, o fluxo morre (alto)."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = list(chunks)
        self._pos = 0

    def read(self, size: int, exception_on_overflow: bool = False) -> bytes:  # noqa: ARG002 - assinatura do stream real
        if self._pos >= len(self._chunks):
            raise CaptureStreamError("fim do roteiro de áudio")
        chunk = self._chunks[self._pos]
        self._pos += 1
        return chunk


def _record(chunks: list[bytes], **recorder_kwargs: object):
    recorder = AdaptiveVadRecorder(**recorder_kwargs)
    stream = ScriptedStream(chunks)
    return recorder.record_phrase(
        stream=stream, sample_rate=SAMPLE_RATE, sample_width=2, chunk_size=CHUNK,
    )


def _voice(n: int) -> list[bytes]:
    return [VOICE_CHUNK] * n


def _silence(n: int) -> list[bytes]:
    return [SILENCE_CHUNK] * n


# ---------------------------------------------------------------------------
# (a) pausa natural no meio da frase não corta a gravação
# ---------------------------------------------------------------------------

def test_natural_pause_mid_phrase_does_not_cut_recording() -> None:
    """Fala 0,5 s + pausa 0,9 s (< 1,2 s) + fala 0,5 s = UMA frase só."""
    audio, _typed, dur, peak = _record(
        _voice(8) + _silence(14) + _voice(8) + _silence(25)
    )
    assert audio is not None
    assert peak > 0
    # 8 + 14 + 8 chunks de fala/pausa (1,92 s) + pré-rolagem + espera de fim:
    # se a pausa cortasse, a duração seria ~1,0 s (só o 1º trecho).
    assert dur >= 2.9, f"a pausa de 0,9 s cortou a frase (dur={dur:.2f}s)"


def test_long_pause_mid_phrase_closes_first_phrase() -> None:
    """Pausa de 1,6 s (> 1,2 s) no meio fecha a 1ª frase; o resto é outra frase."""
    audio, _typed, dur, _peak = _record(
        _voice(8) + _silence(25) + _voice(8) + _silence(25)
    )
    assert audio is not None
    assert dur < 2.0, f"a pausa longa não fechou a frase (dur={dur:.2f}s)"


def test_set_silence_duration_actually_changes_recording() -> None:
    """Regressão v1.3.4: set_silence_duration era ignorado (0,42 s fixo no código).

    Com tolerância de 0,5 s, a pausa de 0,9 s passa a cortar a frase.
    """
    recorder = AdaptiveVadRecorder()
    recorder.set_silence_duration(0.5)
    stream = ScriptedStream(_voice(8) + _silence(14) + _voice(8) + _silence(25))
    audio, _typed, dur, _peak = recorder.record_phrase(
        stream=stream, sample_rate=SAMPLE_RATE, sample_width=2, chunk_size=CHUNK,
    )
    assert audio is not None
    assert dur < 1.5, f"set_silence_duration(0.5) não teve efeito (dur={dur:.2f}s)"


def test_default_silence_duration_is_1_2_seconds() -> None:
    """Padrão documentado: tolera pausa natural, sem esperar demais (ver vad_recorder)."""
    recorder = AdaptiveVadRecorder()
    assert recorder.silence_duration == 1.2
    assert recorder.pause_threshold == 1.2
    recorder.set_silence_duration(9.0)
    assert recorder.silence_duration == 2.5  # teto
    recorder.set_silence_duration(0.1)
    assert recorder.silence_duration == 0.35  # piso


# ---------------------------------------------------------------------------
# (e) frase completa com pausa longa no fim fecha a frase
# ---------------------------------------------------------------------------

def test_long_pause_at_end_closes_phrase() -> None:
    audio, _typed, dur, _peak = _record(_voice(8) + _silence(25))
    assert audio is not None
    # 0,5 s de fala + ~1,15 s de espera de fim de frase: fecha sem enrolar.
    assert 1.0 < dur < 2.5, f"frase não fechou com a pausa final (dur={dur:.2f}s)"


# ---------------------------------------------------------------------------
# Listener: STT vazio / erro / truncado pedem para repetir
# ---------------------------------------------------------------------------

def _listener_with_phrase(monkeypatch: pytest.MonkeyPatch, phrase, **kwargs):
    """Listener com uma frase pronta na fila e callbacks observáveis.

    Sem microfone real: a (re)abertura de microfone é dublada (o PortAudio
    deste Linux aborta com init/terminate concorrentes entre a thread de
    captura e a construção do próximo listener).
    """
    monkeypatch.setattr(GoogleSpeechListener, "_init_microphone", lambda self: False)
    unheard: list[tuple[str, str]] = []
    statuses: list[str] = []
    listener = GoogleSpeechListener(
        language="pt-BR",
        on_unheard=lambda reason, message: unheard.append((reason, message)),
        on_status=statuses.append,
        **kwargs,
    )
    audio = sr.AudioData(b"\x00" * 3200, 16000, 2)
    listener._phrase_queue.put((audio, None, phrase[0], phrase[1]))
    return listener, unheard, statuses


def test_empty_stt_asks_to_repeat_instead_of_silence(monkeypatch: pytest.MonkeyPatch) -> None:
    """(b) Áudio captado (0,8 s) + STT vazio → 'não peguei o final, pode repetir?'."""
    listener, unheard, statuses = _listener_with_phrase(monkeypatch, (0.8, 800))
    try:
        def _empty(audio):
            listener._transcriber.last_failure_kind = "vazio"
            return None, "None"

        monkeypatch.setattr(listener._transcriber, "transcribe", _empty)
        assert listener.listen(idle_timeout=0.4) is None
        assert unheard, "STT vazio não gerou pedido de repetição (silêncio)"
        reason, message = unheard[0]
        assert reason == "vazio"
        assert "repetir" in message
        assert message in statuses, "a tela também não mostrou o pedido"
    finally:
        listener.close()


def test_stt_exception_asks_to_repeat(monkeypatch: pytest.MonkeyPatch) -> None:
    """(c) STT levantando exceção (ex.: sem internet) → 'não consegui te ouvir direito'."""
    listener, unheard, statuses = _listener_with_phrase(monkeypatch, (0.8, 800))
    try:
        def _boom(audio):
            raise RuntimeError("sem internet")

        monkeypatch.setattr(listener._transcriber, "transcribe", _boom)
        assert listener.listen(idle_timeout=0.4) is None
        assert unheard, "erro do STT não gerou pedido de repetição (silêncio)"
        reason, message = unheard[0]
        assert reason == "erro"
        assert "te ouvir direito" in message
        assert "repetir" in message
    finally:
        listener.close()


def test_stt_layer_failure_kind_erro_asks_to_repeat(monkeypatch: pytest.MonkeyPatch) -> None:
    """(c) Todas as camadas do STT falharam (last_failure_kind='erro') → motivo 'erro'."""
    listener, unheard, _statuses = _listener_with_phrase(monkeypatch, (0.8, 800))
    try:
        def _failed(audio):
            listener._transcriber.last_failure_kind = "erro"
            return None, "None"

        monkeypatch.setattr(listener._transcriber, "transcribe", _failed)
        assert listener.listen(idle_timeout=0.4) is None
        assert unheard and unheard[0][0] == "erro"
    finally:
        listener.close()


def test_silence_never_asks_to_repeat(monkeypatch: pytest.MonkeyPatch) -> None:
    """'Não ouvi nada' (silêncio, nenhuma frase) NÃO pede repetição."""
    monkeypatch.setattr(GoogleSpeechListener, "_init_microphone", lambda self: False)
    unheard: list[tuple[str, str]] = []
    listener = GoogleSpeechListener(
        language="pt-BR",
        on_unheard=lambda reason, message: unheard.append((reason, message)),
    )
    try:
        assert listener.listen(idle_timeout=0.3) is None
        assert unheard == []
    finally:
        listener.close()


def test_short_noise_blip_does_not_ask_to_repeat(monkeypatch: pytest.MonkeyPatch) -> None:
    """Blip curto (< 0,5 s) sem transcrição é tratado como ruído, não como fala."""
    listener, unheard, _statuses = _listener_with_phrase(monkeypatch, (0.2, 300))
    try:
        monkeypatch.setattr(
            listener._transcriber, "transcribe", lambda audio: (None, "None")
        )
        assert listener.listen(idle_timeout=0.4) is None
        assert unheard == []
    finally:
        listener.close()


def test_truncated_single_word_asks_for_full_sentence(monkeypatch: pytest.MonkeyPatch) -> None:
    """(d) 1 palavra solta ('tudo') → clarificação, e a palavra não vira comando."""
    listener, unheard, _statuses = _listener_with_phrase(monkeypatch, (0.8, 800))
    try:
        monkeypatch.setattr(
            listener._transcriber, "transcribe", lambda audio: ("tudo", "pt")
        )
        assert listener.listen(idle_timeout=0.4) is None
        assert unheard, "palavra solta não gerou clarificação"
        reason, message = unheard[0]
        assert reason == "truncado"
        assert "frase" in message
    finally:
        listener.close()


def test_single_word_wake_and_answers_are_not_truncated(monkeypatch: pytest.MonkeyPatch) -> None:
    """'jarvis' solto e 'sim' são válidos: voltam como frase, sem clarificação."""
    for word in ("jarvis", "sim", "pare"):
        listener, unheard, _statuses = _listener_with_phrase(monkeypatch, (0.8, 800))
        try:
            monkeypatch.setattr(
                listener._transcriber, "transcribe", lambda audio, w=word: (w, "pt")
            )
            assert listener.listen(idle_timeout=0.4) == word
            assert unheard == [], f"{word!r} foi tratado como truncado"
        finally:
            listener.close()


def test_is_truncated_utterance_unit() -> None:
    assert is_truncated_utterance("tudo") is True
    assert is_truncated_utterance("jarvis") is False
    assert is_truncated_utterance("jarvis que horas são") is False
    assert is_truncated_utterance("sim") is False
    assert is_truncated_utterance("pare") is False
    assert is_truncated_utterance("  ") is False  # vazio não é truncado
    assert is_truncated_utterance("tudo", wake_word="sexta-feira") is True
    assert is_truncated_utterance("sexta-feira", wake_word="sexta-feira") is False


def test_retry_prompts_are_natural_pt_br() -> None:
    assert "repetir" in retry_prompt_for("vazio")
    assert "te ouvir direito" in retry_prompt_for("erro")
    assert "frase" in retry_prompt_for("truncado")
    assert "repetir" in retry_prompt_for("motivo_desconhecido")  # cai no padrão


# ---------------------------------------------------------------------------
# Transcriber: distingue erro de vazio
# ---------------------------------------------------------------------------

class _FakeResponse:
    def __init__(self, body: str) -> None:
        self._body = body.encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _transcriber() -> MultiEngineTranscriber:
    recognizer = MagicMock()
    return MultiEngineTranscriber(recognizer, language="pt-BR", gemini=None)


def test_transcriber_failure_kind_erro_on_network_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sem internet: camada 1 levanta, camada 2 levanta → 'erro'."""
    import urllib.error

    transcriber = _transcriber()
    monkeypatch.setattr(
        "urllib.request.urlopen",
        MagicMock(side_effect=urllib.error.URLError("sem internet")),
    )
    transcriber._recognizer.recognize_google.side_effect = sr.RequestError("falhou")
    audio = sr.AudioData(b"\x00" * 3200, 16000, 2)
    assert transcriber.transcribe(audio) == (None, "None")
    assert transcriber.last_failure_kind == "erro"


def test_transcriber_failure_kind_vazio_on_empty_result(monkeypatch: pytest.MonkeyPatch) -> None:
    """STT respondeu sem texto (ninguém entendeu): camadas sem exceção → 'vazio'."""
    transcriber = _transcriber()
    monkeypatch.setattr(
        "urllib.request.urlopen",
        MagicMock(return_value=_FakeResponse("{}\n")),
    )
    transcriber._recognizer.recognize_google.return_value = ""
    audio = sr.AudioData(b"\x00" * 3200, 16000, 2)
    assert transcriber.transcribe(audio) == (None, "None")
    assert transcriber.last_failure_kind == "vazio"


def test_transcriber_failure_kind_none_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    transcriber = _transcriber()
    body = '{"result": [{"alternative": [{"transcript": "jarvis que horas sao"}]}]}\n'
    monkeypatch.setattr(
        "urllib.request.urlopen",
        MagicMock(return_value=_FakeResponse(body)),
    )
    audio = sr.AudioData(b"\x00" * 3200, 16000, 2)
    text, engine = transcriber.transcribe(audio)
    assert text == "jarvis que horas sao"
    assert engine == "Google-HTTPS-Direct"
    assert transcriber.last_failure_kind is None


# ---------------------------------------------------------------------------
# (f) sensibilidade padrão dentro de faixa saneada
# ---------------------------------------------------------------------------

def test_default_sensitivity_is_sane() -> None:
    """Padrão 3.0x em toda a cadeia: config, painel (1–6) e VAD concordam."""
    settings = JarvisSettings()
    assert settings.get_float("audio_e_microfone.sensibilidade", 3.0) == 3.0
    assert 1.0 <= DEFAULT_SETTINGS["audio_e_microfone"]["sensibilidade"] <= 6.0
    assert settings.get_float("audio_e_microfone.tolerancia_silencio_segundos", 1.2) == 1.2
    assert 0.35 <= settings.get_float("audio_e_microfone.tolerancia_silencio_segundos") <= 2.5

    # Voz normal a distância normal (RMS bruto ~300) cruza o limiar com 3.0x;
    # quase-silêncio (RMS 5) não cruza — nem vira voz nem persegue o piso.
    tracker = LevelTracker(sensitivity=3.0)
    _level, is_voice = tracker.update(300)
    assert is_voice is True
    quiet = LevelTracker(sensitivity=3.0)
    _level, is_voice = quiet.update(5)
    assert is_voice is False


def test_remote_config_sensitivity_is_clamped() -> None:
    """Painel (jarvis_config) → validate_remote_config: fora da faixa, saneado."""
    assert SupabaseSyncService.validate_remote_config({"sensibilidade": 99}) == {
        "sensibilidade": 6.0
    }
    assert SupabaseSyncService.validate_remote_config({"sensibilidade": 0.2}) == {
        "sensibilidade": 1.0
    }
    assert SupabaseSyncService.validate_remote_config({"sensibilidade": "alta"}) == {}
    assert SupabaseSyncService.validate_remote_config({"sensibilidade": 4.5}) == {
        "sensibilidade": 4.5
    }
    assert SupabaseSyncService.validate_remote_config(
        {"tolerancia_silencio_segundos": 9}
    ) == {"tolerancia_silencio_segundos": 2.5}
    assert SupabaseSyncService.validate_remote_config(
        {"tolerancia_silencio_segundos": 0.1}
    ) == {"tolerancia_silencio_segundos": 0.35}


def test_listener_applies_silence_duration_and_wake_word(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(GoogleSpeechListener, "_init_microphone", lambda self: False)
    listener = GoogleSpeechListener(language="pt-BR")
    try:
        listener.set_silence_duration(1.8)
        assert listener._vad.silence_duration == 1.8
        listener.set_wake_word("sexta-feira")
        assert listener._wake_word == "sexta feira"  # guardado normalizado
        assert is_truncated_utterance("sexta-feira", wake_word=listener._wake_word) is False
    finally:
        listener.close()
