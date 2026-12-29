"""Montagem do registro de comandos suportados pelo J.A.R.V.I.S."""

from __future__ import annotations

from typing import TYPE_CHECKING

from jarvis.commands.automation_commands import automation_commands
from jarvis.commands.briefing_commands import briefing_commands
from jarvis.commands.browser_profiles_commands import browser_profiles_commands
from jarvis.commands.claude_commands import claude_commands
from jarvis.commands.coding_commands import coding_commands
from jarvis.commands.cognitive_commands import cognitive_commands
from jarvis.commands.goal_commands import goal_commands
from jarvis.commands.info_commands import info_commands
from jarvis.commands.joke_commands import joke_commands
from jarvis.commands.library_commands import library_commands
from jarvis.commands.location_commands import location_commands
from jarvis.commands.machine_commands import machine_commands
from jarvis.commands.marvel_easter_eggs import marvel_commands
from jarvis.commands.media_commands import media_commands
from jarvis.commands.multimedia_control_commands import multimedia_control_commands
from jarvis.commands.news_commands import news_commands
from jarvis.commands.note_commands import note_commands
from jarvis.commands.pc_control_commands import pc_control_commands
from jarvis.commands.playlist_commands import playlist_commands
from jarvis.commands.presence_commands import presence_commands
from jarvis.commands.privacy_commands import privacy_commands
from jarvis.commands.qa_commands import qa_commands
from jarvis.commands.registry import Command, CommandContext, CommandRegistry, Outcome
from jarvis.commands.resume_commands import resume_commands
from jarvis.commands.shared_memory_commands import shared_memory_commands
from jarvis.commands.screen_commands import screen_commands
from jarvis.commands.spotify_commands import spotify_commands
from jarvis.commands.stop_commands import stop_commands
from jarvis.commands.system_commands import close_commands, system_commands
from jarvis.commands.telemetry_commands import telemetry_commands
from jarvis.commands.timer_commands import timer_commands
from jarvis.commands.travel_commands import travel_commands
from jarvis.commands.travel_extra_commands import travel_extra_commands
from jarvis.commands.user_shortcuts import user_shortcuts
from jarvis.commands.voice_commands import voice_commands
from jarvis.commands.vpn_commands import vpn_commands
from jarvis.commands.weather_commands import weather_commands
from jarvis.commands.atalhos_commands import atalhos_commands
from jarvis.commands.window_navigation_commands import window_navigation_commands
from jarvis.commands.workspace_commands import workspace_commands

if TYPE_CHECKING:
    from jarvis.services.intent_cache import IntentCache

__all__ = ["Command", "CommandContext", "CommandRegistry", "Outcome", "build_registry"]


def build_registry(cache: IntentCache | None = None) -> CommandRegistry:
    """Cria o registro completo de comandos do J.A.R.V.I.S."""
    registry = CommandRegistry(cache=cache)
    registry.register(
        *stop_commands(),
        *claude_commands(),
        *coding_commands(),
        *shared_memory_commands(),
        *resume_commands(),
        *joke_commands(),
        *window_navigation_commands(),
        *close_commands(),
        *user_shortcuts(),
        *workspace_commands(),
        *qa_commands(),
        *library_commands(),
        *browser_profiles_commands(),
        *pc_control_commands(),
        *automation_commands(),
        *vpn_commands(),
        *presence_commands(),
        *machine_commands(),
        *travel_extra_commands(),
        *travel_commands(),
        *weather_commands(),
        *atalhos_commands(),
        *briefing_commands(),
        *news_commands(),
        *location_commands(),
        *timer_commands(),
        *privacy_commands(),
        *voice_commands(),
        *telemetry_commands(),
        *multimedia_control_commands(),
        *screen_commands(),
        *note_commands(),
        *goal_commands(),
        *marvel_commands(),
        *playlist_commands(),
        *spotify_commands(),
        *cognitive_commands(),
        *media_commands(),
        *system_commands(),
        *info_commands(),
    )
    return registry
