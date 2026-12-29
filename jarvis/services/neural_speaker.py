"""Motor de voz neural limpa do J.A.R.V.I.S. (pt-BR-AntonioNeural) com parada instantânea e cache."""

from __future__ import annotations

import asyncio
import ctypes
import hashlib
import logging
from pathlib import Path
import queue
import random
import re
import threading
import time
from typing import Callable

from jarvis.contracts import Speaker
from jarvis.speech import voice_tuning
from jarvis.speech.native_player import play_mp3_native

logger = logging.getLogger(__name__)

FOLGA_DA_FALA_S = 0.3   # v1.7.0: espera mínima antes do "um instante" (a fala do cache sai antes disso)

CACHE_DIR = Path(__file__).resolve().parent.parent.parent / "jarvis_sounds" / "tts_cache"
DEFAULT_MALE_VOICE = "pt-BR-AntonioNeural"
DEFAULT_FEMALE_VOICE = "pt-BR-FranciscaNeural"

LANGUAGE_VOICES: dict[str, str] = {
    "pt": "pt-BR-AntonioNeural", "en": "en-GB-RyanNeural", "es": "es-ES-AlvaroNeural",
    "ja": "ja-JP-KeitaNeural", "fr": "fr-FR-HenriNeural", "de": "de-DE-ConradNeural", "it": "it-IT-DiegoNeural",
}

THINKING_FILLERS = (
    "Só um instante.", "Deixa eu ver.", "Já te respondo.", "Um segundinho.",
)


def tirar_prefixo(texto: str, prefixo: str) -> str | None:
    """O que sobra de ``texto`` depois de ``prefixo`` (comparando palavra por palavra). None = não começa com ele."""
    pw = re.findall(r"\w+", (prefixo or "").lower())
    if not pw:
        return None
    ms = list(re.finditer(r"\w+", texto or ""))
    if len(ms) < len(pw) or [m.group(0).lower() for m in ms[:len(pw)]] != pw:
        return None
    return texto[ms[len(pw) - 1].end():].lstrip(" .,;:!?…").strip()


def split_into_chunks(text: str) -> list[str]:
    return [c.strip() for c in re.split(r"(?<=[.!?।:;])\s+", str(text or "").strip()) if c.strip()]


class SafeNeuralSpeaker:
    """Executor assíncrono para chamadas de fala sem bloquear a UI."""

    def __init__(self, tts_engine: object) -> None:
        self.tts_engine = tts_engine
        self.audio_queue: queue.Queue[tuple[str, Callable[[], None] | None]] = queue.Queue()
        self.is_speaking = False

    def speak_async(self, text: str, lang: str = "pt", on_complete: Callable[[], None] | None = None) -> None:
        def _worker() -> None:
            self.is_speaking = True
            try:
                getattr(self.tts_engine, "say")(text)
            finally:
                self.is_speaking = False
                if on_complete:
                    on_complete()
        threading.Thread(target=_worker, name="tts-async", daemon=True).start()


NeuralSpeakerStream = SafeNeuralSpeaker


class _Vez:
    """Fila justa da fala (v1.7.0): cada fala pega a senha na hora em que é pedida e toca nessa ordem.

    Um Lock comum não garante ordem: o "Um instante, Senhor." pedido antes podia sair DEPOIS da resposta.
    """

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._proxima = 0
        self._atual = 0

    def senha(self) -> int:
        with self._cond:
            s = self._proxima
            self._proxima += 1
            return s

    def esperar(self, senha: int) -> None:
        with self._cond:
            while self._atual != senha:
                self._cond.wait()

    def liberar(self) -> None:
        with self._cond:
            self._atual += 1
            self._cond.notify_all()


