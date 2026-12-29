"""Gerador de roteiro dia a dia 100% local no Ollama com clima real, checklist e arquivo salvo."""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.parse
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from jarvis.services.ollama_optimizer import DEFAULT_NUM_CTX, ollama_stream_chat, strip_thinking
from jarvis.services.ollama_routing import FAST_MODEL, list_installed_models
from jarvis.services.pc_tools import web_search
from jarvis.text_utils import normalize
from jarvis.travel.aviation_checklist import build_travel_checklist
from jarvis.travel.date_comparator import _fetch_window_weather
from jarvis.travel.links_ranker import build_google_flights_url, is_safe_https_url
from jarvis.travel.models import LocationPoint, TravelQuery

logger = logging.getLogger(__name__)

_DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
_DAYS_RE = re.compile(r"\b(\d{1,2})\s*dias?\b")


@dataclass(frozen=True)
class TravelItinerary:
    """Roteiro dia a dia completo gerado localmente + arquivo Markdown salvo."""

    destination_label: str
    start_date: str
    days: int
    model_used: str
    markdown: str
    saved_file: str
    spoken_summary: str
    booking_url: str
    cards: tuple[dict[str, str], ...]


def extract_trip_days(utterance: str, start_iso: str, return_iso: str | None) -> int:
    """Extrai duração do roteiro em dias (1 a 10 dias)."""
    if m := _DAYS_RE.search(normalize(utterance)):
        return max(1, min(10, int(m.group(1))))
    if return_iso:
        try:
            delta = (date.fromisoformat(return_iso) - date.fromisoformat(start_iso)).days + 1
            if 1 <= delta <= 10:
                return delta
        except ValueError:
            pass
    return 3


def _weather_context_lines(dest: LocationPoint, start_d: date, days: int, today: date, opener: Callable[..., Any]) -> list[str]:
    if (start_d - today).days > 12:
        return ["Previsão diária exata abre 16 dias antes; adapte atividades internas e externas."]
    wmap = _fetch_window_weather(dest, start_d, min(days, 7), opener)
    lines: list[str] = []
    for i in range(min(days, 7)):
        d = start_d + timedelta(days=i)
        t_min, t_max, rain = wmap.get(d.isoformat(), (None, None, None))
        if t_min is not None and t_max is not None:
            r_txt = f", chuva {rain}%" if rain is not None else ""
            lines.append(f"Dia {i + 1} ({d.strftime('%d/%m')}): {t_min:.0f}°C a {t_max:.0f}°C{r_txt}")
    return lines or ["Clima indisponível agora; inclua opções abertas e cobertas."]


def _fallback_markdown(dest: LocationPoint, start_d: date, days: int, w_lines: list[str], doc_tip: str, bag_tip: str) -> str:
    blocks = [f"# Roteiro de {days} dias em {dest.display_name} ({start_d.strftime('%d/%m/%Y')})", "", "## Clima", *(f"- {w}" for w in w_lines), "", "## Plano Dia a Dia"]
    for i in range(days):
        d = start_d + timedelta(days=i)
        focus = (
            "Chegada, check-in, reconhecimento da região central e jantar típico." if i == 0
            else "Manhã leve, organização da mala e deslocamento ao embarque com folga." if i == days - 1
            else "Manhã nos principais pontos turísticos, tarde em bairros locais/museus e noite gastronômica."
        )
        blocks.append(f"### Dia {i + 1} ({d.strftime('%d/%m')})\n- {focus}")
    blocks += ["", "## Checklist Essencial", f"- **Documentos:** {doc_tip}", f"- **Bagagem:** {bag_tip}"]
    return "\n".join(blocks)


def _save_itinerary_file(dest: LocationPoint, start_iso: str, content: str, output_dir: Path | None) -> str:
    base_dir = output_dir or (Path(__file__).resolve().parents[2] / "cerebro" / "arquivos")
    try:
        base_dir.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^a-z0-9]+", "-", normalize(dest.name)).strip("-") or "viagem"
        target = base_dir / f"roteiro-{slug}-{start_iso}.md"
        target.write_text(content, encoding="utf-8")
        return str(target)
    except OSError as exc:
        logger.debug("Falha ao salvar roteiro em disco: %s", exc)
        return ""


def _fetch_destination_grounding(dest: LocationPoint, opener: Callable[..., Any]) -> str:
    """Coleta fatos e atrações reais do destino (Wikipedia PT-BR + web) para evitar alucinação do modelo local."""
    parts: list[str] = []
    slug = urllib.parse.quote(dest.name.replace(" ", "_"))
    req = urllib.request.Request(f"https://pt.wikipedia.org/api/rest_v1/page/summary/{slug}", headers={"User-Agent": "JarvisTravel/1.0"})
    try:
        with opener(req, timeout=3.5) as resp:
            ext = str((json.loads(resp.read().decode("utf-8") or "{}")).get("extract") or "").strip()
            if ext:
                parts.append(f"Resumo enciclopédico: {ext[:380]}")
    except Exception:
        pass
    try:
        hits = web_search(f"o que fazer em {dest.name} {dest.country} pontos turisticos", limit=4, opener=opener)
        if hits:
            parts.append("Principais atrações verificadas:\n" + hits[:900])
    except Exception:
        pass
    return "\n".join(parts)


