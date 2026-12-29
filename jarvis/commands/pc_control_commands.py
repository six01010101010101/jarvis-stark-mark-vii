"""Comandos rápidos de voz (< 0,3 s) para controle direto da máquina Windows."""

from __future__ import annotations

import re

from jarvis.commands.registry import Command, CommandContext, Outcome
from jarvis.pc_control import file_ops, system_controls, window_manager

_VOL_PCT_RE = re.compile(r"(?:volume|som)\s+(?:em|para|pra|no|em\s+torno\s+de)?\s*(\d{1,3})\s*%?", re.I)
_PASTA_RE = re.compile(
    r"(?:cria|criar|crie)\s+(?:uma\s+)?pasta\s+(?:chamada\s+)?(.+?)(?:\s+(?:em|na|no)\s+(.+))?$",
    re.I,
)


def _set_volume_pct(ctx: CommandContext, utterance: str) -> Outcome:
    m = _VOL_PCT_RE.search(utterance)
    if not m:
        return Outcome.UNHANDLED
    res = system_controls.set_volume(int(m.group(1)))
    ctx.reply(res.text)
    return Outcome.CONTINUE


def _lock_pc(ctx: CommandContext, _utterance: str) -> Outcome:
    ctx.reply("Bloqueando a tela agora.")
    system_controls.lock_screen()
    return Outcome.CONTINUE


def _save_screenshot(ctx: CommandContext, _utterance: str) -> Outcome:
    res = system_controls.capture_screenshot()
    ctx.reply(res.text)
    return Outcome.CONTINUE


def _minimize_win(ctx: CommandContext, utterance: str) -> Outcome:
    alvo = re.sub(r"^(?:jarvis\s+)?(?:minimiz\w+)\s*(?:a\s+janela\s+(?:do|da)\s+|a\s+|o\s+|essa\s+janela|janela\s+atual)?", "", utterance, flags=re.I).strip()
    res = window_manager.minimize_window(alvo)
    ctx.reply(res.text)
    return Outcome.CONTINUE


def _maximize_win(ctx: CommandContext, utterance: str) -> Outcome:
    alvo = re.sub(r"^(?:jarvis\s+)?(?:maximiz\w+)\s*(?:a\s+janela\s+(?:do|da)\s+|a\s+|o\s+|essa\s+janela|janela\s+atual)?", "", utterance, flags=re.I).strip()
    res = window_manager.maximize_window(alvo)
    ctx.reply(res.text)
    return Outcome.CONTINUE


def _snap_left(ctx: CommandContext, _utterance: str) -> Outcome:
    ctx.reply(window_manager.snap_window("esquerda").text)
    return Outcome.CONTINUE


def _snap_right(ctx: CommandContext, _utterance: str) -> Outcome:
    ctx.reply(window_manager.snap_window("direita").text)
    return Outcome.CONTINUE


def _list_windows(ctx: CommandContext, _utterance: str) -> Outcome:
    wins = window_manager.list_visible_windows()
    if not wins:
        ctx.reply("Não encontrei nenhuma janela aberta agora.")
        return Outcome.CONTINUE
    nomes = ", ".join(w.title[:40] for w in wins[:6])
    ctx.reply(f"Você tem {len(wins)} janelas abertas. Entre elas: {nomes}.")
    return Outcome.CONTINUE


def _create_folder_cmd(ctx: CommandContext, utterance: str) -> Outcome:
    m = _PASTA_RE.search(utterance.strip())
    if not m:
        return Outcome.UNHANDLED
    nome = m.group(1).strip(" .\"'")
    onde = (m.group(2) or "area de trabalho").strip(" .\"'")
    caminho = f"{onde}/{nome}"
    res = file_ops.create_folder(caminho)
    ctx.reply(res.text)
    return Outcome.CONTINUE


def pc_control_commands() -> tuple[Command, ...]:
    """Comandos de voz instantâneos de controle operacional da máquina."""
    return (
        Command("pc_volume_pct", ("volume em", "volume para", "volume pra", "coloca o volume", "colocar volume", "deixa o volume", "som em"), _set_volume_pct),
        Command("pc_lock_screen", ("bloquear tela", "bloqueia a tela", "bloquear pc", "trancar tela", "travar tela"), _lock_pc),
        Command("pc_save_print", ("salvar print", "salva print", "tira um print salvo", "tirar print salvo", "print da tela", "captura a tela"), _save_screenshot),
        Command("pc_minimize", ("minimizar janela", "minimiza a janela", "minimiza essa janela", "minimizar o", "minimizar a", "minimiza o", "minimiza a"), _minimize_win),
        Command("pc_maximize", ("maximizar janela", "maximiza a janela", "maximiza essa janela", "maximizar o", "maximizar a", "maximiza o", "maximiza a"), _maximize_win),
        Command("pc_snap_left", ("janela na esquerda", "joga pra esquerda", "encaixa na esquerda", "divide a tela esquerda"), _snap_left),
        Command("pc_snap_right", ("janela na direita", "joga pra direita", "encaixa na direita", "divide a tela direita"), _snap_right),
        Command("pc_list_windows", ("quais janelas", "janelas abertas", "listar janelas"), _list_windows),
        Command("pc_create_folder", ("criar pasta", "cria pasta", "criar uma pasta", "cria uma pasta"), _create_folder_cmd),
    )
