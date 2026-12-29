"""Onde ficam as pastas do Escritório Virtual do Ken.

Layout (desde 16/12/2026):

    Escritorio Virtual\\
      Jarvis\\        <- este projeto
      Central-Ken\\   <- memória compartilhada, bridge do Claude Code, projetos
      PixelAgents\\   <- lançadores do escritório virtual

Tudo é achado a partir da posição do próprio Jarvis, então a pasta
"Escritorio Virtual" pode mudar de lugar sem quebrar nada. A variável
ESCRITORIO_VIRTUAL força outra raiz; os caminhos antigos (Área de Trabalho e
%USERPROFILE%\\PixelAgents) continuam como reserva.
"""

from __future__ import annotations

import os
from pathlib import Path

JARVIS_DIR = Path(__file__).resolve().parents[1]


def escritorio_root() -> Path:
    configured = os.getenv("ESCRITORIO_VIRTUAL")
    if configured:
        return Path(configured)
    return JARVIS_DIR.parent


def _desktop_candidates() -> list[Path]:
    home = Path.home()
    names = ("Área de Trabalho", "Area de Trabalho", "Desktop")
    return [root / name for root in (home / "OneDrive", home) for name in names]


def central_ken_dir() -> Path:
    """Pasta Central-Ken (projetos do escritório + memória compartilhada)."""
    primary = escritorio_root() / "Central-Ken"
    if primary.is_dir():
        return primary
    for desktop in _desktop_candidates():
        if (desktop / "Central-Ken").is_dir():
            return desktop / "Central-Ken"
    return primary


def pixel_agents_dir() -> Path:
    primary = escritorio_root() / "PixelAgents"
    if primary.is_dir():
        return primary
    legacy = Path.home() / "PixelAgents"
    return legacy if legacy.is_dir() else primary
