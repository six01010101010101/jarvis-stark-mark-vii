"""Atualização automática estilo launcher de jogo.

Fluxo: baixa um manifesto ``update.json`` (versão, URL do zip, sha256, notas),
compara com a versão atual e — conforme o modo das configurações — apenas
avisa ou baixa em segundo plano, confere o hash e deixa a atualização
"preparada" (staging). A troca dos arquivos acontece ao fechar/reabrir, pelo
script ``aplicar_atualizacao.ps1``, que preserva os dados do usuário
(.env, jarvis_memory.db, configuracoes.json e .venv) e mantém um backup da
versão anterior em ``backup-pre-update``.
"""

from __future__ import annotations

import hashlib
import io
import json
import urllib.error
import logging
import re
import subprocess
import time
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
REPO_NAME = "jarvis-stark-mark-vii"
# Repositório oficial do projeto (dono confirmado em 2026-12-11). O pacote
# clique-para-abrir não traz .git, então sem este padrão o atualizador
# nunca saberia onde procurar o manifesto.
OFFICIAL_REPO_OWNER = "six01010101010101"
OFFICIAL_MANIFEST_URL = (
    f"https://raw.githubusercontent.com/{OFFICIAL_REPO_OWNER}/"
    f"{REPO_NAME}/main/update.json"
)
MANIFEST_FILENAME = "update.json"
STAGING_DIRNAME = "atualizacao_pendente"
MARKER_FILENAME = "update_pendente.json"

# Arquivos/dados do usuário que uma atualização NUNCA sobrescreve.
DEFAULT_PRESERVE: tuple[str, ...] = (".env", "jarvis_memory.db", "configuracoes.json", ".venv")

_HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")


def parse_version(version: str) -> tuple[int, ...]:
    """Converte "1.2.0" em (1, 2, 0); trechos não numéricos viram 0."""
    parts: list[int] = []
    for chunk in str(version).strip().lstrip("vV").split("."):
        digits = "".join(c for c in chunk if c.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) or (0,)


def is_newer(remote_version: str, current_version: str) -> bool:
    """True se a versão remota é estritamente maior que a atual."""
    remote, current = parse_version(remote_version), parse_version(current_version)
    size = max(len(remote), len(current))
    remote += (0,) * (size - len(remote))
    current += (0,) * (size - len(current))
    return remote > current


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify_sha256(data: bytes, expected: str) -> bool:
    """Confere o hash do pacote. Sem hash no manifesto, o pacote é recusado (29/12/2026)."""
    expected = (expected or "").strip().lower()
    if not _HEX64.match(expected):
        logger.warning("Manifesto de atualização sem sha256: pacote recusado.")
        return False
    return sha256_hex(data).lower() == expected


@dataclass(frozen=True)
class UpdateManifest:
    """Manifesto remoto de uma versão nova."""

    version: str
    url: str
    sha256: str = ""
    notes: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "UpdateManifest":
        if not isinstance(data, dict):
            raise ValueError("Manifesto de atualização inválido: esperado um objeto JSON.")
        version = str(data.get("version") or data.get("versao") or "").strip()
        url = str(data.get("url") or data.get("url_do_zip") or data.get("download") or "").strip()
        sha = str(data.get("sha256") or "").strip()
        notes = str(data.get("notes") or data.get("notas") or "").strip()
        if not version or not parse_version(version):
            raise ValueError("Manifesto sem 'version' válida.")
        if not url.startswith("https://"):
            raise ValueError("Manifesto sem 'url' de download válida (só https).")
        if sha and not _HEX64.match(sha):
            raise ValueError("Manifesto com 'sha256' malformado (esperado 64 hex).")
        return cls(version=version, url=url, sha256=sha, notes=notes)


@dataclass
class UpdateInfo:
    """Resultado de uma verificação: há (ou não) versão nova."""

    manifest: UpdateManifest
    current_version: str

    @property
    def version(self) -> str:
        return self.manifest.version


def decide_action(mode: str, info: UpdateInfo | None) -> str:
    """Decide o que fazer com uma atualização, conforme o modo das configurações.

    Retorna: "nada" (desligado ou sem novidade), "avisar" ou "baixar_e_agendar".
    """
    if info is None:
        return "nada"
    normalized = (mode or "").strip().lower()
    if normalized == "desligado":
        return "nada"
    if normalized == "avisar":
        return "avisar"
    return "baixar_e_agendar"  # "automatico" (e qualquer padrão seguro)


def default_manifest_url(project_root: Path = PROJECT_ROOT) -> str:
    """Monta a URL raw do ``update.json`` a partir do remote git, se houver.

    O repositório oficial é ``six01010101010101/jarvis-stark-mark-vii``.
    Sem remote git (caso do pacote clique-para-abrir, que não traz .git),
    usa o manifesto oficial — nunca retorna "" por falta de remote.
    """
    try:
        proc = subprocess.run(
            ["git", "-C", str(project_root), "remote", "get-url", "origin"],
            capture_output=True, text=True, timeout=10, check=False,
        )
        remote = (proc.stdout or "").strip()
    except Exception:
        return OFFICIAL_MANIFEST_URL
    match = re.search(r"github\.com[:/](?P<owner>[^/]+)/(?P<repo>[^/]+?)(?:\.git)?$", remote)
    if not match:
        return OFFICIAL_MANIFEST_URL
    return (
        f"https://raw.githubusercontent.com/{match.group('owner')}/"
        f"{match.group('repo')}/main/{MANIFEST_FILENAME}"
    )


