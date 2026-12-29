"""Controle modular completo da máquina Windows sob a política Allowlist-first."""

from __future__ import annotations

from jarvis.pc_control.file_ops import (
    copy_entry,
    create_folder,
    delete_entry,
    extract_zip,
    move_or_rename,
    open_in_explorer,
    resolve_user_path,
)
from jarvis.pc_control.system_controls import (
    capture_screenshot,
    change_volume,
    lock_screen,
    media_action,
    power_action,
    set_volume,
    toggle_mute,
)
from jarvis.pc_control.window_manager import (
    WindowInfo,
    close_window,
    focus_window,
    list_visible_windows,
    maximize_window,
    minimize_window,
    snap_window,
)

__all__ = [
    "WindowInfo",
    "capture_screenshot",
    "change_volume",
    "close_window",
    "copy_entry",
    "create_folder",
    "delete_entry",
    "extract_zip",
    "focus_window",
    "list_visible_windows",
    "lock_screen",
    "maximize_window",
    "media_action",
    "minimize_window",
    "move_or_rename",
    "open_in_explorer",
    "power_action",
    "resolve_user_path",
    "set_volume",
    "snap_window",
    "toggle_mute",
]
