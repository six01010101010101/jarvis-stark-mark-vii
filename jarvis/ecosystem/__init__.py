"""Hub unificado e conector plug-and-play do Escritório Virtual para o J.A.R.V.I.S."""

from __future__ import annotations

from jarvis.ecosystem.ecosystem_hub import EcosystemHub
from jarvis.ecosystem.escritorio_conector import OfficeConfig, load_office_config, save_office_example

__all__ = ["EcosystemHub", "OfficeConfig", "load_office_config", "save_office_example"]
