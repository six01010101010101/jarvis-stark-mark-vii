"""Comandos de voz do Jarvis para AdsPower (principal) e Dolphin Anty (fallback) em equipe."""

from __future__ import annotations

import re

from jarvis.browsers.profiles_client import (
    BrowserProfilesClient,
    format_profiles_summary,
    format_status_summary,
)
from jarvis.commands.registry import Command, CommandContext, Outcome
from jarvis.services import esfera_bus

_PERFIL_OPEN_RE = re.compile(
    r"(?:abrir|abre|iniciar|inicia|subir)\s+(?:o\s+)?perfil\s+(.+?)(?:\s+(?:no|pelo|via)\s+(adspower|ads\s*power|dolphin(?:\s*anty)?))?$",
    re.I,
)


def _detect_provider(utterance: str) -> str:
    low = (utterance or "").lower()
    if "dolphin" in low or "anty" in low:
        return "dolphin"
    if "adspower" in low or "ads power" in low:
        return "adspower"
    return ""


def _status_handler(ctx: CommandContext, _utterance: str) -> Outcome:
    try:
        data = BrowserProfilesClient().status()
        provs = data.get("provedores") or {}
        esfera_bus.publicar(
            "cartoes",
            origem="navegadores",
            itens=[
                {"titulo": "AdsPower (Principal)", "valor": "Online" if (provs.get("adspower") or {}).get("online") else "Fechado (sob demanda)", "detalhe": "API local 50325"},
                {"titulo": "Dolphin Anty (Fallback)", "valor": "Online" if (provs.get("dolphin") or {}).get("online") else "Fechado (sob demanda)", "detalhe": "API local 3001"},
            ],
        )
        ctx.reply(format_status_summary(data))
    except Exception:
        ctx.reply("A Agência local não respondeu para consultar AdsPower e Dolphin Anty agora.")
    return Outcome.CONTINUE


def _list_profiles_handler(ctx: CommandContext, utterance: str) -> Outcome:
    prov = _detect_provider(utterance)
    try:
        data = BrowserProfilesClient().list_profiles(provedor=prov)
        fala, cartoes = format_profiles_summary(data)
        if cartoes:
            esfera_bus.publicar("cartoes", origem="navegadores", itens=cartoes)
        ctx.reply(fala)
    except Exception:
        ctx.reply("Não consegui consultar a lista de perfis agora na Agência local.")
    return Outcome.CONTINUE


def _launch_app_handler(ctx: CommandContext, utterance: str) -> Outcome:
    prov = _detect_provider(utterance) or "adspower"
    try:
        res = BrowserProfilesClient().launch_app(provedor=prov)
        ctx.reply(str(res.get("mensagem") or res.get("erro") or "Comando enviado ao navegador."))
    except Exception:
        ctx.reply("Não consegui iniciar o navegador pela Agência local agora.")
    return Outcome.CONTINUE


def _start_profile_handler(ctx: CommandContext, utterance: str) -> Outcome:
    m = _PERFIL_OPEN_RE.search((utterance or "").strip())
    if not m:
        return Outcome.UNHANDLED
    alvo = m.group(1).strip(" .\"'")
    prov_raw = (m.group(2) or "").lower()
    prov = "dolphin" if "dolphin" in prov_raw else "adspower"
    try:
        res = BrowserProfilesClient().start_profile(nome=alvo, provedor=prov)
        if res.get("ok"):
            fb = " usando Dolphin Anty em fallback" if res.get("usou_fallback") else ""
            ctx.reply(f"Perfil {res.get('nome', alvo)} aberto no {res.get('provedor', prov)}{fb}.")
        else:
            ctx.reply(str(res.get("erro") or "Não consegui abrir esse perfil agora."))
    except Exception:
        ctx.reply("Não consegui falar com a Agência local para abrir o perfil.")
    return Outcome.CONTINUE


def browser_profiles_commands() -> tuple[Command, ...]:
    """Comandos de voz instantâneos para AdsPower, Dolphin Anty e perfis em equipe."""
    return (
        Command(
            "browsers_status",
            ("status do adspower", "status do dolphin", "status dos navegadores", "adspower e dolphin"),
            _status_handler,
        ),
        Command(
            "browsers_list_profiles",
            ("listar perfis", "lista de perfis", "perfis do adspower", "perfis do dolphin", "quais perfis"),
            _list_profiles_handler,
        ),
        Command(
            "browsers_launch_app",
            ("abrir adspower", "abre o adspower", "iniciar adspower", "abrir dolphin", "abre o dolphin", "abrir dolphin anty"),
            _launch_app_handler,
        ),
        Command(
            "browsers_start_profile",
            ("abrir perfil", "abre o perfil", "iniciar perfil", "inicia o perfil"),
            _start_profile_handler,
        ),
    )
