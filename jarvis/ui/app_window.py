"""Central de comando do Jarvis (v1.6.0: identidade sóbria): microfone, serviços,
ações rápidas, confirmação de ações perigosas, conversa e atividade do agente.

Layout em duas colunas (cabe em 1366x768 e cresce com a janela):

    ┌ barra superior ─────────────────────────────────────────────────────┐
    ├ linha de estado (ouvindo / conversa 98s / pensando / mic / IA) ─────┤
    │ COLUNA ESQUERDA (rola)        │ AÇÕES RÁPIDAS (2 x 4)                │
    │  holograma + LED de wake      │ [barra de confirmação, se pendente]  │
    │  voz masc/fem                 │ CONVERSA AO VIVO                     │
    │  microfone + medidor          │ [digite...] [ENVIAR] [PARAR]         │
    │  SERVIÇOS (bolinhas ao vivo)  │ ATIVIDADE DO AGENTE                  │
    ├ barra de status ────────────────────────────────────────────────────┤

Toda chamada vinda de outras threads passa por ``root.after`` — a tela nunca
congela nem quebra por causa de thread.
"""

from __future__ import annotations

from datetime import datetime
import math
import re
import threading
import tkinter as tk
from typing import Callable

from jarvis.services import esfera_bus
from jarvis.ui import theme
from jarvis.ui.audio_meter import StarkMicControlPanel
from jarvis.ui.hud_top_bar import HudTopBar
from jarvis.ui.wake_indicator import WakeIndicator

PANEL_BG = "#1A1A18"
CHAT_BG = "#121211"
BORDER = "#2D2C29"
DIM_TEXT = "#9A968E"
OK_COLOR = "#6DBF96"
BAD_COLOR = "#E58A82"
WARN_COLOR = "#E0B25A"
UNKNOWN_COLOR = "#6B6760"
LEFT_WIDTH = 430

QUICK_ACTIONS: tuple[tuple[str, str, str], ...] = (
    ("esfera", "Esfera", "Abre a esfera do Jarvis: segure espaço para falar, T para digitar"),
    ("conversar", "Conversar", "Abre a conversa sem precisar dizer 'Jarvis'"),
    ("tarefa", "Pedir algo", "Digite qualquer pedido: o Jarvis responde ou executa no PC"),
    ("claude", "Claude Code", "Manda um trabalho para o Claude Code (aparece no escritório)"),
    ("escritorio", "Escritório", "Abre o escritório virtual (Pixel Agents)"),
    ("sistema", "Meu PC", "CPU, memória, disco e o que está pesando"),
    ("docker", "Docker", "Containers do escritório virtual"),
    ("github", "GitHub", "Repositórios, issues e PRs pelo GitHub CLI"),
    ("memoria", "Memória", "Guarda algo na memória compartilhada das IAs"),
)

_TONS = ("#2E2D2A", "#45443F", "#5E5C56", "#7A7871", "#97948C", "#B5B2AA", "#D2CFC8", "#EDEBE6")


def _publicar_conversa(role: str, text: str) -> None:
    """v1.7.0: a esfera mostra a pergunta (balão) e guarda a conversa (detalhes)."""
    texto = str(text or "").strip()
    if not texto or texto.startswith(("✔", "✖")):
        return
    if role == "user":
        texto = re.sub(r"^jarvis[\s,.:!?-]*", "", texto, flags=re.IGNORECASE).strip()
        if texto:
            esfera_bus.publicar("pergunta", texto=texto[:300])
    else:
        esfera_bus.publicar("resposta", texto=texto[:1200])


_ACTIVITY_STYLE = {
    "ok": ("✓", OK_COLOR),
    "erro": ("✗", BAD_COLOR),
    "bloqueado": ("⛔", BAD_COLOR),
    "confirmar": ("❓", WARN_COLOR),
    "trabalhando": ("🏢", theme.ACCENT_CYAN),
    "executando": ("⏳", theme.ACCENT_CYAN),
    "cancelado": ("✖", DIM_TEXT),
}


_ICONE = re.compile("^[\\s\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u2190-\u21FF\u25A0-\u25FF\u2300-\u23FF]+")


def _sem_icone(texto: str) -> str:
    """Status sem emoji na frente e sem 'barra dupla' (identidade sóbria v1.6.0)."""
    return _ICONE.sub("", str(texto or "")).replace(" // ", " · ").strip()


