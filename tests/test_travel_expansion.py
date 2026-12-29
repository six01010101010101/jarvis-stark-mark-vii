"""Testes TDD da expansão Viagens & Aviação: checklist, melhor data, roteiro local e aba Esfera."""

from __future__ import annotations

import io
import json
import sqlite3
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from jarvis.commands.registry import CommandContext, Outcome
from jarvis.commands.travel_extra_commands import travel_extra_commands
from jarvis.database.migrations import run_migrations
from jarvis.services.esfera_server import EsferaServidor
from jarvis.travel.aviation_checklist import build_travel_checklist
from jarvis.travel.date_comparator import compare_best_dates
from jarvis.travel.esfera_api import get_travel_dashboard, handle_travel_action
from jarvis.travel.itinerary_builder import build_day_by_day_itinerary, extract_trip_days
from jarvis.travel.links_ranker import is_safe_https_url
from jarvis.travel.location_resolver import resolve_location
from jarvis.travel.models import TravelQuery, TravelWeather


class _FakeResp:
    def __init__(self, data: str) -> None:
        self._raw = data.encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __iter__(self):
        return iter(io.BytesIO(self._raw))

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def test_aviation_checklist_rules_and_weather_packing() -> None:
    rj = resolve_location("Rio de Janeiro", allow_online=False)
    ar = resolve_location("Argentina", allow_online=False)
    pt = resolve_location("Portugal", allow_online=False)
    us = resolve_location("Estados Unidos", allow_online=False)
    assert rj and ar and pt and us

    c_br = build_travel_checklist(rj, mode="aviao", weather=TravelWeather("Rio", "2027-01-05", 24.0, 32.0, 75, "chuva", "", "forecast"))
    assert not c_br.is_international
    assert any("10 kg" in b for b in c_br.baggage)
    assert any("chuva" in p.lower() for p in c_br.packing) and any("calor" in p.lower() for p in c_br.packing)

    c_bus = build_travel_checklist(rj, mode="onibus")
    assert any("30 kg" in b for b in c_bus.baggage)

    c_ar = build_travel_checklist(ar)
    assert c_ar.is_international and any("10 anos" in d for d in c_ar.documents)

    c_pt = build_travel_checklist(pt, weather=TravelWeather("Lisboa", "2027-01-20", 8.0, 14.0, 10, "ameno", "", "historical_average"))
    assert any("30.000 euros" in d for d in c_pt.documents)
    assert any("casaco" in p.lower() for p in c_pt.packing)

    c_us = build_travel_checklist(us)
    assert any("b1/b2" in d.lower() for d in c_us.documents)


def test_date_comparator_weather_and_live_prices(monkeypatch) -> None:
    sp = resolve_location("São Paulo", allow_online=False)
    cwb = resolve_location("Curitiba", allow_online=False)
    assert sp and cwb
    ref = date(2026, 12, 29)  # terça

    # 30/12 (qua, sol 5%), 31/12 (qui, chuva 20%), 01/01 (sex, chuva 90%), 02/01 (sab, 60%), 03/01 (dom, 80%)
    meteo = json.dumps({
        "daily": {
            "time": ["2026-12-30", "2026-12-31", "2027-01-01", "2027-01-02", "2027-01-03"],
            "temperature_2m_min": [18, 19, 17, 18, 17],
            "temperature_2m_max": [28, 27, 22, 24, 23],
            "precipitation_probability_max": [5, 20, 90, 60, 80],
        }
    })
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)
    monkeypatch.delenv("AMADEUS_CLIENT_ID", raising=False)
    res = compare_best_dates(sp, cwb, anchor_iso="2026-12-31", mode="aviao", days=5, today=ref, opener=lambda *_a, **_k: _FakeResp(meteo))
    assert res.best is not None and res.best.iso_date == "2026-12-30"
    assert res.has_live_prices is False
    assert len(res.cards) == 3 and all(is_safe_https_url(c["url"]) for c in res.cards)


