"""Tela de Configurações do Jarvis — estilo configurações de jogo/app.

Edita o ``configuracoes.json`` (ver jarvis/settings.py) em abas: Geral,
Áudio e Microfone, Voz, Inteligência Artificial, Atualizações, Interface,
Privacidade e Desenvolvedor. Inclui os botões "Testar microfone" e
"Atualizar agora".
"""

from __future__ import annotations

import logging
import tkinter as tk
from tkinter import ttk
from typing import Callable

from jarvis.settings import JarvisSettings
from jarvis.ui import theme

logger = logging.getLogger(__name__)

_BG = "#121211"
_FG = "#EDEBE6"
_FIELD_BG = "#1A1A18"


class JarvisSettingsDialog(tk.Toplevel):
    """Janela modal de configurações ligada ao JarvisSettings."""

    def __init__(
        self,
        parent: tk.Misc,
        settings: JarvisSettings,
        on_save: Callable[[JarvisSettings], None] | None = None,
        on_test_microphone: Callable[[], object] | None = None,
        on_update_now: Callable[[], str] | None = None,
        devices: list | None = None,
        detected_tier_text: str = "",
    ) -> None:
        super().__init__(parent)
        self.title("Jarvis · Configurações")
        self.geometry("560x620")
        self.resizable(False, False)
        self.configure(bg=_BG)
        self._settings = settings
        self._on_save = on_save
        self._on_test_microphone = on_test_microphone
        self._on_update_now = on_update_now
        self._fields: dict[str, tuple[tk.Variable, str]] = {}
        self._mic_labels: list[str] = []
        self._mic_values: list[int | None] = []
        self._mic_names: list[str] = []

        header = tk.Label(
            self, text="Configurações do sistema", font=("Segoe UI", 11, "bold"),
            fg=theme.ACCENT_CYAN, bg=_BG,
        )
        header.pack(pady=(12, 8))

        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True, padx=12)

        self._build_general(self._tab(notebook, "Geral"))
        self._build_audio(self._tab(notebook, "Áudio e Microfone"), devices or [])
        self._build_voice(self._tab(notebook, "Voz"))
        self._build_ai(self._tab(notebook, "Inteligência Artificial"), detected_tier_text)
        self._build_updates(self._tab(notebook, "Atualizações"))
        self._build_interface(self._tab(notebook, "Interface"))
        self._build_privacy(self._tab(notebook, "Privacidade"))
        self._build_developer(self._tab(notebook, "Desenvolvedor"))

        self._status = tk.Label(self, text="", font=("Segoe UI", 8), fg=theme.ALERT_GREEN, bg=_BG)
        self._status.pack(pady=(6, 0))

        btn_frame = tk.Frame(self, bg=_BG)
        btn_frame.pack(fill="x", padx=12, pady=10)
        tk.Button(
            btn_frame, text="Salvar", font=("Segoe UI", 9, "bold"), bg="#24513F", fg="#Ffffff",
            activebackground=theme.ACCENT_CYAN, activeforeground="#121211", relief="flat",
            cursor="hand2", command=self._handle_save,
        ).pack(side="right", padx=4)
        tk.Button(
            btn_frame, text="Fechar", font=("Segoe UI", 9), bg="#262624", fg="#D2CFC8",
            relief="flat", cursor="hand2", command=self.destroy,
        ).pack(side="right", padx=4)

    # -- construção ----------------------------------------------------------
    def _tab(self, notebook: ttk.Notebook, title: str) -> tk.Frame:
        frame = tk.Frame(notebook, bg=_BG)
        notebook.add(frame, text=title)
        return frame

    def _entry(self, parent: tk.Misc, label: str, dotted: str) -> None:
        tk.Label(parent, text=label, font=("Segoe UI", 9), fg=_FG, bg=_BG).pack(anchor="w", padx=16, pady=(8, 2))
        var = tk.StringVar(value=str(self._settings.get(dotted, "") or ""))
        tk.Entry(parent, textvariable=var, font=("Segoe UI", 10), bg=_FIELD_BG, fg="#Ffffff", insertbackground=theme.ACCENT_CYAN).pack(fill="x", padx=16)
        self._fields[dotted] = (var, "str")

    def _combo(self, parent: tk.Misc, label: str, dotted: str, values: list[str]) -> None:
        tk.Label(parent, text=label, font=("Segoe UI", 9), fg=_FG, bg=_BG).pack(anchor="w", padx=16, pady=(8, 2))
        var = tk.StringVar(value=str(self._settings.get(dotted, values[0] if values else "")))
        ttk.Combobox(parent, textvariable=var, values=values, state="readonly").pack(fill="x", padx=16)
        self._fields[dotted] = (var, "str")

    def _check(self, parent: tk.Misc, label: str, dotted: str) -> None:
        var = tk.BooleanVar(value=self._settings.get_bool(dotted, False))
        tk.Checkbutton(
            parent, text=label, variable=var, font=("Segoe UI", 9), fg=_FG, bg=_BG,
            activebackground=_BG, activeforeground=_FG, selectcolor=_FIELD_BG,
        ).pack(anchor="w", padx=16, pady=3)
        self._fields[dotted] = (var, "bool")

    def _scale(self, parent: tk.Misc, label: str, dotted: str, from_: float, to: float, kind: str = "float") -> None:
        tk.Label(parent, text=label, font=("Segoe UI", 9), fg=_FG, bg=_BG).pack(anchor="w", padx=16, pady=(8, 2))
        current = self._settings.get_float(dotted, float(from_))
        var = tk.DoubleVar(value=current)
        tk.Scale(
            parent, variable=var, from_=from_, to=to, orient="horizontal", resolution=0.1 if kind == "float" else 1,
            bg=_BG, fg=theme.ACCENT_CYAN, troughcolor=_FIELD_BG, highlightthickness=0, showvalue=True,
        ).pack(fill="x", padx=16)
        self._fields[dotted] = (var, kind)

    def _build_general(self, tab: tk.Frame) -> None:
        self._entry(tab, "Nome do usuário:", "geral.nome_do_usuario")
        self._combo(tab, "Idioma:", "geral.idioma", ["pt-BR", "en-US", "es-ES", "fr-FR", "de-DE", "ja-JP"])
        self._entry(tab, "Palavra de ativação:", "geral.palavra_de_ativacao")
        self._check(tab, "Iniciar com o Windows", "geral.iniciar_com_o_windows")
        self._check(tab, "Iniciar minimizado", "geral.iniciar_minimizado")
        self._check(tab, "Pedir confirmação antes de ações destrutivas", "geral.pedir_confirmacao_antes_de_acoes_destrutivas")

    def _build_audio(self, tab: tk.Frame, devices: list) -> None:
        tk.Label(tab, text="Microfone:", font=("Segoe UI", 9), fg=_FG, bg=_BG).pack(anchor="w", padx=16, pady=(8, 2))
        self._mic_labels = ["Padrão do Windows"]
        self._mic_values = [None]
        self._mic_names: list[str] = [""]
        for dev in devices:
            idx = getattr(dev, "index", None)
            name = getattr(dev, "display_name", None) or getattr(dev, "name", str(dev))
            self._mic_labels.append(str(name))
            self._mic_values.append(idx)
            self._mic_names.append(str(name))
        saved_name = str(self._settings.get("audio_e_microfone.microfone_nome", "") or "")
        current = self._settings.get("audio_e_microfone.microfone_indice")
        if saved_name in self._mic_names:
            initial = self._mic_labels[self._mic_names.index(saved_name)]
        elif current in self._mic_values:
            initial = self._mic_labels[self._mic_values.index(current)]
        else:
            initial = self._mic_labels[0]
        mic_var = tk.StringVar(value=initial)
        ttk.Combobox(tab, textvariable=mic_var, values=self._mic_labels, state="readonly").pack(fill="x", padx=16)
        self._fields["audio_e_microfone.microfone_indice"] = (mic_var, "mic")
        self._scale(tab, "Sensibilidade do microfone (1.0 a 6.0):", "audio_e_microfone.sensibilidade", 1.0, 6.0)
        self._scale(tab, "Pausa para fechar a frase (segundos):", "audio_e_microfone.tolerancia_silencio_segundos", 0.5, 2.5)
        self._scale(tab, "Ciclo de paciência (segundos):", "audio_e_microfone.ciclo_de_paciencia_segundos", 3, 300, kind="int")
        self._check(tab, "Ganho automático para microfone baixo (AGC)", "audio_e_microfone.ganho_automatico_microfone_baixo")
        self._check(tab, "Testar o microfone ao abrir", "audio_e_microfone.testar_microfone_ao_abrir")
        self._check(tab, "Avisar se o microfone ficar sem sinal", "audio_e_microfone.avisar_se_microfone_sem_sinal")
        self._check(tab, "Mostrar o medidor de voz", "audio_e_microfone.mostrar_medidor_de_voz")
        self._mic_result = tk.Label(tab, text="", font=("Segoe UI", 8), fg=theme.ALERT_GREEN, bg=_BG, wraplength=500, justify="left")
        self._mic_result.pack(anchor="w", padx=16, pady=(8, 2))
        tk.Button(
            tab, text="Testar microfone", font=("Segoe UI", 9, "bold"), bg="#20201E",
            fg=theme.ACCENT_CYAN, relief="flat", cursor="hand2", command=self._handle_test_mic,
        ).pack(anchor="w", padx=16, pady=4)

    def _build_voice(self, tab: tk.Frame) -> None:
        self._combo(tab, "Perfil de voz:", "voz_do_jarvis.perfil", ["masculina", "feminina"])
        self._scale(tab, "Velocidade da fala (120 a 240):", "voz_do_jarvis.velocidade", 120, 240, kind="int")
        self._scale(tab, "Volume (0.0 a 1.0):", "voz_do_jarvis.volume", 0.0, 1.0)
        self._check(tab, "Responder em voz alta", "voz_do_jarvis.responder_em_voz_alta")

    def _build_ai(self, tab: tk.Frame, detected_tier_text: str) -> None:
        if detected_tier_text:
            tk.Label(tab, text=detected_tier_text, font=("Segoe UI", 9, "bold"), fg=theme.ALERT_GREEN, bg=_BG, wraplength=500, justify="left").pack(anchor="w", padx=16, pady=(8, 2))
        self._combo(tab, "Plano do Gemini:", "inteligencia_artificial.gemini.plano", ["auto", "gratuito", "pro"])
        self._entry(tab, "Modelo no plano gratuito:", "inteligencia_artificial.gemini.modelo_plano_gratuito")
        self._entry(tab, "Modelo no plano Pro:", "inteligencia_artificial.gemini.modelo_plano_pro")
        self._check(tab, "Liberar os recursos do Pro automaticamente ao detectar", "inteligencia_artificial.gemini.liberar_recursos_pro_automaticamente")
        self._check(tab, "Usar as IAs gratuitas como reserva (com chave no .env)", "inteligencia_artificial.outras_ias_gratuitas.usar_como_reserva")
        self._check(tab, "Mente coletiva ativa no plano gratuito", "inteligencia_artificial.outras_ias_gratuitas.mente_coletiva.ativa_no_plano_gratuito")
        self._check(tab, "Mente coletiva ativa no plano Pro", "inteligencia_artificial.outras_ias_gratuitas.mente_coletiva.ativa_no_plano_pro")
        tk.Label(tab, text="Ordem de reserva (separada por vírgulas):", font=("Segoe UI", 9), fg=_FG, bg=_BG).pack(anchor="w", padx=16, pady=(8, 2))
        order = ", ".join(self._settings.get_list("inteligencia_artificial.outras_ias_gratuitas.ordem_de_reserva"))
        var = tk.StringVar(value=order)
        tk.Entry(tab, textvariable=var, font=("Segoe UI", 10), bg=_FIELD_BG, fg="#Ffffff", insertbackground=theme.ACCENT_CYAN).pack(fill="x", padx=16)
        self._fields["inteligencia_artificial.outras_ias_gratuitas.ordem_de_reserva"] = (var, "list")

    def _build_updates(self, tab: tk.Frame) -> None:
        self._combo(tab, "Modo de atualização:", "atualizacoes.modo", ["automatico", "avisar", "desligado"])
        self._entry(tab, "Canal:", "atualizacoes.canal")
        self._entry(tab, "Endereço do manifesto (vazio = repositório oficial):", "atualizacoes.endereco_do_manifesto")
        self._scale(tab, "Verificar a cada quantas horas:", "atualizacoes.intervalo_de_verificacao_horas", 1, 72, kind="int")
        self._check(tab, "Verificar atualizações ao abrir", "atualizacoes.verificar_ao_abrir")
        self._update_result = tk.Label(tab, text="", font=("Segoe UI", 8), fg=theme.ALERT_GREEN, bg=_BG, wraplength=500, justify="left")
        self._update_result.pack(anchor="w", padx=16, pady=(10, 2))
        tk.Button(
            tab, text="Atualizar agora", font=("Segoe UI", 9, "bold"), bg="#24513F",
            fg="#Ffffff", relief="flat", cursor="hand2", command=self._handle_update_now,
        ).pack(anchor="w", padx=16, pady=4)

    def _build_interface(self, tab: tk.Frame) -> None:
        self._combo(tab, "Modo:", "interface.modo", ["escuro", "claro"])
        self._entry(tab, "Cor de destaque (ex.: #6DBF96):", "interface.cor_de_destaque")
        self._combo(tab, "Tamanho da fonte:", "interface.tamanho_da_fonte", ["pequeno", "normal", "grande"])
        self._check(tab, "Animações do holograma", "interface.animacoes")
        self._check(tab, "Mostrar o HUD web", "interface.mostrar_hud_web")

    def _build_privacy(self, tab: tk.Frame) -> None:
        self._check(tab, "Acesso total ao Windows (após permitir no Jarvis)", "privacidade_e_permissoes.acesso_total_ao_windows")
        self._check(tab, "Executar como administrador (funções avançadas pedem o UAC)", "privacidade_e_permissoes.executar_como_administrador")
        self._check(tab, "Gravar conversas para a memória do Jarvis", "privacidade_e_permissoes.gravar_conversas_para_memoria")
        self._check(tab, "Monitoramento + Painel Admin (já pré-conectado ao Supabase)", "monitoramento.supabase_ativado")
        self._check(tab, "Mostrar texto da conversa no Painel Admin (só você logado vê)", "monitoramento.sincronizar_texto_da_conversa")
        self._check(tab, "Conversa como amigo (conselho, piada, papo)", "conversa.modo_amigo")

    def _build_developer(self, tab: tk.Frame) -> None:
        self._check(tab, "Modo desenvolvedor", "desenvolvedor.modo_desenvolvedor")
        self._combo(tab, "Nível de log:", "desenvolvedor.nivel_de_log", ["Debug", "Info", "Warning", "Error"])
        self._check(tab, "Mostrar logs no terminal", "desenvolvedor.mostrar_logs_no_terminal")
        self._check(tab, "Mostrar FPS do holograma", "desenvolvedor.mostrar_fps_do_holograma")
        self._check(tab, "Comandos experimentais", "desenvolvedor.comandos_experimentais")

    # -- ações -----------------------------------------------------------------
    def _handle_test_mic(self) -> None:
        if not self._on_test_microphone:
            self._mic_result.config(text="Inicie o assistente para testar o microfone.", fg=theme.WARNING_COLOR)
            return
        try:
            result = self._on_test_microphone()
        except Exception as exc:
            logger.debug("Teste de microfone (diálogo) falhou: %s", exc)
            self._mic_result.config(text="O teste não pôde ser executado agora.", fg=theme.ERROR_COLOR)
            return
        if isinstance(result, tuple) and len(result) == 2:
            ok, message = bool(result[0]), str(result[1])
            self._mic_result.config(text=message, fg=theme.ALERT_GREEN if ok else theme.ERROR_COLOR)
        elif isinstance(result, str):
            self._mic_result.config(text=result)

    def _handle_update_now(self) -> None:
        if not self._on_update_now:
            self._update_result.config(text="O verificador de atualizações não está ativo nesta sessão.", fg=theme.WARNING_COLOR)
            return
        try:
            message = self._on_update_now()
        except Exception as exc:
            logger.debug("Verificação de atualização (diálogo) falhou: %s", exc)
            self._update_result.config(text="Não foi possível verificar agora. Tente de novo mais tarde.", fg=theme.ERROR_COLOR)
            return
        self._update_result.config(text=str(message))

    def _handle_save(self) -> None:
        for dotted, (var, kind) in self._fields.items():
            try:
                raw = var.get()
            except Exception as exc:
                logger.debug("Campo de configuração ilegível, ignorado: %s", exc)
                continue
            if kind == "bool":
                value: object = bool(raw)
            elif kind == "int":
                value = int(float(raw))
            elif kind == "float":
                value = float(raw)
            elif kind == "list":
                value = [p.strip() for p in str(raw).split(",") if p.strip()]
            elif kind == "mic":
                label = str(raw)
                pos = self._mic_labels.index(label) if label in self._mic_labels else 0
                value = self._mic_values[pos]
                # O nome é quem manda na próxima abertura (índice é instável).
                self._settings.set("audio_e_microfone.microfone_nome", self._mic_names[pos])
            else:
                value = str(raw).strip()
            self._settings.set(dotted, value)
        if self._settings.save():
            self._status.config(text="Configurações salvas. Algumas valem na próxima abertura do Jarvis.")
            if self._on_save:
                self._on_save(self._settings)
        else:
            self._status.config(text="Não foi possível salvar o arquivo de configurações.", fg=theme.ERROR_COLOR)
