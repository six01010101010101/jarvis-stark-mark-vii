"""Marca do Jarvis (v1.6.0): monograma sóbrio, no lugar do holograma.

Mesmo jeito de usar do antigo ``StarkHologramMask`` (``set_palette``), para a barra
do topo trocar de tema sem mudar nada mais.
"""

from __future__ import annotations

import tkinter as tk


class Monograma(tk.Canvas):
    def __init__(self, parent: tk.Widget, size: int = 42, bg: str = "#121211", **kwargs) -> None:
        super().__init__(parent, width=size, height=size, bg=bg, highlightthickness=0, bd=0, **kwargs)
        self._size = size
        self._cor = "#6DBF96"
        self._fundo_marca = "#1D2B24"
        self.desenhar()

    def set_palette(self, glow: str = "#6DBF96", dim: str = "#1D2B24", eye: str = "#EDEBE6", bg: str = "#121211") -> None:
        self._cor = glow
        self._fundo_marca = dim if dim != glow else self._fundo_marca
        self.configure(bg=bg)
        self.desenhar()

    def desenhar(self) -> None:
        s, m = self._size, max(3, self._size // 10)
        self.delete("all")
        self.create_oval(m, m, s - m, s - m, fill=self._fundo_marca, outline=self._cor, width=2)
        self.create_text(s / 2, s / 2 + 1, text="J", fill=self._cor, font=("Segoe UI Semibold", max(10, int(s * 0.42))))
