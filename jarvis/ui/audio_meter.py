"""Painel HUD Mark VII: Seletor de Microfone, Medidor dB/RMS, Sensibilidade, Paciência e Poliglota."""

from __future__ import annotations

import logging
import math
import tkinter as tk
from tkinter import ttk
from typing import Callable

from jarvis.speech.audio_stream import AudioDeviceInfo, list_input_devices
from jarvis.ui import theme

logger = logging.getLogger(__name__)


class StarkMicControlPanel(tk.Frame):
    """Painel HUD acoplável: seletor de microfone, medidor dB/RMS ao vivo, ganho, paciência e idioma."""

    def __init__(
        self,
        parent: tk.Widget,
        root: tk.Tk | None = None,
        on_device_selected: Callable[[int, str], None] | None = None,
        devices: list[AudioDeviceInfo] | None = None,
        selected_device_index: int | None = None,
        sensitivity: float = 3.0,
        on_sensitivity_change: Callable[[float], None] | None = None,
        on_patience_change: Callable[[float], None] | None = None,
        on_language_change: Callable[[str], None] | None = None,
        on_test_microphone: Callable[[], object] | None = None,
        on_refresh_devices: Callable[[list], None] | None = None,
        on_detect_microphone: Callable[[], None] | None = None,
        on_copy_diagnostic: Callable[[], object] | None = None,
        on_open_logs: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(
            parent, bg=theme.CARD_BG, highlightbackground=theme.ACCENT_CYAN,
            highlightthickness=1, padx=12, pady=6,
        )
        self._root = root or parent.winfo_toplevel()
        self._on_device_selected = on_device_selected
        self._on_sensitivity_change = on_sensitivity_change
        self._on_patience_change = on_patience_change
        self.on_language_change = on_language_change
        self._on_test_microphone = on_test_microphone
        self._on_refresh_devices = on_refresh_devices
        self._on_detect_microphone = on_detect_microphone
        self._on_copy_diagnostic = on_copy_diagnostic
        self._on_open_logs = on_open_logs
        self._active_device_label = "Microfone Padrão"
        self._sensitivity = max(1.0, min(6.0, float(sensitivity)))
        self._thresh_pct = max(5, min(95, int(round((self._sensitivity - 1.0) / 4.5 * 100))))
        self.pack(fill="x", padx=16, pady=(2, 4))

        style = ttk.Style()
        try:
            style.theme_use("clam")
            style.configure("Stark.TCombobox", fieldbackground="#1A1A18", background=theme.ACCENT_CYAN, foreground=theme.ACCENT_CYAN)
        except Exception as exc:
            logger.debug("Tema 'clam' indisponível: %s", exc)

        tk.Label(self, text="Controle de áudio, paciência & poliglota", bg=theme.CARD_BG, fg=theme.ACCENT_CYAN, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 3))

        # 1. Seletor de Microfone
        dev_row = tk.Frame(self, bg=theme.CARD_BG)
        dev_row.pack(fill="x", pady=(0, 3))
        tk.Label(dev_row, text="Microfone:", bg=theme.CARD_BG, fg="#9A968E", font=("Segoe UI", 8)).pack(side="left")

        # Fonte única: quem resolve o microfone de abertura é o app
        # (salvo por nome -> padrão do Windows -> heurística) e ele passa a
        # lista + a seleção para cá. O painel NÃO escolhe sozinho — era
        # assim que a tela mostrava um microfone e o Jarvis ouvia outro.
        self._devices = list(devices) if devices is not None else list_input_devices()
        self._selected_index = selected_device_index
        self._dev_var = tk.StringVar()
        dev_names = self._device_labels()
        selected_label = self._label_for_index(selected_device_index)
        self._dev_var.set(selected_label or (dev_names[0] if dev_names else "Padrão do Windows"))
        if selected_label:
            dev = self.selected_device
            if dev is not None:
                self._active_device_label = dev.display_name

        self.mic_combo = ttk.Combobox(dev_row, textvariable=self._dev_var, values=dev_names, state="readonly", style="Stark.TCombobox", font=("Segoe UI", 8), width=32)
        self.mic_combo.pack(side="left", padx=(6, 0), fill="x", expand=True)
        self.mic_combo.bind("<<ComboboxSelected>>", self._handle_combo_change)

        refresh_btn = tk.Button(dev_row, text="🔄", bg="#20201E", fg=theme.ACCENT_CYAN, font=("Segoe UI", 8), relief="flat", cursor="hand2", command=self.refresh_device_list)
        refresh_btn.pack(side="left", padx=(4, 0))
        test_btn = tk.Button(dev_row, text="Testar", bg="#20201E", fg=theme.ACCENT_CYAN, font=("Segoe UI", 7, "bold"), relief="flat", cursor="hand2", command=self._handle_test_microphone)
        test_btn.pack(side="left", padx=(4, 0))

        # Linha de ações v1.3.0: detectar pelo sinal real + diagnóstico visível.
        act_row = tk.Frame(self, bg=theme.CARD_BG)
        act_row.pack(fill="x", pady=(0, 3))
        tk.Button(act_row, text="Detectar meu microfone", bg="#1D2B24", fg="#8FD1AF", font=("Segoe UI", 7, "bold"), relief="flat", cursor="hand2", command=self._handle_detect_microphone).pack(side="left", fill="x", expand=True)
        tk.Button(act_row, text="Copiar diagnóstico", bg="#20201E", fg=theme.ACCENT_CYAN, font=("Segoe UI", 7), relief="flat", cursor="hand2", command=self._handle_copy_diagnostic).pack(side="left", padx=(4, 0))
        tk.Button(act_row, text="Logs", bg="#20201E", fg=theme.ACCENT_CYAN, font=("Segoe UI", 7), relief="flat", cursor="hand2", command=self._handle_open_logs).pack(side="left", padx=(4, 0))

        # Linha de saúde do microfone: dispositivo ativo + estado do sinal.
        self._lbl_mic_status = tk.Label(
            self, text=f"🎙️ Ativo: {self._active_device_label} • medindo o nível ao vivo...",
            bg=theme.CARD_BG, fg="#9A968E", font=("Segoe UI", 7), wraplength=440,
            justify="left", anchor="w",
        )
        self._lbl_mic_status.pack(fill="x", pady=(0, 3))

        # 2. Medidor Visual de Voz em Tempo Real
        top_row = tk.Frame(self, bg=theme.CARD_BG)
        top_row.pack(fill="x")
        self._lbl_title = tk.Label(top_row, text="Captação ao vivo:", bg=theme.CARD_BG, fg=theme.ACCENT_CYAN, font=("Segoe UI", 8, "bold"))
        self._lbl_title.pack(side="left")
        self._lbl_val = tk.Label(top_row, text="0% | 0 RMS (-60 dB)", bg=theme.CARD_BG, fg=theme.FG_COLOR, font=("Segoe UI", 8, "bold"))
        self._lbl_val.pack(side="right")

        self.meter_canvas = tk.Canvas(self, height=14, bg="#1A1A18", highlightthickness=1, highlightbackground=theme.ACCENT_CYAN)
        self.meter_canvas.pack(fill="x", pady=(2, 4))

        # 3. Slider de Sensibilidade (Threshold)
        self.thresh_label = tk.Label(self, text=f"Sensibilidade / Ganho Acústico: {self._sensitivity:.1f}x (Alta Captação)", bg=theme.CARD_BG, fg="#EDEBE6", font=("Segoe UI", 8))
        self.thresh_label.pack(anchor="w")
        self.thresh_slider = tk.Scale(self, from_=5, to=95, orient="horizontal", bg=theme.CARD_BG, fg=theme.ACCENT_CYAN, troughcolor="#1A1A18", highlightthickness=0, showvalue=False, command=self._handle_thresh)
        self.thresh_slider.set(self._thresh_pct)
        self.thresh_slider.pack(fill="x", pady=(0, 3))

        # 4. Slider do Ciclo de Paciência (s)
        self.patience_label = tk.Label(self, text="Ciclo de Paciência (Escuta Contínua): 120s", bg=theme.CARD_BG, fg=theme.ALERT_GREEN, font=("Segoe UI", 8, "bold"))
        self.patience_label.pack(anchor="w")
        self.patience_slider = tk.Scale(self, from_=3, to=300, orient="horizontal", bg=theme.CARD_BG, fg=theme.ACCENT_CYAN, troughcolor="#1A1A18", highlightthickness=0, showvalue=False, command=self._handle_patience)
        self.patience_slider.set(120)
        self.patience_slider.pack(fill="x", pady=(0, 3))

        # 5. Seletor e Botão de Idioma (Modo Poliglota)
        tk.Label(self, text="Idioma de Reconhecimento & Resposta:", bg=theme.CARD_BG, fg="#9A968E", font=("Segoe UI", 8)).pack(anchor="w")
        self.lang_options = [
            ("auto", "🌐 Auto-Detectar (Poliglota)"),
            ("pt", "🇧🇷 Português (pt-BR)"),
            ("en", "🇺🇸 English (en-US)"),
            ("es", "🇪🇸 Español (es-ES)"),
            ("ja", "🇯🇵 日本語 (ja-JP)"),
            ("fr", "🇫🇷 Français (fr-FR)"),
            ("de", "🇩🇪 Deutsch (de-DE)"),
        ]
        self.lang_combo = ttk.Combobox(self, values=[label for _, label in self.lang_options], state="readonly", style="Stark.TCombobox", font=("Segoe UI", 8), width=36)
        self.lang_combo.current(1)
        self.lang_combo.pack(fill="x", pady=(2, 3))
        self.lang_combo.bind("<<ComboboxSelected>>", self._handle_language_select)

        self.polyglot_btn = tk.Button(
            self, text="Ativar escuta multi-idioma (auto)", bg="#20201E", fg=theme.ACCENT_CYAN,
            activebackground=theme.ACCENT_CYAN, activeforeground=theme.CARD_BG,
            font=("Segoe UI", 8, "bold"), relief="flat", cursor="hand2", command=self._toggle_polyglot_mode,
        )
        self.polyglot_btn.pack(fill="x")
        self._draw_meter(0.08, rms=0, noise=0, threshold=18, is_voice=False)

    # -- dispositivos -------------------------------------------------------
    def _device_labels(self) -> list[str]:
        labels: list[str] = []
        seen: dict[str, int] = {}
        for dev in self._devices:
            label = dev.display_name
            if label in seen:  # não deveria sobrar duplicado após a dedupe
                label = f"{label} ({dev.host_api or dev.index})"
            seen[label] = dev.index
            labels.append(label)
        return labels

    def _label_for_index(self, index: int | None) -> str | None:
        if index is None:
            return None
        for dev, label in zip(self._devices, self._device_labels()):
            if dev.index == index:
                return label
        return None

    @property
    def selected_device(self) -> AudioDeviceInfo | None:
        label = self._dev_var.get()
        for dev, dev_label in zip(self._devices, self._device_labels()):
            if dev_label == label:
                return dev
        return next((d for d in self._devices if d.index == self._selected_index), None)

    def set_devices(self, devices: list[AudioDeviceInfo], selected_index: int | None = None) -> None:
        """Atualiza a lista e a seleção (resolvidas pelo app, fonte única)."""
        self._devices = list(devices)
        if selected_index is not None:
            self._selected_index = selected_index
        labels = self._device_labels()
        self.mic_combo.config(values=labels)
        label = self._label_for_index(self._selected_index)
        if label:
            self._dev_var.set(label)
            dev = self.selected_device
            if dev is not None:
                self.set_active_device(dev.display_name, dev.index)
        elif labels:
            self._dev_var.set(labels[0])

    def _handle_combo_change(self, _event: object) -> None:
        dev = self.selected_device
        if dev is None:
            return
        self._selected_index = dev.index
        self.set_active_device(dev.display_name, dev.index)
        self.set_mic_health("info", f"medindo o nível de '{dev.display_name}' ao vivo — fale para testar.")
        if self._on_device_selected:
            self._on_device_selected(dev.index, dev.display_name)

    def refresh_device_list(self) -> None:
        """Relista os microfones (ex.: fone USB plugado depois da abertura)."""
        previous = self.selected_device
        try:
            devices = list_input_devices()
        except Exception as exc:
            logger.debug("Relistagem de microfones falhou: %s", exc)
            devices = []
        # Mantém a escolha atual pelo nome se ela continuar presente.
        selected = None
        if previous is not None:
            from jarvis.speech.audio_stream import find_device_by_name
            found = find_device_by_name(devices, previous.display_name)
            selected = found.index if found is not None else None
        self.set_devices(devices, selected)
        if self._on_refresh_devices:
            self._on_refresh_devices(list(self._devices))
        self.set_mic_health("info", f"Lista de microfones atualizada: {len(devices)} dispositivo(s) encontrado(s).")

    def _handle_test_microphone(self) -> None:
        if not self._on_test_microphone:
            self.set_mic_health("info", "Fale perto do microfone e observe o medidor ao vivo.")
            return
        try:
            result = self._on_test_microphone()
        except Exception as exc:
            logger.debug("Teste de microfone falhou: %s", exc)
            self.set_mic_health("teste_falhou", "O teste de microfone não pôde ser executado agora.")
            return
        if isinstance(result, tuple) and len(result) == 2:
            ok, message = bool(result[0]), str(result[1])
            self.set_mic_health("teste_ok" if ok else "teste_falhou", message)
        elif isinstance(result, str):
            self.set_mic_health("info", result)

    def _handle_detect_microphone(self) -> None:
        self.set_mic_health("info", "Detectando: fale alguma coisa agora, perto do seu microfone...")
        if self._on_detect_microphone:
            try:
                self._on_detect_microphone()
            except Exception as exc:
                logger.debug("Detecção de microfone falhou: %s", exc)
                self.set_mic_health("teste_falhou", "A detecção não pôde ser executada agora.")

    def _handle_copy_diagnostic(self) -> None:
        message = "Diagnóstico copiado! Cole aqui na conversa com o Dog para ele analisar."
        try:
            if self._on_copy_diagnostic:
                result = self._on_copy_diagnostic()
                if isinstance(result, str) and result:
                    message = result
        except Exception as exc:
            logger.debug("Cópia do diagnóstico falhou: %s", exc)
            message = "Não consegui copiar o diagnóstico. Use o botão Logs e abra diagnostico-jarvis.txt."
        self.set_mic_health("info", message)

    def _handle_open_logs(self) -> None:
        if self._on_open_logs:
            try:
                self._on_open_logs()
            except Exception as exc:
                logger.debug("Abertura dos logs falhou: %s", exc)

    def set_active_device(self, name: str, index: int | None = None, detail: str = "") -> None:
        """Atualiza o rótulo do dispositivo realmente ativo."""
        self._active_device_label = name

        def _apply() -> None:
            try:
                suffix = f" • {detail}" if detail else " • ouvindo..."
                self._lbl_mic_status.config(text=f"🎙️ Ativo: {self._active_device_label}{suffix}")
            except Exception as exc:
                logger.debug("Rótulo do microfone ativo não atualizado: %s", exc)

        self._root.after(0, _apply)

    def set_mic_health(self, state: str, message: str) -> None:
        """Mostra o estado de saúde do microfone em linguagem simples."""
        colors = {
            "sem_sinal": theme.ERROR_COLOR, "dispositivo_falhou": theme.ERROR_COLOR,
            "teste_falhou": theme.ERROR_COLOR, "fallback": theme.WARNING_COLOR,
            "captura_erro": theme.ERROR_COLOR,
            "sinal_ok": theme.ALERT_GREEN, "teste_ok": theme.ALERT_GREEN,
        }
        color = colors.get(state, "#9A968E")

        def _apply() -> None:
            try:
                self._lbl_mic_status.config(text=f"🎙️ Ativo: {self._active_device_label} • {message}", fg=color)
            except Exception as exc:
                logger.debug("Saúde do microfone não exibida: %s", exc)

        self._root.after(0, _apply)

    def _handle_thresh(self, val: str) -> None:
        v = int(float(val))
        self._thresh_pct, self._sensitivity = v, round(1.0 + (v / 100.0) * 4.5, 1)
        self.thresh_label.config(text=f"Sensibilidade / Ganho Acústico: {self._sensitivity:.1f}x (Limiar {v}%)")
        if self._on_sensitivity_change:
            self._on_sensitivity_change(self._sensitivity)

    def _handle_patience(self, val: str) -> None:
        v = int(float(val))
        self.patience_label.config(text=f"Ciclo de Paciência (Escuta Contínua): {v}s")
        if self._on_patience_change:
            self._on_patience_change(float(v))

    def _handle_language_select(self, _event: object) -> None:
        idx = self.lang_combo.current()
        if idx >= 0:
            code, _ = self.lang_options[idx]
            is_auto = code == "auto"
            self.polyglot_btn.config(
                text="Modo poliglota ativo (ouvindo todas as línguas)" if is_auto else "Ativar escuta multi-idioma (auto)",
                fg=theme.ALERT_GREEN if is_auto else theme.ACCENT_CYAN,
            )
            if self.on_language_change:
                self.on_language_change(code)

    def _toggle_polyglot_mode(self) -> None:
        self.lang_combo.current(0)
        self.polyglot_btn.config(text="Modo poliglota ativo (ouvindo todas as línguas)", fg=theme.ALERT_GREEN)
        if self.on_language_change:
            self.on_language_change("auto")

    def update_live_volume(self, level_0_to_100: float) -> None:
        self.update_level(level_0_to_100 / 100.0)

    def update_level(self, level: float, rms: int = 0, noise: int = 0, threshold: int = 18, is_voice: bool = False) -> None:
        self._root.after(0, lambda: self._draw_meter(level, rms, noise, threshold, is_voice))

    def _draw_meter(self, level: float, rms: int, noise: int, threshold: int, is_voice: bool) -> None:
        c = self.meter_canvas
        c.delete("all")
        w = c.winfo_width() if c.winfo_width() > 100 else 350
        pct = max(0.0, min(level, 1.0))
        pct_display = int(pct * 100)
        db_val = int(20 * math.log10(max(rms, 1) / 32768.0))
        active = is_voice or pct_display >= self._thresh_pct
        self._lbl_title.config(text="Captando voz humana:" if active else "Captação ao vivo:", fg=theme.ALERT_GREEN if active else theme.ACCENT_CYAN)
        self._lbl_val.config(text=f"{pct_display}% | {rms} RMS ({db_val} dB)", fg=theme.ALERT_GREEN if active else theme.FG_COLOR)
        c.create_rectangle(0, 0, max(4 if rms > 0 else 0, int(pct * w)), 14, fill=theme.ALERT_GREEN if active else theme.ACCENT_CYAN, width=0)
        line_x = int((self._thresh_pct / 100.0) * w)
        c.create_line(line_x, 0, line_x, 14, fill="#E58A82", width=2)


AudioMeterWidget = StarkMicControlPanel
