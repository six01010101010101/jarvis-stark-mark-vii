"""Conector opcional plug-and-play do Escritório Virtual (permite ligar/desligar no Jarvis standalone)."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = _ROOT / "config.escritorio.json"
EXAMPLE_PATH = _ROOT / "config.escritorio.example.json"


@dataclass(frozen=True)
class OfficeConfig:
    enabled: bool = True
    agencia_url: str = "http://127.0.0.1:5680"
    n8n_url: str = "http://127.0.0.1:5678"
    hub_ia_url: str = "http://127.0.0.1:4000"
    ollama_url: str = "http://127.0.0.1:11434"
    pixel_ponte_url: str = "http://127.0.0.1:3101"
    pixel_ui_url: str = "http://127.0.0.1:3100"
    claude_bridge_url: str = "http://127.0.0.1:5679"
    adspower_url: str = "http://127.0.0.1:50325"
    dolphin_url: str = "http://127.0.0.1:3001"


def _clean_url(val: Any, default: str) -> str:
    s = str(val or default).strip().rstrip("/")
    return s if s.startswith(("http://", "https://")) else default


def load_office_config(config_path: Path | None = None) -> OfficeConfig:
    """Carrega URLs do Escritório Virtual via config.escritorio.json ou variáveis de ambiente."""
    path = config_path or CONFIG_PATH
    raw: dict[str, Any] = {}
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            raw = {}
    env_flag = os.environ.get("JARVIS_OFFICE_ENABLED", "").strip().lower()
    if env_flag in ("0", "false", "nao", "no"):
        enabled = False
    elif env_flag in ("1", "true", "sim", "yes"):
        enabled = True
    else:
        enabled = bool(raw.get("ativo", True))
    return OfficeConfig(
        enabled=enabled,
        agencia_url=_clean_url(os.environ.get("JARVIS_AGENCIA_URL") or raw.get("agencia_url"), "http://127.0.0.1:5680"),
        n8n_url=_clean_url(os.environ.get("JARVIS_N8N_URL") or raw.get("n8n_url"), "http://127.0.0.1:5678"),
        hub_ia_url=_clean_url(os.environ.get("JARVIS_HUB_URL") or raw.get("hub_ia_url"), "http://127.0.0.1:4000"),
        ollama_url=_clean_url(os.environ.get("OLLAMA_HOST") or raw.get("ollama_url"), "http://127.0.0.1:11434"),
        pixel_ponte_url=_clean_url(os.environ.get("JARVIS_PIXEL_PONTE_URL") or raw.get("pixel_ponte_url"), "http://127.0.0.1:3101"),
        pixel_ui_url=_clean_url(os.environ.get("JARVIS_PIXEL_UI_URL") or raw.get("pixel_ui_url"), "http://127.0.0.1:3100"),
        claude_bridge_url=_clean_url(os.environ.get("JARVIS_CLAUDE_BRIDGE_URL") or raw.get("claude_bridge_url"), "http://127.0.0.1:5679"),
        adspower_url=_clean_url(os.environ.get("ADSPOWER_API_URL") or raw.get("adspower_url"), "http://127.0.0.1:50325"),
        dolphin_url=_clean_url(os.environ.get("DOLPHIN_LOCAL_API_URL") or raw.get("dolphin_url"), "http://127.0.0.1:3001"),
    )


def save_office_example(dest: Path | None = None) -> Path:
    """Cria o modelo plug-and-play config.escritorio.example.json (sem nenhum dado pessoal)."""
    target = dest or EXAMPLE_PATH
    payload = {
        "_leia": "Renomeie para config.escritorio.json para integrar o Jarvis ao seu próprio Escritório Virtual (Agência, n8n, Hub de IA, Pixel Agents, AdsPower/Dolphin).",
        "ativo": False,
        "agencia_url": "http://127.0.0.1:5680",
        "n8n_url": "http://127.0.0.1:5678",
        "hub_ia_url": "http://127.0.0.1:4000",
        "ollama_url": "http://127.0.0.1:11434",
        "pixel_ponte_url": "http://127.0.0.1:3101",
        "pixel_ui_url": "http://127.0.0.1:3100",
        "claude_bridge_url": "http://127.0.0.1:5679",
        "adspower_url": "http://127.0.0.1:50325",
        "dolphin_url": "http://127.0.0.1:3001",
    }
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target
