"""Testes unitários do otimizador local do Ollama (roteamento, tools, streaming e fallback)."""

from __future__ import annotations

import json

from jarvis.services import ollama_optimizer as opt


class _FakeStreamResp:
    def __init__(self, events: list[dict]) -> None:
        self._lines = [(json.dumps(e, ensure_ascii=False) + "\n").encode("utf-8") for e in events]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def __iter__(self):
        return iter(self._lines)

    def read(self):
        return b"".join(self._lines)


def test_choose_ollama_model_routes_by_task_in_auto_mode() -> None:
    installed = ("llama3.2:3b", "qwen2.5-coder:7b", "deepseek-r1:7b")
    assert opt.choose_ollama_model("corrige esse bug no script python", "auto", installed) == opt.CODE_MODEL
    assert opt.choose_ollama_model("analise os pros e contras dessa arquitetura", "auto", installed) == opt.REASONING_MODEL
    assert opt.choose_ollama_model("bom dia, tudo certo por ai?", "auto", installed) == opt.FAST_MODEL


def test_choose_ollama_model_respects_pinned_model_and_falls_back_if_missing() -> None:
    installed = ("llama3.2:3b", "qwen2.5-coder:7b")
    assert opt.choose_ollama_model("oi", "qwen2.5-coder:7b", installed) == "qwen2.5-coder:7b"
    assert opt.choose_ollama_model("analise essa estrategia", "auto", installed) == opt.FAST_MODEL


def test_select_tools_skips_tools_for_pure_chat_and_filters_for_actions() -> None:
    all_tools = [
        {"type": "function", "function": {"name": "abrir", "description": "Abre programa ou site."}},
        {"type": "function", "function": {"name": "docker", "description": "Controla containers Docker."}},
        {"type": "function", "function": {"name": "cotacoes", "description": "Cotações de dólar e bolsa."}},
        {"type": "function", "function": {"name": "info_sistema", "description": "CPU e RAM."}},
    ]
    assert opt.select_tools_for_utterance("me conta uma curiosidade sobre estrelas", all_tools) == []
    docker_only = opt.select_tools_for_utterance("quais containers do docker estao rodando?", all_tools)
    assert [t["function"]["name"] for t in docker_only] == ["docker"]
    dollar_only = opt.select_tools_for_utterance("quanto esta o dolar hoje?", all_tools)
    assert "cotacoes" in [t["function"]["name"] for t in dollar_only]


def test_ollama_stream_chat_anticipates_first_sentence_and_strips_think() -> None:
    seen_payloads: list[dict] = []
    anticipated: list[str] = []

    def fake_open(req, timeout=30):
        seen_payloads.append(json.loads(req.data.decode("utf-8")))
        return _FakeStreamResp([
            {"message": {"content": "<think>raciocinando em segredo</think>"}, "done": False},
            {"message": {"content": "O dólar está em "}, "done": False},
            {"message": {"content": "cinco e setenta. "}, "done": False},
            {"message": {"content": "O euro também caiu."}, "done": False},
            {"message": {"content": ""}, "done": True},
        ])

    res = opt.ollama_stream_chat(
        "http://127.0.0.1:11434/v1/chat/completions",
        opt.REASONING_MODEL,
        [{"role": "user", "content": "dolar"}],
        on_first_sentence=anticipated.append,
        opener=fake_open,
    )
    assert anticipated == ["O dólar está em cinco e setenta."]
    assert res["content"] == "O dólar está em cinco e setenta. O euro também caiu."
    assert seen_payloads[0]["keep_alive"] == opt.DEFAULT_KEEP_ALIVE
    assert seen_payloads[0]["options"]["num_ctx"] == opt.DEFAULT_NUM_CTX
    assert "tools" not in seen_payloads[0]


def test_ollama_stream_chat_normalizes_tool_calls() -> None:
    def fake_open(req, timeout=30):
        return _FakeStreamResp([
            {"message": {"content": "", "tool_calls": [{"function": {"name": "abrir", "arguments": {"alvo": "spotify"}}}]}, "done": True},
        ])

    res = opt.ollama_stream_chat(
        "http://127.0.0.1:11434",
        opt.FAST_MODEL,
        [{"role": "user", "content": "abre spotify"}],
        tools=[{"type": "function", "function": {"name": "abrir", "description": "Abre"}}],
        opener=fake_open,
    )
    assert len(res["tool_calls"]) == 1
    fn = res["tool_calls"][0]["function"]
    assert fn["name"] == "abrir" and json.loads(fn["arguments"]) == {"alvo": "spotify"}


def test_warm_up_ollama_uses_empty_prompt_and_keep_alive() -> None:
    captured: list[dict] = []

    def fake_open(req, timeout=30):
        captured.append(json.loads(req.data.decode("utf-8")))
        return _FakeStreamResp([{"done": True}])

    assert opt.warm_up_ollama("http://127.0.0.1:11434/v1/chat/completions", opt.FAST_MODEL, opener=fake_open)
    assert captured[0] == {
        "model": opt.FAST_MODEL,
        "prompt": "",
        "stream": False,
        "keep_alive": opt.DEFAULT_KEEP_ALIVE,
        "options": {"num_ctx": opt.DEFAULT_NUM_CTX},
    }


def test_pc_agent_local_first_routes_and_anticipates_first_sentence() -> None:
    from jarvis.services.model_router import ModelRouter
    from jarvis.services.pc_agent import OpenAICompatBackend, PCAgent
    from jarvis.services.pc_tools import PCToolbox

    anticipated: list[str] = []
    used_models: list[str] = []

    def fake_open(req, timeout=30):
        url = req if isinstance(req, str) else req.full_url
        if url.endswith("/api/tags"):
            return _FakeStreamResp([{"models": [{"name": "llama3.2:3b"}, {"name": "qwen2.5-coder:7b"}, {"name": "deepseek-r1:7b"}]}])
        body = json.loads(req.data.decode("utf-8"))
        used_models.append(body["model"])
        return _FakeStreamResp([
            {"message": {"content": "Seu script tem um erro de sintaxe. "}, "done": False},
            {"message": {"content": "Falta fechar o parêntese na linha dois."}, "done": False},
            {"message": {"content": ""}, "done": True},
        ])

    opt._tags_cache.clear()
    backend = OpenAICompatBackend("Ollama", "http://127.0.0.1:11434/v1/chat/completions", "auto", opener=fake_open)
    backend.alive = lambda: True  # type: ignore[method-assign]
    agent = PCAgent(None, PCToolbox(), ModelRouter(), backends=[backend], on_antecipar=anticipated.append, local_first=True)
    reply = agent.handle("corrige esse bug no codigo python")
    assert used_models == [opt.CODE_MODEL]
    assert anticipated == ["Seu script tem um erro de sintaxe."]
    assert "erro de sintaxe" in (reply or "")
    assert agent.last_model == f"Ollama ({opt.CODE_MODEL})"
