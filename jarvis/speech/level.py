"""Nível de áudio compartilhado (v1.3.2): piso de ruído que não persegue a voz.

Bug que isto corrige (o "falei e a barrinha não subiu"): o piso de ruído
era inicializado a partir do PRIMEIRO chunk (``max(4, min(rms, 350))`` —
se o primeiro chunk já continha fala, o piso nascia no nível da fala)
e, enquanto não havia voz, era puxado PARA CIMA em direção a qualquer
rms abaixo do limiar (``piso*0.97 + rms*0.03``). Fala baixa, abaixo do
limiar, empurrava o limiar para cima de si mesma para sempre — ela
nunca cruzava, e o medidor ficava parado.

Regras do ``LevelTracker`` (usado pelo VAD, pelo ``MicLevelMonitor`` e
pelo ``MeteredAudioStream``, para os três concordarem):

- o piso nasce BAIXO (4.0), nunca a partir do primeiro chunk;
- adapta PARA BAIXO rápido quando o rms está abaixo do piso
  (``piso*0.85 + rms*0.15`` — o silêncio derruba o piso depressa);
- adapta PARA CIMA só devagar, e SÓ quando o rms está claramente
  abaixo do limiar de voz (``rms < limiar*0.7``) — nunca a partir de um
  chunk que parece fala;
- voz se ``rms >= limiar``, com piso absoluto de ~20 (após o fator de
  sensibilidade), para fala bem baixa não precisar de um piso quase zero;
- nível: voz -> ``min(1.0, max(0.32, sqrt((rms-piso)/(limiar*1.4))*0.68))``;
  sem voz -> proporcional até 0.45 (antes era 0.20, então som baixo mas
  presente era invisível), caindo a 0 no silêncio.

O ``rms`` que entra aqui é o RMS BRUTO do chunk; o fator de
sensibilidade (``sensibilidade/2.0``, o mesmo que o VAD sempre usou) é
aplicado por dentro. O limiar é calculado nas unidades já escaladas e
cai quando a sensibilidade sobe (``*(2.0/sensibilidade)``), como o
medidor ao vivo sempre fez — sensibilidade maior = limiar menor.
"""

from __future__ import annotations

import math
from collections import deque

ABSOLUTE_FLOOR = 20.0
INITIAL_NOISE_FLOOR = 4.0
MAX_NOISE_FLOOR = 400.0
# v1.7.0 — som constante do ambiente (ventilador, PC, ar): o mais baixo dos
# últimos ~2,5 s (40 blocos de 64 ms) é o fundo, porque a fala sempre tem pausas.
JANELA_DO_FUNDO = 40
# O limiar de voz nunca fica abaixo de piso x margem (antes, com sensibilidade
# 3, o limiar podia ficar ABAIXO do piso e o ruído de fundo virava "voz").
MARGEM_PADRAO = 1.45


def compute_level(rms: int, noise: float, threshold: int, is_voice: bool) -> float:
    """Nível 0..1 do medidor para um rms já escalado pela sensibilidade."""
    if is_voice:
        ratio = max(0.0, float(rms - noise)) / max(float(threshold * 1.4), 25.0)
        return min(1.0, max(0.32, math.sqrt(ratio) * 0.68))
    if rms <= 0:
        return 0.0
    base = float(rms) / max(float(threshold * 1.3), 20.0)
    return min(0.45, base * 0.45)


class LevelTracker:
    """Piso de ruído + limiar + nível, com a mesma matemática em todo lugar."""

    def __init__(self, sensitivity: float = 3.0,
                 noise_floor: float = INITIAL_NOISE_FLOOR, adaptar_ao_fundo: bool = False) -> None:
        self._sensitivity = self._clamp_sensitivity(sensitivity)
        self._noise_floor = max(1.0, float(noise_floor))
        self._level = 0.0
        self._is_voice = False
        self._last_scaled_rms = 0
        self._recentes: deque[int] = deque(maxlen=JANELA_DO_FUNDO)
        self.margem_minima = MARGEM_PADRAO
        # Só o detector de fala (VAD) segue o barulho constante da sala; o
        # medidor da tela continua mostrando todo som.
        self.adaptar_ao_fundo = bool(adaptar_ao_fundo)

    @staticmethod
    def _clamp_sensitivity(value: float) -> float:
        try:
            return max(1.0, min(6.0, float(value)))
        except (TypeError, ValueError):
            return 3.0

    @property
    def sensitivity(self) -> float:
        return self._sensitivity

    def set_sensitivity(self, value: float) -> None:
        self._sensitivity = self._clamp_sensitivity(value)

    @property
    def noise_floor(self) -> float:
        return self._noise_floor

    @property
    def threshold(self) -> int:
        """Limiar de voz (unidades escaladas); cai com a sensibilidade."""
        scaled = (self._noise_floor * 1.28 + 8.0) * (2.0 / self._sensitivity)
        return max(int(scaled), int(self._noise_floor * self.margem_minima), int(ABSOLUTE_FLOOR))

    @property
    def level(self) -> float:
        return self._level

    @property
    def is_voice(self) -> bool:
        return self._is_voice

    @property
    def last_scaled_rms(self) -> int:
        """Último RMS após o fator de sensibilidade (o que o VAD compara)."""
        return self._last_scaled_rms

    def reset(self, noise_floor: float = INITIAL_NOISE_FLOOR) -> None:
        self._recentes.clear()
        self._noise_floor = max(1.0, float(noise_floor))
        self._level = 0.0
        self._is_voice = False
        self._last_scaled_rms = 0

    def update(self, raw_rms: int) -> tuple[float, bool]:
        """Alimenta um chunk; devolve ``(nível 0..1, é_voz)``.

        A adaptação do piso acontece ANTES do cálculo do nível, mas
        nunca a partir de um chunk que parece fala: voz (ou quase-voz)
        não move o piso para cima.
        """
        try:
            raw = max(0, int(raw_rms))
        except (TypeError, ValueError):
            raw = 0
        scaled = int(raw * (self._sensitivity / 2.0))
        self._last_scaled_rms = scaled
        threshold = self.threshold
        is_voice = scaled >= threshold
        if scaled < self._noise_floor:
            # Abaixo do piso: desce rápido (o silêncio derruba o piso).
            self._noise_floor = self._noise_floor * 0.85 + scaled * 0.15
        elif not is_voice and scaled < threshold * 0.7:
            # Claramente abaixo do limiar: sobe devagar, sem perseguir fala.
            self._noise_floor = min(
                MAX_NOISE_FLOOR, self._noise_floor * 0.97 + scaled * 0.03)
        # Voz ou quase-voz (rms >= limiar*0.7): o piso não se mexe por este bloco...
        if self.adaptar_ao_fundo:
            self._recentes.append(scaled)
        if self.adaptar_ao_fundo and len(self._recentes) == JANELA_DO_FUNDO:
            fundo = min(self._recentes)
            if fundo > self._noise_floor * 1.1:
                # ...mas se nem o momento mais quieto dos últimos ~2,5 s desce até o
                # piso, aquilo é o barulho constante da sala: o piso sobe até ele.
                self._noise_floor = min(MAX_NOISE_FLOOR, self._noise_floor * 0.9 + fundo * 0.1)
                threshold = self.threshold
                is_voice = scaled >= threshold
        self._is_voice = is_voice
        self._level = compute_level(
            scaled, self._noise_floor, self.threshold, is_voice)
        return self._level, is_voice
