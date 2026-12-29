"""Motor de escuta contínua 24/7 com VAD adaptativo, interrupção imediata ('Jarvis, pare') e STT."""

from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Callable

import speech_recognition as sr

from jarvis.diagnostics import (
    diag_log,
    log_device_enumeration,
    mic_status_line as _diag_mic_status_line,
    record_capture_error,
)
from jarvis.speech.audio_stream import (
    AudioDeviceInfo,
    CaptureStreamError,
    NativeMicrophone,
    candidate_entries,
    compute_rms,
    dedupe_input_devices,
    host_api_alternatives,
    list_input_devices,
    pick_default_device_index,
    test_device_connectivity,
)
from jarvis.speech.level import LevelTracker
from jarvis.speech.metered_stream import MeteredAudioStream, is_transient_read_error
from jarvis.services import tempo_resposta
from jarvis.speech.transcriber import MultiEngineTranscriber, unpack_transcription
from jarvis.speech.vad_recorder import AdaptiveVadRecorder
from jarvis.text_utils import normalize

logger = logging.getLogger(__name__)

DEFAULT_ENERGY_THRESHOLD, MIN_ENERGY_THRESHOLD, MAX_ENERGY_THRESHOLD = 140, 45, 480
STOP_TERMS = ("pare", "para", "parar", "silencio", "silêncio", "cala a boca", "chega", "cancela")

# O AdaptiveVadRecorder devolve -2.0 após 35 chunks seguidos com RMS zero.
ZERO_CHUNKS_PER_WINDOW = 35
# Saúde do microfone: avisar após ~12s de silêncio absoluto e, só quando o
# dispositivo NÃO foi escolhido pelo usuário, trocar para o padrão após ~45s.
SILENCE_WARN_SECONDS = 12.0
SILENCE_FALLBACK_SECONDS = 45.0
# Reabertura após erro FATAL de captura (v1.3.3): backoff crescente, com
# teto — antes era sleep fixo de 0,2s e "Reconectando" sem parar.
REOPEN_BACKOFF_SECONDS: tuple[float, ...] = (0.2, 0.5, 1.0, 2.0)
# Janela de "zero sinal" só vale se NÃO houve sinal real recentemente:
# um dropout de 2s no meio de fala não é "microfone sem sinal".
ZERO_SIGNAL_RECENT_SECONDS = 5.0

ZERO_SIGNAL_GUIDANCE = (
    "Verifique se o fone/microfone está no mudo, se o Windows liberou o microfone "
    "para aplicativos (Configurações > Privacidade e segurança > Microfone) "
    "ou se o microfone certo está selecionado no painel de áudio."
)

# v1.3.4 — pedir para repetir em vez de silêncio.
#
# Antes, áudio captado com transcrição vazia ou com erro do STT caía no
# silêncio: o Jarvis voltava a "Ouvindo // Pode falar..." sem dizer nada e o
# Ken não sabia se tinha sido ouvido. Agora cada motivo tem uma fala natural:
# - "vazio": ouviu som, mas o STT não devolveu palavra ("não peguei o final");
# - "erro": o STT falhou (sem internet / indisponível) ("não consegui te ouvir");
# - "truncado": veio só 1 palavra solta, que não é wake nem comando.
# "Não ouvi nada" (silêncio, nenhuma frase captada) NÃO pede repetição: não
# há o que repetir e o Jarvis ficaria falando sozinho no silêncio.
RETRY_PROMPTS: dict[str, tuple[str, ...]] = {
    "vazio": (
        "Não peguei o final, pode repetir?",
        "Não consegui pegar o final, pode falar de novo?",
    ),
    "erro": (
        "Não consegui te ouvir direito, pode repetir?",
        "A conexão com o reconhecimento de voz falhou, pode repetir?",
    ),
    "truncado": (
        "Peguei só um pedaço, pode repetir a frase toda?",
        "Ouvi só uma palavrinha, pode repetir a frase completa?",
    ),
}
# Uma frase precisa durar ao menos isto para valer um pedido de repetição:
# um blip curto (< 0,5 s) que o STT não entendeu costuma ser ruído/batida,
# não fala — pedir para repetir por causa dele seria o Jarvis falando sozinho.
MIN_PHRASE_SECONDS_FOR_RETRY = 0.5
# No máximo 2 pedidos por chamada de listen(): se o Ken repetir e continuar
# sem entender, o Jarvis cala e volta a escutar em vez de insistir em loop.
MAX_UNHEARD_PROMPTS_PER_LISTEN = 2

# Palavras soltas que SÃO comandos/respostas válidos (não são "truncado"):
# o wake, as paradas e os sim/não/obrigado curtos de resposta a pergunta.
SINGLE_WORD_OK: frozenset[str] = frozenset({
    "pare", "para", "parar", "silencio", "silêncio", "chega", "cancela",
    "sim", "nao", "não", "ok", "obrigado", "obrigada", "valeu", "tchau",
    "oi", "ola", "olá",
})


def retry_prompt_for(reason: str) -> str:
    """Frase natural de pedido de repetição para o motivo (determinística: 1ª variante)."""
    variants = RETRY_PROMPTS.get(reason) or RETRY_PROMPTS["vazio"]
    return variants[0]


def is_truncated_utterance(text: str, wake_word: str = "jarvis") -> bool:
    """True quando a transcrição é 1 palavra solta que não é wake nem comando.

    Uma frase real tem 2+ palavras; 1 palavra que não está na lista de
    comandos/respostas curtas (nem é variação fonética de 'Jarvis' como
    'javis'/'jarves') quase sempre é o STT cortando a frase.
    """
    from jarvis.text_utils import is_wake_word

    words = normalize(text or "").split()
    if len(words) != 1:
        return False
    word = words[0]
    if word == normalize(wake_word or "jarvis") or is_wake_word(word):
        return False
    return word not in SINGLE_WORD_OK


class MicrophoneError(Exception):
    """Nenhum microfone disponível ou falha ao acessá-lo."""


