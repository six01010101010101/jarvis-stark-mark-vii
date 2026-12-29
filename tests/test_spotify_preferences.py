"""Testes da Fase 2: preferências estruturadas + Spotify desktop (app, sem API Web).

Cobre aprender/recuperar a música preferida (com e sem artista), o estilo,
a sobrescrita de preferências, o comando de tocar a preferida resolvendo a
memória, o caso sem preferência (pergunta e NÃO abre o Spotify) e o comando
de tocar uma música explícita. Tudo com dublês: nenhum Spotify/Windows real.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pytest

import importlib

from jarvis.commands import build_registry

# O pacote jarvis.commands expõe a função `spotify_commands`, que sombreia o
# submódulo de mesmo nome; importlib devolve o módulo de verdade.
spotify_commands_module = importlib.import_module("jarvis.commands.spotify_commands")
from jarvis.commands.registry import Outcome
from jarvis.commands.spotify_commands import spotify_commands
from jarvis.database.connection import DatabaseConnection
from jarvis.database.migrations import run_migrations
from jarvis.repositories.memory_repository import MemoryRepository
from jarvis.services.preferences import (
    FAVORITE_ARTIST_KEY,
    FAVORITE_SONG_KEY,
    FAVORITE_STYLE_KEY,
    extract_preferences,
)
from jarvis.services.spotify_service import SpotifyService
from tests.fakes import FakeLauncher, make_context


@dataclass
class FakeSpotifyPlayer:
    calls: int = 0

    def play_first_result(self) -> bool:
        self.calls += 1
        return True


@pytest.fixture
def repo(tmp_path: Path) -> MemoryRepository:
    db = DatabaseConnection(tmp_path / "test_spotify.db")
    run_migrations(db.get_connection())
    return MemoryRepository(db)


@pytest.fixture
def cmd_map() -> dict:
    return {cmd.name: cmd for cmd in spotify_commands()}


@pytest.fixture
def fast_service(monkeypatch: pytest.MonkeyPatch) -> FakeSpotifyPlayer:
    """Troca o player real (teclado do Windows) por um dublê instantâneo."""
    player = FakeSpotifyPlayer()
    monkeypatch.setattr(
        spotify_commands_module,
        "SpotifyService",
        lambda launcher: SpotifyService(launcher, player),
    )
    return player


# ---------------------------------------------------------------- schema/CRUD


def test_migration_creates_user_preferences_table(repo: MemoryRepository) -> None:
    conn = repo._db.get_connection()
    tables = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table';")}
    assert "user_preferences" in tables


def test_preference_repository_crud_and_overwrite(repo: MemoryRepository) -> None:
    assert repo.get_preference(FAVORITE_SONG_KEY) is None
    assert repo.list_preferences() == {}

    repo.set_preference(FAVORITE_SONG_KEY, "Imagine")
    repo.set_preference(FAVORITE_STYLE_KEY, "rock")
    assert repo.get_preference(FAVORITE_SONG_KEY) == "Imagine"
    assert repo.list_preferences() == {
        FAVORITE_SONG_KEY: "Imagine",
        FAVORITE_STYLE_KEY: "rock",
    }

    # Sobrescrever a mesma chave troca o valor, sem duplicar
    repo.set_preference(FAVORITE_SONG_KEY, "Hey Jude")
    assert repo.get_preference(FAVORITE_SONG_KEY) == "Hey Jude"
    assert len(repo.list_preferences()) == 2

    assert repo.delete_preference(FAVORITE_SONG_KEY) is True
    assert repo.get_preference(FAVORITE_SONG_KEY) is None
    assert repo.delete_preference(FAVORITE_SONG_KEY) is False


# ------------------------------------------------------------------ extração


def test_extract_preferences_variants() -> None:
    assert extract_preferences("minha música preferida é Imagine") == {
        FAVORITE_SONG_KEY: "Imagine"
    }
    assert extract_preferences("meu estilo preferido é jazz") == {
        FAVORITE_STYLE_KEY: "jazz"
    }
    assert extract_preferences("bom dia, jarvis") == {}


# --------------------------------------------------------------- aprendizado


def test_learn_favorite_song_without_artist(repo: MemoryRepository, cmd_map: dict) -> None:
    ctx = make_context(memory=repo)
    cmd = cmd_map["spotify_learn_preference"]
    assert cmd.matches("minha música preferida é Bohemian Rhapsody")
    assert cmd.handler(ctx, "minha música preferida é Bohemian Rhapsody") is Outcome.CONTINUE
    assert repo.get_preference(FAVORITE_SONG_KEY) == "Bohemian Rhapsody"
    assert repo.get_preference(FAVORITE_ARTIST_KEY) is None
    assert "Bohemian Rhapsody" in ctx.speaker.spoken[-1]  # type: ignore[attr-defined]


def test_learn_favorite_song_with_artist(repo: MemoryRepository, cmd_map: dict) -> None:
    ctx = make_context(memory=repo)
    cmd = cmd_map["spotify_learn_preference"]
    utterance = "minha música favorita é Garota de Ipanema do Tom Jobim"
    assert cmd.handler(ctx, utterance) is Outcome.CONTINUE
    # O "de" do título não pode virar artista: só o último "do/da" separa
    assert repo.get_preference(FAVORITE_SONG_KEY) == "Garota de Ipanema"
    assert repo.get_preference(FAVORITE_ARTIST_KEY) == "Tom Jobim"
    assert "Tom Jobim" in ctx.speaker.spoken[-1]  # type: ignore[attr-defined]


def test_learn_favorite_song_with_remember_prefix(repo: MemoryRepository, cmd_map: dict) -> None:
    ctx = make_context(memory=repo)
    cmd = cmd_map["spotify_learn_preference"]
    assert cmd.handler(ctx, "lembra que minha música preferida é Imagine") is Outcome.CONTINUE
    assert repo.get_preference(FAVORITE_SONG_KEY) == "Imagine"


def test_learn_style(repo: MemoryRepository, cmd_map: dict) -> None:
    ctx = make_context(memory=repo)
    cmd = cmd_map["spotify_learn_preference"]
    assert cmd.handler(ctx, "meu estilo preferido é rock progressivo") is Outcome.CONTINUE
    assert repo.get_preference(FAVORITE_STYLE_KEY) == "rock progressivo"
    assert "rock progressivo" in ctx.speaker.spoken[-1]  # type: ignore[attr-defined]


def test_learn_overwrites_previous_favorite(repo: MemoryRepository, cmd_map: dict) -> None:
    ctx = make_context(memory=repo)
    cmd = cmd_map["spotify_learn_preference"]
    cmd.handler(ctx, "minha música preferida é Imagine")
    cmd.handler(ctx, "minha música preferida é Hey Jude do The Beatles")
    assert repo.get_preference(FAVORITE_SONG_KEY) == "Hey Jude"
    assert repo.get_preference(FAVORITE_ARTIST_KEY) == "The Beatles"
    assert len(repo.list_preferences()) == 2


def test_episodic_turn_also_extracts_structured_preference(repo: MemoryRepository) -> None:
    repo.save_episodic_turn("lembre que minha música preferida é Chuva de Arroz", "Entendido.")
    assert repo.get_preference(FAVORITE_SONG_KEY) == "Chuva de Arroz"
    # A extração genérica de fatos continua funcionando em paralelo
    assert any("Chuva de Arroz" in fact for fact in repo.get_learned_facts())


# -------------------------------------------------------------------- recall


def test_recall_favorite_song_with_artist(repo: MemoryRepository, cmd_map: dict) -> None:
    repo.set_preference(FAVORITE_SONG_KEY, "Bohemian Rhapsody")
    repo.set_preference(FAVORITE_ARTIST_KEY, "Queen")
    ctx = make_context(memory=repo)
    cmd = cmd_map["spotify_recall_preference"]
    assert cmd.matches("qual é minha música preferida")
    assert cmd.handler(ctx, "qual é minha música preferida") is Outcome.CONTINUE
    spoken = ctx.speaker.spoken[-1]  # type: ignore[attr-defined]
    assert "Bohemian Rhapsody" in spoken
    assert "Queen" in spoken


def test_recall_without_preference_offers_to_learn(repo: MemoryRepository, cmd_map: dict) -> None:
    ctx = make_context(memory=repo)
    cmd = cmd_map["spotify_recall_preference"]
    assert cmd.handler(ctx, "qual é minha música preferida") is Outcome.CONTINUE
    spoken = ctx.speaker.spoken[-1]  # type: ignore[attr-defined]
    assert "Ainda não sei" in spoken
    assert repo.get_preference(FAVORITE_SONG_KEY) is None


def test_recall_style(repo: MemoryRepository, cmd_map: dict) -> None:
    repo.set_preference(FAVORITE_STYLE_KEY, "MPB")
    ctx = make_context(memory=repo)
    cmd = cmd_map["spotify_recall_preference"]
    assert cmd.handler(ctx, "qual é meu estilo preferido") is Outcome.CONTINUE
    assert "MPB" in ctx.speaker.spoken[-1]  # type: ignore[attr-defined]


# ------------------------------------------------------------------- serviço


def test_spotify_service_builds_uri_and_plays_first_result() -> None:
    launcher = FakeLauncher()
    player = FakeSpotifyPlayer()
    service = SpotifyService(launcher, player)

    result = service.play_song("Bohemian Rhapsody", "Queen")

    assert result.opened is True
    assert result.played is True
    assert result.query == "Bohemian Rhapsody Queen"
    assert result.uri == "spotify:search:Bohemian%20Rhapsody%20Queen"
    assert launcher.launched == ["spotify:search:Bohemian%20Rhapsody%20Queen"]
    assert player.calls == 1


def test_spotify_service_launch_failure_does_not_raise() -> None:
    launcher = FakeLauncher(fail=True)
    player = FakeSpotifyPlayer()
    service = SpotifyService(launcher, player)

    result = service.play_song("Imagine")

    assert result.opened is False
    assert result.played is False
    assert player.calls == 0


# ------------------------------------------------------- comando de tocar


def test_play_favorite_uses_stored_preference(
    repo: MemoryRepository, cmd_map: dict, fast_service: FakeSpotifyPlayer
) -> None:
    repo.set_preference(FAVORITE_SONG_KEY, "Bohemian Rhapsody")
    repo.set_preference(FAVORITE_ARTIST_KEY, "Queen")
    ctx = make_context(memory=repo)
    cmd = cmd_map["spotify_play"]
    assert cmd.matches("toca minha música preferida no spotify")
    assert cmd.handler(ctx, "toca minha música preferida no spotify") is Outcome.CONTINUE
    # A busca entregue ao app desktop leva música + artista guardados
    assert ctx.launcher.launched == ["spotify:search:Bohemian%20Rhapsody%20Queen"]  # type: ignore[attr-defined]
    assert fast_service.calls == 1
    assert "Bohemian Rhapsody" in ctx.speaker.spoken[-1]  # type: ignore[attr-defined]


def test_play_favorite_without_preference_asks_and_never_opens_spotify(
    repo: MemoryRepository, cmd_map: dict, fast_service: FakeSpotifyPlayer
) -> None:
    ctx = make_context(memory=repo, listener_answers=[])
    cmd = cmd_map["spotify_play"]
    assert cmd.handler(ctx, "coloca minha música preferida no spotify") is Outcome.CONTINUE
    assert ctx.launcher.launched == []  # type: ignore[attr-defined]
    assert fast_service.calls == 0
    assert any("Qual é" in line for line in ctx.speaker.spoken)  # type: ignore[attr-defined]
    assert repo.get_preference(FAVORITE_SONG_KEY) is None


def test_play_favorite_learns_the_answer_and_plays_it(
    repo: MemoryRepository, cmd_map: dict, fast_service: FakeSpotifyPlayer
) -> None:
    ctx = make_context(memory=repo, listener_answers=["Imagine"])
    cmd = cmd_map["spotify_play"]
    assert cmd.handler(ctx, "toca minha música preferida no spotify") is Outcome.CONTINUE
    assert repo.get_preference(FAVORITE_SONG_KEY) == "Imagine"
    assert ctx.launcher.launched == ["spotify:search:Imagine"]  # type: ignore[attr-defined]
    assert fast_service.calls == 1


def test_play_explicit_song_on_spotify(
    repo: MemoryRepository, cmd_map: dict, fast_service: FakeSpotifyPlayer
) -> None:
    ctx = make_context(memory=repo)
    cmd = cmd_map["spotify_play"]
    assert cmd.handler(ctx, "toca Sweet Child O' Mine no Spotify") is Outcome.CONTINUE
    assert ctx.launcher.launched == ["spotify:search:Sweet%20Child%20O%27%20Mine"]  # type: ignore[attr-defined]
    assert fast_service.calls == 1


# ------------------------------------------------------- fluxo ponta a ponta


def test_registry_end_to_end_learn_then_play(repo: MemoryRepository) -> None:
    """O cenário do Ken: aprende num comando, toca a preferida em outro."""
    registry = build_registry()
    ctx = make_context(memory=repo)

    registry.dispatch(ctx, "minha música preferida é Bohemian Rhapsody do Queen")
    assert repo.get_preference(FAVORITE_SONG_KEY) == "Bohemian Rhapsody"
    assert repo.get_preference(FAVORITE_ARTIST_KEY) == "Queen"

    registry.dispatch(ctx, "qual é minha música preferida")
    assert "Bohemian Rhapsody" in ctx.speaker.spoken[-1]  # type: ignore[attr-defined]

    registry.dispatch(ctx, "toca minha música preferida no spotify")
    assert ctx.launcher.launched == ["spotify:search:Bohemian%20Rhapsody%20Queen"]  # type: ignore[attr-defined]
