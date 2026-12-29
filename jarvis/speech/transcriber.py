"""Motor de transcrição multicamada ultra-rápido (HTTPS L16 Direto + Google STT + Gemini)."""

from __future__ import annotations

from collections.abc import Callable

import json
import logging
import os
import queue
import re
import threading
import time
import urllib.request
from urllib.parse import urlencode

import speech_recognition as sr

logger = logging.getLogger(__name__)

HTTPS_SPEECH_ENDPOINT = "https://www.google.com/speech-api/v2/recognize"
# v1.7.0 (16/12): a 2ª camada do Google entra na disputa se a 1ª não responder nesse tempo (fica a que chegar
# primeiro). Antes ela só começava depois de a 1ª desistir (2,8 s): uma frase curta chegou a levar 6,8 s.
SEGUNDA_CAMADA_APOS_S = 1.0
SEGUNDA_CAMADA_POR_SEGUNDO_S = 0.12   # frase longa demora mais para subir e ser lida: espera um pouco mais
LIMITE_CAMADAS_S = 6.5
def _chave_da_biblioteca() -> str:
    """A chave pública que a própria biblioteca SpeechRecognition usa no Google (a do Chromium)."""
    try:
        from speech_recognition.recognizers.google import create_request_builder
        return create_request_builder(endpoint=HTTPS_SPEECH_ENDPOINT, key=None).key or ""
    except Exception:   # outra versão da biblioteca: a 1ª camada falha rápido e a 2ª (recognize_google) assume
        return ""


_CHAVE_DA_BIBLIOTECA = _chave_da_biblioteca()


def chave_do_google() -> str:
    """Chave da Speech API do Google: a sua (GOOGLE_SPEECH_KEY no .env) ou a pública da biblioteca.

    v1.7.0 (16/12): nenhuma chave fica mais escrita no código do Jarvis, que é público no GitHub."""
    return os.environ.get("GOOGLE_SPEECH_KEY", "").strip() or _CHAVE_DA_BIBLIOTECA


CHROME_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

LANGUAGE_PROFILES: dict[str, dict[str, str | None]] = {
    "auto": {"name": "🌐 Auto-Detectar (Poliglota)", "whisper_code": None, "bcp47": "pt-BR", "tts_voice": "pt-BR-AntonioNeural"},
    "pt":   {"name": "🇧🇷 Português (pt-BR)",       "whisper_code": "pt", "bcp47": "pt-BR", "tts_voice": "pt-BR-AntonioNeural"},
    "en":   {"name": "🇺🇸 English (en-US)",          "whisper_code": "en", "bcp47": "en-US", "tts_voice": "en-GB-RyanNeural"},
    "es":   {"name": "🇪🇸 Español (es-ES)",          "whisper_code": "es", "bcp47": "es-ES", "tts_voice": "es-ES-AlvaroNeural"},
    "ja":   {"name": "🇯🇵 日本語 (ja-JP)",            "whisper_code": "ja", "bcp47": "ja-JP", "tts_voice": "ja-JP-KeitaNeural"},
    "fr":   {"name": "🇫🇷 Français (fr-FR)",         "whisper_code": "fr", "bcp47": "fr-FR", "tts_voice": "fr-FR-HenriNeural"},
    "de":   {"name": "🇩🇪 Deutsch (de-DE)",          "whisper_code": "de", "bcp47": "de-DE", "tts_voice": "de-DE-ConradNeural"},
    "it":   {"name": "🇮🇹 Italiano (it-IT)",         "whisper_code": "it", "bcp47": "it-IT", "tts_voice": "it-IT-DiegoNeural"},
}


def unpack_transcription(raw_result: object) -> tuple[str, str]:
    """Desempacota de forma segura qualquer saída do transcriber (tuple, dict ou str) para (texto, idioma)."""
    if raw_result is None:
        return "", "pt"
    if isinstance(raw_result, tuple):
        text = str(raw_result[0] or "").strip() if len(raw_result) > 0 else ""
        lang = str(raw_result[1] or "pt").strip() if len(raw_result) > 1 else "pt"
        return text, lang
    if isinstance(raw_result, dict):
        # v1.3.4 (Frente C): valor None virava a string "None" ("lang": None
        # → idioma "None") — `or` garante os padrões de verdade.
        return (
            str(raw_result.get("text") or "").strip(),
            str(raw_result.get("lang") or "pt").strip(),
        )
    return str(raw_result).strip(), "pt"


def detect_language_code(text: str, default: str = "pt") -> str:
    from jarvis.speech.language_guard import detect_strict_language

    return detect_strict_language(text, current=default)


