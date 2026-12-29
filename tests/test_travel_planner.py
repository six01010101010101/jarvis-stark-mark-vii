"""Testes unitários e de integração do subprojeto de Viagens & Aviação do J.A.R.V.I.S."""

from __future__ import annotations

import io
import json
import sqlite3
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from jarvis.commands.registry import CommandContext, Outcome
from jarvis.commands.travel_commands import travel_commands
from jarvis.database.migrations import run_migrations
from jarvis.services import command_policy, domain_intelligence, ollama_routing
from jarvis.travel.bus_provider import search_bus
from jarvis.travel.flight_provider import search_flights
from jarvis.travel.links_ranker import is_safe_https_url, rank_trusted_links
from jarvis.travel.location_resolver import resolve_location
from jarvis.travel.models import TravelQuery
from jarvis.travel.planner_service import TravelPlannerService
from jarvis.travel.query_parser import parse_travel_query
from jarvis.travel.repository import TravelRepository
from jarvis.travel.weather_provider import fetch_travel_weather


class _FakeResponse:
    def __init__(self, payload: bytes | str) -> None:
        self._data = payload.encode("utf-8") if isinstance(payload, str) else payload

    def read(self) -> bytes:
        return self._data

    def __iter__(self):
        return iter(io.BytesIO(self._data))

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def _mem_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    run_migrations(conn)
    return conn


def test_query_parser_dates_modes_and_routes() -> None:
    ref = date(2026, 12, 29)
    q1 = parse_travel_query("quanto tá a passagem para o Rio de Janeiro amanhã", today=ref)
    assert (q1.origin_text, q1.destination_text, q1.departure_date, q1.date_explicit, q1.mode) == ("São Paulo", "rio de janeiro", "2026-12-30", True, "ambos")
    q2 = parse_travel_query("tem voo saindo de Campinas para Lisboa dia 15/02", today=ref)
    assert (q2.origin_text, q2.destination_text, q2.departure_date, q2.mode) == ("campinas", "lisboa", "2027-02-15", "aviao")
    q3 = parse_travel_query("ônibus para Curitiba de 10 a 15 de janeiro para 2 pessoas", today=ref)
    assert (q3.destination_text, q3.departure_date, q3.return_date, q3.mode, q3.passengers) == ("curitiba", "2027-01-10", "2027-01-15", "onibus", 2)


def test_location_resolver_offline_and_online_geocode() -> None:
    sp = resolve_location("São Paulo", allow_online=False)
    ba = resolve_location("Bahia", allow_online=False)
    jp = resolve_location("Japão", allow_online=False)
    assert sp and sp.iata == "GRU" and sp.bus_reachable is True
    assert ba and ba.iata == "SSA" and ba.name == "Salvador"
    assert jp and jp.iata == "HND" and jp.bus_reachable is False

    geo_json = json.dumps({"results": [{"name": "Ouro Preto", "country": "Brasil", "country_code": "BR", "admin1": "Minas Gerais", "latitude": -20.3855, "longitude": -43.5036}]})
    op = resolve_location("Ouro Preto", allow_online=True, opener=lambda *_a, **_k: _FakeResponse(geo_json))
    assert op is not None and op.name == "Ouro Preto" and op.iata == "CNF" and op.bus_reachable is True


