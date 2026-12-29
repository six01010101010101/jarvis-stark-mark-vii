"""Cliente local da Agência para orquestração de perfis AdsPower (principal) e Dolphin Anty (fallback)."""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any, Callable

DEFAULT_AGENCIA_URL = "http://127.0.0.1:5680"


class BrowserProfilesClient:
    """Comunica-se apenas com os endpoints locais /navegadores/* da Agência (127.0.0.1:5680)."""

    def __init__(
        self,
        base_url: str = DEFAULT_AGENCIA_URL,
        *,
        opener: Callable[..., Any] = urllib.request.urlopen,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._opener = opener

    def _get(self, path: str, params: dict[str, Any] | None = None, timeout: float = 8.0) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        if params:
            clean = {k: v for k, v in params.items() if v not in (None, "")}
            if clean:
                url = f"{url}?{urllib.parse.urlencode(clean)}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
        with self._opener(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace") or "{}")

    def _post(self, path: str, payload: dict[str, Any], timeout: float = 25.0) -> dict[str, Any]:
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self._opener(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace") or "{}")

    def status(self) -> dict[str, Any]:
        return self._get("/navegadores/status", timeout=6.0)

    def list_profiles(self, *, provedor: str = "", limite: int = 50) -> dict[str, Any]:
        return self._get("/navegadores/perfis", {"provedor": provedor, "limite": limite}, timeout=8.0)

    def launch_app(self, provedor: str = "adspower", *, esperar_segundos: float = 0.0) -> dict[str, Any]:
        return self._post("/navegadores/abrir-app", {"provedor": provedor, "esperar_segundos": esperar_segundos}, timeout=15.0)

    def start_profile(self, *, nome: str = "", perfil_id: str = "", provedor: str = "adspower") -> dict[str, Any]:
        return self._post(
            "/navegadores/perfil/iniciar",
            {"nome": nome, "perfil_id": perfil_id, "provedor": provedor, "origem_agente": "jarvis"},
            timeout=20.0,
        )

    def stop_profile(self, *, nome: str = "", perfil_id: str = "", provedor: str = "adspower") -> dict[str, Any]:
        return self._post(
            "/navegadores/perfil/parar",
            {"nome": nome, "perfil_id": perfil_id, "provedor": provedor},
            timeout=15.0,
        )

    def run_coordinated_workflow(self, *, tema: str = "", perfil: str = "", provedor: str = "adspower") -> dict[str, Any]:
        return self._post(
            "/navegadores/workflow",
            {"tema": tema, "perfil": perfil, "provedor": provedor},
            timeout=90.0,
        )


def format_status_summary(data: dict[str, Any]) -> str:
    provs = data.get("provedores") or {}
    ads = provs.get("adspower") or {}
    dol = provs.get("dolphin") or {}
    st_ads = "online" if ads.get("online") else ("instalado e fechado" if ads.get("instalado") else "não instalado")
    st_dol = "online" if dol.get("online") else ("instalado e fechado" if dol.get("instalado") else "não instalado")
    extra = " Dolphin Anty está atuando em fallback automático." if data.get("fallback_em_uso") else ""
    return f"AdsPower principal está {st_ads}. Dolphin Anty reserva está {st_dol}.{extra}"


def format_profiles_summary(data: dict[str, Any]) -> tuple[str, list[dict[str, str]]]:
    perfis = data.get("perfis") or []
    cartoes = [
        {
            "titulo": f"{p.get('nome', 'Perfil')} ({str(p.get('provedor', '')).title()})",
            "valor": str(p.get("grupo") or "Perfil"),
            "detalhe": f"ID: {p.get('id', '')}",
        }
        for p in perfis[:10]
    ]
    if not perfis:
        avisos = data.get("avisos") or {}
        if avisos:
            return (
                "Nenhum perfil disponível agora porque AdsPower e Dolphin Anty estão fechados. "
                "Peça para abrir o AdsPower ou o Dolphin Anty quando quiser listar ou iniciar um perfil.",
                [],
            )
        return "Não encontrei perfis cadastrados nos navegadores conectados.", []
    nomes = ", ".join(f"{p.get('nome')} no {p.get('provedor')}" for p in perfis[:6])
    fb = " (usando Dolphin Anty em fallback)" if data.get("usou_fallback") else ""
    return f"Encontrei {len(perfis)} perfis{fb}: {nomes}.", cartoes
