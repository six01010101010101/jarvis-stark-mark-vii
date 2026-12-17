"""Preferências estruturadas do usuário: chaves canônicas e extração a partir da fala.

Diferente dos fatos genéricos de `semantic_facts` (texto livre), aqui cada
preferência vira um par chave → valor consultável: a música preferida, o
artista preferido e o estilo preferido. É isso que permite ao Jarvis
resolver comandos como "toca minha música preferida no Spotify" dias depois
de o usuário ter dito "minha música preferida é ...".
"""

from __future__ import annotations

import re

FAVORITE_SONG_KEY = "musica_preferida"
FAVORITE_ARTIST_KEY = "artista_preferido"
FAVORITE_STYLE_KEY = "estilo_preferido"

PREFERENCE_LABELS = {
    FAVORITE_SONG_KEY: "música preferida",
    FAVORITE_ARTIST_KEY: "artista preferido",
    FAVORITE_STYLE_KEY: "estilo preferido",
}

_REMEMBER_PREFIX = re.compile(
    r"^(?:lembra|lembre|guarda|guarde|anota|anote)(?:-se)?\s+que\s+", re.IGNORECASE
)
_SONG_RE = re.compile(
    r"(?:minha\s+)?m[uú]sica\s+(?:preferida|favorita)\s+[eé]\s+(.+)$", re.IGNORECASE
)
_ARTIST_RE = re.compile(
    r"(?:meu|minha)\s+(?:artista|cantor|cantora|banda)\s+"
    r"(?:preferido|preferida|favorito|favorita)\s+[eé]\s+(.+)$",
    re.IGNORECASE,
)
_STYLE_RES = (
    re.compile(
        r"(?:meu\s+)?estilo\s+(?:musical\s+)?(?:preferido|favorito)\s+[eé]\s+(.+)$",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:meu\s+)?g[eê]nero\s+(?:musical\s+)?(?:preferido|favorito)\s+[eé]\s+(.+)$",
        re.IGNORECASE,
    ),
)
# Separador música/artista: "Garota de Ipanema do Tom Jobim", "X, da Y".
# Usa-se a ÚLTIMA ocorrência, para não partir títulos com "de" no meio.
_ARTIST_SPLIT_RE = re.compile(r"(?:\s*,\s*|\s+)(?:do|da)\s+", re.IGNORECASE)
_TRAILING_NOISE_RE = re.compile(
    r"\s+(?:no spotify|por favor|pfv)\s*$", re.IGNORECASE
)


def _clean_value(value: str) -> str:
    """Limpa o valor capturado: espaços, pontuação final e ruídos de cortesia."""
    cleaned = " ".join(value.strip().split())
    cleaned = _TRAILING_NOISE_RE.sub("", cleaned)
    return cleaned.strip(" .!?,;")


def _split_song_artist(raw: str) -> tuple[str, str | None]:
    """Separa 'música do/da artista' em (música, artista); sem artista, (música, None)."""
    matches = list(_ARTIST_SPLIT_RE.finditer(raw))
    if not matches:
        return raw, None
    last = matches[-1]
    song, artist = raw[: last.start()].strip(" ,"), raw[last.end():].strip()
    if not song or not artist:
        return raw, None
    return song, artist


def extract_preferences(text: str) -> dict[str, str]:
    """Extrai preferências estruturadas de uma fala do usuário.

    Reconhece, entre outras formas:
    - "minha música preferida é <música>" / "minha música favorita é <música> do <artista>"
    - "lembra que minha música preferida é <música>"
    - "meu artista/banda preferido(a) é <artista>"
    - "meu estilo (musical) preferido é <estilo>" / "meu gênero preferido é <estilo>"

    Retorna um dict chave → valor (vazio se nada for reconhecido).
    """
    if not text:
        return {}
    cleaned = _REMEMBER_PREFIX.sub("", text.strip())
    prefs: dict[str, str] = {}

    song_match = _SONG_RE.search(cleaned)
    if song_match:
        song, artist = _split_song_artist(_clean_value(song_match.group(1)))
        if song:
            prefs[FAVORITE_SONG_KEY] = song
        if artist:
            prefs[FAVORITE_ARTIST_KEY] = artist

    artist_match = _ARTIST_RE.search(cleaned)
    if artist_match:
        artist = _clean_value(artist_match.group(1))
        if artist:
            prefs[FAVORITE_ARTIST_KEY] = artist

    for style_re in _STYLE_RES:
        style_match = style_re.search(cleaned)
        if style_match:
            style = _clean_value(style_match.group(1))
            if style:
                prefs[FAVORITE_STYLE_KEY] = style
            break

    return prefs
