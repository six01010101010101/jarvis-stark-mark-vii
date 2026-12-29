"""Controles diretos do sistema Windows: volume exato, mídia, print salvo, bloqueio e energia."""

from __future__ import annotations

import ctypes
from datetime import datetime
import logging
from pathlib import Path
import subprocess
from typing import Callable

from jarvis.services.pc_tools import ToolResult

logger = logging.getLogger(__name__)

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_ROOT = Path(__file__).resolve().parents[2]
SCREENSHOTS_DIR = _ROOT / "screenshots"

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT = 0xB0
VK_MEDIA_PREV = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3
KEYEVENTF_KEYUP = 0x0002

_MEDIA_KEYS: dict[str, tuple[int, str]] = {
    "play_pause": (VK_MEDIA_PLAY_PAUSE, "Reprodução alternada."),
    "pausar": (VK_MEDIA_PLAY_PAUSE, "Reprodução pausada."),
    "tocar": (VK_MEDIA_PLAY_PAUSE, "Reprodução retomada."),
    "proxima": (VK_MEDIA_NEXT, "Avancei para a próxima faixa."),
    "next": (VK_MEDIA_NEXT, "Avancei para a próxima faixa."),
    "anterior": (VK_MEDIA_PREV, "Voltei para a faixa anterior."),
    "prev": (VK_MEDIA_PREV, "Voltei para a faixa anterior."),
    "parar": (VK_MEDIA_STOP, "Reprodução parada."),
    "stop": (VK_MEDIA_STOP, "Reprodução parada."),
}


def _tap_vk(vk_code: int, times: int = 1) -> None:
    user32 = ctypes.windll.user32
    for _ in range(max(1, times)):
        user32.keybd_event(vk_code, 0, 0, 0)
        user32.keybd_event(vk_code, 0, KEYEVENTF_KEYUP, 0)


def set_volume(percent: int, *, tap: Callable[[int, int], None] = _tap_vk) -> ToolResult:
    """Ajusta o volume do Windows para um percentual aproximado (0 a 100%)."""
    lvl = max(0, min(100, int(percent)))
    # Cada toque em VK_VOLUME_UP/DOWN move exatamente 2% no mixer padrão do Windows.
    tap(VK_VOLUME_DOWN, 50)
    steps_up = round(lvl / 2)
    if steps_up > 0:
        tap(VK_VOLUME_UP, steps_up)
    return ToolResult(f"Volume ajustado para {lvl}%.")


def change_volume(delta_percent: int, *, tap: Callable[[int, int], None] = _tap_vk) -> ToolResult:
    """Sobe ou desce o volume relativamente em percentual (ex.: +10 ou -20)."""
    steps = max(1, min(50, round(abs(int(delta_percent)) / 2)))
    if delta_percent >= 0:
        tap(VK_VOLUME_UP, steps)
        return ToolResult(f"Aumentei o volume em cerca de {steps * 2}%.")
    tap(VK_VOLUME_DOWN, steps)
    return ToolResult(f"Diminuí o volume em cerca de {steps * 2}%.")


def toggle_mute(*, tap: Callable[[int, int], None] = _tap_vk) -> ToolResult:
    tap(VK_VOLUME_MUTE, 1)
    return ToolResult("Mudo do sistema alternado.")


def media_action(action: str, *, tap: Callable[[int, int], None] = _tap_vk) -> ToolResult:
    key = (action or "").strip().lower()
    if key not in _MEDIA_KEYS:
        return ToolResult("Ação de mídia não reconhecida. Use: pausar, tocar, proxima, anterior ou parar.", ok=False)
    vk, msg = _MEDIA_KEYS[key]
    tap(vk, 1)
    return ToolResult(msg)


def capture_screenshot(dest_dir: Path | None = None, *, grabber: Callable[[], object] | None = None) -> ToolResult:
    """Salva uma captura PNG da tela em Jarvis/screenshots/."""
    pasta = dest_dir or SCREENSHOTS_DIR
    pasta.mkdir(parents=True, exist_ok=True)
    alvo = pasta / f"print-{datetime.now():%Y%m%d-%H%M%S}.png"
    try:
        if grabber is None:
            from PIL import ImageGrab
            img = ImageGrab.grab(all_screens=True)
        else:
            img = grabber()
        save_fn = getattr(img, "save", None)
        if not callable(save_fn):
            return ToolResult("Falha ao salvar a captura de tela.", ok=False)
        save_fn(str(alvo))
        return ToolResult(f"Print salvo em {alvo.name} na pasta screenshots.")
    except Exception as exc:
        logger.warning("Captura de tela falhou: %s", exc)
        return ToolResult(f"Não consegui capturar a tela agora: {exc}", ok=False)


def lock_screen(*, locker: Callable[[], object] | None = None) -> ToolResult:
    """Bloqueia a sessão do Windows imediatamente (ação segura e reversível)."""
    try:
        if locker is not None:
            locker()
        else:
            ctypes.windll.user32.LockWorkStation()
        return ToolResult("Tela bloqueada.")
    except Exception as exc:
        return ToolResult(f"Não consegui bloquear a tela: {exc}", ok=False)


def power_action(
    action: str,
    *,
    confirmed: bool = False,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> ToolResult:
    """Ações de energia com confirmação obrigatória para desligar, reiniciar ou suspender."""
    act = (action or "").strip().lower()
    if act in ("cancelar", "cancelar_desligamento"):
        runner(["shutdown", "/a"], capture_output=True, text=True, creationflags=_NO_WINDOW, timeout=10)
        return ToolResult("Desligamento ou reinício agendado cancelado.")

    prompts = {
        "desligar": ("desligar o computador", ["shutdown", "/s", "/t", "5"]),
        "reiniciar": ("reiniciar o computador", ["shutdown", "/r", "/t", "5"]),
        "suspender": ("suspender o computador", ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"]),
    }
    if act not in prompts:
        return ToolResult("Ação de energia inválida. Use: suspender, reiniciar, desligar ou cancelar.", ok=False)
    desc, cmd = prompts[act]
    if not confirmed:
        return ToolResult.confirm(f"Atenção, ação de risco alto: vou {desc}. Confirma?")
    runner(cmd, capture_output=True, text=True, creationflags=_NO_WINDOW, timeout=15)
    return ToolResult(f"Executando: {desc}.")