def test_itinerary_builder_local_ollama_and_file_save(tmp_path: Path) -> None:
    assert extract_trip_days("roteiro de 4 dias em Lisboa", "2027-01-10", None) == 4
    assert extract_trip_days("viagem", "2027-01-10", "2027-01-14") == 5
    assert extract_trip_days("roteiro para Salvador", "2027-01-10", None) == 3

    sp = resolve_location("São Paulo", allow_online=False)
    lis = resolve_location("Lisboa", allow_online=False)
    assert sp and lis
    q = TravelQuery("monta um roteiro de 3 dias em Lisboa", "São Paulo", "Lisboa", "2027-01-20", mode="aviao")

    def fake_opener(req, timeout=5):
        url = req if isinstance(req, str) else req.full_url
        if "/api/tags" in url:
            return _FakeResp(json.dumps({"models": [{"name": "llama3.2:3b"}]}))
        if "/api/chat" in url:
            body = "<think>planejando</think>### Dia 1\n- Manhã: Baixa e Praça do Comércio.\n- Tarde: Alfama e Castelo de São Jorge.\n- Noite: Jantar no Chiado.\n### Dia 2\n- Manhã: Belém.\n- Tarde: LX Factory.\n### Dia 3\n- Manhã: Sintra."
            return _FakeResp(json.dumps({"message": {"content": body}, "done": True}) + "\n")
        return _FakeResp(json.dumps({"daily": {}}))

    it = build_day_by_day_itinerary(sp, lis, q, today=date(2026, 12, 29), output_dir=tmp_path, opener=fake_opener)
    assert it.days == 3 and it.model_used == "llama3.2:3b"
    assert "<think>" not in it.markdown and "Alfama" in it.markdown
    assert it.saved_file and Path(it.saved_file).is_file()
    assert is_safe_https_url(it.booking_url)


def test_esfera_travel_api_auth_and_extra_commands() -> None:
    # Testa rota /viagens e /viagens.js com segurança de token no EsferaServidor
    srv = EsferaServidor({"saude": lambda: {"ok": True}, "viagens": get_travel_dashboard, "viagens_acao": handle_travel_action}, porta=18793)
    assert srv.iniciar()
    try:
        with urllib.request.urlopen(f"{srv.endereco}viagens.js", timeout=3) as r:
            assert r.status == 200 and b"ViagensUI" in r.read()
        try:
            urllib.request.urlopen(f"{srv.endereco}viagens", timeout=3)
            assert False, "Deveria exigir token!"
        except urllib.error.HTTPError as e:
            assert e.code == 401
        with urllib.request.urlopen(f"{srv.endereco}viagens?t={srv.token}", timeout=3) as r:
            dash = json.loads(r.read().decode("utf-8"))
            assert dash["ok"] is True and "origem_padrao" in dash and "provedores" in dash
            assert "SERPAPI_API_KEY" not in json.dumps(dash)
    finally:
        srv.parar()

    # Testa comandos de voz extras (checklist + extração de destino com 'em')
    conn = sqlite3.connect(":memory:")
    run_migrations(conn)
    replies: list[str] = []
    ctx = CommandContext(
        speaker=MagicMock(), listener=MagicMock(), view=MagicMock(), answers=MagicMock(),
        messages=MagicMock(), launcher=MagicMock(), processes=MagicMock(),
        memory=SimpleNamespace(_db=SimpleNamespace(get_connection=lambda: conn)),
    )
    with patch.object(CommandContext, "reply", side_effect=lambda txt, **_k: replies.append(txt)):
        with patch("jarvis.commands.travel_extra_commands.fetch_travel_weather", return_value=TravelWeather("Miami", "2027-01-10", 20.0, 26.0, 15, "céu limpo", "", "forecast")):
            cmds = {c.name: c for c in travel_extra_commands(clock=lambda: date(2026, 12, 29), use_local_ollama=False)}
            assert cmds["checklist_viagem"].handler(ctx, "precisa de visto para os Estados Unidos") == Outcome.CONTINUE
            assert any("b1/b2" in r.lower() for r in replies)
            assert cmds["roteiro_viagem"].handler(ctx, "monta um roteiro de viagem em Lisboa") == Outcome.CONTINUE
            assert any("Lisboa" in r for r in replies)
