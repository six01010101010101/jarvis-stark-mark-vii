"""Testes do atualizador automático (sem rede: fetcher é um dublê)."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest

from jarvis.services.updater import (
    DEFAULT_PRESERVE,
    UpdateChecker,
    UpdateInfo,
    UpdateManifest,
    decide_action,
    is_newer,
    parse_version,
    sha256_hex,
    verify_sha256,
)


def _zip_bytes(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buffer.getvalue()


def test_parse_and_compare_versions() -> None:
    assert parse_version("1.2.0") == (1, 2, 0)
    assert parse_version("v2.0") == (2, 0)
    assert is_newer("1.2.0", "1.1.0") is True
    assert is_newer("1.10.0", "1.9.9") is True
    assert is_newer("1.2.0", "1.2.0") is False
    assert is_newer("1.1.9", "1.2.0") is False


def test_manifest_parsing_accepts_pt_and_en_keys() -> None:
    en = UpdateManifest.from_dict({"version": "1.3.0", "url": "https://x/j.zip", "sha256": "a" * 64, "notes": "n"})
    assert en.version == "1.3.0" and en.sha256 == "a" * 64
    pt = UpdateManifest.from_dict({"versao": "1.3.0", "url_do_zip": "https://x/j.zip", "notas": "oi"})
    assert pt.version == "1.3.0" and pt.notes == "oi"


def test_manifest_parsing_rejects_invalid() -> None:
    with pytest.raises(ValueError):
        UpdateManifest.from_dict({"url": "https://x/j.zip"})  # sem versão
    with pytest.raises(ValueError):
        UpdateManifest.from_dict({"version": "1.3.0", "url": "ftp://x/j.zip"})  # url inválida
    with pytest.raises(ValueError):
        UpdateManifest.from_dict({"version": "1.3.0", "url": "http://x/j.zip"})  # sem https
    with pytest.raises(ValueError):
        UpdateManifest.from_dict({"version": "1.3.0", "url": "https://x/j.zip", "sha256": "curto"})


def test_sha256_verification() -> None:
    data = b"pacote do jarvis"
    assert verify_sha256(data, sha256_hex(data)) is True
    assert verify_sha256(data, hashlib.sha256(b"outro").hexdigest()) is False
    assert verify_sha256(data, "") is False  # 29/12/2026: sem hash no manifesto, o pacote é recusado


def test_decide_action_by_mode() -> None:
    info = UpdateInfo(manifest=UpdateManifest("9.9.9", "https://x/j.zip"), current_version="1.2.0")
    assert decide_action("desligado", info) == "nada"
    assert decide_action("avisar", info) == "avisar"
    assert decide_action("automatico", info) == "baixar_e_agendar"
    assert decide_action("automatico", None) == "nada"
    assert decide_action("desligado", None) == "nada"


def test_preserve_list_defaults_and_from_settings() -> None:
    assert ".env" in DEFAULT_PRESERVE
    assert "jarvis_memory.db" in DEFAULT_PRESERVE
    assert "configuracoes.json" in DEFAULT_PRESERVE
    assert ".venv" in DEFAULT_PRESERVE
    checker = UpdateChecker(current_version="1.2.0", preserve=(".env", "dados.db"))
    assert checker.preserve == (".env", "dados.db")


def _checker(tmp_path: Path, payloads: dict[str, bytes], **kwargs: object) -> UpdateChecker:
    def fetcher(url: str) -> bytes:
        return payloads[url]

    return UpdateChecker(
        current_version="1.2.0",
        manifest_url="https://repo.example/update.json",
        project_root=tmp_path,
        fetcher=fetcher,
        **kwargs,  # type: ignore[arg-type]
    )


def test_check_finds_newer_version_without_network(tmp_path: Path) -> None:
    manifest = {"version": "1.3.0", "url": "https://x/jarvis.zip", "sha256": "", "notes": "novo"}
    checker = _checker(tmp_path, {"https://repo.example/update.json": json.dumps(manifest).encode()})
    info = checker.check()
    assert info is not None and info.version == "1.3.0"


def test_check_returns_none_when_same_version_or_disabled(tmp_path: Path) -> None:
    manifest = {"version": "1.2.0", "url": "https://x/jarvis.zip"}
    payloads = {"https://repo.example/update.json": json.dumps(manifest).encode()}
    assert _checker(tmp_path, payloads).check() is None
    assert _checker(tmp_path, payloads, mode="desligado").check() is None


def test_download_and_stage_verifies_hash_and_writes_marker(tmp_path: Path) -> None:
    package = _zip_bytes({"jarvis/__init__.py": "__version__ = '1.3.0'\n", "README.md": "novo"})
    manifest = {
        "version": "1.3.0", "url": "https://x/jarvis.zip",
        "sha256": sha256_hex(package), "notes": "Notas da versão",
    }
    payloads = {
        "https://repo.example/update.json": json.dumps(manifest).encode(),
        "https://x/jarvis.zip": package,
    }
    checker = _checker(tmp_path, payloads)
    info = checker.check()
    assert info is not None
    staged = checker.download_and_stage(info)
    assert (staged / "README.md").read_text(encoding="utf-8") == "novo"
    marker = checker.has_staged_update()
    assert marker is not None
    assert marker["version"] == "1.3.0"
    assert marker["preserve"] == list(DEFAULT_PRESERVE)


def test_download_and_stage_rejects_wrong_hash(tmp_path: Path) -> None:
    package = _zip_bytes({"README.md": "x"})
    info = UpdateInfo(
        manifest=UpdateManifest("1.3.0", "https://x/jarvis.zip", sha256="0" * 64),
        current_version="1.2.0",
    )
    checker = _checker(tmp_path, {"https://x/jarvis.zip": package})
    with pytest.raises(ValueError):
        checker.download_and_stage(info)
    assert checker.has_staged_update() is None
