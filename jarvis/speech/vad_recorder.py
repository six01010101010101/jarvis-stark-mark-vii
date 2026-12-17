"""Gravador com Detecção de Atividade de Voz (VAD) adaptativa ultra-rápida, sensibilidade e medidor VU."""

from __future__ import annotations


import audioop
from collections import deque
import logging
import sys
import time
from typing import Callable

import speech_recognition as sr

from jarvis.speech.audio_stream import compute_rms
from jarvis.speech.level import LevelTracker, compute_level

logger = logging.getLogger(__name__)


def _console_write(text: str) -> None:
    """Medidor no terminal SÓ quando há terminal (v1.4.0).

    Aberto pelo atalho/Jarvis.exe (pythonw), o stdout é None: escrever nele
    levantava AttributeError DENTRO da captura e era a causa raiz do
    "Reconectando o microfone..." sem fim.
    """
    stream = sys.stdout
    if stream is None:
        return
    try:
        stream.write(text)
        stream.flush()
    except Exception:
        pass


ECHO_GUARD_SECONDS = 0.45

# v1.3.4 — tolerância a silêncio no fim da frase (VAD).
#
# Por que 1.2 s (e não 0.42 s nem 2.2 s):
# - 0.42 s (padrão até a v1.3.3) cortava frases com pausa natural: em pt-BR
#   as pausas entre palavras/trechos ficam em 0.3–0.8 s e uma respiração ou
#   hesitação ("jarvis... coloca minha música... preferida") chega a ~1 s.
# - 2.2 s é a tolerância da SESSÃO de conversa (quanto tempo o diálogo fica
#   aberto esperando a próxima fala), não o fim de frase: usá-la aqui faria
#   o Jarvis esperar 2.2 s parado após CADA frase antes de responder.
# - 1.2 s tolera a pausa natural e a hesitação, e custa só ~1.2 s de espera
#   depois que o Ken termina de falar — parecido com a latência do STT.
# Ajustável em configuracoes.json (audio_e_microfone.tolerancia_silencio_segundos)
# e pelo painel (jarvis_config.tolerancia_silencio_segundos).
DEFAULT_SILENCE_DURATION_SECONDS = 1.2
MIN_SILENCE_DURATION_SECONDS = 0.35
MAX_SILENCE_DURATION_SECONDS = 2.5
# Janela máxima de uma frase: 4.5 s cortava perguntas/comandos longos ditos
# com calma ("jarvis, coloca minha música preferida no spotify e aumenta o
# volume" passa fácil de 4.5 s). O STT aceita áudios bem mais longos; 10 s
# cobre frase longa sem deixar o buffer crescer sem limite.
# v1.4.0: 10 s ainda cortava pedidos ditados com calma ("manda pro Claude
# Code criar um arquivo ... com ..."). 25 s cabe no limite do STT do Google
# (~60 s) e o buffer segue limitado (~800 KB a 16 kHz mono).
MAX_PHRASE_SECONDS = 25.0

# v1.7.0 — filtro de som ambiente (microfone de mesa): quanto de voz de verdade
# a frase precisa ter e quanto o pico precisa passar do ruído de fundo.
# (segundos mínimos de voz, pico mínimo em vezes o piso de ruído)
FILTROS_DE_AMBIENTE = {"leve": (0.15, 1.5), "normal": (0.26, 2.2), "forte": (0.40, 3.0)}
# margem mínima do limiar de voz sobre o fundo, por nível de filtro
MARGENS_DE_AMBIENTE = {"leve": 1.25, "normal": 1.45, "forte": 1.8}


