"""Ponte das ferramentas de controle completo do PC para o PCToolbox (Ollama, Gemini e Claude)."""

from __future__ import annotations

from typing import Any

from jarvis.pc_control import file_ops, system_controls, window_manager
from jarvis.services.pc_tools import ToolResult, ToolSpec
from jarvis.services.window_switcher import WindowSwitcher

PC_CONTROL_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        "controle_sistema",
        "Controla o Windows: volume (0-100 ou subir/descer), mudo, mídia (pausar/tocar/proxima/anterior/parar), "
        "tirar print salvo em PNG, bloquear tela, ou energia (suspender/reiniciar/desligar/cancelar com confirmação).",
        {
            "acao": ("string", "'volume', 'subir_volume', 'baixar_volume', 'mudo', 'midia', 'print', 'bloquear', 'suspender', 'reiniciar', 'desligar' ou 'cancelar_desligamento'"),
            "valor": ("string", "percentual (ex.: '40') ou ação de mídia ('pausar', 'proxima', 'anterior')"),
        },
        ("acao",),
    ),
    ToolSpec(
        "gerenciar_janelas",
        "Lista janelas abertas, foca/troca para um app, minimiza, maximiza, fecha gentilmente, encaixa à esquerda/direita ou mostra a área de trabalho.",
        {
            "acao": ("string", "'listar', 'focar', 'minimizar', 'maximizar', 'fechar', 'esquerda', 'direita' ou 'area_trabalho'"),
            "janela": ("string", "nome do aplicativo ou título da janela (opcional para janela atual)"),
        },
        ("acao",),
    ),
    ToolSpec(
        "operar_arquivos",
        "Cria pasta nova, copia, move, renomeia, envia para a Lixeira, extrai ZIP ou abre no Explorer (mover/apagar/sobrescrever pedem confirmação).",
        {
            "acao": ("string", "'criar_pasta', 'copiar', 'mover', 'renomear', 'apagar', 'extrair_zip' ou 'abrir_pasta'"),
            "origem": ("string", "caminho ou apelido (ex.: 'area de trabalho/projetos', 'downloads/arquivo.zip')"),
            "destino": ("string", "caminho de destino para copiar/mover/renomear/extrair (opcional)"),
        },
        ("acao", "origem"),
    ),
)


def handle_system_control(args: dict[str, Any], confirmed: bool) -> ToolResult:
    acao = str(args.get("acao") or "").strip().lower()
    valor = str(args.get("valor") or "").strip()
    if acao == "volume":
        try:
            pct = int("".join(ch for ch in valor if ch.isdigit()) or "50")
        except ValueError:
            return ToolResult("Informe o volume de 0 a 100.", ok=False)
        return system_controls.set_volume(pct)
    if acao in ("subir_volume", "aumentar_volume"):
        delta = int("".join(ch for ch in valor if ch.isdigit()) or "10")
        return system_controls.change_volume(delta)
    if acao in ("baixar_volume", "diminuir_volume"):
        delta = int("".join(ch for ch in valor if ch.isdigit()) or "10")
        return system_controls.change_volume(-delta)
    if acao == "mudo":
        return system_controls.toggle_mute()
    if acao == "midia":
        return system_controls.media_action(valor or "play_pause")
    if acao in ("print", "screenshot", "capturar_tela"):
        return system_controls.capture_screenshot()
    if acao in ("bloquear", "bloquear_tela"):
        return system_controls.lock_screen()
    if acao in ("suspender", "reiniciar", "desligar", "cancelar_desligamento", "cancelar"):
        return system_controls.power_action(acao, confirmed=confirmed)
    return ToolResult(f"Ação de sistema desconhecida: '{acao}'.", ok=False)


def handle_window_manager(args: dict[str, Any], _confirmed: bool) -> ToolResult:
    acao = str(args.get("acao") or "").strip().lower()
    janela = str(args.get("janela") or "").strip()
    if acao == "listar":
        wins = window_manager.list_visible_windows()
        if not wins:
            return ToolResult("Não encontrei janelas abertas agora.")
        nomes = ", ".join(w.title[:45] for w in wins[:10])
        return ToolResult(f"Janelas abertas ({len(wins)}): {nomes}.")
    if acao in ("focar", "trocar", "ir"):
        return window_manager.focus_window(janela)
    if acao == "minimizar":
        return window_manager.minimize_window(janela)
    if acao == "maximizar":
        return window_manager.maximize_window(janela)
    if acao == "fechar":
        return window_manager.close_window(janela)
    if acao in ("esquerda", "direita"):
        return window_manager.snap_window(acao, janela)
    if acao in ("area_trabalho", "desktop", "minimizar_tudo"):
        WindowSwitcher.show_desktop()
        return ToolResult("Mostrei a Área de Trabalho.")
    return ToolResult(f"Ação de janela desconhecida: '{acao}'.", ok=False)


def handle_file_ops(args: dict[str, Any], confirmed: bool) -> ToolResult:
    acao = str(args.get("acao") or "").strip().lower()
    origem = str(args.get("origem") or "").strip()
    destino = str(args.get("destino") or "").strip()
    if acao == "criar_pasta":
        return file_ops.create_folder(origem)
    if acao == "copiar":
        return file_ops.copy_entry(origem, destino, confirmed=confirmed)
    if acao in ("mover", "renomear"):
        return file_ops.move_or_rename(origem, destino, confirmed=confirmed)
    if acao == "apagar":
        return file_ops.delete_entry(origem, confirmed=confirmed)
    if acao == "extrair_zip":
        return file_ops.extract_zip(origem, destino, confirmed=confirmed)
    if acao == "abrir_pasta":
        return file_ops.open_in_explorer(origem, select=False)
    return ToolResult(f"Operação de arquivo desconhecida: '{acao}'.", ok=False)
