"""Despachante unificado do Ecossistema do Ken (Agentes, Hub/GPT, Muse/Estúdio, n8n, Supabase, Docker, WhatsApp Comercial)."""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any, Callable

from jarvis.ecosystem.escritorio_conector import OfficeConfig, load_office_config
from jarvis.services.pc_tools import ToolResult

_BLOCKED_RE = re.compile(r"\bevolution\b|perfil\s*0?1\b|whatsapp\s+pessoal|meu\s+whatsapp", re.I)
_CONFIRM_TARGETS = frozenset({"whatsapp_comercial", "disparo", "campanha", "n8n_webhook", "docker_alterar"})


class EcosystemHub:
    """Conecta o Jarvis em sintonia com todos os agentes locais e do Escritório Virtual de forma segura."""

    def __init__(
        self,
        config: OfficeConfig | None = None,
        *,
        opener: Callable[..., Any] = urllib.request.urlopen,
    ) -> None:
        self.cfg = config or load_office_config()
        self._opener = opener

    def _post(self, url: str, payload: dict[str, Any], timeout: float = 35.0) -> dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self._opener(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace") or "{}")

    def _get(self, url: str, timeout: float = 3.0) -> bool:
        try:
            with self._opener(urllib.request.Request(url, method="GET"), timeout=timeout) as resp:
                return int(getattr(resp, "status", 200)) < 500
        except Exception:
            return False

    def _avisar_escritorio(self, agente: str, fazendo: str, estado: str = "trabalhando") -> None:
        if not self.cfg.enabled:
            return
        try:
            self._post(f"{self.cfg.pixel_ponte_url}/atividade", {"agente": agente, "fazendo": fazendo[:100], "estado": estado}, timeout=2.0)
        except Exception:
            pass

    def status_geral(self) -> ToolResult:
        alvos = {
            "Ollama": f"{self.cfg.ollama_url}/api/tags",
            "Agência/Estúdio": f"{self.cfg.agencia_url}/health",
            "Hub de IA (GPT/Gemini/Local)": f"{self.cfg.hub_ia_url}/health/liveliness",
            "n8n": f"{self.cfg.n8n_url}/healthz",
            "Pixel Agents": f"{self.cfg.pixel_ponte_url}/saude",
            "AdsPower": f"{self.cfg.adspower_url}/status",
            "Dolphin Anty": f"{self.cfg.dolphin_url}/v1.0/browser_profiles",
        }
        ativos = [n for n, u in alvos.items() if self._get(u)]
        desligados = [n for n in alvos if n not in ativos]
        return ToolResult(
            f"No ar: {', '.join(ativos) or 'nenhum'}. "
            + (f"Desligados ou sob demanda: {', '.join(desligados)}." if desligados else "Todos ativos.")
        )

    def dispatch(
        self,
        destino: str,
        tarefa: str = "",
        *,
        modelo: str = "conversa",
        confirmed: bool = False,
    ) -> ToolResult:
        """Executa ou delega com segurança para qualquer agente/serviço conectado ao Escritório."""
        dest = (destino or "status").strip().lower()
        texto = (tarefa or "").strip()
        if _BLOCKED_RE.search(f"{dest} {texto}"):
            return ToolResult.deny("WhatsApp pessoal (Perfil 01) e o container evolution são protegidos pelas suas regras. Use o WhatsApp comercial da Agência.")

        if dest in ("status", "saude", "servicos"):
            return self.status_geral()
        if not self.cfg.enabled and dest not in ("ollama", "github", "supabase"):
            return ToolResult("O conector do Escritório Virtual está desligado (config.escritorio.json). Ative-o para acionar agentes do escritório.", ok=False)

        if dest in _CONFIRM_TARGETS and not confirmed:
            return ToolResult.confirm(f"Vou acionar '{dest}' com a tarefa '{texto[:90]}'. Confirma?")

        if dest in ("hub", "gpt", "gemini", "raciocinio", "codigo", "ollama"):
            mod = "local" if dest == "ollama" else (modelo if modelo in ("conversa", "codigo", "raciocinio", "local") else "conversa")
            self._avisar_escritorio("dog", f"Consultando Hub de IA ({mod}): {texto[:55]}")
            res = self._post(f"{self.cfg.n8n_url}/webhook/hub-ia-v2", {"pergunta": texto, "modelo": mod}, timeout=45.0)
            self._avisar_escritorio("dog", "Consulta concluída", "concluido")
            ans = str(res.get("resposta") or res.get("text") or res.get("output") or res).strip()
            return ToolResult(ans[:1500], ok=bool(ans))

        if dest in ("claude", "claude_code", "dog"):
            self._avisar_escritorio("dog", f"Executando via Claude Code: {texto[:60]}")
            res = self._post(f"{self.cfg.n8n_url}/webhook/claude-code", {"tarefa": texto, "projeto": ""}, timeout=90.0)
            self._avisar_escritorio("dog", "Tarefa Claude Code finalizada", "concluido")
            return ToolResult(str(res.get("resposta") or res.get("saida") or "Tarefa enviada ao Claude Code.")[:1200])

        if dest in ("muse", "estudio", "foto", "video", "canva"):
            tipo = "video" if dest == "video" else ("canva" if dest == "canva" else "foto")
            self._avisar_escritorio("designer", f"Estúdio ({tipo}): {texto[:60]}")
            res = self._post(f"{self.cfg.agencia_url}/estudio/{tipo}", {"tipo": tipo, "assunto": texto, "formato": "vertical"}, timeout=30.0)
            return ToolResult(f"Estúdio ({tipo}) acionado: {res.get('id') or res.get('mensagem') or 'em andamento'}.", ok=bool(res.get("ok", True)))

        if dest == "whatsapp_comercial":
            self._avisar_escritorio("atendente", f"Atendimento comercial: {texto[:55]}")
            res = self._post(f"{self.cfg.agencia_url}/atendimento", {"mensagem": texto, "canal": "whatsapp"}, timeout=30.0)
            self._avisar_escritorio("atendente", "Resposta comercial pronta", "concluido")
            return ToolResult(str(res.get("resposta") or res.get("mensagem") or "Atendimento comercial processado.")[:900])

        if dest == "supabase":
            from jarvis.services import supabase_sync
            ok = bool(getattr(supabase_sync, "is_configured", lambda: False)())
            return ToolResult("Integração Supabase configurada e pronta." if ok else "Supabase está aguardando reativação/URL no .env local.")

        return ToolResult(f"Destino '{dest}' não reconhecido. Use: status, hub/gpt/gemini/ollama, claude, muse/estudio, whatsapp_comercial ou supabase.", ok=False)