def test_flight_provider_serpapi_and_honest_human_gate(monkeypatch) -> None:
    orig = resolve_location("São Paulo", allow_online=False)
    dest = resolve_location("Rio de Janeiro", allow_online=False)
    assert orig and dest
    q = TravelQuery("voo para o rio dia 15/01", "São Paulo", "Rio de Janeiro", "2027-01-15", mode="aviao", date_explicit=True)

    serp_payload = json.dumps({
        "best_flights": [{
            "price": 412,
            "total_duration": 65,
            "flights": [{"airline": "LATAM", "airplane": "Airbus A320", "departure_airport": {"time": "2027-01-15 08:10"}, "arrival_airport": {"time": "2027-01-15 09:15"}}],
        }],
        "search_metadata": {"google_flights_url": "https://www.google.com/travel/flights/search?tfs=abc"},
    })
    monkeypatch.setenv("SERPAPI_API_KEY", "test-key-only")
    res = search_flights(orig, dest, q, opener=lambda *_a, **_k: _FakeResponse(serp_payload), enable_fast_flights=False)
    assert res.available is True
    assert res.cheapest is not None and res.cheapest.price_brl == 412.0 and res.cheapest.airline == "LATAM"

    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)
    monkeypatch.delenv("AMADEUS_CLIENT_ID", raising=False)
    monkeypatch.delenv("AMADEUS_CLIENT_SECRET", raising=False)
    with patch("fast_flights.fetch_flights_html", return_value="<html><title>Verifying...</title></html>"):
        res_gate = search_flights(orig, dest, q, enable_fast_flights=True)
    assert res_gate.available is None
    assert res_gate.options == ()
    assert "verificação humana" in res_gate.note.lower()
    assert is_safe_https_url(res_gate.query_url)


def test_bus_and_weather_providers() -> None:
    orig = resolve_location("São Paulo", allow_online=False)
    rj = resolve_location("Rio de Janeiro", allow_online=False)
    pt = resolve_location("Portugal", allow_online=False)
    assert orig and rj and pt
    q = TravelQuery("ônibus pro Rio", "São Paulo", "Rio de Janeiro", "2027-01-05", mode="onibus")

    osrm_payload = json.dumps({"code": "Ok", "routes": [{"distance": 433620.0, "duration": 20120.0}]})
    bus = search_bus(orig, rj, q, opener=lambda *_a, **_k: _FakeResponse(osrm_payload))
    assert bus.available_by_road is True and bus.distance_km == 433.6 and bus.estimated_duration_min is not None
    assert bus.booking_links and "clickbus.com.br" in bus.booking_links[0].url

    bus_eu = search_bus(orig, pt, q)
    assert bus_eu.available_by_road is False

    fc_payload = json.dumps({"daily": {"temperature_2m_min": [21.0], "temperature_2m_max": [30.2], "precipitation_probability_max": [40], "weather_code": [2]}})
    w_near = fetch_travel_weather(rj, "2027-01-05", today=date(2026, 12, 29), opener=lambda *_a, **_k: _FakeResponse(fc_payload))
    assert w_near.source == "forecast" and w_near.temp_max_c == 30.2 and w_near.rain_prob_pct == 40

    hist_payload = json.dumps({"daily": {"temperature_2m_min": [18.0, 20.0], "temperature_2m_max": [28.0, 30.0], "precipitation_sum": [0.0, 4.2]}})
    w_far = fetch_travel_weather(rj, "2027-03-10", today=date(2026, 12, 29), opener=lambda *_a, **_k: _FakeResponse(hist_payload))
    assert w_far.source == "historical_average" and w_far.temp_max_c == 29.0


