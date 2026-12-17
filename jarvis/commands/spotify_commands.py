"""Comandos do Spotify desktop e das preferências musicais estruturadas.

Fluxo (visão do Ken): o usuário diz "minha música preferida é X do Y", o
Jarvis guarda a preferência estruturada; outro dia, "toca minha música
preferida no Spotify" resolve a preferência e toca no aplicativo desktop.
"""

from __future__ import annotations

import re

from jarvis.commands.registry import Command, CommandContext, Outcome
from jarvis.services.preferences import (
    FAVORITE_ARTIST_KEY,
    FAVORITE_SONG_KEY,
    FAVORITE_STYLE_KEY,
    extract_preferences,
)
from jarvis.services.spotify_service import SpotifyService
from jarvis.text_utils import normalize

_PLAY_VERBS_RE = re.compile(
    r"^(?:toca|tocar|toque|coloca|colocar|coloque|ponha|reproduz|reproduza|ouve|ouvir)\s+",
    re.IGNORECASE,
)
_SPOTIFY_TAIL_RE = re.compile(r"\s+(?:no|do|pelo)\s+spotify\s*$", re.IGNORECASE)
_SPOTIFY_WORD_RE = re.compile(r"\s+spotify\s*$", re.IGNORECASE)
_OPEN_ONLY = {
    "spotify", "no spotify", "abrir spotify", "abre spotify", "abrir o spotify",
    "entra no spotify", "entrar no spotify", "abre o spotify",
}


def _spotify_service(ctx: CommandContext) -> SpotifyService:
    return SpotifyService(ctx.launcher)


def _ask(ctx: CommandContext, prompt: str) -> str | None:
    ctx.reply(prompt)
    ctx.view.show_status("Ouvindo...")
    answer = ctx.listener.listen()
    ctx.absorb(answer)
    return answer


def _learn_preference(ctx: CommandContext, utterance: str) -> Outcome:
    """Aprende preferências estruturadas: 'minha música preferida é X do Y'."""
    prefs = extract_preferences(utterance)
    if not prefs:
        ctx.reply("Não consegui identificar a preferência, senhor. Diga, por exemplo: 'minha música preferida é ...'.")
        return Outcome.CONTINUE
    if not ctx.memory:
        ctx.reply("Memória permanente indisponível no momento, senhor.")
        return Outcome.CONTINUE

    for key, value in prefs.items():
        ctx.memory.set_preference(key, value)

    confirmations: list[str] = []
    if FAVORITE_SONG_KEY in prefs:
        song = prefs[FAVORITE_SONG_KEY]
        artist = prefs.get(FAVORITE_ARTIST_KEY)
        confirmations.append(
            f"sua música preferida é {song}" + (f", de {artist}" if artist else "")
        )
    if FAVORITE_ARTIST_KEY in prefs and FAVORITE_SONG_KEY not in prefs:
        confirmations.append(f"seu artista preferido é {prefs[FAVORITE_ARTIST_KEY]}")
    if FAVORITE_STYLE_KEY in prefs:
        confirmations.append(f"seu estilo preferido é {prefs[FAVORITE_STYLE_KEY]}")

    ctx.reply("Memorizado, senhor: " + "; ".join(confirmations) + ".")
    return Outcome.CONTINUE


def _recall_preference(ctx: CommandContext, utterance: str) -> Outcome:
    """Responde 'qual é minha música preferida?' a partir da memória estruturada."""
    if not ctx.memory:
        ctx.reply("Banco de memórias inacessível, senhor.")
        return Outcome.CONTINUE

    norm = normalize(utterance)
    if "estilo" in norm or "genero" in norm:
        style = ctx.memory.get_preference(FAVORITE_STYLE_KEY)
        if style:
            ctx.reply(f"Seu estilo preferido é {style}, senhor.")
        else:
            ctx.reply(
                "Ainda não sei qual é o seu estilo preferido, senhor. "
                "Diga 'meu estilo preferido é ...' que eu memorizo na hora."
            )
        return Outcome.CONTINUE

    if "artista" in norm or "banda" in norm or "cantor" in norm:
        artist = ctx.memory.get_preference(FAVORITE_ARTIST_KEY)
        if artist:
            ctx.reply(f"Seu artista preferido é {artist}, senhor.")
        else:
            ctx.reply(
                "Ainda não sei qual é o seu artista preferido, senhor. "
                "Diga 'meu artista preferido é ...' que eu memorizo na hora."
            )
        return Outcome.CONTINUE

    song = ctx.memory.get_preference(FAVORITE_SONG_KEY)
    if song:
        artist = ctx.memory.get_preference(FAVORITE_ARTIST_KEY)
        ctx.reply(
            f"Sua música preferida é {song}" + (f", de {artist}, senhor." if artist else ", senhor.")
        )
    else:
        ctx.reply(
            "Ainda não sei qual é a sua música preferida, senhor. "
            "Diga 'minha música preferida é ...' que eu memorizo na hora."
        )
    return Outcome.CONTINUE


