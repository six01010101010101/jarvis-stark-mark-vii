"""Voz gerada no próprio PC (v1.7.0): Piper, com vozes abertas em português do Brasil.

O Ken pediu no máximo 3 s entre parar de falar e a voz do Jarvis. A voz da Microsoft (Edge) depende
do servidor dela, que no dia 16/12 variou de 0,4 s a 7 s por frase. Esta roda no processador:

- ~0,1 a 0,4 s por frase (umas 20 vezes mais rápido que a própria fala), sem internet;
- vozes em ``Jarvis/vozes`` (pt_BR-cadu-medium e pt_BR-faber-medium, domínio público — CC0).
  No teste de 16/12 o Whisper entendeu 99% das palavras do cadu (a Microsoft: 96%);
- o "Tom" da engrenagem vale aqui também: a frase é gerada um pouco mais rápida e tocada mais devagar
  na mesma proporção — mesma duração, voz mais grave — sem processar o áudio (só muda a taxa do WAV);
- sem o Piper instalado ou sem o modelo, ``disponivel()`` dá False e o Jarvis usa a voz da Microsoft.
"""

from __future__ import annotations

import logging
import threading
import time
import wave
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

PASTA_VOZES = Path(__file__).resolve().parents[2] / "vozes"
VOZES_LOCAIS: dict[str, str] = {
    "pt_BR-cadu-medium": "Cadu: grave e clara (recomendada)",
    "pt_BR-faber-medium": "Faber: mais leve",
}
VOZ_LOCAL_PADRAO = "pt_BR-cadu-medium"

_trava = threading.Lock()          # o fonetizador do Piper (espeak) não é para duas frases ao mesmo tempo
_carregadas: dict[str, Any] = {}
_aquecidas: set[str] = set()
_falhou: set[str] = set()


def _modelo(voz: str) -> Path:
    return PASTA_VOZES / f"{voz}.onnx"


def disponivel(voz: str | None = None) -> bool:
    """Dá para falar com a voz local agora (Piper instalado + modelo e configuração na pasta)?"""
    voz = voz or VOZ_LOCAL_PADRAO
    if voz not in VOZES_LOCAIS or voz in _falhou:
        return False
    if not (_modelo(voz).is_file() and Path(f"{_modelo(voz)}.json").is_file()):
        return False
    try:
        import piper_tts  # noqa: F401
    except Exception:
        return False
    return True


def fator_do_tom(tom_hz: float) -> float:
    """Tom da engrenagem (-30 a +30, igual ao da Microsoft) -> quanto a voz desce (0,8) ou sobe (1,2).

    -18 (o do Ken) dá 0,88: 12% mais grave, o que ficou natural no teste; mais que isso a voz começa a
    soar "de gigante"."""
    return max(0.8, min(1.2, 1.0 + float(tom_hz) / 150.0))


def escala_da_velocidade(velocidade_ppm: float) -> float:
    """Velocidade da engrenagem (175 = normal) -> duração da fala no Piper (1,0 = ritmo natural da voz)."""
    return max(0.5, min(1.8, 175.0 / max(100.0, min(300.0, float(velocidade_ppm)))))


def _carregar(voz: str) -> Any:
    modelo = _carregadas.get(voz)
    if modelo is None:
        from piper_tts import PiperVoice
        inicio = time.monotonic()
        caminho = _modelo(voz)
        try:
            import json
            import onnxruntime as ort
            from piper_tts.voice import PiperConfig

            # Em CPUs com muitos núcleos (12+), 2 threads evitam contenção no VITS e
            # aceleram a síntese em ~3,5x (~155 ms vs ~580 ms em frase curta).
            so = ort.SessionOptions()
            so.intra_op_num_threads = 2
            so.inter_op_num_threads = 1
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            so.add_session_config_entry("session.intra_op.allow_spinning", "0")
            sess = ort.InferenceSession(str(caminho), sess_options=so, providers=["CPUExecutionProvider"])
            with open(f"{caminho}.json", "r", encoding="utf-8") as f:
                cfg = PiperConfig.from_dict(json.load(f))
            modelo = PiperVoice(session=sess, config=cfg)
        except Exception:
            modelo = PiperVoice.load(str(caminho))
        _carregadas[voz] = modelo
        logger.info("Voz local %s carregada em %.2f s.", voz, time.monotonic() - inicio)
    return modelo