def test_planner_local_ollama_synthesis_and_repository() -> None:
    conn = _mem_conn()
    repo = TravelRepository(conn)
    assert repo.get_default_origin() == "São Paulo"
    repo.set_default_origin("Campinas")
    assert repo.get_default_origin() == "Campinas"

    def fake_opener(req, timeout=5):
        url = req if isinstance(req, str) else req.full_url
        if "/api/tags" in url:
            return _FakeResponse(json.dumps({"models": [{"name": "llama3.2:3b"}, {"name": "deepseek-r1:7b"}]}))
        if "/api/chat" in url:
            chunk = json.dumps({
                "message": {"content": "<think>analisando</think>Chefe, para o Rio em 05/01 o voo leva cerca de 1h10 e de ônibus são 7h. Clima de 21 a 30 graus. O melhor site é o Google Flights e o link clicável está na Esfera."},
                "done": True,
            }) + "\n"
            return _FakeResponse(chunk)
        if "project-osrm.org" in url:
            return _FakeResponse(json.dumps({"code": "Ok", "routes": [{"distance": 490000.0, "duration": 22000.0}]}))
        return _FakeResponse(json.dumps({"daily": {"temperature_2m_min": [21.0], "temperature_2m_max": [30.0], "precipitation_probability_max": [35], "weather_code": [2]}}))

    svc = TravelPlannerService(repository=repo, clock=lambda: date(2026, 12, 29), opener=fake_opener, use_local_ollama=True, enable_fast_flights=False)
    plan = svc.plan_trip("plano de viagem para o Rio de Janeiro dia 05/01")
    assert plan is not None
    assert plan.origin.iata == "VCP" and plan.destination.iata == "GIG"
    assert "<think>" not in plan.spoken_summary
    assert "https://" not in plan.spoken_summary
    assert plan.best_link is not None and is_safe_https_url(plan.best_link.url)
    assert any(is_safe_https_url(c.get("url", "")) for c in plan.cards)
    latest = repo.latest_plan()
    assert latest is not None and "Rio de Janeiro" in latest.destination_name


def test_commands_policy_routing_and_domain() -> None:
    from pathlib import Path
    from jarvis import ferramentas_cli

    assert not is_safe_https_url("javascript:alert(1)")
    assert not is_safe_https_url("http://inseguro.com")
    cli_path = str(Path(ferramentas_cli.__file__).resolve())
    assert command_policy.evaluate_shell_command(f'python "{cli_path}" viagem "passagem para Recife"').level == command_policy.SAFE
    assert command_policy.evaluate_shell_command('python "C:/fake/ferramentas_cli.py" viagem "passagem"').level != command_policy.SAFE
    assert domain_intelligence.classify_domain("quanto tá a passagem de avião para Lisboa?").domain == "viagem_aviacao"

    fake_tools = [{"type": "function", "function": {"name": "plano_viagem", "description": "Viagens"}}]
    selected = ollama_routing.select_tools_for_utterance("quanto custa a passagem de ônibus para Curitiba", fake_tools)
    assert [t["function"]["name"] for t in selected] == ["plano_viagem"]

    conn = _mem_conn()
    repo = TravelRepository(conn)
    repo.set_default_origin("São Paulo")
    replies: list[str] = []
    opened: list[str] = []
    ctx = CommandContext(
        speaker=MagicMock(), listener=MagicMock(), view=MagicMock(), answers=MagicMock(),
        messages=MagicMock(), launcher=MagicMock(), processes=MagicMock(),
        memory=SimpleNamespace(_db=SimpleNamespace(get_connection=lambda: conn)),
    )
    with patch.object(CommandContext, "reply", side_effect=lambda txt, **_k: replies.append(txt)):
        cmds = {c.name: c for c in travel_commands(clock=lambda: date(2026, 12, 29), use_local_ollama=False, open_browser=lambda u: opened.append(u) or True)}
        assert cmds["definir_origem_viagem"].handler(ctx, "definir origem de viagem para Curitiba") == Outcome.CONTINUE
        assert repo.get_default_origin() == "Curitiba"
        assert cmds["abrir_link_viagem"].handler(ctx, "abre o link da viagem") == Outcome.CONTINUE
        assert opened == []

    # Verifica rank_trusted_links para modo ônibus
    sp, cwb = resolve_location("São Paulo", allow_online=False), resolve_location("Curitiba", allow_online=False)
    assert sp and cwb
    q_bus = TravelQuery("ônibus", "São Paulo", "Curitiba", "2027-01-10", mode="onibus")
    b_res = search_bus(sp, cwb, q_bus, opener=lambda *_a, **_k: _FakeResponse('{"code":"Ok","routes":[{"distance":408000,"duration":19000}]}'))
    links, best = rank_trusted_links(sp, cwb, q_bus, None, list(b_res.booking_links))
    assert best is not None and best.site == "ClickBus" and len(links) >= 4
