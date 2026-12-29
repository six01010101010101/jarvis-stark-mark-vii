"""Grounding factual rápido: cálculo matemático/unidades determinístico + Wikipedia/Web em paralelo."""

from __future__ import annotations

import ast
import logging
import operator
import re
import time
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Callable

from jarvis.services.domain_intelligence import DomainProfile
from jarvis.text_utils import normalize

logger = logging.getLogger(__name__)

_CACHE_TTL_S = 600.0
_cache: dict[str, tuple[float, str]] = {}

_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
    ast.USub: operator.neg,
}

_PCT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:%|por\s*cento)\s+de\s+(\d+(?:[.,]\d+)?)")
_CONV_RE = re.compile(
    r"(-?\d+(?:[.,]\d+)?)\s*(?:graus?\s+)?(km|quilometros?|milhas?|metros?|pes|kg|quilos?|libras?|celsius|fahrenheit|tb|terabytes?|gb|gigabytes?|mb|megabytes?)"
    r"\s+(?:em|para|pra)\s+(?:graus?\s+)?(km|quilometros?|milhas?|metros?|pes|kg|quilos?|libras?|celsius|fahrenheit|tb|terabytes?|gb|gigabytes?|mb|megabytes?)"
)

_UNIT_ALIASES = {
    "quilometro": "km", "quilometros": "km", "km": "km",
    "milha": "mi", "milhas": "mi",
    "metro": "m", "metros": "m",
    "pe": "ft", "pes": "ft",
    "quilo": "kg", "quilos": "kg", "kg": "kg",
    "libra": "lb", "libras": "lb",
    "celsius": "c", "fahrenheit": "f",
    "terabyte": "tb", "terabytes": "tb", "tb": "tb",
    "gigabyte": "gb", "gigabytes": "gb", "gb": "gb",
    "megabyte": "mb", "megabytes": "mb", "mb": "mb",
}
_UNIT_LABELS = {
    "km": "km", "mi": "milhas", "m": "metros", "ft": "pés", "kg": "kg", "lb": "libras",
    "c": "°C", "f": "°F", "tb": "TB", "gb": "GB", "mb": "MB",
}
_LINEAR_CONVERSIONS: dict[tuple[str, str], float] = {
    ("km", "mi"): 0.621371, ("mi", "km"): 1.609344,
    ("m", "ft"): 3.28084, ("ft", "m"): 0.3048,
    ("kg", "lb"): 2.20462, ("lb", "kg"): 0.453592,
    ("tb", "gb"): 1024.0, ("gb", "tb"): 1 / 1024.0,
    ("gb", "mb"): 1024.0, ("mb", "gb"): 1 / 1024.0,
    ("tb", "mb"): 1024.0 * 1024.0, ("mb", "tb"): 1 / (1024.0 * 1024.0),
}


def _fmt_num(val: float) -> str:
    if abs(val - round(val)) < 1e-6:
        return str(int(round(val)))
    return f"{val:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_OPS:
        if isinstance(node.op, ast.Pow) and abs(_eval_node(node.right)) > 20:
            raise ValueError("expoente grande demais")
        return float(_SAFE_OPS[type(node.op)](_eval_node(node.left), _eval_node(node.right)))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_OPS:
        return float(_SAFE_OPS[type(node.op)](_eval_node(node.operand)))
    raise ValueError("expressão não suportada")


