"""Catálogo e persistência JSON de perfis de ambiente (trabalho, estudos, testes) e projetos."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from jarvis.paths import JARVIS_DIR, central_ken_dir, escritorio_root
from jarvis.text_utils import normalize
from jarvis.workspace.models import WorkspaceProfile

logger = logging.getLogger(__name__)


def default_profiles(root: Path | None = None) -> dict[str, WorkspaceProfile]:
    """Cria os 3 perfis padrão (trabalho, estudos, testes) ancorados no Escritório Virtual."""
    esc = root or escritorio_root()
    jarvis_dir = esc / "Jarvis" if (esc / "Jarvis").is_dir() else JARVIS_DIR
    lab_dir = (esc / "Central-Ken" / "laboratorio") if (esc / "Central-Ken" / "laboratorio").is_dir() else central_ken_dir()
    if not lab_dir.is_dir():
        lab_dir = jarvis_dir

    return {
        "trabalho": WorkspaceProfile(
            profile_id="trabalho",
            name="Ambiente de Trabalho",
            description="Abre VS Code, terminal pronto no projeto, Escritório Virtual e checa Git/Docker.",
            project_dir=str(jarvis_dir),
            open_editor=True,
            open_terminal=True,
            urls=("http://localhost:3100",),
            safe_commands=("git status -sb", "docker ps"),
            run_tests=False,
        ),
        "estudos": WorkspaceProfile(
            profile_id="estudos",
            name="Ambiente de Estudos",
            description="Abre VS Code e terminal limpo na pasta de estudos/laboratório sem distrações.",
            project_dir=str(lab_dir),
            open_editor=True,
            open_terminal=True,
            urls=(),
            safe_commands=("python --version", "git status -sb"),
            run_tests=False,
        ),
        "testes": WorkspaceProfile(
            profile_id="testes",
            name="Ambiente de Testes (QA)",
            description="Abre o projeto e roda a suíte automatizada de testes com relatório completo.",
            project_dir=str(jarvis_dir),
            open_editor=False,
            open_terminal=False,
            urls=(),
            safe_commands=("git status -sb",),
            run_tests=True,
        ),
    }


def resolve_project_dir(hint: str, *, root: Path | None = None) -> Path | None:
    """Localiza um projeto real pelo nome dentro do Escritório Virtual ou Central-Ken."""
    clean = normalize(hint or "")
    if not clean:
        return None
    esc = root or escritorio_root()
    candidates: list[Path] = []
    for base in (esc, esc / "Central-Ken"):
        if base.is_dir():
            candidates.extend(p for p in base.iterdir() if p.is_dir() and not p.name.startswith("."))

    exact_map: dict[str, Path] = {}
    for p in candidates:
        exact_map.setdefault(normalize(p.name), p)
    if clean in exact_map:
        return exact_map[clean]
    for key, path in exact_map.items():
        if key in clean or clean in key:
            return path
    return None


class WorkspaceProfilesStore:
    """Carrega e salva perfis de ambiente em cerebro/ambientes.json (mesclando com os padrões)."""

    def __init__(self, config_path: Path | None = None, *, root: Path | None = None) -> None:
        self._root = root or escritorio_root()
        self._path = config_path or (JARVIS_DIR / "cerebro" / "ambientes.json")

    def list_profiles(self) -> dict[str, WorkspaceProfile]:
        profiles = default_profiles(self._root)
        if not self._path.is_file():
            return profiles
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8") or "{}")
        except (OSError, ValueError) as exc:
            logger.debug("ambientes.json inválido: %s", exc)
            return profiles
        if not isinstance(raw, dict):
            return profiles
        for pid, data in raw.items():
            if not isinstance(data, dict):
                continue
            key = normalize(str(pid)).replace(" ", "_")
            if not key:
                continue
            profiles[key] = WorkspaceProfile(
                profile_id=key,
                name=str(data.get("name") or pid).strip(),
                description=str(data.get("description") or "").strip(),
                project_dir=str(data.get("project_dir") or str(self._root / "Jarvis")),
                open_editor=bool(data.get("open_editor", True)),
                open_terminal=bool(data.get("open_terminal", True)),
                urls=tuple(str(u) for u in (data.get("urls") or ()) if isinstance(u, str)),
                safe_commands=tuple(str(c) for c in (data.get("safe_commands") or ()) if isinstance(c, str)),
                run_tests=bool(data.get("run_tests", False)),
            )
        return profiles

    def get_profile(self, profile_id: str) -> WorkspaceProfile | None:
        key = normalize(profile_id).replace(" ", "_")
        return self.list_profiles().get(key)

    def save_profile(self, profile: WorkspaceProfile) -> Path:
        current: dict[str, Any] = {}
        if self._path.is_file():
            try:
                loaded = json.loads(self._path.read_text(encoding="utf-8") or "{}")
                if isinstance(loaded, dict):
                    current = loaded
            except (OSError, ValueError):
                current = {}
        current[profile.profile_id] = {
            "name": profile.name,
            "description": profile.description,
            "project_dir": profile.project_dir,
            "open_editor": profile.open_editor,
            "open_terminal": profile.open_terminal,
            "urls": list(profile.urls),
            "safe_commands": list(profile.safe_commands),
            "run_tests": profile.run_tests,
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        return self._path
