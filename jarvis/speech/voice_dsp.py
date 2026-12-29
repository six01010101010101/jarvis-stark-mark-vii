"""Processamento DSP leve em NumPy para deixar a voz local (Piper) natural, fluida e sem cliques.

Roda em < 4 ms por frase:
- remove silêncios excessivos nas pontas e aplica micro-fades (zero clique/estalo);
- insere respiração natural (~170 ms) entre frases da mesma resposta;
- suaviza aspereza metálica (warmth shelf), adiciona ambiência sutil de estúdio e limitador macio;
- reamostra limpo para 48 kHz padrão do Windows (elimina engasgos de taxas quebradas como 20286 Hz).
"""

from __future__ import annotations

import numpy as np


def trim_edges(
    samples: np.ndarray,
    sample_rate: int,
    *,
    threshold: float = 0.012,
    pad_start_ms: float = 14.0,
    pad_end_ms: float = 45.0,
) -> np.ndarray:
    """Remove silêncio morto nas pontas preservando ataque suave e cauda natural."""
    if samples.size == 0:
        return samples
    active = np.flatnonzero(np.abs(samples) > threshold)
    if active.size == 0:
        return samples
    pad_s = int(sample_rate * pad_start_ms / 1000.0)
    pad_e = int(sample_rate * pad_end_ms / 1000.0)
    start = max(0, int(active[0]) - pad_s)
    end = min(samples.size, int(active[-1]) + pad_e)
    return samples[start:end]


def apply_fade(
    samples: np.ndarray,
    sample_rate: int,
    *,
    fade_in_ms: float = 8.0,
    fade_out_ms: float = 14.0,
) -> np.ndarray:
    """Aplica fade-in e fade-out em meio-cosseno para eliminar cliques nas bordas."""
    out = samples.copy()
    n = out.size
    if n < 8:
        return out
    n_in = min(n // 2, max(1, int(sample_rate * fade_in_ms / 1000.0)))
    n_out = min(n // 2, max(1, int(sample_rate * fade_out_ms / 1000.0)))
    if n_in > 1:
        ramp_in = 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, n_in, dtype=np.float32)))
        out[:n_in] *= ramp_in
    if n_out > 1:
        ramp_out = 0.5 * (1.0 + np.cos(np.linspace(0.0, np.pi, n_out, dtype=np.float32)))
        out[-n_out:] *= ramp_out
    return out


def join_speech_chunks(
    chunks: list[np.ndarray],
    sample_rate: int,
    *,
    pause_ms: float = 170.0,
) -> np.ndarray:
    """Une frases geradas pelo Piper com fade suave e pausa natural de respiração."""
    cleaned: list[np.ndarray] = []
    for raw in chunks:
        arr = np.asarray(raw, dtype=np.float32)
        if arr.size == 0:
            continue
        if np.issubdtype(np.asarray(raw).dtype, np.integer):
            arr = arr / 32768.0
        trimmed = trim_edges(arr, sample_rate)
        faded = apply_fade(trimmed, sample_rate)
        if faded.size > 0:
            cleaned.append(faded)
    if not cleaned:
        return np.zeros(0, dtype=np.int16)
    pause = np.zeros(max(1, int(sample_rate * pause_ms / 1000.0)), dtype=np.float32)
    parts: list[np.ndarray] = []
    for idx, piece in enumerate(cleaned):
        if idx > 0:
            parts.append(pause)
        parts.append(piece)
    merged = np.concatenate(parts)
    return humanize_pcm(merged, sample_rate)


def humanize_pcm(samples_f32: np.ndarray, sample_rate: int) -> np.ndarray:
    """Polimento acústico rápido: calor vocal, leve ambiência de estúdio e limitador suave."""
    x = np.asarray(samples_f32, dtype=np.float32)
    if x.size < 32:
        return np.clip(x * 32767.0, -32768.0, 32767.0).astype("<i2")

    # 1. Remove offset DC
    x = x - float(np.mean(x))

    # 2. Suavização sutil de agudos ásperos do vocoder VITS (3-tap warm filter, 22% blend)
    smooth = np.empty_like(x)
    smooth[0] = x[0]
    smooth[-1] = x[-1]
    smooth[1:-1] = 0.25 * x[:-2] + 0.50 * x[1:-1] + 0.25 * x[2:]
    warm = 0.78 * x + 0.22 * smooth

    # 3. Ambiência sutil de estúdio (duas reflexões curtas em ~17 ms e ~31 ms, 4.5% wet)
    d1 = max(1, int(sample_rate * 0.017))
    d2 = max(1, int(sample_rate * 0.031))
    amb = warm.copy()
    if warm.size > d1:
        amb[d1:] += 0.032 * warm[:-d1]
    if warm.size > d2:
        amb[d2:] += 0.018 * warm[:-d2]

    # 4. Normalização + limitador macio (tanh) para volume cheio sem clipar
    peak = float(np.max(np.abs(amb)))
    if peak > 1e-4:
        target = 0.86
        gain = min(1.8, target / peak)
        amb = np.tanh((amb * gain) * 1.08) / np.tanh(1.08)

    amb = apply_fade(amb, sample_rate, fade_in_ms=6.0, fade_out_ms=14.0)
    return np.clip(amb * 32767.0, -32768.0, 32767.0).astype("<i2")


def resample_pcm(pcm_int16: bytes, src_rate: int, dst_rate: int = 48000) -> bytes:
    """Reamostra PCM mono 16-bit para a taxa padrão da placa de som sem engasgos."""
    if not pcm_int16 or src_rate <= 0 or src_rate == dst_rate:
        return pcm_int16
    src = np.frombuffer(pcm_int16, dtype="<i2").astype(np.float32)
    if src.size < 2:
        return pcm_int16
    n_out = max(1, int(round(src.size * (dst_rate / float(src_rate)))))
    grid = np.linspace(0.0, float(src.size - 1), n_out, dtype=np.float64)
    dst = np.interp(grid, np.arange(src.size, dtype=np.float64), src)
    return np.clip(dst, -32768.0, 32767.0).astype("<i2").tobytes()
