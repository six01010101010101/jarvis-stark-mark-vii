"""Testes da camada de inteligência ampla por domínio e grounding factual verificado."""

from __future__ import annotations

import time

import pytest

from jarvis.services import domain_intelligence as di
from jarvis.services import fact_grounder as fg


@pytest.mark.parametrize("query,expected_domain", [
    ("quanto é 15% de 2400?", "matematica_unidades"),
    ("converte 100 km em milhas", "matematica_unidades"),
    ("como prevenir sql injection e configurar owasp no backend?", "ciberseguranca"),
    ("qual a diferença entre docker e kubernetes em microsserviços?", "tecnologia_codigo"),
    ("quais os benefícios do magnésio dimalato para o sono?", "saude_bem_estar"),
    ("como calcular o CAC e o ROI de tráfego pago?", "financas_negocios"),
    ("o que diz o código de defesa do consumidor sobre garantia?", "direito_normas"),
    ("quem ganhou a última eleição e quais as notícias de hoje?", "atualidades_fatos"),
    ("como funciona um buraco negro na física?", "ciencia_historia"),
    ("me dá uma ideia criativa para um nome de podcast", "geral"),
])
def test_classify_domain_covers_wide_subject_areas(query: str, expected_domain: str) -> None:
    prof = di.classify_domain(query)
    assert prof.domain == expected_domain


def test_detect_depth_calibrates_short_vs_explanatory() -> None:
    assert di.detect_depth("qual a capital do Japão?") == "curta"
    assert di.detect_depth("me explica passo a passo como funciona HTTPS") == "explicativa"
    assert di.detect_depth("qual a diferença entre SSD NVMe e SATA?") == "explicativa"


def test_exact_calculations_and_unit_conversions() -> None:
    assert "360" in (fg.try_exact_calculation("quanto é 15% de 2400?") or "")
    assert "62,14" in (fg.try_exact_calculation("converte 100 km em milhas") or "")
    assert "86 °F" in (fg.try_exact_calculation("30 graus celsius em fahrenheit") or "")
    assert "2048 GB" in (fg.try_exact_calculation("2 terabytes em gigabytes") or "")
    assert "42" in (fg.try_exact_calculation("quanto é 6 vezes 7") or "")


def test_gather_grounding_respects_timeout_and_combines_math_and_wiki() -> None:
    fg._cache.clear()
    prof = di.classify_domain("quem inventou a teoria da relatividade?")
    res = fg.gather_grounding(
        "quem inventou a teoria da relatividade?",
        prof,
        timeout=0.4,
        wiki_fetcher=lambda _q: "Albert Einstein formulou a teoria da relatividade em 1905 e 1915.",
    )
    assert "Albert Einstein" in res

    # Fonte lenta nunca trava o turno de voz:
    prof_news = di.classify_domain("notícias de tecnologia hoje")
    def slow(_q: str) -> str:
        time.sleep(1.0)
        return "tarde demais"
    t0 = time.monotonic()
    res_slow = fg.gather_grounding("notícias de tecnologia hoje", prof_news, timeout=0.15, news_fetcher=slow)
    assert time.monotonic() - t0 < 0.5
    assert "tarde demais" not in res_slow


def test_health_domain_enforces_anvisa_precision_rule() -> None:
    prof = di.classify_domain("suplemento de vitamina D cura cansaço?")
    directive = di.build_precision_directive(prof, "curta")
    assert "ANVISA" in directive and "Nunca invente" in directive


def test_ollama_routing_uses_domain_profile_for_cybersec_and_finance() -> None:
    from jarvis.services import ollama_routing as ort

    installed = ("llama3.2:3b", "qwen2.5-coder:7b", "deepseek-r1:7b")
    assert ort.choose_ollama_model("como configurar zero trust e mitigar phishing?", "auto", installed) == ort.CODE_MODEL
    assert ort.choose_ollama_model("qual a diferença entre CDI e Selic nos investimentos?", "auto", installed) == ort.REASONING_MODEL


def test_pc_agent_returns_exact_math_instantly_and_injects_grounding_on_explanatory() -> None:
    import json
    from jarvis.services.model_router import ModelRouter
    from jarvis.services.pc_agent import OpenAICompatBackend, PCAgent, _speakable
    from jarvis.services.pc_tools import PCToolbox

    captured_system: list[str] = []

    class _Resp:
        def __init__(self, payload: dict) -> None:
            self._lines = [(json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")]
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def __iter__(self): return iter(self._lines)
        def read(self): return b"".join(self._lines)

    def fake_open(req, timeout=30):
        url = req if isinstance(req, str) else req.full_url
        if url.endswith("/api/tags"):
            return _Resp({"models": [{"name": "llama3.2:3b"}, {"name": "deepseek-r1:7b"}]})
        body = json.loads(req.data.decode("utf-8"))
        captured_system.append(body["messages"][0]["content"])
        return _Resp({"message": {"content": "FALADA em voz alta: Quinze por cento de 2400 dá 360."}, "done": True})

    backend = OpenAICompatBackend("Ollama", "http://127.0.0.1:11434/v1/chat/completions", "auto", opener=fake_open)
    backend.alive = lambda: True  # type: ignore[method-assign]
    agent = PCAgent(None, PCToolbox(), ModelRouter(), backends=[backend], local_first=True)

    # Pergunta direta de conta/conversão sai em 0ms sem erro de LLM:
    direct = agent.handle("quanto é 15% de 2400?")
    assert direct == "15% de 2400 dá 360."
    assert agent.last_model == "Cálculo Exato (local)"
    assert captured_system == []

    # Pergunta explicativa injeta cálculo verificado no LLM e limpa prefixo vazado:
    explained = agent.handle("me explica passo a passo quanto é 15% de 2400")
    assert explained == "Quinze por cento de 2400 dá 360."
    assert "360" in captured_system[0]
    assert _speakable("FALADA em voz alta: Olá.") == "Olá."