def _play_query(ctx: CommandContext, query: str, label: str) -> Outcome:
    """Executa a reprodução de uma busca no Spotify desktop e responde ao usuário."""
    result = _spotify_service(ctx).play_search(query)
    if not result.opened:
        ctx.reply("Não consegui abrir o Spotify, senhor. Verifique se o aplicativo está instalado.")
    elif result.played:
        ctx.reply(f"Colocando {label} para tocar no Spotify, senhor.")
    else:
        ctx.reply(
            f"Abri a busca por {label} no Spotify, senhor. "
            "Se não começar sozinho, basta dar o play no primeiro resultado."
        )
    return Outcome.CONTINUE


def _play_favorite(ctx: CommandContext) -> Outcome:
    """Toca a música preferida guardada; se não houver, pergunta e aprende."""
    if not ctx.memory:
        ctx.reply("Memória permanente indisponível no momento, senhor.")
        return Outcome.CONTINUE

    song = ctx.memory.get_preference(FAVORITE_SONG_KEY)
    artist = ctx.memory.get_preference(FAVORITE_ARTIST_KEY)

    if not song:
        answer = _ask(ctx, "Ainda não sei qual é a sua música preferida, senhor. Qual é?")
        if not answer:
            ctx.reply(
                "Qual é a sua música preferida, senhor? "
                "Diga o nome que eu memorizo e já coloco para tocar.",
                pending_intent="spotify_favorite_song",
            )
            return Outcome.CONTINUE
        learned = extract_preferences(f"minha música preferida é {answer}")
        song = learned.get(FAVORITE_SONG_KEY) or answer.strip()
        artist = learned.get(FAVORITE_ARTIST_KEY)
        ctx.memory.set_preference(FAVORITE_SONG_KEY, song)
        if artist:
            ctx.memory.set_preference(FAVORITE_ARTIST_KEY, artist)
        ctx.reply(f"Memorizado, senhor: sua música preferida é {song}.")

    label = song + (f", de {artist}" if artist else "")
    query = f"{song} {artist}" if artist else song
    return _play_query(ctx, query, label)


def _extract_explicit_query(utterance: str) -> str:
    """Extrai a busca de 'toca <música> no Spotify' preservando o texto original."""
    query = _PLAY_VERBS_RE.sub("", utterance.strip())
    query = _SPOTIFY_TAIL_RE.sub("", query)
    query = _SPOTIFY_WORD_RE.sub("", query)
    query = re.sub(r"^m[uú]sica\s+", "", query.strip(), flags=re.IGNORECASE)
    return query.strip(" .!?")


def _play_spotify(ctx: CommandContext, utterance: str) -> Outcome:
    """Ponto de entrada: preferida, música explícita ou apenas abrir o app."""
    norm = normalize(utterance)
    if norm in _OPEN_ONLY:
        ctx.reply("Abrindo o Spotify, senhor.")
        try:
            ctx.launcher.launch("spotify:")
        except Exception:  # noqa: BLE001 - LaunchError ou falha do sistema
            ctx.reply("Não consegui abrir o Spotify, senhor.")
        return Outcome.CONTINUE

    if "musica preferida" in norm or "musica favorita" in norm:
        return _play_favorite(ctx)

    query = _extract_explicit_query(utterance)
    if not query:
        answer = _ask(ctx, "Qual música deseja ouvir no Spotify, senhor?")
        if not answer:
            ctx.reply("Qual música deseja ouvir no Spotify, senhor?", pending_intent="play_spotify")
            return Outcome.CONTINUE
        query = answer.strip()

    return _play_query(ctx, query, query)


def spotify_commands() -> tuple[Command, ...]:
    """Retorna os comandos de preferências musicais e do Spotify desktop."""
    return (
        Command(
            "spotify_learn_preference",
            (
                "minha musica preferida e", "minha musica favorita e",
                "musica preferida e", "musica favorita e",
                "meu estilo preferido e", "meu estilo favorito e",
                "estilo preferido e", "estilo favorito e",
                "estilo musical preferido e",
                "meu genero preferido e", "meu genero favorito e",
                "meu artista preferido e", "minha artista preferida e",
                "minha banda preferida e", "meu cantor preferido e",
                "minha cantora preferida e",
            ),
            _learn_preference,
        ),
        Command(
            "spotify_recall_preference",
            (
                "qual e minha musica preferida", "qual minha musica preferida",
                "qual e minha musica favorita", "qual minha musica favorita",
                "qual e meu estilo preferido", "qual meu estilo preferido",
                "qual e meu estilo favorito",
                "qual e meu artista preferido", "qual meu artista preferido",
                "qual e minha banda preferida",
                "qual e meu genero preferido", "qual meu genero preferido",
            ),
            _recall_preference,
        ),
        Command(
            "spotify_play",
            (
                "no spotify", "toca minha musica preferida", "tocar minha musica preferida",
                "coloca minha musica preferida", "colocar minha musica preferida",
                "toca minha musica favorita", "coloca minha musica favorita",
                "minha musica preferida", "minha musica favorita",
            ),
            _play_spotify,
        ),
    )