class MicHealthMonitor:
    """Acumula janelas de silêncio absoluto (RMS zero) e decide o que fazer.

    Regras (correção do bug em que o Jarvis abandonava o microfone escolhido):
    - dispositivo ESCOLHIDO pelo usuário nunca é trocado automaticamente;
    - após ``warn_after_seconds`` de zero contínuo, avisa uma vez ("warn");
    - após ``fallback_after_seconds`` (só sem escolha do usuário), permite
      uma única troca para o microfone padrão ("fallback"), sempre avisada.
    """

    def __init__(
        self, warn_after_seconds: float = SILENCE_WARN_SECONDS,
        fallback_after_seconds: float = SILENCE_FALLBACK_SECONDS,
    ) -> None:
        self._warn_after = float(warn_after_seconds)
        self._fallback_after = float(fallback_after_seconds)
        self._zero_seconds = 0.0
        self._warned = False
        self._fallback_done = False

    @property
    def zero_seconds(self) -> float:
        return self._zero_seconds

    def reset(self) -> None:
        self._zero_seconds = 0.0
        self._warned = False
        self._fallback_done = False

    def note_zero_window(self, window_seconds: float, *, user_selected: bool) -> str:
        """Registra uma janela de RMS zero; retorna 'ok', 'warn' ou 'fallback'."""
        self._zero_seconds += max(0.0, float(window_seconds))
        if (
            not user_selected and not self._fallback_done
            and self._zero_seconds >= self._fallback_after
        ):
            self._fallback_done = True
            return "fallback"
        if not self._warned and self._zero_seconds >= self._warn_after:
            self._warned = True
            return "warn"
        return "ok"

    def note_signal(self) -> bool:
        """Registra que houve sinal; retorna True se havia um problema ativo."""
        recovered = self._warned or self._zero_seconds > 0.0 or self._fallback_done
        self.reset()
        return recovered