def try_exact_calculation(utterance: str) -> str | None:
    """Resolve porcentagens, conversões de unidades e aritmética com 100% de precisão."""
    norm = normalize(utterance or "")
    if not norm:
        return None

    m_pct = _PCT_RE.search(utterance.lower())
    if m_pct:
        pct = float(m_pct.group(1).replace(",", "."))
        base = float(m_pct.group(2).replace(",", "."))
        return f"{_fmt_num(pct)}% de {_fmt_num(base)} dá {_fmt_num(base * pct / 100.0)}."

    m_conv = _CONV_RE.search(norm)
    if m_conv:
        val = float(m_conv.group(1).replace(",", "."))
        src = _UNIT_ALIASES.get(m_conv.group(2), "")
        dst = _UNIT_ALIASES.get(m_conv.group(3), "")
        if src == "c" and dst == "f":
            return f"{_fmt_num(val)} °C equivalem a {_fmt_num(val * 9 / 5 + 32)} °F."
        if src == "f" and dst == "c":
            return f"{_fmt_num(val)} °F equivalem a {_fmt_num((val - 32) * 5 / 9)} °C."
        factor = _LINEAR_CONVERSIONS.get((src, dst))
        if factor is not None:
            return f"{_fmt_num(val)} {_UNIT_LABELS[src]} equivalem a {_fmt_num(val * factor)} {_UNIT_LABELS[dst]}."

    expr_src = norm.replace(" vezes ", " * ").replace(" x ", " * ").replace(" dividido por ", " / ")
    expr_src = expr_src.replace(" mais ", " + ").replace(" menos ", " - ").replace(" elevado a ", " ** ")
    m_expr = re.search(r"(?<![a-z0-9_])\(?-?\d+(?:[.,]\d+)?(?:\s*[\+\-\*\/\%]\s*\(?-?\d+(?:[.,]\d+)?\)?)+\)?", expr_src)
    if m_expr:
        expr = m_expr.group(0).replace(",", ".")
        if len(expr) <= 60:
            try:
                res = _eval_node(ast.parse(expr, mode="eval").body)
                return f"O resultado é {_fmt_num(res)}."
            except Exception:
                return None
    return None


def _cached_call(key: str, fn: Callable[[], str | None]) -> str | None:
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and now - hit[0] < _CACHE_TTL_S:
        return hit[1] or None
    try:
        val = (fn() or "").strip()
    except Exception as exc:
        logger.debug("Grounding %s falhou: %s", key, exc)
        val = ""
    _cache[key] = (now, val)
    return val or None


def gather_grounding(
    utterance: str,
    profile: DomainProfile,
    *,
    timeout: float = 2.2,
    wiki_fetcher: Callable[[str], str | None] | None = None,
    news_fetcher: Callable[[str], str | None] | None = None,
    web_fetcher: Callable[[str], str | None] | None = None,
) -> str:
    """Coleta fatos verificados (matemática + Wikipedia/Web) respeitando o teto de latência."""
    lines: list[str] = []
    exact = try_exact_calculation(utterance)
    if exact:
        lines.append(exact)

    tasks: list[tuple[str, Callable[[], str | None]]] = []
    norm_key = normalize(utterance)[:80]
    if profile.needs_wiki:
        wf = wiki_fetcher
        if wf is None:
            from jarvis.services.web_knowledge import fetch_wikipedia_pt
            wf = fetch_wikipedia_pt
        tasks.append(("Wikipedia", lambda f=wf: _cached_call(f"wiki:{norm_key}", lambda: f(utterance))))

    if profile.needs_live_web:
        nf = news_fetcher
        if nf is None:
            from jarvis.services.web_knowledge import fetch_google_web_pt
            nf = fetch_google_web_pt
        tasks.append(("Notícias", lambda f=nf: _cached_call(f"news:{norm_key}", lambda: f(utterance))))
        if web_fetcher is not None:
            tasks.append(("Web", lambda f=web_fetcher: _cached_call(f"web:{norm_key}", lambda: f(utterance))))

    if tasks:
        pool = ThreadPoolExecutor(max_workers=len(tasks), thread_name_prefix="jarvis-grounding")
        try:
            futures = {pool.submit(fn): label for label, fn in tasks}
            done, _ = wait(futures, timeout=timeout)
            for fut, label in futures.items():
                if fut in done:
                    try:
                        res = (fut.result() or "").strip()
                        if res:
                            lines.append(f"{label}: {res[:420]}")
                    except Exception:
                        pass
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    return "\n".join(lines)
