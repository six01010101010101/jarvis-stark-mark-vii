"""Testes v1.3.1: monitoramento Supabase/Painel (a versão pública vem sem o projeto de ninguém).

Prova que: (1) o monitoramento vem LIGADO de fábrica (settings +
configuracoes.json), (2) o .env.example vem vazio: cada pessoa conecta o
próprio projeto, (3) com env presente + toggle ligado o sync inicializa e
fala com a rede (HTTP falso), (4) toggle desligado = zero rede, e
(5) o manifesto de atualização aponta para o repositório oficial mesmo
sem .git (pacote clique-para-abrir).
"""

from __future__ import annotations

import json
from pathlib import Path

from jarvis import __version__
from jarvis.config import load_settings
from jarvis.services.supabase_sync import SupabaseSyncService
from jarvis.services.updater import OFFICIAL_MANIFEST_URL, default_manifest_url
from jarvis.settings import DEFAULT_SETTINGS, JarvisSettings

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SUPABASE_URL_ESPERADA = "https://projeto-teste.supabase.co"


class _RespostaFalsa:
    status = 201

    def read(self) -> bytes:
        return b"[]"

    def __enter__(self) -> "_RespostaFalsa":
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _opener_falso(chamadas: list):
    def opener(req, timeout=None):  # noqa: ANN001 - dublê de urlopen
        chamadas.append(req)
        return _RespostaFalsa()

    return opener


def test_versao_131() -> None:
    # v1.4.0: em vez de fixar um número (quebrava a cada versão), garante que
    # o manifesto de atualização e o código falam a MESMA versão.
    import json
    from pathlib import Path

    manifest = json.loads((Path(__file__).resolve().parents[1] / "update.json").read_text(encoding="utf-8"))
    assert manifest["version"] == __version__


def test_monitoramento_ligado_de_fabrica() -> None:
    assert DEFAULT_SETTINGS["monitoramento"]["supabase_ativado"] is True
    arquivo = PROJECT_ROOT / "configuracoes.json"   # só existe depois da 1ª abertura
    if arquivo.exists():
        cfg = json.loads(arquivo.read_text(encoding="utf-8"))
        assert cfg["monitoramento"]["supabase_ativado"] is True
    # Sem arquivo do usuário, o padrão mesclado também vem ligado...
    assert JarvisSettings().get_bool("monitoramento.supabase_ativado", True) is True
    # ...mas o toggle continua funcionando: desligar é respeitado.
    desligado = JarvisSettings({"monitoramento": {"supabase_ativado": False}})
    assert desligado.get_bool("monitoramento.supabase_ativado", True) is False


def test_env_example_sem_projeto_de_ninguem() -> None:
    texto = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")
    valores = {}
    for linha in texto.splitlines():
        if "=" in linha and not linha.lstrip().startswith("#"):
            nome, _, valor = linha.partition("=")
            valores[nome.strip()] = valor.strip()
    assert valores["SUPABASE_URL"] == "" and valores["SUPABASE_ANON_KEY"] == ""
    assert "eyJ" not in texto  # nenhuma chave de projeto no exemplo


def test_sync_inicializa_com_env_e_toggle_ligado(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "chave-teste")
    monkeypatch.setenv("JARVIS_USER_NAME", "Ken")
    monkeypatch.setenv("SUPABASE_URL", SUPABASE_URL_ESPERADA)
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-teste")
    monkeypatch.delenv("SUPABASE_KEY", raising=False)

    settings = load_settings(tmp_path / "sem-env")
    assert settings.supabase_url == SUPABASE_URL_ESPERADA
    assert settings.supabase_key == "anon-teste"

    chamadas: list = []
    sync = SupabaseSyncService(
        settings.supabase_url,
        settings.supabase_key,
        enabled=True,
        http_opener=_opener_falso(chamadas),
    )
    assert sync.is_configured
    assert sync.push_status({"online": True, "versao": __version__}) is True
    assert len(chamadas) == 1
    assert chamadas[0].full_url.startswith(SUPABASE_URL_ESPERADA + "/rest/v1/jarvis_status")


def test_toggle_desligado_sem_rede() -> None:
    chamadas: list = []
    sync = SupabaseSyncService(
        SUPABASE_URL_ESPERADA,
        "anon-teste",
        enabled=False,
        http_opener=_opener_falso(chamadas),
    )
    assert not sync.is_configured
    assert sync.push_status({"online": True}) is False
    assert sync.push_event("info", "teste") is False
    assert chamadas == []


def test_manifesto_oficial_sem_git(tmp_path: Path) -> None:
    # Pasta sem .git = pacote clique-para-abrir: usa o repo oficial.
    assert default_manifest_url(tmp_path) == OFFICIAL_MANIFEST_URL
    assert OFFICIAL_MANIFEST_URL == (
        "https://raw.githubusercontent.com/six01010101010101/"
        "jarvis-stark-mark-vii/main/update.json"
    )
    manifesto = json.loads((PROJECT_ROOT / "update.json").read_text(encoding="utf-8"))
    from jarvis import __version__
    assert manifesto["version"] == __version__  # v1.4.0: sem número fixo