class GoogleSpeechListener:
    """Escuta contínua em thread dedicada com interrupção instantânea por voz e VU meter."""

    def __init__(
        self, language: str = "pt-BR", device_index: int | None = None, timeout_seconds: float | None = None,
        is_speaking: Callable[[], bool] | None = None, on_volume: Callable[..., None] | None = None,
        on_status: Callable[[str], None] | None = None, on_language_detected: Callable[[str], None] | None = None,
        on_interrupt: Callable[[], None] | None = None, terminal: object | None = None, gemini: object | None = None,
        on_mic_health: Callable[[str, str], None] | None = None, agc_enabled: bool = True,
        warn_on_silence: bool = True, device_probe: Callable[[int | None], bool] | None = None,
        user_selected: bool | None = None,
        on_device_applied: Callable[[int | None, str, str, int], None] | None = None,
        pa_factory: Callable[[], object] | None = None,
        wake_word: str = "jarvis",
        on_unheard: Callable[[str, str], None] | None = None,
        prefer_local_whisper: bool = False,
    ) -> None:
        self._language, self._timeout = language, timeout_seconds
        self._is_speaking, self._on_volume = is_speaking, on_volume
        self._on_status, self._terminal, self._gemini = on_status, terminal, gemini
        self._on_language_detected, self._on_interrupt = on_language_detected, on_interrupt
        self._on_mic_health = on_mic_health
        # v1.3.4 — pedir para repetir: quem fala o pedido é quem integra
        # (o app fala via speaker); sem callback, só a tela mostra a frase.
        self._wake_word = normalize(wake_word or "jarvis") or "jarvis"
        self._on_unheard = on_unheard
        self._agc_enabled = bool(agc_enabled)
        self._device_probe = device_probe
        self._on_device_applied = on_device_applied
        self._pa_factory = pa_factory
        self._zero_alt_tried_names: set[str] = set()
        self._raw_devices_cache: list[AudioDeviceInfo] | None = None
        self._diag_seen: set[str] = set()
        self._last_applied: tuple[int | None, str, str, int] | None = None
        self._last_volume_time = 0.0
        self._total_fail_health_sent = False
        # Reabertura após erro fatal (v1.3.3): tentativas na rajada atual
        # e passo do backoff; zeram só quando a captura prova saúde
        # (frase completa ou leituras fluindo) — abrir o fluxo não
        # prova nada se a leitura morrer logo depois.
        self._reopen_attempts = 0
        self._backoff_step = 0
        self._stream_opened_at = 0.0
        self._capture_error_health_sent = False
        self._stop_event, self._reopen_event, self._lock = threading.Event(), threading.Event(), threading.Lock()
        self._listening = threading.Event()
        self._phrase_queue: queue.Queue[tuple[sr.AudioData | None, str | None, float, int]] = queue.Queue()

        self._recognizer = sr.Recognizer()
        self._recognizer.energy_threshold, self._recognizer.pause_threshold = DEFAULT_ENERGY_THRESHOLD, 0.65
        self._recognizer.dynamic_energy_threshold = True
        self._transcriber = MultiEngineTranscriber(
            self._recognizer,
            language=language,
            gemini=gemini,
            prefer_local_whisper=prefer_local_whisper,
        )
        self._vad = AdaptiveVadRecorder(on_volume=on_volume)
        self._health = MicHealthMonitor(
            warn_after_seconds=SILENCE_WARN_SECONDS if warn_on_silence else float("inf"),
        )

        # _requested_device_index = o que o usuário pediu; _device_index = alvo
        # atual de captura; _active_device_index = o que está REALMENTE em uso.
        self._requested_device_index = device_index
        self._user_selected = (device_index is not None) if user_selected is None else bool(user_selected)
        self._device_index: int | None = device_index
        self._active_device_index: int | None = None
        self._requested_applied = False
        self.device_verified = False
        self._mic = None
        self.device_name, self.sample_rate = "Microfone Padrão", 16000
        # v1.3.3 — última transcrição do botão "Testar microfone" (None quando
        # o teste não transcreveu nada). O app lê para exibir o que foi dito.
        self.last_mic_test_transcription: str | None = None
        # Entrada realmente em uso (pode ser outra host API do mesmo
        # aparelho físico): host API e taxa nativa dela. A captura em si
        # é sempre convertida para 16 kHz mono (sample_rate acima).
        self.host_api = ""
        self.native_rate = 16000
        self._init_microphone()
        self._worker = threading.Thread(target=self._capture_loop, name="jarvis-mic-capture", daemon=True)

    # -- dispositivos -------------------------------------------------------
    def _probe_ok(self, device_index: int | None) -> bool:
        if self._device_probe is None:
            return True
        try:
            return bool(self._device_probe(device_index))
        except Exception as exc:
            # v1.3.4 (Frente C): sonda falhou — trata como "não ok", com registro.
            logger.debug("Sonda de dispositivo %r falhou: %s", device_index, exc)
            return False

    def _diag_once(self, key: str, message: str) -> None:
        # O loop de captura reenumera/reabre a cada ~0,3s sem microfone:
        # sem isto o log de diagnóstico cresceria sem parar.
        if key not in self._diag_seen:
            self._diag_seen.add(key)
            diag_log(message)

    def _open_verified(
        self, device_index: int | None,
        raw_devices: list[AudioDeviceInfo] | None = None,
        *, allow_alternatives: bool = True,
    ) -> object | None:
        """Cria o microfone e PROVA que ele abre (entra e sai do fluxo).

        Abertura NATIVA (``NativeMicrophone``: taxa/canais do aparelho,
        convertido para 16 kHz mono). Se a entrada pedida recusar —
        clássico da entrada WASAPI forçada a mono/int16 — tenta
        automaticamente o MESMO microfone físico pelas outras host APIs
        (DirectSound/WDM/MME), avisando. Nunca troca para outro aparelho
        físico aqui: isso é decisão de quem chama, sempre avisada.
        """
        if raw_devices is None:
            raw_devices = self._raw_devices_cache
        entries: list[AudioDeviceInfo] = []
        if device_index is not None and allow_alternatives:
            try:
                entries = candidate_entries(device_index, raw_devices)
            except Exception as exc:
                logger.debug("Candidatos de entrada para %r falharam: %s", device_index, exc)
                entries = []
        indices: list[int | None] = [d.index for d in entries] or [device_index]
        by_index = {d.index: d for d in entries}
        for pos, idx in enumerate(indices):
            if not self._probe_ok(idx):
                diag_log(f"Abertura recusada pela sonda de teste: índice={idx}")
                continue
            mic = NativeMicrophone(idx, pa_factory=self._pa_factory, raw_devices=raw_devices)
            try:
                with mic as source:
                    if getattr(source, "stream", None) is None:
                        raise OSError("fluxo vazio ao abrir")
            except Exception as exc:
                self._diag_once(
                    f"open-fail-{idx}-{exc}",
                    f"Falha ao abrir microfone índice={idx} "
                    f"host_api={(by_index.get(idx).host_api if idx in by_index else '')!r}: {exc}",
                )
                continue
            diag_log(
                f"Microfone aberto: índice={idx} nome={mic.device_name!r} "
                f"host_api={mic.host_api!r} taxa_nativa={mic.native_rate} "
                f"canais_nativos={mic.native_channels} (convertido p/ 16 kHz mono)"
            )
            if pos > 0:
                name = mic.device_name or (
                    by_index[idx].name if idx in by_index else self.device_name)
                host = mic.host_api or (by_index[idx].host_api if idx in by_index else "")
                self._notify_host_api_alternative(name, host, idx)
            return mic
        # Sem caminho legado (v1.3.2): o sr.Microphone forçava mono/int16,
        # o formato que o WASAPI recusa — a tela mostrava o nome certo com
        # a captura quebrada por dentro. Se nada nativo abriu, é falha de
        # verdade: None, com o motivo no diagnóstico (quem chama decide o
        # fallback avisado — ver _init_microphone).
        diag_log(
            f"Não consegui abrir o microfone índice={device_index} em nenhuma "
            f"entrada nativa (tentadas: {indices})."
        )
        return None

    def _notify_host_api_alternative(self, name: str, host_api: str,
                                     index: int | None) -> None:
        host_label = host_api or "outra entrada do Windows"
        message = (
            f"A entrada principal do microfone '{name}' não abriu; abri o mesmo "
            f"microfone via {host_label} (índice {index}). É o mesmo aparelho, "
            "só outra porta de entrada do Windows."
        )
        diag_log(message)
        self._emit_health("host_api_alternativo", message)
        if self._on_status:
            self._on_status(f"🎙️ Mesmo microfone aberto via {host_label}")

    def _describe(self, device_index: int | None, devs: list[AudioDeviceInfo],
                  mic: object | None = None) -> None:
        # A captura entregue ao VAD/STT é sempre 16 kHz mono (convertida);
        # native_rate guarda a taxa real do aparelho, para diagnóstico.
        self.sample_rate = 16000
        mic_name = str(getattr(mic, "device_name", "") or "")
        mic_host = str(getattr(mic, "host_api", "") or "")
        mic_rate = getattr(mic, "native_rate", None)
        for d in devs:
            if d.index == device_index:
                self.device_name = mic_name or d.name
                self.host_api = mic_host or d.host_api
                self.native_rate = int(mic_rate) if mic_rate else int(d.sample_rate or 16000)
                return
        if mic_name:
            self.device_name = mic_name
        elif device_index is None:
            self.device_name = "Microfone Padrão"
        self.host_api = mic_host
        if mic_rate:
            self.native_rate = int(mic_rate)

    def _apply_mic(self, mic: object, fallback_index: int | None,
                   devs: list[AudioDeviceInfo]) -> int | None:
        """Registra o microfone realmente aplicado e avisa quem integra.

        O índice ativo pode ser o de outra host API do mesmo aparelho
        físico (``mic.device_index``); ``on_device_applied`` dispara
        sempre que o aparelho/entrada em uso muda de verdade.
        """
        mic_index = getattr(mic, "device_index", None)
        active = mic_index if isinstance(mic_index, int) else fallback_index
        self._mic = mic
        self._total_fail_health_sent = False
        self._device_index = active
        self._active_device_index = active
        self._describe(active, devs, mic)
        applied = (active, self.device_name, self.host_api, self.native_rate)
        if applied != self._last_applied:
            self._last_applied = applied
            diag_log(
                f"Microfone aplicado: índice={active} nome={self.device_name!r} "
                f"host_api={self.host_api!r} taxa_nativa={self.native_rate}"
            )
            if self._on_device_applied is not None:
                try:
                    self._on_device_applied(active, self.device_name,
                                            self.host_api, self.native_rate)
                except Exception as exc:
                    # v1.3.4 (Frente C): o aparelho FOI aplicado; só o aviso
                    # falhou — registra e segue.
                    logger.debug("Callback de aparelho aplicado falhou: %s", exc)
        return active

    def _init_microphone(self) -> bool:
        """(Re)abre o microfone respeitando a escolha do usuário.

        Retorna True quando o dispositivo em uso é o desejado (o pedido do
        usuário, ou um padrão resolvido quando nada foi pedido). Se o
        dispositivo pedido não abrir, avisa e usa o padrão — nunca finge
        que a seleção foi aplicada.
        """
        try:
            raw_devs = list_input_devices(dedupe=False)
        except Exception as exc:
            logger.debug("Lista de microfones indisponível: %s", exc)
            raw_devs = []
        devs = dedupe_input_devices(list(raw_devs))
        requested = self._requested_device_index
        enum_key = "enum-" + repr(
            [(d.index, d.name, d.host_api) for d in raw_devs] + [requested])
        if enum_key not in self._diag_seen:
            self._diag_seen.add(enum_key)
            log_device_enumeration(
                raw_devs, devs,
                selection_source="usuario" if self._user_selected else "padrao_ou_heuristica",
                chosen=next((d for d in raw_devs if d.index == requested), requested),
            )

        if requested is not None:
            self._raw_devices_cache = raw_devs
            mic = self._open_verified(requested)
            if mic is not None:
                # Outra host API do mesmo aparelho físico conta como
                # aplicado: é o microfone que o usuário escolheu.
                self._apply_mic(mic, requested, raw_devs)
                self._requested_applied = True
                self.device_verified = True
                return True
            self._requested_applied = False
            self.device_verified = False
            label = next((d.name for d in devs if d.index == requested), f"índice {requested}")
            self._emit_health(
                "dispositivo_falhou",
                f"Não consegui abrir o microfone selecionado ({label}). "
                f"Usando o microfone padrão do Windows. {ZERO_SIGNAL_GUIDANCE}",
            )
            if self._on_status:
                self._on_status("⚠️ Microfone selecionado indisponível — usando o padrão")

        candidates: list[int | None] = []
        if requested is None:
            try:
                picked = pick_default_device_index(devs)
            except Exception as exc:
                logger.debug("Não foi possível escolher o microfone padrão: %s", exc)
                picked = None
            if picked is not None:
                candidates.append(picked)
        candidates.append(None)
        for idx in candidates:
            if requested is not None and idx == requested:
                continue
            mic = self._open_verified(idx)
            if mic is not None:
                self._apply_mic(mic, idx, raw_devs)
                self._requested_applied = requested is None
                self.device_verified = True
                return requested is None

        self._mic = None
        self._active_device_index = None
        self.device_verified = False
        if not self._total_fail_health_sent:
            self._total_fail_health_sent = True
            self._emit_health(
                "dispositivo_falhou",
                "Não consegui abrir nenhum microfone neste computador. "
                f"{ZERO_SIGNAL_GUIDANCE}",
            )
        return False

    @property
    def active_device_index(self) -> int | None:
        """Índice do microfone realmente em uso (None = padrão do Windows)."""
        return self._active_device_index

    @property
    def requested_device_index(self) -> int | None:
        """Índice que o usuário pediu (pode diferir do ativo se ele falhou)."""
        return self._requested_device_index

    @property
    def reopen_attempts(self) -> int:
        """Tentativas de reabertura na rajada atual de erro fatal (0 = ok)."""
        return self._reopen_attempts

    @property
    def mic_status_line(self) -> str:
        """Linha de saúde para a tela: "Microfone: OK" ou o último erro.

        Ver ``jarvis.diagnostics.mic_status_line``: "Microfone: último
        erro: <tipo>: <resumo> (Nx, HH:MM:SS)".
        """
        return _diag_mic_status_line()

    def _note_capture_recovered(self) -> None:
        """A captura provou saúde: zera a rajada de erro e avisa a tela.

        Chamado quando uma frase completa sai do fluxo, quando uma
        janela de zero é descartada com sinal recente, ou quando o idle
        lê com sucesso por 2s seguidos. Antes, a volta era silenciosa
        e ninguém sabia que tinha falhado — nem que tinha voltado.
        """
        if self._reopen_attempts <= 0:
            return
        self._reopen_attempts = 0
        self._backoff_step = 0
        self._capture_error_health_sent = False
        diag_log(
            f"Microfone '{self.device_name}' recuperado após falha de "
            f"captura; captura retomada no mesmo aparelho."
        )
        self._emit_health(
            "sinal_ok",
            f"O microfone '{self.device_name}' voltou a captar sinal.",
        )

    def _reopen_same_device(self) -> bool:
        """Reabre o MESMO dispositivo após erro fatal (nunca o padrão).

        Fecha o microfone atual e tenta de novo o aparelho em uso — com
        as outras host APIs do MESMO aparelho físico como alternativa
        (``_open_verified`` já faz isso). A escolha do usuário
        (``_requested_device_index``) nunca muda aqui: se o aparelho
        sumiu, o loop continua tentando ele com backoff, em vez de
        trocar sozinho para o padrão do Windows. True = reaberto.
        """
        target = (self._active_device_index if self._active_device_index is not None
                  else self._requested_device_index)
        with self._lock:
            old, self._mic = self._mic, None
        if old is not None:
            try:
                old.close()
            except Exception as exc:
                logger.debug("Falha ao fechar o microfone anterior: %s", exc)
        raw = self._raw_devices_cache
        if raw is None:
            try:
                raw = list_input_devices(dedupe=False)
            except Exception as exc:
                logger.debug("Lista de microfones indisponível na reabertura: %s", exc)
                raw = []
            self._raw_devices_cache = raw
        mic = self._open_verified(target, raw)
        if mic is None:
            with self._lock:
                self._mic = old
            return False
        self._apply_mic(mic, target, raw)
        self.device_verified = True
        return True

    def set_device(self, device_index: int) -> bool:
        """Troca o microfone; retorna True SOMENTE se o pedido foi aplicado."""
        with self._lock:
            self._requested_device_index = device_index
            self._user_selected = True
            self._device_index = device_index
            self._health.reset()
            self._zero_alt_tried_names.clear()
            applied = self._init_microphone()
            self._reopen_event.set()
            return bool(applied and self._requested_applied)

    def refresh_devices(self) -> list[AudioDeviceInfo]:
        """Relista os microfones (ex.: um USB plugado depois da abertura)."""
        try:
            return list_input_devices()
        except Exception as exc:
            logger.debug("Lista de microfones indisponível: %s", exc)
            return []

    def set_sensitivity(self, value: float) -> None:
        self._vad.set_sensitivity(value)

    def set_silence_duration(self, seconds: float) -> None:
        """Pausa de silêncio que fecha uma frase (v1.3.4; ver vad_recorder)."""
        self._vad.set_silence_duration(seconds)

    def set_ambient_filter(self, nivel: str) -> None:
        """v1.7.0: leve / normal / forte — quanto barulho de fundo é descartado."""
        self._vad.set_ambient_filter(nivel)

    def set_local_whisper(self, enabled: bool) -> None:
        """Ativa/desativa a camada 0 local (Whisper GPU) na transcrição."""
        self._transcriber.set_local_whisper(enabled)

    @property
    def capturando_fala(self) -> bool:
        """Alguém está falando agora, ou a última frase ainda está sendo transcrita."""
        vad = self._vad
        return bool(getattr(vad, "frase_em_curso", False)
                    or time.monotonic() - getattr(vad, "fim_da_ultima_frase", 0.0) < 3.0)

    def set_wake_word(self, word: str) -> None:
        """Palavra de ativação usada para não confundir 'jarvis' solto com frase truncada."""
        self._wake_word = normalize(word or "jarvis") or "jarvis"

    def set_agc_enabled(self, enabled: bool) -> None:
        """Liga/desliga o ganho automático (AGC) aplicado antes do VAD."""
        self._agc_enabled = bool(enabled)

    def set_language(self, lang_code: str) -> None:
        self._transcriber.set_language_mode(lang_code)

    # -- saúde do microfone ---------------------------------------------------
    def _emit_health(self, state: str, message: str) -> None:
        logger.warning("Saúde do microfone [%s]: %s", state, message)
        if self._on_mic_health:
            try:
                self._on_mic_health(state, message)
            except Exception as exc:
                # v1.3.4 (Frente C): a saúde JÁ foi logada acima; só o
                # callback da tela falhou — registra e segue.
                logger.debug("Callback de saúde do microfone falhou: %s", exc)

    def _try_zero_signal_alternative(self) -> bool:
        """Silêncio absoluto: tenta o mesmo aparelho via outra host API.

        Uma entrada WASAPI pode abrir mas entregar só zeros; a entrada
        MME/DirectSound do MESMO microfone físico costuma entregar o
        sinal. Vale mesmo para microfone escolhido pelo usuário (não é
        trocar de aparelho), sempre avisado, uma vez por aparelho e por
        episódio de silêncio. True = reabrir o fluxo na nova entrada.
        """
        active = self._active_device_index
        if active is None:
            return False
        key = (self.device_name or str(active)).strip().lower()
        if key in self._zero_alt_tried_names:
            return False
        self._zero_alt_tried_names.add(key)
        try:
            raw_devs = list_input_devices(dedupe=False)
        except Exception as exc:
            logger.debug("Alternativa sem sinal abortada (sem lista): %s", exc)
            return False
        alternatives = [
            d for d in host_api_alternatives(active, raw_devs) if d.index != active
        ]
        if not alternatives:
            return False
        diag_log(
            f"Silêncio absoluto em '{self.device_name}' (índice {active}, "
            f"{self.host_api or '?'}): tentando o mesmo microfone via "
            f"{alternatives[0].host_api or '?'} (índice {alternatives[0].index})."
        )
        for alt in alternatives:
            mic = self._open_verified(alt.index, raw_devs, allow_alternatives=False)
            if mic is None:
                continue
            self._apply_mic(mic, alt.index, raw_devs)
            self._requested_applied = True
            self.device_verified = True
            self._health.reset()
            self._notify_host_api_alternative(
                self.device_name, self.host_api or alt.host_api, alt.index)
            return True
        diag_log("Alternativa de host API também não abriu; mantendo a entrada atual.")
        return False

    def _note_zero_signal(self, window_seconds: float,
                          *, vad_stream: object | None = None) -> bool:
        """Processa uma janela de RMS zero; True = reabrir o fluxo (fallback).

        Guarda (v1.3.3): se o fluxo medido viu sinal real recentemente
        (RMS > 0 nos últimos ``ZERO_SIGNAL_RECENT_SECONDS``), NÃO há
        "zero sinal" — a janela de 35 chunks foi um dropout isolado, e
        trocar/reabrir o dispositivo por causa dela é o que derrubava a
        captura. Nesse caso só registra e segue no MESMO dispositivo.
        """
        last_signal_at = getattr(vad_stream, "last_signal_at", None)
        if last_signal_at is not None:
            # v1.7.0: este fluxo JÁ entregou som de verdade. Silêncio digital depois disso é a
            # trava de ruído do próprio microfone (comum em microfone de mesa/USB) quando a sala
            # fica quieta — não é defeito. Trocar de entrada (ex.: WASAPI -> DirectSound) aqui
            # deixava o Jarvis surdo: o som chegava distorcido e o "Jarvis" virava outra coisa.
            agora = time.monotonic()
            if agora - getattr(self, "_gate_log_at", -1e9) >= 300.0:
                self._gate_log_at = agora
                diag_log(
                    f"Silêncio digital em '{self.device_name}' índice={self._active_device_index} "
                    f"(trava de ruído do microfone; sinal real há {agora - float(last_signal_at):.1f}s) "
                    "— normal, seguindo no mesmo aparelho."
                )
            return False
        if last_signal_at is not None:
            ago = time.monotonic() - float(last_signal_at)
            if ago <= ZERO_SIGNAL_RECENT_SECONDS:
                last_rms = int(getattr(vad_stream, "last_rms", 0) or 0)
                diag_log(
                    f"Janela de silêncio absoluto IGNORADA em '{self.device_name}' "
                    f"índice={self._active_device_index}: sinal real há {ago:.1f}s "
                    f"(último RMS {last_rms}) — sem troca de dispositivo."
                )
                return False
        # v1.6.0: registra no máximo uma vez a cada 30 s (antes eram 2 linhas por
        # segundo com o microfone no mudo, enchendo o log e o disco).
        agora = time.monotonic()
        self._zero_log_count = getattr(self, "_zero_log_count", 0) + 1
        if agora - getattr(self, "_zero_log_at", -1e9) >= 30.0:
            repetidas = self._zero_log_count - 1
            diag_log(
                f"Janela de silêncio absoluto (RMS zero, ~{window_seconds:.1f}s) em "
                f"'{self.device_name}' índice={self._active_device_index} "
                f"host_api={self.host_api!r} taxa_nativa={self.native_rate}"
                + (f" (+{repetidas} iguais nos últimos 30 s)" if repetidas > 0 else "")
            )
            self._zero_log_at, self._zero_log_count = agora, 0
        # Antes de avisar/cair para o padrão: o mesmo aparelho físico por
        # outra host API pode ser a correção inteira.
        if self._try_zero_signal_alternative():
            return True
        action = self._health.note_zero_window(window_seconds, user_selected=self._user_selected)
        if action == "warn":
            self._emit_health(
                "sem_sinal",
                f"Sem sinal do microfone '{self.device_name}'. {ZERO_SIGNAL_GUIDANCE}",
            )
            if self._on_status:
                self._on_status("⚠️ Microfone sem sinal — verifique o dispositivo")
            return False
        if action == "fallback":
            self._emit_health(
                "fallback",
                "O microfone ficou sem sinal por muito tempo; trocando para o "
                "microfone padrão do Windows.",
            )
            if self._on_status:
                self._on_status("⚠️ Trocando para o microfone padrão (o anterior estava sem sinal)")
            self._requested_device_index = None
            self._user_selected = False
            self._health.reset()
            self._init_microphone()
            return True
        return False

    def _note_signal(self) -> None:
        self._zero_alt_tried_names.clear()
        if self._health.note_signal():
            self._emit_health("sinal_ok", f"O microfone '{self.device_name}' voltou a captar sinal.")

    def self_test(self) -> tuple[bool, str]:
        """Teste rápido do microfone ativo: ele abre e entrega áudio?"""
        idx = self._active_device_index if self._active_device_index is not None else self._device_index
        ok = False
        if idx is not None:
            try:
                ok = bool(test_device_connectivity(idx))
            except Exception as exc:
                logger.debug("Teste de conectividade de %r falhou: %s", idx, exc)
                ok = False
            if not ok:
                # O mesmo aparelho por outra host API também conta.
                try:
                    raw_devs = list_input_devices(dedupe=False)
                    for alt in host_api_alternatives(idx, raw_devs):
                        if test_device_connectivity(alt.index, raw_devices=raw_devs):
                            ok = True
                            break
                except Exception as exc:
                    logger.debug("Alternativas por host API falharam: %s", exc)
        if not ok and self._mic is not None:
            ok = True  # o loop de captura já está com o fluxo aberto
        if ok:
            message = f"Microfone '{self.device_name}' respondendo normalmente."
            self._emit_health("teste_ok", message)
            if self._on_status:
                self._on_status("🎙️ Teste de microfone: OK")
        else:
            message = (
                f"O microfone '{self.device_name}' não respondeu ao teste. "
                f"Verifique a conexão e o botão de mudo. {ZERO_SIGNAL_GUIDANCE}"
            )
            self._emit_health("teste_falhou", message)
            if self._on_status:
                self._on_status("⚠️ Teste de microfone falhou — veja o painel de áudio")
        return ok, message

    # -- volume ao vivo -------------------------------------------------------
    def _publish_volume(self, level: float, rms: int, noise: int,
                        threshold: int, is_voice: bool) -> None:
        """Publica um nível no callback on_volume (nunca mata a captura)."""
        if self._on_volume is None:
            return
        try:
            self._on_volume(level, rms, noise, threshold, is_voice)
        except TypeError:
            try:
                self._on_volume(level)
            except Exception as exc:
                logger.debug("Callback de volume (1 arg) falhou: %s", exc)
        except Exception as exc:
            # v1.3.4 (Frente C): o callback nunca pode matar a captura, mas
            # a falha fica no log em vez de sumir.
            logger.debug("Callback de volume falhou: %s", exc)

    def _publish_volume_throttled(self, level: float) -> None:
        """on_volume do fluxo medido: no máximo 1 callback a cada ~50 ms."""
        if self._on_volume is None:
            return
        now = time.monotonic()
        if now - self._last_volume_time < 0.05:
            return
        self._last_volume_time = now
        try:
            self._on_volume(float(level))
        except Exception as exc:
            logger.debug("Callback de volume (throttled) falhou: %s", exc)  # nunca mata a captura

    def mic_speech_test(self, seconds: float = 3.0, transcribe: bool = False) -> tuple[bool, int, str]:
        """Teste de FALA (3 s): o microfone entrega voz de verdade?

        Diferente do ``self_test`` (só conectividade: abre e entrega
        áudio), este escuta de verdade pelo microfone NATIVO, publica o
        nível via ``on_volume`` enquanto roda e diz se houve voz. É o
        teste do botão "Testar" — o que responde "o Jarvis está me
        ouvindo?". Devolve ``(ouviu, pico_rms, veredito_pt-BR)``.

        v1.3.3 — ``transcribe=True`` (só o botão "Testar" usa): os quadros
        de áudio já lidos para medir o nível são guardados e transcritos
        no fim pelo mesmo transcriber da escuta; o veredito passa a trazer
        ``Você disse: "<transcrição>"`` e a transcrição fica em
        ``last_mic_test_transcription``. A transcrição nunca derruba o
        teste: qualquer falha só deixa o veredito sem ela. Sem
        ``transcribe`` o comportamento é exatamente o de antes.
        """
        name = self.device_name or "Microfone Padrão"
        seconds = max(0.5, min(10.0, float(seconds or 3.0)))
        self.last_mic_test_transcription = None
        idx = (self._active_device_index if self._active_device_index is not None
               else self._device_index)
        raw_devs = self._raw_devices_cache
        if raw_devs is None:
            try:
                raw_devs = list_input_devices(dedupe=False)
            except Exception as exc:
                logger.debug("Teste de fala sem lista de aparelhos: %s", exc)
                raw_devs = None
        entries: list[int | None] = []
        if idx is not None:
            try:
                entries = [d.index for d in candidate_entries(idx, raw_devs)] or [idx]
            except Exception as exc:
                logger.debug("Candidatos do teste de fala falharam: %s", exc)
                entries = [idx]
        else:
            entries = [None]
        mic = None
        for entry in entries:
            candidate = NativeMicrophone(entry, pa_factory=self._pa_factory,
                                         raw_devices=raw_devs)
            try:
                candidate.__enter__()
            except Exception as exc:
                logger.debug("Abertura de candidato %r no teste falhou: %s", entry, exc)
                continue
            if candidate.stream is None:
                candidate.close()
                continue
            mic = candidate
            break
        if mic is None:
            verdict = (
                f"Não consegui abrir o microfone '{name}' para o teste de fala. "
                f"Verifique a conexão e o botão de mudo. {ZERO_SIGNAL_GUIDANCE}"
            )
            diag_log(f"Teste de fala falhou ao abrir: microfone '{name}' índice={idx}")
            self._emit_health("teste_falhou", verdict)
            return False, 0, verdict

        tracker = LevelTracker(sensitivity=self._vad.sensitivity)
        peak_rms = 0
        heard = False
        frames = bytearray()  # v1.3.3: só usado com transcribe=True
        deadline = time.monotonic() + seconds
        last_publish = 0.0
        try:
            while time.monotonic() < deadline and not self._stop_event.is_set():
                try:
                    data = mic.stream.read(1024, exception_on_overflow=False)
                except TypeError:
                    data = mic.stream.read(1024)
                except Exception as exc:
                    logger.debug("Leitura no teste de fala falhou: %s", exc)
                    data = b""
                if not data:
                    time.sleep(0.02)
                    continue
                level, is_voice = tracker.update(compute_rms(bytes(data)))
                peak_rms = max(peak_rms, tracker.last_scaled_rms)
                if is_voice:
                    heard = True
                    if transcribe:
                        frames.extend(bytes(data))
                now = time.monotonic()
                if now - last_publish >= 0.05:
                    last_publish = now
                    self._publish_volume(level, tracker.last_scaled_rms,
                                         int(tracker.noise_floor),
                                         tracker.threshold, is_voice)
        finally:
            mic.close()
        if heard:
            verdict = f"Ouvindo você — pico {peak_rms} RMS no microfone '{name}'"
            if transcribe and frames:
                # Stream nativo convertido: 16 kHz mono int16 (ver
                # NativeMicrophone.SAMPLE_RATE/SAMPLE_WIDTH).
                try:
                    audio = sr.AudioData(bytes(frames), 16000, 2)
                    text, _engine = unpack_transcription(self._transcriber.transcribe(audio))
                    if text:
                        self.last_mic_test_transcription = text
                        verdict += f' — Você disse: "{text}"'
                        diag_log(f"Teste de fala transcreveu: \"{text}\"")
                except Exception as exc:  # transcrição nunca derruba o teste
                    logger.debug("Teste de fala sem transcrição: %s", exc)
            diag_log(f"Teste de fala OK: pico {peak_rms} RMS no microfone '{name}'")
            self._emit_health("teste_ok", verdict)
        else:
            verdict = (
                f"Sem sinal de voz em {seconds:g} s no microfone '{name}' — veja o diagnóstico"
            )
            diag_log(
                f"Teste de fala sem voz: pico {peak_rms} RMS no microfone '{name}'")
            self._emit_health("teste_falhou", verdict)
        return heard, peak_rms, verdict

    # -- captura --------------------------------------------------------------
    def _capture_loop(self) -> None:
        while not self._stop_event.is_set():
            if self._mic is None:
                self._init_microphone()
                if self._mic is None:
                    time.sleep(0.3)
                    continue

            with self._lock:
                mic = self._mic

            try:
                with mic as source:
                    if source.stream is None:
                        self._init_microphone()
                        time.sleep(0.2)
                        continue

                    # Fluxo aberto: marca quando abriu. O contador de
                    # tentativas NÃO zera aqui — abrir não prova nada se
                    # a leitura morrer logo depois; ele zera quando a
                    # captura prova saúde (frase completa ou leituras
                    # fluindo), em _note_capture_recovered.
                    self._stream_opened_at = time.monotonic()

                    s_rate = int(getattr(source, "SAMPLE_RATE", 16000) or 16000)
                    s_width = int(getattr(source, "SAMPLE_WIDTH", 2) or 2)
                    c_size = int(getattr(source, "CHUNK", 1024) or 1024)
                    # O fluxo é envolvido UMA vez por abertura (v1.3.2): o
                    # MESMO MeteredAudioStream alimenta o VAD e o medidor,
                    # no idle e na escuta — a barrinha sobe sempre que o
                    # microfone entrega som, não só dentro do record_phrase.
                    # Sem AGC, o ganho desliga mas o medidor continua.
                    vad_stream: object = MeteredAudioStream(
                        source.stream, on_volume=self._publish_volume_throttled,
                        verbose=False, agc_enabled=self._agc_enabled,
                    )

                    while not self._stop_event.is_set():
                        is_spk = bool(self._is_speaking and self._is_speaking())
                        if not self._listening.is_set() or is_spk:
                            try:
                                vad_stream.read(c_size, exception_on_overflow=False)
                            except CaptureStreamError:
                                # Fluxo morto no idle: sobe para reabrir o
                                # mesmo dispositivo (não gira em silêncio).
                                raise
                            except Exception as exc:
                                # Leitura descartada no idle: registra para o
                                # diagnóstico não ficar cego (o fatal sobe
                                # pelo CaptureStreamError acima).
                                logger.debug("Leitura descartada no idle: %s", exc)
                            if (self._reopen_attempts > 0
                                    and time.monotonic() - self._stream_opened_at >= 2.0):
                                # Idle lendo bem há 2s: a rajada acabou.
                                self._note_capture_recovered()
                            time.sleep(0.02)
                            continue

                        audio, typed, dur, peak_rms = self._vad.record_phrase(
                            stream=vad_stream, sample_rate=s_rate, sample_width=s_width,
                            chunk_size=c_size, is_speaking=self._is_speaking,
                            stop_event=self._stop_event, reopen_event=self._reopen_event,
                            terminal=self._terminal,
                        )
                        if dur == -1.0:
                            break
                        if dur == -2.0:
                            window_seconds = ZERO_CHUNKS_PER_WINDOW * c_size / float(max(s_rate, 8000))
                            if self._note_zero_signal(window_seconds, vad_stream=vad_stream):
                                break  # fallback aplicado: reabre no padrão
                            # Janela descartada (sinal recente) = leituras
                            # fluindo: a rajada de erro, se havia, acabou.
                            self._note_capture_recovered()
                            continue  # mesmo dispositivo: tenta de novo

                        if self._is_speaking and self._is_speaking():
                            continue

                        if typed or audio is not None:
                            if audio is not None:
                                self._note_signal()
                                tempo_resposta.frase_fechada(getattr(self._vad, "silence_duration", 0.0))
                            self._phrase_queue.put((audio, typed, dur, peak_rms))
                            # Frase completa = o fluxo funciona: zera a rajada.
                            self._note_capture_recovered()
            except Exception as exc:
                # Causa raiz do "Reconectando sem parar" (v1.3.2): TODA
                # exceção caía aqui com sleep fixo de 0,2s, sem backoff,
                # sem contador e sem registro — o erro sumia (só ia para
                # o logger, que some no pythonw) e o loop re-tentava a
                # mesma abertura para sempre. Agora: transitório não
                # reabre nem mostra "Reconectando"; fatal registra em
                # diagnostics, reabre NO MESMO dispositivo, com backoff
                # crescente (0,2s → 0,5s → 1s → máx 2s) e contador.
                if self._stop_event.is_set():
                    break
                record_capture_error(exc)
                if is_transient_read_error(exc):
                    # Rede de segurança: o normal é o transitório ser
                    # absorvido na leitura (Metered/_read_chunk) sem
                    # chegar aqui. Se escapar, só registra e segue.
                    logger.debug("Erro transitório de captura ignorado: %s", exc)
                    continue
                self._reopen_attempts += 1
                delay = REOPEN_BACKOFF_SECONDS[
                    min(self._backoff_step, len(REOPEN_BACKOFF_SECONDS) - 1)]
                self._backoff_step = min(
                    self._backoff_step + 1, len(REOPEN_BACKOFF_SECONDS) - 1)
                logger.warning(
                    "Falha de captura do microfone (tentativa %s): %s",
                    self._reopen_attempts, exc)
                if self._on_status:
                    self._on_status(
                        "⚠️ Reconectando o microfone... "
                        f"(tentativa {self._reopen_attempts})")
                if not self._capture_error_health_sent:
                    self._capture_error_health_sent = True
                    self._emit_health(
                        "captura_erro",
                        f"Falha ao captar do microfone '{self.device_name}': {exc}. "
                        f"Tentando de novo no mesmo aparelho. {self.mic_status_line}",
                    )
                self._reopen_same_device()
                # Backoff sempre, mesmo com a reabertura ok: sem ele, o
                # ciclo falha→reabre→falha martelava o aparelho a cada
                # ~0,2s quando o fluxo abria mas morria na leitura.
                self._stop_event.wait(delay)

    # v1.5.1: o app troca por "só na conversa ativa". Em espera, ruído do
    # ambiente que o STT não entendeu não vira "repete?" na tela a cada 2 s
    # nem enche o log — ninguém falou com o Jarvis.
    prompt_allowed: Callable[[], bool] = staticmethod(lambda: True)

    def _prompt_unheard(self, reason: str) -> None:
        """Pede para repetir de jeito natural (voz + tela), nunca em silêncio.

        ``reason`` é "vazio" (ouviu som, STT sem texto), "erro" (STT falhou)
        ou "truncado" (só 1 palavra solta). O callback ``on_unheard`` é quem
        fala de verdade (o app, via speaker); aqui a tela sempre mostra a
        frase, sem ícone de erro — não é erro do usuário, é o Jarvis que
        não pegou. O callback nunca pode derrubar a escuta.
        """
        try:
            allowed = bool(self.prompt_allowed())
        except Exception:
            allowed = True
        if not allowed:
            agora = time.monotonic()
            if agora - getattr(self, "_vazio_log_at", -1e9) >= 20.0:
                self._vazio_log_at = agora
                logger.info("Ouvi som em espera, mas a transcrição não trouxe palavras (%s); ignorado.", reason)
            else:
                logger.debug("Som sem fala em espera (%s); ignorado.", reason)
            if self._on_status:
                self._on_status("🟢 Ouvindo // Pode falar...")
            return
        message = retry_prompt_for(reason)
        logger.info("Não entendi a fala (%s); pedindo para repetir.", reason)
        if self._on_status:
            self._on_status(message)
        if self._on_unheard is not None:
            try:
                self._on_unheard(reason, message)
            except Exception as exc:
                logger.debug("Callback on_unheard falhou: %s", exc)

    def listen(self, idle_timeout: float = 1.0) -> str | None:
        if not self._worker.is_alive() and not self._stop_event.is_set():
            self._worker.start()
        self._listening.set()
        deadline = time.monotonic() + idle_timeout
        prompts_used = 0
        while not self._stop_event.is_set() and time.monotonic() < deadline:
            try:
                audio, typed, dur, peak_rms = self._phrase_queue.get(timeout=0.1)
            except queue.Empty:
                continue

            if typed:
                self._listening.clear()
                clean_typed, _ = unpack_transcription(typed)
                print(f"\n📋 [LOG CMD 1/4 - TECLADO] Digitado: \"{clean_typed}\"", flush=True)
                return clean_typed

            if audio is None or (self._is_speaking and self._is_speaking()):
                continue

            print(f"\n📋 [LOG CMD 1/4 - VOZ CAPTADA] ({dur:.1f}s | Pico: {peak_rms} RMS)", flush=True)
            if self._on_status:
                self._on_status("🧠 Processando sua voz...")

            inicio_stt = time.monotonic()
            try:
                raw_res = self._transcriber.transcribe(audio)
                text, engine = unpack_transcription(raw_res)
                failure_kind = getattr(self._transcriber, "last_failure_kind", None)
            except Exception as exc:
                # v1.3.4 — antes isto virava text="" silencioso e o loop só
                # voltava a escutar: erro de transcrição = silêncio.
                logger.error("Erro na transcrição: %s", exc)
                text, engine, failure_kind = "", "Erro", "erro"

            if text:
                tempo_resposta.transcricao(inicio_stt)
            else:
                tempo_resposta.esquecer()
            if text:
                if is_truncated_utterance(text, wake_word=self._wake_word):
                    # v1.3.4 — 1 palavra solta (não é wake nem comando): o
                    # STT quase sempre cortou a frase; pede a frase toda em
                    # vez de devolver a palavra solta como se fosse um pedido.
                    if prompts_used < MAX_UNHEARD_PROMPTS_PER_LISTEN:
                        prompts_used += 1
                        self._prompt_unheard("truncado")
                    continue
                self._listening.clear()
                self._phrase_queue.queue.clear()
                if self._on_language_detected:
                    self._on_language_detected(self._transcriber.last_detected_language)
                self._dispatch_success(text, engine=engine)
                return text

            # Sem texto, MAS houve áudio: ouvi, não entendi — pede para
            # repetir em vez de voltar ao silêncio. Sem áudio nenhum, o loop
            # só segue (silêncio não pede repetição).
            # "erro" = STT falhou (sem internet/indisponível); "vazio" = o
            # STT respondeu sem texto. Frases curtíssimas (< 0,5 s) não
            # pedem repetição: costumam ser ruído, não fala.
            reason = "erro" if (engine == "Erro" or failure_kind == "erro") else "vazio"
            if dur >= MIN_PHRASE_SECONDS_FOR_RETRY and prompts_used < MAX_UNHEARD_PROMPTS_PER_LISTEN:
                prompts_used += 1
                self._prompt_unheard(reason)
            elif self._on_status:
                self._on_status("🟢 Ouvindo // Pode falar...")
        return None

    def _transcribe(self, audio: sr.AudioData) -> str | None:
        try:
            res = self._recognizer.recognize_google(audio, language=self._language)
            text = str(res).strip() if res else ""
            if text:
                self._dispatch_success(text, engine="Google-Cloud")
                return text
        except (sr.UnknownValueError, sr.RequestError):
            pass
        return None

    def _dispatch_success(self, text: str, engine: str) -> None:
        print(f"📋 [LOG CMD 2/4 - LEITURA] Você falou: \"{text}\" (Motor: {engine})", flush=True)
        if self._on_status:
            self._on_status(f"Você disse: '{text}'")

    def close(self, timeout: float = 1.5) -> None:
        """Encerra a escuta de verdade (v1.4.0): sinaliza, espera a thread de
        captura sair e fecha o microfone — antes só sinalizava, e o fluxo
        PyAudio podia ficar aberto segurando o aparelho depois de fechar."""
        self._stop_event.set()
        self._reopen_event.set()
        self._listening.clear()
        worker = self._worker
        if worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=timeout)
        if worker.is_alive():
            # A thread ainda está dentro do fluxo: fechar o PyAudio debaixo
            # dela pode derrubar o processo. Ela é daemon e sai com o app.
            logger.debug("Thread de captura não saiu em %.1fs; deixando o fluxo com ela.", timeout)
            return
        with self._lock:
            mic, self._mic = self._mic, None
        if mic is not None and hasattr(mic, "close"):
            try:
                mic.close()
            except Exception as exc:
                logger.debug("Falha ao fechar o microfone no encerramento: %s", exc)
