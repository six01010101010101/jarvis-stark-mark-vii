"""Configuração comum dos testes (v1.4.0).

Os testes NÃO podem escrever no log real do Ken nem ler a memória
compartilhada real da Área de Trabalho: cada sessão de testes usa uma pasta
temporária própria para os dois.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="jarvis-tests-"))
os.environ.setdefault("JARVIS_LOG_DIR", str(_TMP / "logs"))
os.environ.setdefault("MEMORIA_COMPARTILHADA_PATH", str(_TMP / "sem-memoria" / "CONTEXTO.md"))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _sem_abrir_escritorio_de_verdade(monkeypatch):
    """v1.5.0: delegar ao Claude Code abre o escritório sozinho — nos testes, não."""
    from jarvis.services import claude_code_service

    monkeypatch.setattr(claude_code_service, "AUTO_OPEN_OFFICE", False)


import pytest as _pytest_v170


@_pytest_v170.fixture(autouse=True)
def _estilo_amigo_nos_testes_antigos(request):
    """v1.7.0: o padrão do app é o estilo "jarvis" (do filme). Os testes antigos documentam o
    estilo "amigo" (saudações "Oi, Ken!"...), que continua disponível na engrenagem; os testes
    da v1.7.0 configuram o estilo que querem."""
    from jarvis.services import persona
    antes = dict(persona._ESTADO)
    if "test_v170" not in request.node.nodeid:
        persona._ESTADO.update(estilo="amigo")
    else:
        persona._ESTADO.update(estilo="jarvis", tratamento="Senhor")
    yield
    persona._ESTADO.clear(); persona._ESTADO.update(antes)


@_pytest_v170.fixture(autouse=True)
def _sem_conexao_de_voz_nos_testes(monkeypatch):
    """v1.7.0: quando uma frase fecha, o Jarvis já abre as conexões da voz Edge — nos testes, não."""
    from jarvis.services import tempo_resposta
    monkeypatch.setattr(tempo_resposta, "_ao_fechar", [])


@_pytest_v170.fixture(autouse=True)
def _voz_da_microsoft_nos_testes(monkeypatch):
    """v1.7.0: o configuracoes.json do Ken pode estar com a voz local (Piper); os testes de voz partem
    da voz da Microsoft e os da voz local ligam a dela."""
    from jarvis.speech import voice_tuning
    monkeypatch.setitem(voice_tuning.CONFIG, "provedor", "edge")
    monkeypatch.setitem(voice_tuning.CONFIG, "voz_local", "pt_BR-cadu-medium")



@_pytest_v170.fixture(autouse=True)
def _tratamento_zerado_nos_testes():
    """v1.7.0: o "chefe/Senhor" sai no máximo a cada 3 min; cada teste começa podendo chamar."""
    from jarvis.services import persona
    persona.zerar_tratamento()
    yield
    persona.zerar_tratamento()