class MultiEngineTranscriber:
    """Converte áudio capturado em texto em tempo real com ou sem VPN."""

    def __init__(
        self,
        recognizer: sr.Recognizer,
        language: str = "pt-BR",
        gemini: object | None = None,
        prefer_local_whisper: bool = False,
    ) -> None:
        self._recognizer = recognizer
        self._language = language
        self._gemini = gemini
        self._prefer_local_whisper = bool(prefer_local_whisper)
        self.selected_lang_mode = "pt"
        self.last_detected_language = "pt"
        # v1.3.4 — por que a última transcrição falhou (None = ok):
        # "erro" = ao menos uma camada levantou exceção (sem internet, STT
        # indisponível); "vazio" = as camadas responderam mas nenhuma
        # devolveu texto (ouviu som, não entendeu palavra). O listener usa
        # isto para pedir para repetir com a frase certa, em vez de silêncio.
        self.last_failure_kind: str | None = None
        self._layer_error = False

    def set_language_mode(self, lang_code: str) -> None:
        # v1.3.4 (Frente C): código None/"" derrubava o listener com
        # AttributeError no split — ignora e mantém o modo atual.
        if not lang_code or not isinstance(lang_code, str):
            logger.debug("Modo de idioma ignorado (código inválido: %r)", lang_code)
            return
        code = lang_code.split("-")[0].lower() if "-" in lang_code else lang_code.lower()
        if code in LANGUAGE_PROFILES:
            self.selected_lang_mode = code
            if code != "auto":
                self._language = str(LANGUAGE_PROFILES[code]["bcp47"] or "pt-BR")
                self.last_detected_language = code
            print(f"[JARVIS IDIOMA] 🌐 Modo alterado para: {LANGUAGE_PROFILES[code]['name']}", flush=True)

    def set_local_whisper(self, enabled: bool) -> None:
        """Ativa ou desativa a camada 0 local (Whisper GPU da Agência)."""
        self._prefer_local_whisper = bool(enabled)

    def transcribe(self, audio: sr.AudioData) -> tuple[str | None, str]:
        """Tenta transcrever o áudio através de múltiplas camadas de baixa latência."""
        self._layer_error = False
        self.last_failure_kind = None
        from jarvis.speech import voice_tuning
        audio = voice_tuning.limpar_audio(audio)  # v1.6.0: tira grave de fundo e chiado
        # Camada 0 (local GPU): Whisper na placa de vídeo (~45-80 ms, sem internet).
        if self._prefer_local_whisper:
            from jarvis.speech import local_whisper_stt
            text, motor = local_whisper_stt.transcribe_audio(audio)
            if text:
                self.last_detected_language = detect_language_code(
                    text, self.selected_lang_mode if self.selected_lang_mode != "auto" else "pt"
                )
                return text, motor
        # Camadas 1 e 2 (Google): a 1ª é HTTPS direto com PCM L16 16kHz (mais rápida, sem flac.exe); a 2ª, o
        # Recognizer pelo endpoint HTTPS. Se a 1ª demorar, a 2ª começa junto e vale a que responder primeiro.
        text, motor = self._google_em_disputa(audio)
        if text:
            self.last_detected_language = detect_language_code(text, self.selected_lang_mode if self.selected_lang_mode != "auto" else "pt")
            return text, motor

        # Camada 3: Gemini Audio API Autenticada
        text = self._transcribe_gemini(audio)
        if text:
            self.last_detected_language = detect_language_code(text, self.selected_lang_mode if self.selected_lang_mode != "auto" else "pt")
            return text, "Gemini-Neural"

        self.last_failure_kind = "erro" if self._layer_error else "vazio"
        return None, "None"

    def _google_em_disputa(self, audio: sr.AudioData) -> tuple[str | None, str]:
        """1ª camada já; a 2ª quando a 1ª falhar, voltar vazia ou passar do tempo de espera. Devolve (texto, motor)."""
        respostas: queue.Queue = queue.Queue()

        def rodar(motor: str, camada: Callable[[sr.AudioData], str | None]) -> None:
            try:
                respostas.put((motor, camada(audio)))
            except Exception as exc:          # a camada já registra o próprio erro; aqui só não pode travar
                self._layer_error = True
                logger.debug("Camada %s falhou: %s", motor, exc)
                respostas.put((motor, None))

        def disparar(motor: str, camada: Callable[[sr.AudioData], str | None]) -> None:
            threading.Thread(target=rodar, args=(motor, camada), name=f"jarvis-stt-{motor}", daemon=True).start()

        try:
            segundos = len(audio.frame_data) / float(max(1, audio.sample_rate * audio.sample_width))
        except Exception:
            segundos = 3.0
        espera_1a = SEGUNDA_CAMADA_APOS_S + SEGUNDA_CAMADA_POR_SEGUNDO_S * min(segundos, 15.0)
        disparar("Google-HTTPS-Direct", self._transcribe_https_l16)
        rodando, segunda, inicio = 1, False, time.monotonic()
        while rodando:
            restante = LIMITE_CAMADAS_S - (time.monotonic() - inicio)
            if restante <= 0:
                break
            try:
                motor, texto = respostas.get(timeout=restante if segunda else min(restante, max(0.0, espera_1a - (time.monotonic() - inicio))))
            except queue.Empty:
                if not segunda:               # a 1ª está lenta: a 2ª entra na disputa
                    segunda, rodando = True, rodando + 1
                    logger.debug("Transcrição: 1ª camada lenta (%.1f s); 2ª camada em paralelo.", espera_1a)
                    disparar("Google-STT", self._transcribe_google_https)
                continue
            rodando -= 1
            if texto:
                return texto, motor
            if not segunda:                   # a 1ª voltou sem texto ou com erro: tenta a 2ª, como antes
                segunda, rodando = True, rodando + 1
                disparar("Google-STT", self._transcribe_google_https)
        if rodando:
            self._layer_error = True          # alguma camada nem respondeu no limite: é falha, não silêncio
        return None, "None"

    def _transcribe_https_l16(self, audio: sr.AudioData) -> str | None:
        """Envia PCM 16-bit 16kHz diretamente via HTTPS com cabeçalho de navegador real."""
        try:
            raw_pcm = audio.get_raw_data(convert_rate=16000, convert_width=2)
            if not raw_pcm:
                return None
            params = urlencode({
                "client": "chromium",
                "lang": self._language,
                "key": chave_do_google(),
                "pFilter": 0,
            })
            url = f"{HTTPS_SPEECH_ENDPOINT}?{params}"
            req = urllib.request.Request(
                url,
                data=raw_pcm,
                headers={
                    "Content-Type": "audio/l16; rate=16000",
                    "User-Agent": CHROME_USER_AGENT,
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=2.8) as resp:
                body = resp.read().decode("utf-8", errors="ignore")
            return self._parse_chromium_json(body)
        except Exception as exc:
            self._layer_error = True
            logger.debug("Camada 1 (HTTPS L16) falhou: %s", exc)
            return None

    def _transcribe_google_https(self, audio: sr.AudioData) -> str | None:
        try:
            self._recognizer.operation_timeout = 2.8
            res = self._recognizer.recognize_google(
                audio,
                language=self._language,
                endpoint=HTTPS_SPEECH_ENDPOINT,
            )
            clean = str(res).strip()
            return clean if clean else None
        except sr.UnknownValueError:
            # O Google respondeu, só não achou palavra (ruído): é "vazio",
            # não falha de conexão — antes virava "erro" e o Jarvis dizia que
            # o reconhecimento de voz tinha caído.
            return None
        except Exception as exc:
            self._layer_error = True
            logger.debug("Camada 2 (Google STT HTTPS) falhou: %s", exc)
            return None

    # v1.5.0: em espera (sem conversa ativa) o barulho do ambiente NÃO vai para
    # o Gemini — gastava a cota gratuita a cada ruído. O app troca este
    # predicado para "só durante a conversa ativa".
    gemini_allowed: "Callable[[], bool]" = staticmethod(lambda: True)

    def _transcribe_gemini(self, audio: sr.AudioData) -> str | None:
        if not self._gemini or not hasattr(self._gemini, "transcribe_audio"):
            return None
        try:
            if not self.gemini_allowed():
                return None
        except Exception:
            return None
        try:
            wav_bytes = audio.get_wav_data(convert_rate=16000, convert_width=2)
            clean = self._gemini.transcribe_audio(wav_bytes)
            return str(clean).strip() if clean else None
        except Exception as exc:
            self._layer_error = True
            logger.debug("Camada 3 (Gemini Audio) falhou: %s", exc)
            return None

    @staticmethod
    def _parse_chromium_json(response_text: str) -> str | None:
        for line in response_text.splitlines():
            line_str = line.strip()
            if not line_str:
                continue
            try:
                data = json.loads(line_str)
                results = data.get("result", [])
                if results:
                    alts = results[0].get("alternative", [])
                    if alts and "transcript" in alts[0]:
                        transcript = str(alts[0]["transcript"]).strip()
                        if transcript:
                            return transcript
            except Exception as exc:
                # Linha malformada do STT: ignora SÓ ela e tenta a próxima,
                # com registro — antes era `continue` silencioso.
                logger.debug("Linha de transcrição ignorada (%r): %s", line_str[:80], exc)
                continue
        return None