def build_day_by_day_itinerary(
    origin: LocationPoint,
    dest: LocationPoint,
    query: TravelQuery,
    *,
    today: date | None = None,
    ollama_url: str = "",
    output_dir: Path | None = None,
    use_local_ollama: bool = True,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> TravelItinerary:
    """Gera roteiro dia a dia personalizado via Ollama local (ancorado em clima e atrações reais)."""
    ref = today or date.today()
    try:
        start_d = date.fromisoformat(query.departure_date)
    except ValueError:
        start_d = ref + timedelta(days=7)
    days = extract_trip_days(query.raw_text, start_d.isoformat(), query.return_date)
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="jarvis-itinerary") as pool:
        w_fut = pool.submit(_weather_context_lines, dest, start_d, days, ref, opener)
        g_fut = pool.submit(_fetch_destination_grounding, dest, opener)
        w_lines = w_fut.result()
        grounding = g_fut.result()
    chk = build_travel_checklist(dest, mode=query.mode)
    booking_url = build_google_flights_url(origin, dest, query)

    fallback_md = _fallback_markdown(dest, start_d, days, w_lines, chk.documents[0], chk.baggage[0])
    markdown = fallback_md
    model_used = "deterministico"

    if use_local_ollama:
        base = (ollama_url or os.getenv("OLLAMA_URL") or _DEFAULT_OLLAMA_URL).strip()
        installed = list_installed_models(base, opener=opener, timeout=1.2)
        if installed:
            model = FAST_MODEL if FAST_MODEL in installed else installed[0]
            prompt_sys = (
                "Você é o J.A.R.V.I.S., especialista de viagens falando EXCLUSIVAMENTE em Português do Brasil fluente. "
                "Crie um roteiro dia a dia prático em Markdown (Dia 1, Dia 2... com Manhã, Tarde e Noite), adaptado ao clima real. "
                "REGRA INVIOLÁVEL: use SOMENTE atrações reais que estejam no bloco [ATRAÇÕES REAIS DO DESTINO] ou notoriamente pertencentes "
                "àquela cidade; NUNCA invente nomes de restaurantes, praias inexistentes, aeroportos ou preços."
            )
            user_msg = (
                f"Destino: {dest.display_name} ({dest.iata}) | Origem: {origin.display_name} ({origin.iata}) | "
                f"Início: {start_d.strftime('%d/%m/%Y')} | Duração: {days} dias.\n"
                f"Clima:\n" + "\n".join(w_lines) + (f"\n\n[ATRAÇÕES REAIS DO DESTINO]\n{grounding}" if grounding else "")
            )
            try:
                msg = ollama_stream_chat(
                    base, model, [{"role": "system", "content": prompt_sys}, {"role": "user", "content": user_msg}],
                    timeout=20.0, num_ctx=DEFAULT_NUM_CTX, num_predict=600, temperature=0.25, opener=opener,
                )
                generated = strip_thinking(str(msg.get("content") or "")).strip()
                if len(generated) >= 120:
                    markdown = f"# Roteiro de {days} dias em {dest.display_name}\n\n{generated}\n\n## Checklist\n- {chk.documents[0]}\n- {chk.baggage[0]}"
                    model_used = model
            except Exception as exc:
                logger.debug("Ollama roteiro falhou (usando template): %s", exc)

    saved_path = _save_itinerary_file(dest, start_d.isoformat(), markdown, output_dir)
    fname = Path(saved_path).name if saved_path else "memória"
    spoken = (
        f"Montei o roteiro de {days} dias em {dest.display_name} começando em {start_d.strftime('%d/%m')} "
        f"(gerado localmente por {model_used}), já adaptado ao clima e com checklist de documentos e bagagem. "
        f"Salvei o roteiro completo em {fname} e deixei o link de passagens na Esfera."
    )
    cards = (
        {"nome": f"Roteiro · {dest.name}", "valor": f"{days} dias", "detalhe": f"Início {start_d.strftime('%d/%m')} · salvo em {fname}"[:72], "icone": "viagem", "url": booking_url if is_safe_https_url(booking_url) else "", "cta": "Ver passagens"},
        chk.cards[0],
        chk.cards[1],
    )
    return TravelItinerary(dest.display_name, start_d.isoformat(), days, model_used, markdown, saved_path, spoken, booking_url, cards)
