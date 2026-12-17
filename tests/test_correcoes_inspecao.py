"""Correções da inspeção do PyCharm (17/12/2026)."""

from __future__ import annotations

import subprocess
from pathlib import Path


class _Ctx:
    def __init__(self) -> None:
        self.falas: list[str] = []

    def reply(self, texto: str) -> None:
        self.falas.append(texto)


def test_audio_do_filme_toca_o_mp3_que_vem_com_o_jarvis(monkeypatch):
    # Antes: importava _play_mp3_native de neural_speaker (não existe) e apontava para um MP3 fora do projeto.
    from jarvis.commands import marvel_easter_eggs as m
    from jarvis.speech import native_player

    tocados: list[Path] = []
    monkeypatch.setattr(native_player, "play_mp3_native", lambda caminho, **_k: tocados.append(caminho) or True)
    assert m.BOOT_JARVIS_MP3.exists()   # assets/BootJarvis.MP3 vai junto com o projeto
    ctx = _Ctx()
    m._movie_audio(ctx, "tocar boot")
    assert tocados == [m.BOOT_JARVIS_MP3]
    assert ctx.falas and "Mark" in ctx.falas[0]


def test_imagem_com_placa_lenta_ou_sem_gerador_responde_em_vez_de_quebrar(monkeypatch, tmp_path):
    from jarvis import ferramentas_cli as f

    agencia = tmp_path / "Agencia"
    (agencia / ".venv" / "Scripts").mkdir(parents=True)
    (agencia / ".venv" / "Scripts" / "python.exe").write_text("x")
    (agencia / "imagem_local.py").write_text("x")
    monkeypatch.setattr(f, "AGENCIA_PASTA", agencia)
    monkeypatch.setattr(f, "RAIZ", tmp_path / "Jarvis")
    monkeypatch.setattr(f, "_liberar_vram_ollama", lambda: None)
    estado = tmp_path / "Jarvis" / "cerebro" / ".estado"

    def lento(*_a, **_k):
        raise subprocess.TimeoutExpired(cmd="imagem_local.py", timeout=900)

    monkeypatch.setattr(subprocess, "run", lento)
    assert "demorou demais" in f.imagem("um gato astronauta")
    assert not list(estado.glob("pedido-imagem-*.json"))   # o pedido temporário foi apagado

    def sem_python(*_a, **_k):
        raise FileNotFoundError("python.exe")

    monkeypatch.setattr(subprocess, "run", sem_python)
    assert "não abriu" in f.imagem("um gato astronauta")
    assert not list(estado.glob("pedido-imagem-*.json"))