def sintetizar(texto: str, destino: Path, *, voz: str | None = None, tom_hz: float = 0,
               velocidade: float = 175, volume: float = 1.0) -> bool:
    """Gera o WAV da frase em ``destino``. False = não deu (quem chamou usa a voz da Microsoft)."""
    voz = voz if voz in VOZES_LOCAIS else VOZ_LOCAL_PADRAO
    texto = (texto or "").strip()
    if not texto or not disponivel(voz):
        return False
    fator = fator_do_tom(tom_hz)
    try:
        import numpy as np
        from piper_tts import SynthesisConfig
        with _trava:
            try:
                modelo = _carregar(voz)
            except Exception as exc:
                _falhou.add(voz)      # modelo ou biblioteca com problema: não tenta de novo nesta sessão
                logger.warning("Voz local %s não carregou (%s): usando a voz da Microsoft.", voz, exc)
                return False
            base = getattr(modelo.config, "length_scale", None) or 1.0
            # Prosódia humanizada: noise_scale=0.68 traz naturalidade/calor vocal e
            # noise_w_scale=0.80 varia a duração das sílabas como fala humana (em vez de metrônomo).
            # Compensação suave do fator de tom evita esmagar consoantes em vozes mais graves.
            fator_comp = max(0.88, fator ** 0.5)
            cfg = SynthesisConfig(
                length_scale=base * escala_da_velocidade(velocidade) * fator_comp,
                noise_scale=0.68,
                noise_w_scale=0.80,
                normalize_audio=True,
                volume=max(0.05, min(1.0, float(volume))),
            )
            pedacos = [c.audio_int16_array for c in modelo.synthesize(texto, syn_config=cfg)]
            taxa = int(modelo.config.sample_rate)
        if not pedacos:
            return False
        from jarvis.speech.voice_dsp import join_speech_chunks

        pcm = join_speech_chunks(pedacos, taxa, pause_ms=260.0)
        if pcm.size == 0:
            return False
        destino.parent.mkdir(parents=True, exist_ok=True)
        temporario = destino.with_suffix(f".{threading.get_ident()}.tmp")
        with wave.open(str(temporario), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(max(8000, int(round(taxa * fator))))   # tocar mais devagar = mais grave
            w.writeframes(pcm.tobytes())
        temporario.replace(destino)
        return True
    except Exception as exc:
        logger.warning("Voz local falhou (%s): usando a voz da Microsoft.", exc)
        return False


def limpar_cache(pasta: Path, limite_mb: float = 200.0) -> int:
    """Mantém os WAVs da voz local no cache abaixo do limite (apaga os mais antigos). Devolve quantos apagou.

    Cada resposta falada fica no cache (WAV ~40 KB por segundo de fala); sem isso a pasta cresceria
    centenas de MB por mês. Uma fala apagada é refeita em ~0,2 s se for preciso de novo."""
    try:
        arquivos = sorted(
            ((f.stat().st_mtime, f.stat().st_size, f) for pat in ("tts_lc_*.wav", "tts_kk_*.wav", "tts_qw_*.wav") for f in pasta.glob(pat)),
            key=lambda item: item[0],
        )
    except OSError:
        return 0
    total, limite, apagados = sum(t for _, t, _ in arquivos), limite_mb * 1024 * 1024, 0
    for _, tamanho, arquivo in arquivos:
        if total <= limite:
            break
        try:
            arquivo.unlink()
            total -= tamanho
            apagados += 1
        except OSError:
            continue
    return apagados


def aquecida(voz: str | None = None) -> bool:
    return (voz if voz in VOZES_LOCAIS else VOZ_LOCAL_PADRAO) in _aquecidas


def aquecer(voz: str | None = None) -> bool:
    """Carrega o modelo e gera uma frase curta (o 1º pedido de verdade já sai rápido). Só pesa na 1ª vez."""
    voz = voz if voz in VOZES_LOCAIS else VOZ_LOCAL_PADRAO
    if voz in _aquecidas:
        return True
    if not disponivel(voz):
        return False
    try:
        with _trava:
            list(_carregar(voz).synthesize("Pronto."))
        _aquecidas.add(voz)
        return True
    except Exception as exc:
        logger.warning("Voz local não aqueceu (%s).", exc)
        return False