class JarvisWindow:
    """Central de comando: voz, chat, serviços e ações do agente no PC."""

    def __init__(
        self,
        root: tk.Tk,
        on_start: Callable[[], None],
        on_voice_change: Callable[[str], None] | None = None,
        on_device_selected: Callable[[int, str], None] | None = None,
        mic_devices: list | None = None,
        selected_mic_index: int | None = None,
        mic_sensitivity: float = 3.0,
        on_sensitivity_change: Callable[[float], None] | None = None,
        on_patience_change: Callable[[float], None] | None = None,
        on_language_change: Callable[[str], None] | None = None,
        on_text_command: Callable[[str], None] | None = None,
        on_interrupt: Callable[[], None] | None = None,
        on_settings_click: Callable[[], None] | None = None,
        on_test_microphone: Callable[[], object] | None = None,
        on_detect_microphone: Callable[[], None] | None = None,
        on_copy_diagnostic: Callable[[], object] | None = None,
        on_open_logs: Callable[[], None] | None = None,
        actions: dict[str, Callable[[], None]] | None = None,
        on_confirm: Callable[[bool], None] | None = None,
        on_service_click: Callable[[str], None] | None = None,
    ) -> None:
        self._root, self._on_start = root, on_start
        self._on_voice_change, self._on_device_selected = on_voice_change, on_device_selected
        self._on_sensitivity_change, self._on_patience_change = on_sensitivity_change, on_patience_change
        self._on_language_change, self._on_text_command, self._on_interrupt = on_language_change, on_text_command, on_interrupt
        self._on_settings_click, self._on_test_microphone = on_settings_click, on_test_microphone
        self._on_confirm, self._on_service_click = on_confirm, on_service_click
        self._speaking, self._theme_mode = threading.Event(), "dark"
        self._is_active, self._angle_y, self._pulse_val = False, 0.0, 0.0
        self._actions = dict(actions or {})
        self._service_widgets: dict[str, tuple[tk.Label, tk.Label]] = {}
        self._history: list[str] = []
        self._history_pos = 0

        root.title(theme.WINDOW_TITLE)
        try:
            from pathlib import Path as _Path

            icon = _Path(__file__).resolve().parents[2] / "assets" / "jarvis.ico"
            if icon.exists():
                root.iconbitmap(default=str(icon))
        except Exception:
            pass  # sem ícone, a janela abre igual
        root.resizable(True, True)
        root.configure(bg=theme.BG_COLOR)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = min(theme.WINDOW_WIDTH, sw - 40), min(theme.WINDOW_HEIGHT, sh - 80)
        root.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 2 - 20)}")
        root.minsize(940, 620)
        root.lift()
        root.attributes("-topmost", True)
        root.after(1500, lambda: root.attributes("-topmost", False))

        self._top_bar = HudTopBar(root, root=root, bg=theme.BG_COLOR, fg=theme.FG_COLOR, on_vpn_toggle=self._toggle_vpn, on_account_click=self._open_account, on_theme_toggle=self._toggle_theme, on_settings_click=on_settings_click)
        self._top_bar.pack(fill="x", padx=theme.SPACE_LG, pady=(theme.SPACE_XS, theme.SPACE_XS))

        self._state_line = tk.Label(
            root, text="Iniciando...", bg=theme.CARD_BG, fg=theme.ALERT_GREEN,
            font=theme.FONT_SMALL_BOLD, anchor="w", padx=10, pady=3,
            highlightbackground=theme.ACCENT_CYAN, highlightthickness=1,
        )
        self._state_line.pack(fill="x", padx=theme.SPACE_LG, pady=(0, theme.SPACE_XS))

        self._status_bar = tk.Label(root, text=theme.INITIAL_TEXT, bg=theme.CARD_BG, fg=theme.FG_COLOR, highlightbackground=BORDER, highlightthickness=1, font=theme.FONT_MONO_STATUS, anchor="w", padx=10, pady=3)
        self._status_bar.pack(side="bottom", pady=(2, theme.SPACE_XS), fill="x", padx=theme.SPACE_LG)

        body = tk.Frame(root, bg=theme.BG_COLOR)
        body.pack(fill="both", expand=True, padx=theme.SPACE_SM)
        left = self._build_scroll_column(body)
        right = tk.Frame(body, bg=theme.BG_COLOR)
        right.pack(side="left", fill="both", expand=True, padx=(6, 4))

        # ---- coluna esquerda: presença, voz, microfone, serviços ----------
        self._wake_led = WakeIndicator(left, root)
        self._canvas = tk.Canvas(left, width=theme.CANVAS_SIZE, height=theme.CANVAS_SIZE, bg=theme.BG_COLOR, highlightthickness=0, cursor="hand2")
        self._canvas.pack(pady=1)
        self._canvas.bind("<Button-1>", lambda _: self._handle_start())

        vf = tk.Frame(left, bg=theme.BG_COLOR)
        vf.pack(pady=(0, 4))
        self._btn_male = tk.Button(vf, text="Voz masculina", bg=theme.ACTIVE_BTN_BG, fg=theme.FG_COLOR, font=("Segoe UI", 8, "bold"), bd=0, padx=10, pady=3, cursor="hand2", command=lambda: self._select_voice("male"))
        self._btn_male.pack(side="left", padx=4)
        self._btn_female = tk.Button(vf, text="Voz feminina", bg=theme.INACTIVE_BTN_BG, fg=theme.MUTED_COLOR, font=("Segoe UI", 8, "bold"), bd=0, padx=10, pady=3, cursor="hand2", command=lambda: self._select_voice("female"))
        self._btn_female.pack(side="left", padx=4)

        self._meter = StarkMicControlPanel(
            left, root=root, on_device_selected=on_device_selected,
            on_sensitivity_change=on_sensitivity_change, on_patience_change=on_patience_change,
            on_language_change=on_language_change, on_test_microphone=on_test_microphone,
            on_detect_microphone=on_detect_microphone, on_copy_diagnostic=on_copy_diagnostic,
            on_open_logs=on_open_logs,
            devices=mic_devices, selected_device_index=selected_mic_index,
            sensitivity=mic_sensitivity,
        )
        self._build_services_panel(left)

        # ---- coluna direita: ações, confirmação, conversa, atividade ------
        self._build_quick_actions(right)
        self._build_confirm_bar(right)
        self._build_chat_panel(right)
        self._build_activity_panel(right)

        self._render_frame()
        self._animate()
        root.after(600, self._handle_start)

    # ================================================================ layout
    def _build_scroll_column(self, parent: tk.Misc) -> tk.Frame:
        """Coluna esquerda com rolagem (o painel de áudio é alto)."""
        holder = tk.Frame(parent, bg=theme.BG_COLOR, width=LEFT_WIDTH)
        holder.pack(side="left", fill="y")
        holder.pack_propagate(False)
        canvas = tk.Canvas(holder, bg=theme.BG_COLOR, highlightthickness=0, width=LEFT_WIDTH - 14)
        bar = tk.Scrollbar(holder, orient="vertical", command=canvas.yview, width=10)
        inner = tk.Frame(canvas, bg=theme.BG_COLOR)
        window_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window_id, width=e.width))
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")

        def _wheel(event: tk.Event) -> None:
            canvas.yview_scroll(int(-event.delta / 120), "units")

        holder.bind("<Enter>", lambda _e: canvas.bind_all("<MouseWheel>", _wheel))
        holder.bind("<Leave>", lambda _e: canvas.unbind_all("<MouseWheel>"))
        return inner

    def _card(self, parent: tk.Misc, title: str, *, color: str | None = None) -> tk.Frame:
        card = tk.Frame(parent, bg=PANEL_BG, highlightbackground=BORDER, highlightthickness=1, padx=8, pady=6)
        tk.Label(card, text=title, bg=PANEL_BG, fg=color or theme.ACCENT_COLOR, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 4))
        return card

    def _build_services_panel(self, parent: tk.Misc) -> None:
        card = self._card(parent, "Serviços do ambiente (clique para abrir)")
        card.pack(fill="x", padx=16, pady=(2, 8))
        grid = tk.Frame(card, bg=PANEL_BG)
        grid.pack(fill="x")
        for col in range(3):
            grid.grid_columnconfigure(col, weight=1, uniform="svc")
        initial = (
            ("gemini", "Gemini"), ("claude", "Claude Code"), ("pixel", "Escritório"),
            ("n8n", "n8n"), ("hub", "Hub local"), ("ollama", "Ollama"),
            ("docker", "Docker"), ("github", "GitHub"), ("supabase", "Supabase"),
        )
        for i, (key, label) in enumerate(initial):
            cell = tk.Frame(grid, bg=PANEL_BG, cursor="hand2", padx=2, pady=2)
            cell.grid(row=i // 3, column=i % 3, sticky="we")
            name = tk.Label(cell, text=f"● {label}", bg=PANEL_BG, fg=UNKNOWN_COLOR, font=("Segoe UI", 9, "bold"), anchor="w", cursor="hand2")
            name.pack(anchor="w")
            detail = tk.Label(cell, text="verificando...", bg=PANEL_BG, fg=DIM_TEXT, font=("Segoe UI", 7), anchor="w", cursor="hand2")
            detail.pack(anchor="w")
            for widget in (cell, name, detail):
                widget.bind("<Button-1>", lambda _e, k=key: self._service_clicked(k))
            self._service_widgets[key] = (name, detail)

    def _build_quick_actions(self, parent: tk.Misc) -> None:
        if not self._actions:
            return
        card = tk.Frame(parent, bg=theme.BG_COLOR)
        card.pack(fill="x", pady=(0, 6))
        for col in range(4):
            card.grid_columnconfigure(col, weight=1, uniform="act")
        shown = [a for a in QUICK_ACTIONS if a[0] in self._actions]
        for i, (key, label, tip) in enumerate(shown):
            btn = tk.Button(
                card, text=label, bg="#20201E", fg=theme.FG_COLOR, activebackground="#2D2C29",
                activeforeground="#Ffffff", font=("Segoe UI", 9, "bold"), bd=0, pady=7, cursor="hand2",
                command=self._actions[key],
            )
            btn.grid(row=i // 4, column=i % 4, sticky="we", padx=3, pady=3)
            btn.bind("<Enter>", lambda _e, b=btn, t=tip: (b.config(bg="#2D2C29"), self._status_bar.config(text=t)))
            btn.bind("<Leave>", lambda _e, b=btn: b.config(bg="#20201E"))

    def _build_confirm_bar(self, parent: tk.Misc) -> None:
        self._confirm_bar = tk.Frame(parent, bg="#2E2616", highlightbackground=WARN_COLOR, highlightthickness=2, padx=10, pady=8)
        self._confirm_text = tk.Label(self._confirm_bar, text="", bg="#2E2616", fg="#F2DDB0", font=("Segoe UI", 10, "bold"), wraplength=560, justify="left", anchor="w")
        self._confirm_text.pack(side="left", fill="x", expand=True)
        tk.Button(self._confirm_bar, text="Cancelar", bg="#301D1B", fg="#F0B8B2", font=("Segoe UI", 9, "bold"), bd=0, padx=12, pady=5, cursor="hand2",
                  command=lambda: self._confirm(False)).pack(side="right", padx=(6, 0))
        tk.Button(self._confirm_bar, text="Confirmar", bg="#1D2B24", fg="#8FD1AF", font=("Segoe UI", 9, "bold"), bd=0, padx=12, pady=5, cursor="hand2",
                  command=lambda: self._confirm(True)).pack(side="right")
        self._chat_anchor = tk.Frame(parent, bg=theme.BG_COLOR, height=0)
        self._chat_anchor.pack(fill="x")

    def _build_chat_panel(self, parent: tk.Misc) -> None:
        cb = self._card(parent, "Conversa ao vivo · você & Jarvis")
        cb.pack(fill="both", expand=True)
        lf = tk.Frame(cb, bg=CHAT_BG)
        lf.pack(fill="both", expand=True)
        sb = tk.Scrollbar(lf, width=10)
        sb.pack(side="right", fill="y")
        self._chat_log = tk.Text(lf, height=10, bg=CHAT_BG, fg="#EDEBE6", font=("Segoe UI", 10), wrap="word", state="disabled", bd=0, padx=10, pady=8, spacing1=2, spacing3=4, yscrollcommand=sb.set)
        self._chat_log.pack(side="left", fill="both", expand=True)
        sb.config(command=self._chat_log.yview)
        for tag, col, f in [
            ("time", "#6B6760", ("Segoe UI", 8)),
            ("user_lbl", theme.ALERT_GREEN, ("Segoe UI", 9, "bold")),
            ("user_txt", "#DCEFE4", ("Segoe UI", 10)),
            ("jarvis_lbl", theme.FG_COLOR, ("Segoe UI", 9, "bold")),
            ("jarvis_txt", "#EDEBE6", ("Segoe UI", 10)),
            ("heard", "#9A968E", ("Segoe UI", 8)),
        ]:
            self._chat_log.tag_config(tag, foreground=col, font=f)
        self._chat_log.tag_config("jarvis_txt", lmargin1=14, lmargin2=14)
        self._chat_log.tag_config("user_txt", lmargin1=14, lmargin2=14)

        row = tk.Frame(cb, bg=PANEL_BG)
        row.pack(fill="x", pady=(6, 0))
        self._chat_entry = tk.Entry(row, bg="#1A1A18", fg="#EDEBE6", insertbackground=theme.FG_COLOR, font=("Segoe UI", 11), bd=0, highlightthickness=1, highlightbackground=BORDER, highlightcolor=theme.ACCENT_CYAN)
        self._chat_entry.pack(side="left", fill="x", expand=True, padx=(0, 6), ipady=5)
        self._chat_entry.bind("<Return>", lambda _: self._submit_text())
        self._chat_entry.bind("<Up>", lambda _: self._history_move(-1))
        self._chat_entry.bind("<Down>", lambda _: self._history_move(1))
        self._placeholder = "Pergunte ou peça qualquer coisa...  (↑ repete o último pedido)"
        self._set_placeholder()
        self._chat_entry.bind("<FocusIn>", lambda _: self._clear_placeholder())
        self._chat_entry.bind("<FocusOut>", lambda _: self._set_placeholder())
        tk.Button(row, text="Enviar", bg=theme.ACTIVE_BTN_BG, fg="#Ffffff", font=("Segoe UI", 9, "bold"), bd=0, padx=12, cursor="hand2", command=self._submit_text).pack(side="left", padx=(0, 6), fill="y")
        tk.Button(row, text="Parar", bg="#301D1B", fg="#F0B8B2", font=("Segoe UI", 9, "bold"), bd=0, padx=10, cursor="hand2", command=self._handle_stop).pack(side="right", fill="y")

    def _build_activity_panel(self, parent: tk.Misc) -> None:
        card = self._card(parent, "Atividade do agente · ações no PC e no escritório", color=theme.ACCENT_CYAN)
        card.pack(fill="x", pady=(6, 0))
        self._activity = tk.Text(card, height=5, bg=CHAT_BG, fg="#D2CFC8", font=("Segoe UI", 9), wrap="word", state="disabled", bd=0, padx=8, pady=4)
        self._activity.pack(fill="x")
        for kind, (_icon, color) in _ACTIVITY_STYLE.items():
            self._activity.tag_config(kind, foreground=color)
        self._activity.tag_config("time", foreground="#6B6760")
        self._append_activity_now("ok", "Pronto. Peça por voz ou digite; ações perigosas sempre pedem confirmação.")

    # ============================================================ interações
    def _set_placeholder(self) -> None:
        if not self._chat_entry.get():
            self._chat_entry.insert(0, self._placeholder)
            self._chat_entry.config(fg=DIM_TEXT)

    def _clear_placeholder(self) -> None:
        if self._chat_entry.get() == self._placeholder:
            self._chat_entry.delete(0, "end")
            self._chat_entry.config(fg="#EDEBE6")

    def _history_move(self, step: int) -> None:
        if not self._history:
            return
        self._history_pos = max(0, min(len(self._history), self._history_pos + step))
        self._chat_entry.delete(0, "end")
        if self._history_pos < len(self._history):
            self._chat_entry.insert(0, self._history[self._history_pos])

    def _service_clicked(self, key: str) -> None:
        if self._on_service_click:
            self._on_service_click(key)

    def _confirm(self, approved: bool) -> None:
        if self._on_confirm:
            self._on_confirm(approved)
        else:
            self.hide_confirmation()

    def _toggle_vpn(self) -> None:
        from jarvis.services.proton_vpn import ProtonVPNManager
        vpn = ProtonVPNManager()
        if vpn.is_installed():
            vpn.launch_client()
            self.show_status("Proton VPN · conexão iniciada")
        else:
            self.show_status("Proton VPN · não localizado")

    def _open_account(self) -> None:
        from jarvis.ui.account_dialog import AccountSettingsDialog
        AccountSettingsDialog(self._root, current_name="Ken", current_title="Senhor", on_save=lambda n, t: self.show_status(f"CONTA ATUALIZADA: {n} ({t})"))

    def _toggle_theme(self) -> None:
        self._theme_mode = "light" if self._theme_mode == "dark" else "dark"
        pal = theme.get_theme_palette(self._theme_mode)
        self._root.configure(bg=pal["bg"])
        self._top_bar.set_palette(pal["bg"], pal["fg"])
        self._canvas.configure(bg=pal["bg"])
        self.show_status(f"Tema: {self._theme_mode}")

    def _handle_stop(self) -> None:
        if self._on_interrupt:
            self._on_interrupt()
        if self._on_text_command:
            self._on_text_command("jarvis pare")

    def _submit_text(self) -> None:
        txt = self._chat_entry.get().strip()
        if txt and txt != self._placeholder:
            self._chat_entry.delete(0, "end")
            self._history.append(txt)
            self._history = self._history[-50:]
            self._history_pos = len(self._history)
            if self._on_text_command:
                self._on_text_command(txt)

    # ============================================== API usada pelo app/agente
    def set_services(self, states: list) -> None:
        """Atualiza as bolinhas de serviço (chamar na thread da tela)."""
        for state in states:
            widgets = self._service_widgets.get(getattr(state, "key", ""))
            if not widgets:
                continue
            name, detail = widgets
            color = OK_COLOR if state.ok else (BAD_COLOR if state.ok is False else UNKNOWN_COLOR)
            name.config(text=f"● {state.label}", fg=color)
            detail.config(text=str(state.detail)[:30])

    def add_activity(self, kind: str, text: str) -> None:
        self._root.after(0, lambda: self._append_activity_now(kind, text))

    def _append_activity_now(self, kind: str, text: str) -> None:
        icon, _color = _ACTIVITY_STYLE.get(kind, ("•", DIM_TEXT))
        self._activity.config(state="normal")
        self._activity.insert("end", f"{datetime.now().strftime('%H:%M:%S')} ", "time")
        self._activity.insert("end", f"{icon} {text}\n", kind if kind in _ACTIVITY_STYLE else "")
        lines = int(self._activity.index("end-1c").split(".")[0])
        if lines > 200:
            self._activity.delete("1.0", f"{lines - 200}.0")
        self._activity.see("end")
        self._activity.config(state="disabled")

    def show_confirmation(self, prompt: str) -> None:
        self._confirm_text.config(text=f"❓ {prompt}\n(diga \"sim\" ou \"não\", ou use os botões)")
        if not self._confirm_bar.winfo_ismapped():
            self._confirm_bar.pack(fill="x", pady=(0, 6), before=self._chat_anchor)
        self._root.bell()

    def hide_confirmation(self) -> None:
        if self._confirm_bar.winfo_ismapped():
            self._confirm_bar.pack_forget()

    def show_heard(self, line: str) -> None:
        """Mostra TODA transcrição que chega (``Ouvi: "..." (wake: sim/não)``)."""
        def _ins() -> None:
            self._chat_log.config(state="normal")
            self._chat_log.insert("end", f"{datetime.now().strftime('%H:%M:%S')}  ", "time")
            self._chat_log.insert("end", f"🎧 {line}\n", "heard")
            self._chat_log.see("end")
            self._chat_log.config(state="disabled")
        self._root.after(0, _ins)

    def append_chat(self, role: str, text: str) -> None:
        _publicar_conversa(role, text)
        def _ins() -> None:
            self._chat_log.config(state="normal")
            self._chat_log.insert("end", f"{datetime.now().strftime('%H:%M:%S')}  ", "time")
            if role == "user":
                self._chat_log.insert("end", "Você\n", "user_lbl")
                self._chat_log.insert("end", f"{text}\n", "user_txt")
            else:
                self._chat_log.insert("end", "Jarvis\n", "jarvis_lbl")
                self._chat_log.insert("end", f"{text}\n\n", "jarvis_txt")
            self._chat_log.see("end")
            self._chat_log.config(state="disabled")
        self._root.after(0, _ins)

    def _select_voice(self, profile: str) -> None:
        is_m = profile == "male"
        self._btn_male.config(bg=theme.ACTIVE_BTN_BG if is_m else theme.INACTIVE_BTN_BG, fg=theme.FG_COLOR if is_m else theme.MUTED_COLOR)
        self._btn_female.config(bg=theme.INACTIVE_BTN_BG if is_m else theme.ACTIVE_BTN_BG, fg=theme.MUTED_COLOR if is_m else theme.FG_COLOR)
        if self._on_voice_change:
            self._on_voice_change(profile)

    def _render_frame(self) -> None:
        """v1.7.0: a mesma esfera de partículas da tela nova, em miniatura: respira e pulsa quando fala."""
        c, cx, cy = self._canvas, theme.CANVAS_SIZE // 2, theme.CANVAS_SIZE // 2
        speaking = self._speaking.is_set()
        if not getattr(self, "_pontos", None):
            c.delete("all")
            n, ouro = 240, math.pi * (3 - math.sqrt(5))
            self._pontos = []
            for i in range(n):
                y = 1 - 2 * ((i + 0.5) / n)
                r = math.sqrt(1 - y * y)
                a = i * ouro
                self._pontos.append((math.cos(a) * r, y, math.sin(a) * r, c.create_rectangle(0, 0, 0, 0, width=0)))
        onda = math.sin(self._pulse_val)
        raio = 68 * (1 + (0.07 + 0.05 * onda if speaking else 0.012 * onda))
        rot = math.radians(self._angle_y)
        cos_y, sin_y, cos_x, sin_x = math.cos(rot), math.sin(rot), math.cos(0.38), math.sin(0.38)
        for x, y, z, item in self._pontos:
            amp = 1 + (0.06 * math.sin(self._pulse_val * 1.7 + y * 3) if speaking else 0.0)
            x1 = (x * cos_y - z * sin_y) * amp
            z1 = (x * sin_y + z * cos_y) * amp
            y2 = y * amp * cos_x - z1 * sin_x
            z2 = y * amp * sin_x + z1 * cos_x
            prof = (z2 + 1) / 2
            px, py, t = cx + x1 * raio, cy + y2 * raio, 1.0 + prof * 1.4
            c.coords(item, px, py, px + t, py + t)
            c.itemconfig(item, fill=_TONS[min(len(_TONS) - 1, int(prof * len(_TONS)))])

    def _animate(self) -> None:
        if self._is_active:
            self._angle_y = (self._angle_y + (4.0 if self._speaking.is_set() else 1.8)) % 360
            self._pulse_val += 0.22 if self._speaking.is_set() else 0.08
            self._render_frame()
        self._root.after(theme.ANIMATION_INTERVAL_MS, self._animate)

    def _handle_start(self) -> None:
        if not self._is_active:
            self._is_active = True
            self._status_bar.config(text="Sistema ativo · escutando...")
            self._on_start()

    def update_mic_level(self, level: float, rms: int = 0, noise: int = 0, threshold: int = 18, is_voice: bool = False) -> None:
        self._meter.update_level(level, rms=rms, noise=noise, threshold=threshold, is_voice=is_voice)
        esfera_bus.publicar("nivel", nivel=round(float(level) * (1.0 if is_voice else 0.35), 3))

    def show_mic_health(self, state: str, message: str) -> None:
        self._meter.set_mic_health(state, message)

    def set_mic_device(self, name: str, index: int | None = None, detail: str = "") -> None:
        self._meter.set_active_device(name, index, detail)

    def set_mic_devices(self, devices: list, selected_index: int | None = None) -> None:
        self._root.after(0, lambda: self._meter.set_devices(devices, selected_index))

    def set_info_line(self, text: str) -> None:
        self._root.after(0, lambda: self._top_bar.set_info(text))

    def set_state_line(self, text: str) -> None:
        """Chamado na thread da tela (via after do app)."""
        if self._state_line.cget("text") != text:
            color = theme.ERROR_COLOR if ("⛔" in text or "⚠" in text) else theme.ALERT_GREEN
            self._state_line.config(text=text, fg=color)

    def show_status(self, text: str) -> None:
        self._root.after(0, lambda: self._status_bar.config(text=_sem_icone(text)[:220]))

    def set_wake_state(self, state: str, heard: str = "") -> None:
        self._wake_led.set_state(state, heard)

    def set_speaking(self, speaking: bool) -> None:
        self._speaking.set() if speaking else self._speaking.clear()

    @property
    def is_speaking(self) -> bool:
        return self._speaking.is_set()

    def mark_stopped(self, error_message: str | None = None) -> None:
        self._is_active = False
        self._root.after(0, lambda: self._status_bar.config(text=_sem_icone(error_message or "Em espera")))