class AdaptiveVadRecorder:
    """Detecta início e fim da fala com resposta imediata e atualiza o nível em tempo real."""

    def __init__(self, on_volume: Callable[..., None] | None = None,
                 silence_duration: float = DEFAULT_SILENCE_DURATION_SECONDS) -> None:
        self._on_volume = on_volume
        # Piso de ruído compartilhado (level.py): nasce baixo (4.0) e nunca
        # é inicializado pelo primeiro chunk nem perseguido pela fala baixa.
        self._tracker = LevelTracker(sensitivity=3.0, adaptar_ao_fundo=True)
        self._sensitivity: float = 3.0
        self.silence_duration: float = float(silence_duration)
        self.pause_threshold: float = float(silence_duration)
        self._last_ui_time = 0.0
        self._echo_guard_until = 0.0
        self.filtro_de_ambiente = "normal"
        self.frase_em_curso = False      # alguém está falando agora (frase sendo gravada)
        self.fim_da_ultima_frase = 0.0   # monotonic de quando a última frase válida terminou
        self.frases_descartadas = 0      # barulhos que o filtro jogou fora

    def set_ambient_filter(self, nivel: str) -> None:
        self.filtro_de_ambiente = nivel if nivel in FILTROS_DE_AMBIENTE else "normal"
        self._tracker.margem_minima = MARGENS_DE_AMBIENTE[self.filtro_de_ambiente]

    @property
    def _noise_floor(self) -> float:
        return self._tracker.noise_floor

    @property
    def sensitivity(self) -> float:
        return self._sensitivity

    def set_sensitivity(self, value: float) -> None:
        """Define o multiplicador de sensibilidade do microfone (1.0x a 6.0x)."""
        self._sensitivity = max(1.0, min(6.0, float(value)))
        self._tracker.set_sensitivity(self._sensitivity)

    def set_silence_duration(self, seconds: float) -> None:
        self.silence_duration = max(MIN_SILENCE_DURATION_SECONDS,
                                    min(MAX_SILENCE_DURATION_SECONDS, float(seconds)))
        self.pause_threshold = self.silence_duration

    def record_phrase(
        self,
        stream: object,
        sample_rate: int,
        sample_width: int,
        chunk_size: int,
        is_speaking: Callable[[], bool] | None = None,
        stop_event: object | None = None,
        reopen_event: object | None = None,
        terminal: object | None = None,
    ) -> tuple[sr.AudioData | None, str | None, float, int]:
        """Escuta o fluxo até captar uma frase completa mantendo o medidor de áudio vivo."""
        sec_per_chunk = float(chunk_size) / float(max(sample_rate, 8000))
        # v1.3.4 — antes isto era 0.42 s FIXO e ignorava self.silence_duration:
        # o set_silence_duration existia mas não mudava nada na prática.
        pause_chunks_needed = max(4, int(self.silence_duration / sec_per_chunk))
        min_voice_chunks = max(2, int(0.12 / sec_per_chunk))
        max_phrase_chunks = max(22, int(MAX_PHRASE_SECONDS / sec_per_chunk))

        pre_roll: deque[bytes] = deque(maxlen=max(4, int(0.24 / sec_per_chunk)))
        recorded: list[bytes] = []
        speaking_started = False
        voice_chunks = 0
        silence_chunks = 0
        zero_chunks = 0
        peak_rms = 0

        while True:
            if stop_event and getattr(stop_event, "is_set", lambda: False)():
                return None, None, 0.0, 0
            if reopen_event and getattr(reopen_event, "is_set", lambda: False)():
                getattr(reopen_event, "clear", lambda: None)()
                return None, None, -1.0, 0

            if not speaking_started and terminal and hasattr(terminal, "get_input"):
                typed = terminal.get_input(timeout=0.005)
                if typed:
                    return None, str(typed), 0.0, 0

            buf = self._read_chunk(stream, chunk_size)
            if not buf:
                time.sleep(0.02)
                continue

            raw_rms = compute_rms(buf)
            if raw_rms == 0:
                zero_chunks += 1
                if zero_chunks >= 35:
                    return None, None, -2.0, 0
            else:
                zero_chunks = 0

            now = time.monotonic()
            in_speech = bool(is_speaking and is_speaking())
            if in_speech:
                self._echo_guard_until = now + 0.45
            if in_speech or now < self._echo_guard_until:
                # Guarda de eco: a própria voz do Jarvis não alimenta o
                # medidor nem o piso de ruído (publica nível 0 e descarta).
                self._update_hud(0.0, 0, int(self._noise_floor),
                                 self._tracker.threshold, is_voice=False)
                recorded.clear()
                pre_roll.clear()
                speaking_started = False
                self.frase_em_curso = False
                voice_chunks = silence_chunks = 0
                continue

            # Piso/limiar/nível compartilhados: o tracker escala o rms pela
            # sensibilidade e decide voz sem perseguir a fala baixa.
            level, _is_voice = self._tracker.update(raw_rms)
            rms = self._tracker.last_scaled_rms
            start_threshold = self._tracker.threshold

            if not speaking_started:
                is_voice = _is_voice

                pre_roll.append(buf)
                self._update_hud(level, rms, int(self._noise_floor),
                                 start_threshold, is_voice=False)

                if is_voice:
                    speaking_started = True
                    self.frase_em_curso = True
                    voice_chunks = 1
                    silence_chunks = 0
                    peak_rms = rms
                    recorded.extend(pre_roll)
            else:
                recorded.append(buf)
                if rms > peak_rms:
                    peak_rms = rms

                continue_threshold = max(
                    start_threshold,
                    int(self._noise_floor + (peak_rms - self._noise_floor) * 0.16),
                )
                is_voice = rms >= continue_threshold

                if is_voice:
                    voice_chunks += 1
                    silence_chunks = max(0, silence_chunks - 2)
                else:
                    silence_chunks += 1

                cont_level = compute_level(rms, self._noise_floor,
                                           continue_threshold, is_voice)
                self._update_hud(cont_level, rms, int(self._noise_floor),
                                 continue_threshold, is_voice=True)

                if silence_chunks >= pause_chunks_needed or len(recorded) >= max_phrase_chunks:
                    self.frase_em_curso = False
                    voz_minima, pico_minimo = FILTROS_DE_AMBIENTE.get(self.filtro_de_ambiente, FILTROS_DE_AMBIENTE["normal"])
                    pouca_voz = voice_chunks * sec_per_chunk < voz_minima
                    fraco = peak_rms < self._noise_floor * pico_minimo
                    if voice_chunks >= min_voice_chunks and (pouca_voz or fraco):
                        # Barulho do ambiente (batida, TV ao fundo, cadeira): nem vai
                        # para a transcrição, então também não vira "pode repetir?".
                        self.frases_descartadas += 1
                        agora_d = time.monotonic()
                        if agora_d - getattr(self, "_descarte_log_at", -1e9) >= 20.0:
                            self._descarte_log_at = agora_d
                            logger.info("Filtro de ambiente descartou um som (%.2f s de voz, pico %d, fundo %d, filtro %s).",
                                        voice_chunks * sec_per_chunk, int(peak_rms), int(self._noise_floor),
                                        self.filtro_de_ambiente)
                        voice_chunks = 0
                    if voice_chunks >= min_voice_chunks:
                        self.fim_da_ultima_frase = time.monotonic()
                        raw_pcm = b"".join(recorded)
                        if 0 < peak_rms < 1100:
                            gain = min(7.0, (1400.0 / float(peak_rms)) * (self._sensitivity / 2.5))
                            try:
                                raw_pcm = audioop.mul(raw_pcm, sample_width, gain)
                            except Exception:
                                pass
                        dur = len(recorded) * sec_per_chunk
                        return sr.AudioData(raw_pcm, sample_rate, sample_width), None, dur, peak_rms

                    recorded.clear()
                    speaking_started = False
                    voice_chunks = 0
                    silence_chunks = 0

    @staticmethod
    def _read_chunk(stream: object, size: int) -> bytes:
        """Lê um chunk; erro fatal do fluxo SOBE, falha isolada some.

        Antes, TODA exceção virava ``b""`` e o ``record_phrase`` girava
        para sempre em chunks vazios — o fluxo morto sem nenhuma frase
        e sem nenhum erro visível (v1.3.2). Agora o ``MeteredAudioStream``
        decide: overflow/falha isolada devolve ``b""`` (chunk perdido,
        segue ouvindo); fluxo morto levanta ``CaptureStreamError`` e
        aqui ele NÃO é engolido — sobe para o loop de captura reabrir
        o mesmo dispositivo. Falha isolada de um fluxo direto (sem
        Metered) continua sendo ignorada como antes.
        """
        from jarvis.speech.audio_stream import CaptureStreamError
        from jarvis.speech.metered_stream import is_fatal_read_error

        try:
            return getattr(stream, "read")(size, exception_on_overflow=False)  # type: ignore[no-any-return]
        except TypeError:
            try:
                return getattr(stream, "read")(size)  # type: ignore[no-any-return]
            except Exception as exc:
                if isinstance(exc, CaptureStreamError) or is_fatal_read_error(exc):
                    raise
                return b""
        except Exception as exc:
            if isinstance(exc, CaptureStreamError) or is_fatal_read_error(exc):
                raise
            return b""

    def _update_hud(self, level: float, rms: int, noise: int, threshold: int, is_voice: bool) -> None:
        if self._on_volume:
            try:
                self._on_volume(level, rms, noise, threshold, is_voice)
            except TypeError:
                try:
                    self._on_volume(level)
                except Exception:
                    pass
            except Exception:
                pass

        now = time.time()
        interval = 0.05 if is_voice else 0.22
        if now - self._last_ui_time >= interval:
            self._last_ui_time = now
            bars = max(1 if rms > 0 else 0, int(level * 18))
            meter = "█" * bars + "░" * (18 - bars)
            pct = int(level * 100)
            if is_voice:
                _console_write(
                    f"\r🟢 [CAPTANDO VOZ!] [{meter}] Nível:{pct:3d}% | Voz:{rms:4d} RMS | Sens:{self._sensitivity:.1f}x (Limiar:{threshold:3d}) "
                )
            else:
                _console_write(
                    f"\r🎙️ [ESCUTA ATIVA] [{meter}] Nível:{pct:3d}% | Voz:{rms:4d} RMS | Sens:{self._sensitivity:.1f}x (Limiar:{threshold:3d}) "
                )
