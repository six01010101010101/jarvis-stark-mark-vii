"""Integração com o aplicativo desktop do Spotify (sem API Web, sem OAuth).

O Ken usa o app do Spotify instalado no Windows, já logado. Sem a API
oficial, o caminho para tocar uma música específica é:

1. Abrir a URI `spotify:search:<busca>` pelo launcher do sistema — o Windows
   entrega a URI ao aplicativo desktop, que mostra os resultados da busca.
2. Automatizar o teclado para confirmar o primeiro resultado (Enter),
   seguindo o mesmo padrão de `keybd_event` protegido por try/except já
   usado em `browser_controller.py` e `multimedia_control_commands.py`.

Limitação honesta: a etapa 2 depende do layout/foco do aplicativo (a busca
precisa estar em foco e o primeiro resultado selecionável via Enter). Por
isso toda chamada nativa é protegida: se a automação falhar, o comando não
quebra — a busca ao menos fica aberta no app para o usuário dar o play.
"""

from __future__ import annotations

import ctypes
import logging
import time
from dataclasses import dataclass
from typing import Callable, Protocol
from urllib.parse import quote

from jarvis.contracts import LaunchError, ProgramLauncher

logger = logging.getLogger(__name__)

VK_RETURN = 0x0D
KEYEVENTF_KEYUP = 0x0002


class SpotifyPlayer(Protocol):
    """Costura injetável: confirma a reprodução do primeiro resultado da busca."""

    def play_first_result(self) -> bool:
        """Tenta tocar o primeiro resultado; True se a automação foi enviada."""
        ...


class WindowsSpotifyPlayer:
    """Automação de teclado do Windows para dar play no primeiro resultado."""

    def __init__(
        self,
        load_delay: float = 2.5,
        result_delay: float = 1.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._load_delay = load_delay
        self._result_delay = result_delay
        self._sleep = sleep

    def _tap(self, vk_code: int) -> bool:
        try:
            user32 = ctypes.windll.user32
            user32.keybd_event(vk_code, 0, 0, 0)
            user32.keybd_event(vk_code, 0, KEYEVENTF_KEYUP, 0)
            return True
        except Exception as exc:  # noqa: BLE001 - chamada nativa nunca pode derrubar o comando
            logger.debug("Falha ao enviar tecla ao Spotify: %s", exc)
            return False

    def play_first_result(self) -> bool:
        """Espera a busca carregar e confirma o primeiro resultado com Enter."""
        try:
            self._sleep(self._load_delay)
            if not self._tap(VK_RETURN):
                return False
            self._sleep(self._result_delay)
            # Segundo Enter: na página/faixa aberta, confirma a reprodução.
            return self._tap(VK_RETURN)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Automação de reprodução do Spotify falhou: %s", exc)
            return False


@dataclass(frozen=True)
class SpotifyPlaybackResult:
    """Resultado de uma tentativa de reprodução no Spotify desktop."""

    query: str
    uri: str
    opened: bool
    played: bool


class SpotifyService:
    """Busca e reproduz músicas no aplicativo desktop do Spotify."""

    def __init__(
        self,
        launcher: ProgramLauncher,
        player: SpotifyPlayer | None = None,
    ) -> None:
        self._launcher = launcher
        self._player = player if player is not None else WindowsSpotifyPlayer()

    @staticmethod
    def build_search_uri(query: str) -> str:
        """Monta a URI de busca do app desktop: spotify:search:<termos codificados>."""
        return f"spotify:search:{quote(query.strip(), safe='')}"

    def play_search(self, query: str) -> SpotifyPlaybackResult:
        """Abre a busca no app do Spotify e tenta tocar o primeiro resultado."""
        uri = self.build_search_uri(query)
        try:
            # launch() (e não open_url) porque a URI spotify: não é http/https;
            # o Windows a entrega ao aplicativo desktop registrado.
            self._launcher.launch(uri)
            opened = True
        except LaunchError as exc:
            logger.debug("Não foi possível abrir o Spotify: %s", exc)
            opened = False

        played = False
        if opened:
            try:
                played = bool(self._player.play_first_result())
            except Exception as exc:  # noqa: BLE001
                logger.debug("Player do Spotify falhou: %s", exc)
                played = False
        return SpotifyPlaybackResult(query=query, uri=uri, opened=opened, played=played)

    def play_song(self, song: str, artist: str | None = None) -> SpotifyPlaybackResult:
        """Toca uma música (com o artista, se conhecido) no Spotify desktop."""
        query = " ".join(part for part in (song.strip(), (artist or "").strip()) if part)
        return self.play_search(query)
