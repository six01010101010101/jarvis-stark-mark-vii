"""Gera o ícone do Jarvis (assets/jarvis.ico + assets/jarvis-icon.png).

Tema Stark/holográfico: reator circular ciano com anéis segmentados,
núcleo brilhante e detalhe dourado. Desenhado em 1024 px e reduzido com
antisserrilhado para cada tamanho do .ico (16 a 256 px).

Uso:  .venv\\Scripts\\python tools\\gerar_icone.py
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
S = 1024
C = S / 2
CYAN = (0, 217, 255)
CYAN_SOFT = (120, 240, 255)
GOLD = (255, 183, 3)
NAVY = (4, 10, 22)


def _ring(draw: ImageDraw.ImageDraw, r: float, width: int, color, start=0, end=360) -> None:
    draw.arc((C - r, C - r, C + r, C + r), start=start, end=end, fill=color, width=width)


def build() -> Image.Image:
    base = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(base)
    # Fundo: disco escuro com borda dourada fina.
    d.ellipse((24, 24, S - 24, S - 24), fill=NAVY + (255,))
    _ring(d, C - 30, 18, GOLD + (255,))

    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    # Anel externo segmentado (12 segmentos).
    for i in range(12):
        a0 = i * 30 + 4
        _ring(g, 400, 34, CYAN + (255,), a0, a0 + 22)
    # Anel médio contínuo + marcas.
    _ring(g, 318, 16, CYAN_SOFT + (230,))
    for i in range(36):
        ang = math.radians(i * 10)
        r1, r2 = 270, 296 if i % 3 else 252
        g.line(
            (C + r1 * math.cos(ang), C + r1 * math.sin(ang), C + r2 * math.cos(ang), C + r2 * math.sin(ang)),
            fill=CYAN + (220,), width=7,
        )
    # Triângulo do núcleo (apontando para cima), vazado.
    tri_r = 190
    pts = [
        (C + tri_r * math.cos(math.radians(a)), C + tri_r * math.sin(math.radians(a)))
        for a in (-90, 30, 150)
    ]
    g.polygon(pts, outline=CYAN_SOFT + (255,), width=26)
    # Núcleo brilhante.
    for r, alpha in ((130, 60), (100, 120), (72, 220), (48, 255)):
        g.ellipse((C - r, C - r, C + r, C + r), fill=(200, 250, 255, alpha))

    blurred = glow.filter(ImageFilter.GaussianBlur(18))
    base = Image.alpha_composite(base, blurred)
    base = Image.alpha_composite(base, glow)
    return base


def main() -> None:
    img = build()
    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)
    img.resize((512, 512), Image.LANCZOS).save(assets / "jarvis-icon.png")
    sizes = [(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)]
    img.resize((256, 256), Image.LANCZOS).save(assets / "jarvis.ico", sizes=sizes)
    print(f"Ícone gerado em {assets / 'jarvis.ico'}")


if __name__ == "__main__":
    main()
