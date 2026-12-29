"""Identidade visual do Jarvis (v1.6.0): grafite, papel e verde — a mesma do Painel do escritório."""

from __future__ import annotations

WINDOW_TITLE = "Jarvis · Escritório Virtual"
WINDOW_GEOMETRY = "1200x800"
WINDOW_WIDTH = 1200
WINDOW_HEIGHT = 800
INITIAL_TEXT = "Pronto. Diga “Jarvis” e fale normalmente."
LABEL_WRAP = 480

DARK_THEME: dict[str, str] = {
    "name": "dark",
    "bg": "#121211",
    "card_bg": "#1A1A18",
    "fg": "#EDEBE6",
    "text": "#EDEBE6",
    "accent": "#6DBF96",
    "dim": "#2D2C29",
    "active_btn": "#1D2B24",
    "inactive_btn": "#20201E",
    "hologram_glow": "#6DBF96",
    "hologram_dim": "#1D2B24",
    "hologram_eye": "#EDEBE6",
}

LIGHT_THEME: dict[str, str] = {
    "name": "light",
    "bg": "#F5F4F0",
    "card_bg": "#FFFFFF",
    "fg": "#1B1A17",
    "text": "#1B1A17",
    "accent": "#1E5B45",
    "dim": "#E3E0D8",
    "active_btn": "#DCEFE4",
    "inactive_btn": "#E3E0D8",
    "hologram_glow": "#1E5B45",
    "hologram_dim": "#DCEFE4",
    "hologram_eye": "#1B1A17",
}


def get_theme_palette(mode: str = "dark") -> dict[str, str]:
    """Retorna o dicionário de cores para o tema especificado ('dark' ou 'light')."""
    return LIGHT_THEME if mode.lower() == "light" else DARK_THEME


# Constantes de compatibilidade retroativa
BG_COLOR = DARK_THEME["bg"]
CARD_BG = DARK_THEME["card_bg"]
FG_COLOR = DARK_THEME["fg"]
ACCENT_COLOR = "#6DBF96"
ACCENT_CYAN = DARK_THEME["accent"]
ALERT_GREEN = "#6DBF96"
MUTED_COLOR = "#9A968E"
HOLO_CYAN = DARK_THEME["accent"]
HOLO_GREEN = "#6DBF96"
HOLO_CORE = "#4E9A76"
ACTIVE_BTN_BG = DARK_THEME["active_btn"]
INACTIVE_BTN_BG = DARK_THEME["inactive_btn"]

CANVAS_SIZE = 180
ANIMATION_INTERVAL_MS = 60  # v1.6.0: animação calma = menos CPU
LINE_COLOR = "#2D2C29"
ACCENT_SOFT = "#1D2B24"
HOLO_DIM = "#3E6B55"

# --- Design tokens (escala única para as duas interfaces: tkinter e HUD web) ---
# Espaçamentos (espelham os --hud-space-* de web/css/hud-tokens.css)
SPACE_XS = 2
SPACE_SM = 4
SPACE_MD = 8
SPACE_LG = 12
SPACE_XL = 16
# Tipografia
FONT_TITLE = ("Segoe UI Semibold", 13)
FONT_HEADING = ("Segoe UI", 9, "bold")
FONT_BODY = ("Segoe UI", 9)
FONT_SMALL = ("Segoe UI", 8)
FONT_SMALL_BOLD = ("Segoe UI", 8, "bold")
FONT_MONO_STATUS = ("Segoe UI", 8, "bold")
# Raios/realces
BORDER_WIDTH = 1
WARNING_COLOR = "#E0B25A"
ERROR_COLOR = "#E58A82"
SUCCESS_COLOR = ALERT_GREEN


def set_accent_color(hex_color: str) -> str:
    """Aplica a cor de destaque das configurações.

    Retorna a cor aplicada (ou a atual, se o valor for inválido). Só muda os
    tons de destaque — o fundo escuro e a identidade visual permanecem.
    """
    global ACCENT_CYAN, HOLO_CYAN
    value = (hex_color or "").strip()
    if len(value) == 7 and value.startswith("#"):
        try:
            int(value[1:], 16)
        except ValueError:
            return ACCENT_CYAN
        DARK_THEME["accent"] = value
        DARK_THEME["hologram_glow"] = value
        ACCENT_CYAN = value
        HOLO_CYAN = value
        return value
    return ACCENT_CYAN

IRONMAN_3D_VERTICES = (
    (0, -65, 0), (-25, -55, 15), (25, -55, 15), (-35, -40, 20), (35, -40, 20),
    (-28, -20, 35), (28, -20, 35), (0, -22, 38),
    (-26, -10, 36), (-10, -10, 37), (-24, -5, 36), (-12, -5, 37),
    (10, -10, 37), (26, -10, 36), (12, -5, 37), (24, -5, 36),
    (-35, 10, 25), (35, 10, 25), (-20, 35, 30), (20, 35, 30),
    (-10, 55, 25), (10, 55, 25), (0, 60, 25),
    (-45, -15, 0), (45, -15, 0), (-40, 20, -5), (40, 20, -5),
)

IRONMAN_3D_EDGES = (
    (0, 1), (0, 2), (1, 3), (2, 4), (1, 5), (2, 6), (5, 7), (6, 7),
    (8, 9), (9, 11), (11, 10), (10, 8),
    (12, 13), (13, 15), (15, 14), (14, 12),
    (5, 8), (6, 13), (8, 16), (13, 17), (16, 18), (17, 19),
    (18, 20), (19, 21), (20, 22), (21, 22),
    (3, 23), (4, 24), (23, 25), (24, 26), (25, 18), (26, 19),
)
