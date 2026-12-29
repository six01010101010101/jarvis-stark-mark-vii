"""Streaming nativo, warm-up sem inferência e limpeza de saída para o Ollama local."""

from __future__ import annotations

import json
import logging
import re
import urllib.request
from collections.abc import Callable, Sequence
from typing import Any

from jarvis.services.ollama_routing import (
    CODE_MODEL,
    FAST_MODEL,
    LOCAL_MODEL_CHOICES,
    REASONING_MODEL,
    _tags_cache,
    choose_ollama_model,
    list_installed_models,
    ollama_base_url,
    select_tools_for_utterance,
)

logger = logging.getLogger(__name__)

DEFAULT_KEEP_ALIVE = "30m"
DEFAULT_NUM_CTX = 4096
DEFAULT_NUM_PREDICT = 450

_SENTENCE_END_RE = re.compile(r"[.!?…][\"')\]]*\s")
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.S)

__all__ = [
    "CODE_MODEL", "DEFAULT_KEEP_ALIVE", "DEFAULT_NUM_CTX", "DEFAULT_NUM_PREDICT",
    "FAST_MODEL", "LOCAL_MODEL_CHOICES", "REASONING_MODEL", "_tags_cache",
    "choose_ollama_model", "list_installed_models", "ollama_base_url",
    "ollama_stream_chat", "select_tools_for_utterance", "strip_thinking", "warm_up_ollama",
]


def strip_thinking(text: str) -> str:
    """Remove blocos <think>...</think> (ex.: DeepSeek R1) antes de falar ou exibir."""
    cleaned = _THINK_BLOCK_RE.sub("", text or "")
    if "<think>" in cleaned:
        cleaned = cleaned.split("<think>", 1)[0]
    return cleaned.strip()


def _close_clean_sentence(text: str) -> str:
    """Se a resposta bateu no limite de tokens no meio da frase, fecha no último ponto completo."""
    t = (text or "").strip()
    if len(t) < 60 or t[-1] in ".!?…\"')":
        return t
    last_end = max(t.rfind("."), t.rfind("!"), t.rfind("?"), t.rfind("…"))
    return t[: last_end + 1].strip() if last_end >= 40 else t


def warm_up_ollama(
    base_url: str,
    model: str = FAST_MODEL,
    *,
    keep_alive: str = DEFAULT_KEEP_ALIVE,
    num_ctx: int = DEFAULT_NUM_CTX,
    opener: Callable[..., Any] = urllib.request.urlopen,
    timeout: float = 120.0,
) -> bool:
    """Carrega o modelo na VRAM com o mesmo num_ctx do chat (evita recarga do runner)."""
    base = ollama_base_url(base_url)
    payload = {
        "model": model,
        "prompt": "",
        "stream": False,
        "keep_alive": keep_alive,
        "options": {"num_ctx": num_ctx},
    }
    req = urllib.request.Request(
        f"{base}/api/generate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with opener(req, timeout=timeout) as resp:
            resp.read()
        return True
    except Exception as exc:
        logger.debug("Warm-up do Ollama (%s) falhou: %s", model, exc)
        return False


def _extract_first_sentence(text: str, min_chars: int = 12) -> str | None:
    for match in _SENTENCE_END_RE.finditer(text):
        piece = text[: match.end()].strip()
        if len(piece) >= min_chars:
            return piece
    return None


def _normalize_tool_calls(raw_calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for idx, call in enumerate(raw_calls):
        fn = call.get("function") or {}
        args = fn.get("arguments")
        if not isinstance(args, str):
            args = json.dumps(args or {}, ensure_ascii=False)
        normalized.append({
            "id": str(call.get("id") or f"ollama_call_{idx}"),
            "type": "function",
            "function": {"name": str(fn.get("name") or ""), "arguments": args},
        })
    return normalized


def ollama_stream_chat(
    base_url: str,
    model: str,
    messages: list[dict[str, Any]],
    *,
    tools: Sequence[dict[str, Any]] = (),
    timeout: float = 60.0,
    keep_alive: str = DEFAULT_KEEP_ALIVE,
    num_ctx: int = DEFAULT_NUM_CTX,
    num_predict: int = DEFAULT_NUM_PREDICT,
    temperature: float = 0.4,
    on_first_sentence: Callable[[str], None] | None = None,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> dict[str, Any]:
    """Chama /api/chat do Ollama em streaming com antecipação da 1ª frase e suporte a tools."""
    base = ollama_base_url(base_url)
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": True,
        "keep_alive": keep_alive,
        "options": {"num_ctx": num_ctx, "num_predict": num_predict, "temperature": temperature},
    }
    if tools:
        payload["tools"] = list(tools)
    req = urllib.request.Request(
        f"{base}/api/chat",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    chunks: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    in_think = False
    anticipated = False

    with opener(req, timeout=timeout) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="ignore").strip() if isinstance(raw_line, (bytes, bytearray)) else str(raw_line).strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except ValueError:
                continue
            msg = data.get("message") or {}
            if msg.get("tool_calls"):
                tool_calls.extend(msg["tool_calls"])
            token = str(msg.get("content") or "")
            if token:
                chunks.append(token)
                if "<think>" in token:
                    in_think = True
                if "</think>" in token:
                    in_think = False
                if on_first_sentence and not anticipated and not tool_calls and not in_think:
                    first = _extract_first_sentence(strip_thinking("".join(chunks)))
                    if first:
                        anticipated = True
                        try:
                            on_first_sentence(first)
                        except Exception as exc:
                            logger.debug("Antecipação do Ollama falhou: %s", exc)
            if data.get("done"):
                break

    result: dict[str, Any] = {"content": _close_clean_sentence(strip_thinking("".join(chunks)))}
    if tool_calls:
        result["tool_calls"] = _normalize_tool_calls(tool_calls)
    return result