# Só o GitHub entrega atualização (o pacote vira código do Jarvis): manifesto adulterado não aponta para outro lugar.
HOSTS_DE_ATUALIZACAO = ("github.com", "raw.githubusercontent.com", "objects.githubusercontent.com",
                        "release-assets.githubusercontent.com", "codeload.github.com")
MAX_PACOTE = 500 * 1024 * 1024
MAX_DESCOMPACTADO = 2 * 1024 * 1024 * 1024


def endereco_confiavel(url: str) -> bool:
    try:
        partes = urlsplit(url or "")
        return partes.scheme == "https" and partes.username is None and partes.port in (None, 443) and partes.hostname in HOSTS_DE_ATUALIZACAO
    except ValueError:
        return False


class _SoParaOGitHub(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        if not endereco_confiavel(newurl):
            raise ValueError("A atualização tentou sair do GitHub; download cancelado.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _default_fetcher(url: str) -> bytes:
    if not endereco_confiavel(url):
        raise ValueError("Endereço de atualização fora do GitHub; recusado.")
    request = urllib.request.Request(url, headers={"User-Agent": "Jarvis-Updater"})
    with urllib.request.build_opener(_SoParaOGitHub).open(request, timeout=30) as response:
        dados = response.read(MAX_PACOTE + 1)
    if len(dados) > MAX_PACOTE:
        raise ValueError("Pacote de atualização grande demais; recusado.")
    return dados


@dataclass
class UpdateChecker:
    """Verifica, baixa e prepara atualizações (rede injetável para testes)."""

    current_version: str
    manifest_url: str = ""
    mode: str = "automatico"
    project_root: Path = PROJECT_ROOT
    preserve: tuple[str, ...] = DEFAULT_PRESERVE
    fetcher: Callable[[str], bytes] = field(default=_default_fetcher)

    @property
    def staging_dir(self) -> Path:
        return Path(self.project_root) / STAGING_DIRNAME

    def effective_manifest_url(self) -> str:
        return self.manifest_url or default_manifest_url(Path(self.project_root))

    def check(self) -> UpdateInfo | None:
        """Consulta o manifesto; retorna UpdateInfo se houver versão maior."""
        if (self.mode or "").strip().lower() == "desligado":
            return None
        url = self.effective_manifest_url()
        if not url:
            logger.info("Atualizações: endereço do manifesto não configurado.")
            return None
        try:
            raw = self.fetcher(url)
            manifest = UpdateManifest.from_dict(json.loads(raw.decode("utf-8")))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                # v1.4.0: o manifesto ainda não foi publicado no repositório —
                # não é erro do Jarvis; só não há como saber de versão nova.
                logger.info("Atualizações: manifesto ainda não publicado no repositório (404). Seguindo na versão atual.")
            else:
                logger.warning("Não foi possível verificar atualizações: %s", exc)
            return None
        except Exception as exc:
            logger.warning("Não foi possível verificar atualizações: %s", exc)
            return None
        if is_newer(manifest.version, self.current_version):
            return UpdateInfo(manifest=manifest, current_version=self.current_version)
        return None

    def download_and_stage(self, info: UpdateInfo) -> Path:
        """Baixa o zip, confere o sha256 e extrai para a pasta de staging.

        Levanta ValueError se o hash não conferir (nada é preparado).
        Retorna o caminho da pasta preparada.
        """
        data = self.fetcher(info.manifest.url)
        if not verify_sha256(data, info.manifest.sha256):
            raise ValueError("O pacote baixado não confere com o sha256 do manifesto.")
        staging = self.staging_dir
        extracted = staging / "arquivos"
        if extracted.exists():
            import shutil
            shutil.rmtree(extracted, ignore_errors=True)
        extracted.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if sum(i.file_size for i in zf.infolist()) > MAX_DESCOMPACTADO:
                raise ValueError("Pacote de atualização grande demais depois de aberto; recusado.")
            for member in zf.namelist():
                # Nunca extrair para fora da pasta de staging.
                target = (extracted / member).resolve()
                if not target.is_relative_to(extracted.resolve()):
                    raise ValueError(f"Caminho inseguro dentro do pacote: {member}")
            zf.extractall(extracted)
        marker = {
            "version": info.manifest.version,
            "notes": info.manifest.notes,
            "staged_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "preserve": list(self.preserve),
            "files_dir": str(extracted),
        }
        (staging / MARKER_FILENAME).write_text(
            json.dumps(marker, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        logger.info("Atualização %s preparada em %s", info.manifest.version, extracted)
        return extracted

    def has_staged_update(self) -> dict | None:
        """Retorna o marcador de atualização preparada, se existir."""
        marker = self.staging_dir / MARKER_FILENAME
        if not marker.exists():
            return None
        try:
            data = json.loads(marker.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None
