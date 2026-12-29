"""Gerenciador avançado de janelas no Windows (listar, focar, minimizar, maximizar, fechar e snap)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import logging

from jarvis.services.pc_tools import ToolResult
from jarvis.text_utils import normalize

logger = logging.getLogger(__name__)

SW_RESTORE = 9
SW_MINIMIZE = 6
SW_MAXIMIZE = 3
WM_CLOSE = 0x0010
VK_LWIN = 0x5B
VK_LEFT = 0x25
VK_RIGHT = 0x27
KEYEVENTF_KEYUP = 0x0002

_ALIASES: dict[str, tuple[str, ...]] = {
    "chrome": ("google chrome", "chrome"),
    "navegador": ("google chrome", "microsoft edge", "firefox", "opera", "brave"),
    "edge": ("microsoft edge", "edge"),
    "vscode": ("visual studio code", "vscode"),
    "vs code": ("visual studio code", "vscode"),
    "terminal": ("windows terminal", "powershell", "prompt de comando", "cmd"),
    "explorer": ("explorador de arquivos", "file explorer"),
    "explorador": ("explorador de arquivos", "file explorer"),
    "antigravity": ("antigravity",),
    "spotify": ("spotify",),
    "discord": ("discord",),
}


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    pid: int


def list_visible_windows() -> list[WindowInfo]:
    """Retorna as janelas visíveis com título na área de trabalho atual."""
    found: list[WindowInfo] = []
    try:
        user32 = ctypes.windll.user32
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(hwnd: int, _lp: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if title and title not in ("Program Manager", "Default IME", "MSCTFIME UI"):
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                found.append(WindowInfo(hwnd=int(hwnd), title=title, pid=int(pid.value)))
            return True

        user32.EnumWindows(enum_proc(_cb), 0)
    except Exception as exc:
        logger.debug("Falha ao listar janelas: %s", exc)
    return found


def _find_window(query: str, windows: list[WindowInfo] | None = None) -> WindowInfo | None:
    q = normalize(query or "").strip()
    if not q:
        return None
    candidatos = _ALIASES.get(q, (q,))
    lista = windows if windows is not None else list_visible_windows()
    for w in lista:
        t = normalize(w.title)
        if any(c in t for c in candidatos):
            return w
    return None


def _target_hwnd(query: str) -> tuple[int | None, str]:
    if (query or "").strip():
        win = _find_window(query)
        return (win.hwnd, win.title) if win else (None, "")
    try:
        user32 = ctypes.windll.user32
        hwnd = int(user32.GetForegroundWindow())
        if not hwnd:
            return None, ""
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return hwnd, buf.value.strip() or "a janela atual"
    except Exception:
        return None, ""


def focus_window(query: str) -> ToolResult:
    from jarvis.pc_control.action_announcer import announce_action
    win = _find_window(query)
    if not win:
        return ToolResult(f"Não encontrei nenhuma janela aberta com '{query}'.", ok=False)
    try:
        announce_action("Trazendo para a frente a janela", win.title[:45])
        user32 = ctypes.windll.user32
        user32.ShowWindow(win.hwnd, SW_RESTORE)
        user32.BringWindowToTop(win.hwnd)
        user32.SetForegroundWindow(win.hwnd)
        return ToolResult(f"Foquei na janela {win.title[:60]}.")
    except Exception as exc:
        return ToolResult(f"Não consegui focar a janela: {exc}", ok=False)


def minimize_window(query: str = "") -> ToolResult:
    hwnd, title = _target_hwnd(query)
    if not hwnd:
        return ToolResult(f"Não encontrei a janela '{query}' para minimizar.", ok=False)
    ctypes.windll.user32.ShowWindow(hwnd, SW_MINIMIZE)
    return ToolResult(f"Minimizei {title[:60]}.")


def maximize_window(query: str = "") -> ToolResult:
    hwnd, title = _target_hwnd(query)
    if not hwnd:
        return ToolResult(f"Não encontrei a janela '{query}' para maximizar.", ok=False)
    ctypes.windll.user32.ShowWindow(hwnd, SW_MAXIMIZE)
    return ToolResult(f"Maximizei {title[:60]}.")


def close_window(query: str = "") -> ToolResult:
    """Envia WM_CLOSE gentil (programas perguntam se querem salvar antes de fechar)."""
    from jarvis.pc_control.action_announcer import announce_action
    hwnd, title = _target_hwnd(query)
    if not hwnd:
        return ToolResult(f"Não encontrei a janela '{query}' para fechar.", ok=False)
    announce_action("Fechando a janela", title[:45])
    ctypes.windll.user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    return ToolResult(f"Enviei comando de fechar para {title[:60]}.")


def snap_window(side: str, query: str = "") -> ToolResult:
    """Encaixa a janela atual (ou indicada) na metade esquerda ou direita da tela."""
    if query:
        focus_window(query)
    key = VK_LEFT if (side or "").strip().lower().startswith("esq") else VK_RIGHT
    label = "esquerda" if key == VK_LEFT else "direita"
    try:
        user32 = ctypes.windll.user32
        user32.keybd_event(VK_LWIN, 0, 0, 0)
        user32.keybd_event(key, 0, 0, 0)
        user32.keybd_event(key, 0, KEYEVENTF_KEYUP, 0)
        user32.keybd_event(VK_LWIN, 0, KEYEVENTF_KEYUP, 0)
        return ToolResult(f"Encaixei a janela na metade {label} da tela.")
    except Exception as exc:
        return ToolResult(f"Não consegui encaixar a janela: {exc}", ok=False)