class NeuralSpeaker(Speaker):
    """Sintetizador oficial do Jarvis (voz masculina pt-BR-AntonioNeural) com parada instantânea."""

    def __init__(self, fallback: Speaker, on_start: Callable[[], None], on_end: Callable[[], None]) -> None:
        self._fallback, self._on_start, self._on_end = fallback, on_start, on_end
        self._vez = _Vez()
        self._profile, self._voice = "male", DEFAULT_MALE_VOICE
        self._lang_code = "pt"
        self.is_speaking = False
        self._stop_event = threading.Event()
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        threading.Thread(target=self._limpar_cache_local, name="jarvis-limpa-cache-voz", daemon=True).start()
        self._stream = SafeNeuralSpeaker(self)
        self._voz_forcada: str | None = None
        # v1.7.0 (resposta rápida): começo da resposta já falado enquanto o cérebro escrevia o resto.
        self._antecipa_trava = threading.Lock()
        self._antecipado = ""
        self._antecipado_em = 0.0
        self._antecipado_cortado = False
        # v1.7.0: um arquivo de voz é gerado uma vez só, mesmo pedido por duas threads ao mesmo tempo.
        self._arquivos_trava = threading.Lock()
        self._arquivos: dict[str, threading.Lock] = {}
        # v1.7.0: fila de respostas seguidas (várias perguntas numa fala): a próxima já é
        # gerada enquanto a anterior toca, sem buraco de silêncio entre elas.
        self._fila: queue.Queue | None = None
        self._fila_thread: threading.Thread | None = None
        self._fila_cancelada = False
        # Cada stop() abre uma "geração" nova: falas pedidas antes dele e ainda na espera não saem mais.
        self._geracao = 0
        try:
            from jarvis.services import tempo_resposta
            from jarvis.speech import edge_rapido
            tempo_resposta.ao_fechar_frase(self._aquecer_voz_rapida)
        except Exception:
            pass

    @staticmethod
    def _aquecer_voz_rapida() -> None:
        if voice_tuning.CONFIG.get("provedor") == "local":
            from jarvis.speech import kokoro_gpu_tts, qwen_gpu_tts, voz_local, wav_player
            threading.Thread(target=wav_player.warm_up, name="jarvis-aquece-audio-out", daemon=True).start()
            voz = voice_tuning.CONFIG.get("voz_local")
            if qwen_gpu_tts.is_qwen_voice(voz):
                if not qwen_gpu_tts.aquecida():
                    threading.Thread(target=qwen_gpu_tts.aquecer, name="jarvis-aquece-qwen", daemon=True).start()
                return
            if kokoro_gpu_tts.is_kokoro_voice(voz):
                if not kokoro_gpu_tts.aquecida(voz):
                    threading.Thread(target=kokoro_gpu_tts.aquecer, args=(voz,), name="jarvis-aquece-kokoro",
                                     daemon=True).start()
                return
            if voz_local.disponivel(voz):
                if not voz_local.aquecida(voz):   # trocou de voz na engrenagem: carrega enquanto a fala é transcrita
                    threading.Thread(target=voz_local.aquecer, args=(voz,), name="jarvis-aquece-voz-local",
                                     daemon=True).start()
                return            # a voz sai do PC: não precisa abrir conexão com a Microsoft
        if voice_tuning.CONFIG.get("voz_rapida", True):
            from jarvis.speech import edge_rapido
            edge_rapido.instancia().aquecer()

    def stop(self) -> None:
        """Interrompe qualquer reprodução de voz imediatamente ('Jarvis, pare')."""
        self._geracao += 1
        self._stop_event.set()
        self._fila_cancelada = True
        with self._antecipa_trava:
            if self._antecipado:
                self._antecipado_cortado = True   # o resto dessa resposta também não sai
        try:
            from jarvis.speech import wav_player
            wav_player.stop_playback()
        except Exception:
            pass
        try:
            import winsound
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass
        try:
            ctypes.windll.winmm.mciSendStringW("stop all", None, 0, 0)
            ctypes.windll.winmm.mciSendStringW("close all", None, 0, 0)
        except Exception:
            pass
        if hasattr(self._fallback, "stop"):
            self._fallback.stop()

    def set_voice(self, profile: str) -> bool:
        p = profile.lower()
        code = p.split("-")[0] if "-" in p else p
        if code in LANGUAGE_VOICES:
            self._profile, self._voice = code, LANGUAGE_VOICES[code]
        elif any(w in p for w in ("cinema", "ryan", "paul", "bettany", "ingles", "english")):
            self._profile, self._voice = "cinema", "en-GB-RyanNeural"
        elif any(w in p for w in ("fem", "maria", "mulher", "francisca")):
            self._profile, self._voice = "female", DEFAULT_FEMALE_VOICE
        else:
            self._profile, self._voice = "male", DEFAULT_MALE_VOICE
        if hasattr(self._fallback, "set_voice"):
            self._fallback.set_voice(self._profile)
        return True

    def set_language_voice(self, lang_code: str) -> str:
        from jarvis.speech.language_guard import normalize_lang_code

        code = normalize_lang_code(lang_code)
        self._lang_code = code
        if code in LANGUAGE_VOICES:
            self._voice = LANGUAGE_VOICES[code]
        return self._voice

    def get_voice(self) -> str:
        if self._usa_qwen():
            return "Jarvis Humano HD (Qwen3-TTS RTX 4060)"
        if self._usa_kokoro():
            from jarvis.speech import kokoro_gpu_tts
            return kokoro_gpu_tts.VOZES_KOKORO.get(str(voice_tuning.CONFIG.get("voz_local") or ""), "Jarvis Neural (RTX 4060)")
        if self._usa_local():
            from jarvis.speech import voz_local
            nome = voz_local.VOZES_LOCAIS.get(voice_tuning.CONFIG.get("voz_local"), "").split(":")[0]
            return f"{nome or 'Voz local'} (no PC)"
        if self._voice == DEFAULT_MALE_VOICE:
            return f"Neural Jarvis ({DEFAULT_MALE_VOICE})"
        if self._voice == DEFAULT_FEMALE_VOICE or self._profile == "female":
            return f"Neural Feminina ({DEFAULT_FEMALE_VOICE})"
        if self._voice == "en-GB-RyanNeural":
            return "Neural Cinema (en-GB-RyanNeural / Paul Bettany)"
        return f"Neural Poliglota ({self._voice})"

    @staticmethod
    def _limpar_cache_local() -> None:
        try:
            from jarvis.speech import voz_local
            apagados = voz_local.limpar_cache(CACHE_DIR)
            if apagados:
                logger.info("Cache da voz local: %d falas antigas apagadas (limite de 200 MB).", apagados)
        except Exception as exc:
            logger.debug("Limpeza do cache da voz local falhou: %s", exc)

    def _usa_qwen(self) -> bool:
        """Voz humana HD Qwen3-TTS-0.6B em streaming na RTX 4060."""
        if getattr(self, "_voz_forcada", None) is not None or voice_tuning.CONFIG.get("provedor") != "local":
            return False
        from jarvis.speech import qwen_gpu_tts
        return qwen_gpu_tts.is_qwen_voice(voice_tuning.CONFIG.get("voz_local")) and qwen_gpu_tts.is_available()

    def _usa_kokoro(self) -> bool:
        """Voz neural Kokoro-82M na RTX 4060 (via Agência local)."""
        if getattr(self, "_voz_forcada", None) is not None:
            return False
        if voice_tuning.CONFIG.get("provedor") != "local":
            return False
        from jarvis.speech import kokoro_gpu_tts
        return kokoro_gpu_tts.is_kokoro_voice(voice_tuning.CONFIG.get("voz_local")) and kokoro_gpu_tts.is_available()

    def _usa_local(self) -> bool:
        """v1.7.0: voz gerada no PC (Piper) — escolhida na engrenagem e com o modelo na pasta vozes."""
        if getattr(self, "_voz_forcada", None) is not None:
            return False          # "Ouvir" de um estilo da Microsoft na engrenagem
        if voice_tuning.CONFIG.get("provedor") != "local":
            return False
        from jarvis.speech import kokoro_gpu_tts, qwen_gpu_tts, voz_local
        voz = voice_tuning.CONFIG.get("voz_local")
        if qwen_gpu_tts.is_qwen_voice(voz) or kokoro_gpu_tts.is_kokoro_voice(voz):
            return voz_local.disponivel("pt_BR-faber-medium") or voz_local.disponivel(voz_local.VOZ_LOCAL_PADRAO)
        return voz_local.disponivel(voz)

    def _ajustes_da_voz(self) -> dict:
        return {**voice_tuning.CONFIG, **(getattr(self, "_ajuste_forcado", None) or {})}

    def _caminho_qwen(self, text: str) -> Path:
        c = self._ajustes_da_voz()
        lang = getattr(self, "_lang_code", "pt")
        chave = f"qwen_v2_{lang}_{c.get('voz_local')}_{c.get('volume')}_{text.strip()}"
        return CACHE_DIR / f"tts_qw_{hashlib.md5(chave.encode('utf-8')).hexdigest()[:16]}.wav"

    def _sintetizar_qwen(self, text: str, out_path: Path) -> bool:
        from jarvis.speech import qwen_gpu_tts
        c = self._ajustes_da_voz()
        lang = getattr(self, "_lang_code", "pt")
        return qwen_gpu_tts.sintetizar(text, out_path, volume=c.get("volume", 1.0), idioma=lang)

    def _caminho_kokoro(self, text: str) -> Path:
        c = self._ajustes_da_voz()
        chave = f"kokoro_v1_{c.get('voz_local')}_{c.get('velocidade')}_{c.get('volume')}_{text.strip()}"
        return CACHE_DIR / f"tts_kk_{hashlib.md5(chave.encode('utf-8')).hexdigest()[:16]}.wav"

    def _sintetizar_kokoro(self, text: str, out_path: Path) -> bool:
        from jarvis.speech import kokoro_gpu_tts
        c = self._ajustes_da_voz()
        return kokoro_gpu_tts.sintetizar(
            text, out_path, voz=c.get("voz_local"),
            velocidade=c.get("velocidade", 168), volume=c.get("volume", 1.0),
        )

    def _caminho_local(self, text: str) -> Path:
        c = self._ajustes_da_voz()
        chave = f"local_v2_{c.get('voz_local')}_{c.get('tom_hz')}_{c.get('velocidade')}_{c.get('volume')}_{text.strip()}"
        return CACHE_DIR / f"tts_lc_{hashlib.md5(chave.encode('utf-8')).hexdigest()[:16]}.wav"

    def _sintetizar_local(self, text: str, out_path: Path) -> bool:
        from jarvis.speech import kokoro_gpu_tts, qwen_gpu_tts, voz_local
        c = self._ajustes_da_voz()
        voz = c.get("voz_local")
        if qwen_gpu_tts.is_qwen_voice(voz) or kokoro_gpu_tts.is_kokoro_voice(voz):
            voz = "pt_BR-faber-medium" if voz_local.disponivel("pt_BR-faber-medium") else voz_local.VOZ_LOCAL_PADRAO
        return voz_local.sintetizar(text, out_path, voz=voz, tom_hz=c.get("tom_hz", 0),
                                    velocidade=c.get("velocidade", 175), volume=c.get("volume", 1.0))

    def _caminho_da_fala(self, text: str) -> Path:
        """Onde fica (no cache) a fala desse texto com a voz em uso agora."""
        if self._usa_elevenlabs(text):
            return self._caminho_elevenlabs(text)
        if self._usa_qwen():
            return self._caminho_qwen(text)
        if self._usa_kokoro():
            return self._caminho_kokoro(text)
        if self._usa_local():
            return self._caminho_local(text)
        return self._get_cache_path(text)

    def _usa_elevenlabs(self, text: str) -> bool:
        from jarvis.speech import elevenlabs_tts
        return getattr(self, "_voz_forcada", None) is None and elevenlabs_tts.disponivel(len(text))

    def _get_cache_path(self, text: str) -> Path:
        p = voice_tuning.parametros_edge(getattr(self, "_ajuste_forcado", None))
        chave = f"{self._voz_efetiva()}_{p['rate']}_{p['pitch']}_{p['volume']}_{text.strip()}"
        digest = hashlib.md5(chave.encode("utf-8")).hexdigest()[:16]
        return CACHE_DIR / f"tts_{digest}.mp3"

    @staticmethod
    def _caminho_elevenlabs(text: str) -> Path:
        c = voice_tuning.CONFIG
        chave = f"eleven_{c.get('elevenlabs_voz_id')}_{c.get('elevenlabs_modelo')}_{c.get('velocidade')}_{text.strip()}"
        return CACHE_DIR / f"tts_el_{hashlib.md5(chave.encode('utf-8')).hexdigest()[:16]}.mp3"

    def _synthesize_edge(self, text: str, out_path: Path) -> bool:
        if out_path.exists() and out_path.stat().st_size > 0:
            return True
        voz = self._voz_efetiva()
        # v1.7.0: conexões já abertas e dois pedidos em paralelo (~0,4 s em vez de 1,5-3 s).
        if voice_tuning.CONFIG.get("voz_rapida", True):
            from jarvis.speech import edge_rapido
            p = voice_tuning.parametros_edge(getattr(self, "_ajuste_forcado", None))
            dados = edge_rapido.instancia().sintetizar(text, voz, p["rate"], p["volume"], p["pitch"], prazo=6.0)
            if dados:
                temporario = out_path.with_suffix(f".{threading.get_ident()}.tmp")
                try:
                    temporario.write_bytes(dados)
                    temporario.replace(out_path)
                    return True
                except OSError:
                    temporario.unlink(missing_ok=True)
        async def _run() -> None:
            import edge_tts
            await edge_tts.Communicate(text, voz, **voice_tuning.parametros_edge(getattr(self, "_ajuste_forcado", None))).save(str(out_path))
        for _ in range(3):
            loop = asyncio.new_event_loop()
            try:
                loop.run_until_complete(asyncio.wait_for(_run(), timeout=6.5))
                if out_path.exists() and out_path.stat().st_size > 0:
                    return True
            except Exception:
                time.sleep(0.1)
            finally:
                loop.close()
        return False

    def _voz_efetiva(self) -> str:
        """Voz escolhida nas configurações (só troca as vozes em português)."""
        forcada = getattr(self, "_voz_forcada", None)
        if forcada:
            return forcada
        escolhida = voice_tuning.CONFIG.get("voz_neural") or ""
        if escolhida and self._voice in (DEFAULT_MALE_VOICE, DEFAULT_FEMALE_VOICE):
            return escolhida
        return self._voice

    def _preparar(self, pedaco: str) -> Path | None:
        """Gera (ou acha no cache) o mp3 de um pedaço. None = falhou."""
        chave = f"{self._voz_efetiva()}|{getattr(self, '_ajuste_forcado', None)}|{pedaco}"
        with self._arquivos_trava:
            trava = self._arquivos.setdefault(chave, threading.Lock())
            if len(self._arquivos) > 256:
                self._arquivos = {chave: trava}
        with trava:
            return self._preparar_sem_trava(pedaco)

    def _preparar_sem_trava(self, pedaco: str) -> Path | None:
        if self._usa_elevenlabs(pedaco):  # v1.7.0: opcional e com teto; se falhar, cai para a Edge
            from jarvis.speech import elevenlabs_tts
            arquivo = self._caminho_elevenlabs(pedaco)
            if (arquivo.exists() and arquivo.stat().st_size > 0) or elevenlabs_tts.sintetizar(pedaco, arquivo):
                return arquivo
        if self._usa_qwen():    # voz humana HD Qwen3-TTS na RTX 4060; se indisponível cai pro Piper
            arquivo = self._caminho_qwen(pedaco)
            if (arquivo.exists() and arquivo.stat().st_size > 0) or self._sintetizar_qwen(pedaco, arquivo):
                return arquivo
        if self._usa_kokoro():  # voz neural StyleTTS2 na RTX 4060 (~250 ms, 24 kHz); sem GPU cai pro Piper
            arquivo = self._caminho_kokoro(pedaco)
            if (arquivo.exists() and arquivo.stat().st_size > 0) or self._sintetizar_kokoro(pedaco, arquivo):
                return arquivo
        if self._usa_local():   # v1.7.0: voz do PC, ~0,2 s por frase; se falhar, cai para a Microsoft
            arquivo = self._caminho_local(pedaco)
            if (arquivo.exists() and arquivo.stat().st_size > 0) or self._sintetizar_local(pedaco, arquivo):
                return arquivo
        arquivo = self._get_cache_path(pedaco)
        return arquivo if self._synthesize_edge(pedaco, arquivo) else None

    @staticmethod
    def _pedacos(texto: str) -> list[str]:
        """v1.7.0: 1ª frase curta sai sozinha (começa a falar rápido); o resto vai em blocos grandes, que soam
        mais naturais que frase por frase: o 2º com até ~220 letras (fica pronto antes de a 1ª frase acabar), os
        seguintes com até ~400 (gerados enquanto o anterior toca)."""
        frases = []
        for frase in split_into_chunks(texto):   # "…horizonte de eventos: passou dali…" fica junto (soa natural)
            if frases and frases[-1].endswith((":", ";")):
                frases[-1] = f"{frases[-1]} {frase}"
            else:
                frases.append(frase)
        if len(frases) > 1 and len(frases[0]) < 14:  # "Claro." sozinho fica picado
            frases[0:2] = [f"{frases[0]} {frases[1]}"]
        if len(frases) <= 1 or not voice_tuning.CONFIG.get("fala_por_frases", True):
            return [texto]
        blocos, atual = [frases[0]], ""
        for frase in frases[1:]:
            if atual and len(atual) + len(frase) > (220 if len(blocos) == 1 else 400):
                blocos.append(atual)
                atual = frase
            else:
                atual = f"{atual} {frase}".strip()
        if atual:
            blocos.append(atual)
        return blocos

    def say(self, text: str, voz: str | None = None, ajuste: dict | None = None) -> None:
        clean = voice_tuning.texto_para_fala(text.strip(), idioma=getattr(self, "_lang_code", "pt"))
        if not clean:
            return
        self._dizer_com_senha(clean, voz, ajuste, self._vez.senha(), self._geracao)

    def dizer_sem_esperar(self, text: str) -> None:
        """Pede a fala agora (pega a senha já) e volta na hora; ela toca na ordem em que foi pedida."""
        clean = voice_tuning.texto_para_fala((text or "").strip(), idioma=getattr(self, "_lang_code", "pt"))
        if clean:
            threading.Thread(target=self._dizer_com_senha, args=(clean, None, None, self._vez.senha(), self._geracao),
                             name="jarvis-fala", daemon=True).start()

    def _dizer_com_senha(self, clean: str, voz: str | None, ajuste: dict | None, senha: int, geracao: int) -> None:
        self._vez.esperar(senha)
        try:
            self._dizer(self._sem_o_antecipado(clean, voz, ajuste), voz, ajuste, geracao=geracao)
        finally:
            self._vez.liberar()

    def _sem_o_antecipado(self, clean: str, voz: str | None, ajuste: dict | None) -> str:
        """Se o começo desta resposta já foi falado (antecipar), devolve só o resto ("" = nada)."""
        if voz is None and ajuste is None:
            with self._antecipa_trava:
                prefixo, cortado = self._antecipado, self._antecipado_cortado
                resto = tirar_prefixo(clean, prefixo) if prefixo else None
                if prefixo and (resto is not None or time.monotonic() - self._antecipado_em > 30):
                    self._antecipado, self._antecipado_cortado = "", False
            if resto is not None:   # o começo já foi falado: só o resto
                if cortado or not resto:
                    return ""
                return voice_tuning.texto_para_fala(resto)
        return clean

    def antecipar(self, frase: str) -> None:
        """v1.7.0: fala JÁ a 1ª frase da resposta, enquanto o cérebro ainda escreve o resto.
        Quando a resposta inteira chegar pelo say(), esse começo não é repetido."""
        clean = voice_tuning.texto_para_fala((frase or "").strip())
        if not clean:
            return
        fila = self._fila
        if fila is not None:
            self._preparar_em_segundo_plano(clean)
            fila.put((clean, True))
        else:
            # A senha é pega aqui, antes de a resposta inteira chegar: a ordem fica garantida.
            threading.Thread(target=self._tocar_com_senha, args=(clean, self._vez.senha(), self._geracao),
                             name="jarvis-antecipa", daemon=True).start()
        with self._antecipa_trava:
            self._antecipado, self._antecipado_em, self._antecipado_cortado = clean, time.monotonic(), False

    def _tocar_com_senha(self, clean: str, senha: int, geracao: int) -> None:
        """Toca exatamente este texto (sem tirar o antecipado), na vez da senha."""
        self._vez.esperar(senha)
        try:
            self._dizer(clean, None, None, geracao=geracao)
        finally:
            self._vez.liberar()

    # ---------------------------------------------------------------- fila
    def iniciar_fila(self) -> None:
        """Várias respostas seguidas: say() vira falar_em_fila() até terminar_fila()."""
        if self._fila is not None:
            return
        self._fila_cancelada = False
        self._fila = queue.Queue()
        self._fila_thread = threading.Thread(target=self._tocar_fila, args=(self._fila,), name="jarvis-fila-fala", daemon=True)
        self._fila_thread.start()

    def falar_em_fila(self, text: str) -> None:
        fila = self._fila
        if fila is None:
            self.say(text)
            return
        clean = voice_tuning.texto_para_fala((text or "").strip())
        if clean:
            self._preparar_em_segundo_plano(clean)
            fila.put((text, False))

    def terminar_fila(self, limite: float = 240.0) -> None:
        fila, thread = self._fila, self._fila_thread
        if fila is None:
            return
        fila.put(None)
        if thread is not None:
            thread.join(timeout=limite)
        self._fila, self._fila_thread = None, None

    def _tocar_fila(self, fila: queue.Queue) -> None:
        while True:
            item = fila.get()
            if item is None:
                return
            if self._fila_cancelada:
                continue
            texto, antecipada = item
            try:
                if antecipada:
                    self._tocar_com_senha(texto, self._vez.senha(), self._geracao)
                else:
                    self.say(texto)
            except Exception as exc:
                logger.debug("Fala da fila falhou: %s", exc)

    def _preparar_em_segundo_plano(self, clean: str) -> None:
        pedacos = self._pedacos(clean)
        if pedacos:
            threading.Thread(target=self._preparar_quieto, args=(pedacos[0],), name="jarvis-prepara-voz", daemon=True).start()

    def _preparar_quieto(self, pedaco: str) -> None:
        try:
            self._preparar(pedaco)
        except Exception:
            pass

    def _dizer(self, clean: str, voz: str | None, ajuste: dict | None, *, geracao: int | None = None) -> None:
        """Gera e toca (quem chama já está na sua vez da fila)."""
        if not clean or (geracao is not None and geracao != self._geracao):
            return   # nada a dizer, ou pediram para parar depois que esta fala entrou na espera
        if voz is None and ajuste is None:
            from jarvis.services import persona
            clean = persona.dosar_fala(clean)   # v1.7.0: o "chefe" sai só de vez em quando, como uma pessoa fala
        self.is_speaking = True
        self._stop_event.clear()
        self._voz_forcada, self._ajuste_forcado = voz, ajuste
        comecou = False
        try:
            # No Qwen3-TTS HD: se já estiver no cache toca em 0 ms; senão faz streaming PCM direto da GPU!
            if self._usa_qwen():
                cache_wav = self._caminho_qwen(clean)
                if cache_wav.exists() and cache_wav.stat().st_size > 0:
                    comecou = True
                    self._on_start()
                    from jarvis.services import tempo_resposta
                    tempo_resposta.voz_comecou()
                    if play_mp3_native(cache_wav, stop_event=self._stop_event):
                        return
                else:
                    from jarvis.speech import qwen_gpu_tts
                    c = self._ajustes_da_voz()

                    def _ao_iniciar_stream() -> None:
                        nonlocal comecou
                        if not comecou:
                            comecou = True
                            self._on_start()
                            from jarvis.services import tempo_resposta
                            tempo_resposta.voz_comecou()

                    if qwen_gpu_tts.falar_streaming(
                        clean, cache_wav, volume=c.get("volume", 1.0), idioma=getattr(self, "_lang_code", "pt"),
                        stop_event=self._stop_event, on_first_audio=_ao_iniciar_stream,
                    ):
                        return
            # No Kokoro GPU (~260 ms para 4 s de fala), manter até ~240 caracteres num único bloco
            # entrega prosódia contínua sem costura entre frases curtas.
            pedacos = [clean] if (self._usa_kokoro() and len(clean) <= 240) else self._pedacos(clean)
            # v1.7.0: enquanto um pedaço toca, o próximo já está sendo gerado.
            futuro: dict[int, Path | None] = {}

            def _gerar(i: int) -> None:
                futuro[i] = self._preparar(pedacos[i])

            trabalho = threading.Thread(target=_gerar, args=(0,), daemon=True)
            trabalho.start()
            for i, pedaco in enumerate(pedacos):
                if i == 0 and not comecou:
                    comecou = self._segurar_os_3_segundos(trabalho)
                trabalho.join(timeout=25)
                arquivo = futuro.get(i)
                if i + 1 < len(pedacos) and not self._stop_event.is_set():
                    trabalho = threading.Thread(target=_gerar, args=(i + 1,), daemon=True)
                    trabalho.start()
                if self._stop_event.is_set():
                    break
                if not comecou:
                    # v1.7.0: a esfera só vira "falando" quando o som sai de verdade.
                    comecou = True
                    self._on_start()
                    from jarvis.services import tempo_resposta
                    tempo_resposta.voz_comecou()
                tocou = bool(arquivo) and play_mp3_native(arquivo, stop_event=self._stop_event)
                if not tocou and not self._stop_event.is_set():
                    self._fallback.say(pedaco)
        finally:
            self._voz_forcada = self._ajuste_forcado = None
            self.is_speaking = False
            self._on_end()

    def _segurar_os_3_segundos(self, trabalho: threading.Thread) -> bool:
        """v1.7.0: meta de no máximo 3 s entre o Senhor parar de falar e a voz do Jarvis.

        Se a voz da resposta ainda não ficou pronta quando o prazo chega, toca um "Um instante,
        Senhor." que já está no cache (sai na hora) e a resposta vem logo depois. True = tocou.
        """
        from jarvis.services import persona, tempo_resposta
        prazo = tempo_resposta.prazo_primeira_voz()
        if prazo is None:
            return False
        # folga mínima: fala pedida já depois do prazo (ou que está no cache) fica pronta em instantes
        trabalho.join(timeout=max(FOLGA_DA_FALA_S, prazo - time.monotonic()))
        if not trabalho.is_alive() or self._stop_event.is_set():
            return False
        frase = persona.frase_pensando()
        arquivo = self._caminho_da_fala(voice_tuning.texto_para_fala(frase))
        if not (arquivo.exists() and arquivo.stat().st_size > 0):
            return False              # só vale se já estiver no cache (senão demoraria igual)
        self._on_start()
        tempo_resposta.voz_comecou()
        play_mp3_native(arquivo, stop_event=self._stop_event)
        return True

    def dizer_com_voz(self, text: str, voz: str, ajuste: dict | None = None) -> None:
        """Prévia de voz da engrenagem da Esfera (estilo = voz + tom + velocidade, sem salvar)."""
        self.say(text, voz=voz, ajuste=ajuste)

    def aquecer_frases(self, frases: list[str]) -> int:
        """v1.7.0: sintetiza no cache, em segundo plano, as falas curtas que saem toda hora.
        Devolve quantas ficaram prontas (as que já estavam no cache não custam nada)."""
        if self._usa_qwen():
            from jarvis.speech import qwen_gpu_tts, wav_player
            qwen_gpu_tts.aquecer()
            wav_player.warm_up()
            # No Qwen3-TTS pré-aquece apenas as 10 falas essenciais de ativação/pausa/espera
            frases = frases[:10]
        elif self._usa_kokoro():
            from jarvis.speech import kokoro_gpu_tts, wav_player
            kokoro_gpu_tts.aquecer(voice_tuning.CONFIG.get("voz_local"))
            wav_player.warm_up()
        elif self._usa_local():     # a voz do PC já fica carregada: a 1ª resposta não paga o carregamento
            from jarvis.speech import voz_local, wav_player
            voz_local.aquecer(voice_tuning.CONFIG.get("voz_local"))
            wav_player.warm_up()
        prontas = 0
        for frase in frases:
            try:
                if self._preparar(frase) is not None:
                    prontas += 1
            except Exception:
                continue
        return prontas

    def speak_async(self, text: str, on_complete: Callable[[], None] | None = None) -> None:
        self._stream.speak_async(text, on_complete=on_complete)

    def speak_thinking_filler(self) -> None:
        threading.Thread(target=self.say, args=(random.choice(THINKING_FILLERS),), daemon=True).start()
