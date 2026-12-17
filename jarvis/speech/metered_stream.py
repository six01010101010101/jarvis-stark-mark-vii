"""Stream wrapper com Ganho Automático (AGC) e telemetria acústica ao vivo no CMD."""

from __future__ import annotations


import audioop
import sys
import time
from typing import Callable

from jarvis.speech.audio_stream import CaptureStreamError, compute_rms
from jarvis.speech.level import LevelTracker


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


# Leituras com erro em sequência antes de declarar o fluxo morto: com
# erro, o read retorna na hora (sem dados), então 10 falhas seguidas
# acontecem em milissegundos — um fluxo que falha 10x seguidas já
# morreu de verdade, e girar em b"" para sempre é o bug da v1.3.2.
MAX_CONSECUTIVE_READ_ERRORS = 10

# Mensagens que indicam fluxo fechado/morto (fatal na hora, sem esperar
# as 10 falhas): o aparelho sumiu ou o fluxo foi encerrado por fora.
_FATAL_READ_MARKERS = (
    "closed", "invalid", "not open", "stream closed", "disconnected",
    "dispositivo desconectado", "was terminated",
)


def is_fatal_read_error(exc: BaseException) -> bool:
    """True quando a mensagem indica fluxo fechado/dispositivo sumido."""
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _FATAL_READ_MARKERS)


def is_transient_read_error(exc: BaseException) -> bool:
    """True para erro transitório de leitura (overflow / chunk perdido)."""
    return "overflow" in f"{type(exc).__name__}: {exc}".lower()


class MeteredAudioStream:
    """Amplifica voz baixa automaticamente (AGC) e exibe VU meter em tempo real no CMD.

    O nível/piso de ruído usa o ``LevelTracker`` compartilhado (v1.3.2):
    a mesma matemática do VAD e do medidor ao vivo. ``sensitivity=2.0``
    aqui significa fator 1.0 — este fluxo trabalha com o RMS bruto.
    ``agc_enabled=False`` desliga só o ganho (o medidor continua).
    """

    def __init__(
        self, raw_stream: object, on_volume: Callable[[float], None] | None = None,
        verbose: bool = True, agc_enabled: bool = True,
    ) -> None:
        self._raw = raw_stream
        self._on_volume = on_volume
        self._verbose = verbose
        self._agc_enabled = bool(agc_enabled)
        self._last_update = 0.0
        self._tracker = LevelTracker(sensitivity=2.0)
        # Telemetria de leitura (v1.3.3): o que o VAD usa para saber se
        # há sinal real, e o que distingue erro transitório de fatal.
        self.last_rms: int = 0
        self.last_signal_at: float | None = None  # monotonic do último RMS > 0
        self.consecutive_read_errors: int = 0
        self.transient_read_errors: int = 0
        self.last_read_error: str = ""

    def _note_read_error(self, exc: Exception) -> bytes:
        """Classifica um erro de leitura: transitório some, fatal levanta.

        - overflow (chunk perdido): ignora o chunk e segue — NÃO
          reabre o fluxo, NÃO mostra "Reconectando";
        - fluxo fechado/dispositivo sumido: fatal na hora;
        - qualquer outro erro 10x seguidas: fluxo morto, fatal.
        O erro é registrado em diagnostics (tipo + mensagem + contagem
        + último horário) em todos os casos.
        """
        from jarvis.diagnostics import record_capture_error

        self.last_read_error = f"{type(exc).__name__}: {exc}"
        record_capture_error(exc)
        if is_transient_read_error(exc):
            self.transient_read_errors += 1
            return b""
        if is_fatal_read_error(exc):
            raise CaptureStreamError(f"fluxo de captura encerrado: {exc}") from exc
        self.consecutive_read_errors += 1
        if self.consecutive_read_errors >= MAX_CONSECUTIVE_READ_ERRORS:
            raise CaptureStreamError(
                f"fluxo de captura falhou {self.consecutive_read_errors}x "
                f"seguidas (último: {exc})"
            ) from exc
        return b""

    def read(self, size: int, exception_on_overflow: bool = False) -> bytes:
        try:
            data = getattr(self._raw, "read")(size, exception_on_overflow=exception_on_overflow)
        except TypeError:
            try:
                data = getattr(self._raw, "read")(size)
            except Exception as exc:
                return self._note_read_error(exc)
        except Exception as exc:
            return self._note_read_error(exc)

        if not data:
            return b""

        self.consecutive_read_errors = 0
        raw_rms = compute_rms(data)
        self.last_rms = raw_rms
        if raw_rms > 0:
            self.last_signal_at = time.monotonic()
        level, is_voice = self._tracker.update(raw_rms)

        # Ganho Automático (AGC): amplifica microfones baixos para nitidez máxima na transcrição
        if self._agc_enabled and is_voice and 0 < raw_rms < 1400:
            gain = min(16.0, max(1.5, 1200.0 / float(raw_rms)))
            try:
                data = audioop.mul(data, 2, gain)
            except Exception:
                pass

        if self._on_volume:
            try:
                self._on_volume(level)
            except Exception:
                pass  # o callback nunca pode matar a captura

        now = time.time()
        interval = 0.05 if is_voice else 0.45
        if self._verbose and now - self._last_update >= interval:
            self._last_update = now
            bars = max(1 if is_voice else 0, int(level * 20))
            meter_str = "█" * bars + "░" * (20 - bars)
            pct = int(level * 100)
            if is_voice:
                _console_write(
                    f"\r🟢 [OUVINDO SUA VOZ!] Sinal: [{meter_str}] {pct}% (RMS:{raw_rms}) | CAPTANDO FALA...      "
                )
            else:
                _console_write(
                    f"\r🎙️ [MICROFONE ATIVO] Sinal: [{meter_str}] {pct}% (RMS:{raw_rms}) | Pode falar seu comando... "
                )

        return data  # type: ignore[no-any-return]

    def close(self) -> None:
        try:
            getattr(self._raw, "close", lambda: None)()
        except Exception:
            pass

    def __getattr__(self, name: str) -> object:
        return getattr(self._raw, name)
