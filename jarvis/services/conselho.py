"""Conselho de IAs (v1.7.0): a mesma pergunta para várias IAs ao mesmo tempo, e uma resposta única.

Grátis (sempre): Gemini na nuvem + um modelo local do Ollama escolhido pelo assunto
(DeepSeek R1 para raciocínio, Qwen Coder para código, Llama para o resto).
Pagas (Claude, DeepSeek API...): só entram com a chave no .env E com
"inteligencia_artificial.ias_pagas_no_conselho" ligado — decisão de custo do Ken, desligado por padrão.
Nenhuma chave é registrada em log ou devolvida.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Callable

logger = logging.getLogger(__name__)

OLLAMA = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/v1/chat/completions")
LOCAIS = {"raciocinio": "deepseek-r1:7b", "codigo": "qwen2.5-coder:7b", "geral": "llama3.2:3b"}
NOMES_LOCAIS = {"deepseek-r1:7b": "DeepSeek R1 (local)", "qwen2.5-coder:7b": "Qwen Coder (local)", "llama3.2:3b": "Llama (local)"}
_CODIGO = re.compile(r"\b(codigo|código|python|javascript|script|programa|funcao|função|bug|erro de|api|sql|html|css)\b", re.I)
_RACIOCINIO = re.compile(r"\b(por que|porque|decid|vale a pena|compar|analis|estrateg|melhor opcao|melhor opção|prós|pros e contras|risco|calcul|planej)\w*", re.I)

SISTEMA = ("Responda em português do Brasil, de forma objetiva e correta, em no máximo 6 frases. "
           "Não invente números: se não souber, diga que não sabe.")

_gemini: Callable[[str, str], str | None] | None = None
_pagas_ligadas = False


def configurar(gemini: Callable[[str, str], str | None] | None = None, pagas: bool | None = None) -> None:
    global _gemini, _pagas_ligadas
    if gemini is not None:
        _gemini = gemini
    if pagas is not None:
        _pagas_ligadas = bool(pagas)


def modelo_local_para(pergunta: str) -> str:
    if _CODIGO.search(pergunta):
        return LOCAIS["codigo"]
    if _RACIOCINIO.search(pergunta):
        return LOCAIS["raciocinio"]
    return LOCAIS["geral"]


def _limpar(texto: str) -> str:
    texto = re.sub(r"<think>.*?</think>", "", texto or "", flags=re.S)   # o DeepSeek R1 "pensa alto"
    return texto.strip()


def _post(url: str, corpo: dict, cabecalhos: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(corpo).encode("utf-8"),
                                 headers={"Content-Type": "application/json", **cabecalhos})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _ollama(modelo: str, pergunta: str, timeout: float) -> str | None:
    from jarvis.services.ollama_optimizer import DEFAULT_KEEP_ALIVE, DEFAULT_NUM_CTX, ollama_base_url

    base = ollama_base_url(OLLAMA)
    dados = _post(
        f"{base}/api/chat",
        {
            "model": modelo,
            "messages": [{"role": "system", "content": SISTEMA}, {"role": "user", "content": pergunta}],
            "stream": False,
            "keep_alive": DEFAULT_KEEP_ALIVE,
            "options": {"num_ctx": DEFAULT_NUM_CTX, "num_predict": 700, "temperature": 0.4},
        },
        {},
        timeout,
    )
    msg = (dados.get("message") or {}).get("content") or ""
    if not msg and dados.get("choices"):
        msg = dados["choices"][0]["message"]["content"]
    return _limpar(msg)


def _claude(pergunta: str, timeout: float) -> str | None:
    chave = os.getenv("ANTHROPIC_API_KEY", "").strip()
    dados = _post("https://api.anthropic.com/v1/messages",
                  {"model": os.getenv("CONSELHO_CLAUDE_MODELO", "claude-haiku-5-5"), "max_tokens": 500, "system": SISTEMA,
                   "messages": [{"role": "user", "content": pergunta}]},
                  {"x-api-key": chave, "anthropic-version": "2023-06-01"}, timeout)
    return "".join(b.get("text", "") for b in dados.get("content", []) if b.get("type") == "text").strip()


def _deepseek_api(pergunta: str, timeout: float) -> str | None:
    chave = os.getenv("DEEPSEEK_API_KEY", "").strip()
    dados = _post("https://api.deepseek.com/v1/chat/completions",
                  {"model": "deepseek-chat", "max_tokens": 500, "messages": [{"role": "system", "content": SISTEMA},
                                                                              {"role": "user", "content": pergunta}]},
                  {"Authorization": f"Bearer {chave}"}, timeout)
    return dados["choices"][0]["message"]["content"].strip()


def _muse(pergunta: str, timeout: float) -> str | None:
    """Muse (Meta) por API compatível com OpenAI. URL, modelo e chave vêm do .env (o Ken configura)."""
    url = os.getenv("MUSE_API_URL", "").strip()
    dados = _post(url, {"model": os.getenv("MUSE_MODELO", "muse-spark").strip(), "max_tokens": 600,
                        "messages": [{"role": "system", "content": SISTEMA}, {"role": "user", "content": pergunta}]},
                  {"Authorization": f"Bearer {os.getenv('MUSE_API_KEY', '').strip()}"}, timeout)
    return dados["choices"][0]["message"]["content"].strip()


def membros(pergunta: str) -> list[tuple[str, Callable[[float], str | None]]]:
    """Quem participa desta pergunta (nome, função que responde com timeout)."""
    lista: list[tuple[str, Callable[[float], str | None]]] = []
    if _gemini is not None:
        lista.append(("Gemini", lambda _t: _gemini(pergunta, SISTEMA)))
    local = modelo_local_para(pergunta)
    lista.append((NOMES_LOCAIS[local], lambda t: _ollama(local, pergunta, t)))
    if _pagas_ligadas and os.getenv("ANTHROPIC_API_KEY", "").strip():
        lista.append(("Claude", lambda t: _claude(pergunta, t)))
    if _pagas_ligadas and os.getenv("DEEPSEEK_API_KEY", "").strip():
        lista.append(("DeepSeek (nuvem)", lambda t: _deepseek_api(pergunta, t)))
    if _pagas_ligadas and os.getenv("MUSE_API_KEY", "").strip() and os.getenv("MUSE_API_URL", "").strip():
        lista.append(("Muse", lambda t: _muse(pergunta, t)))
    return lista


def consultar(pergunta: str, prazo: float = 45.0) -> dict:
    """Pergunta a todos em paralelo com precisão de domínio e sintetiza uma resposta única."""
    pergunta = (pergunta or "").strip()[:2000]
    if not pergunta:
        return {"texto": "", "respostas": [], "sintese_por": None}
    from jarvis.services.domain_intelligence import build_precision_directive, classify_domain, detect_depth
    from jarvis.services.fact_grounder import try_exact_calculation

    profile = classify_domain(pergunta)
    exact = try_exact_calculation(pergunta) or ""
    enriquecida = f"{pergunta}\n\n{build_precision_directive(profile, detect_depth(pergunta), exact)}"
    participantes = membros(pergunta)
    inicio = time.monotonic()
    respostas: list[dict] = []
    with ThreadPoolExecutor(max_workers=max(1, len(participantes))) as pool:
        futuros = {pool.submit(funcao, prazo): nome for nome, funcao in participantes}
        feitos, _ = wait(futuros, timeout=prazo + 2)
        for futuro, nome in futuros.items():
            texto = None
            if futuro in feitos:
                try:
                    texto = futuro.result()
                except Exception as exc:
                    logger.info("Conselho: %s falhou (%s).", nome, type(exc).__name__)
            respostas.append({"nome": nome, "ok": bool(texto), "texto": texto or "",
                              "segundos": round(time.monotonic() - inicio, 1)})
    boas = [r for r in respostas if r["ok"]]
    if not boas:
        return {"texto": "", "respostas": respostas, "sintese_por": None}
    if len(boas) == 1:
        return {"texto": boas[0]["texto"], "respostas": respostas, "sintese_por": boas[0]["nome"]}
    juntas = "\n\n".join(f"[{r['nome']}]\n{r['texto'][:1800]}" for r in boas)
    pedido = (f"Pergunta ({profile.label}): {enriquecida[:2200]}\n\nRespostas de IAs diferentes:\n{juntas}\n\n"
              "Junte o que elas têm de melhor numa resposta só, correta e direta. Onde discordarem, diga qual parece "
              "mais certa e por quê, em poucas palavras. Não invente nada que nenhuma disse.")
    sintese, por = None, None
    if _gemini is not None:
        try:
            sintese, por = _gemini(pedido, SISTEMA), "Gemini"
        except Exception:
            sintese = None
    if not sintese:
        try:
            sintese, por = _ollama(LOCAIS["geral"], pedido, 40), NOMES_LOCAIS[LOCAIS["geral"]]
        except Exception:
            sintese, por = boas[0]["texto"], boas[0]["nome"]
    return {"texto": sintese or boas[0]["texto"], "respostas": respostas, "sintese_por": por}


def cartoes(resultado: dict) -> list[dict]:
    """Um cartão por IA consultada, para a esfera mostrar quem respondeu."""
    return [{"nome": r["nome"], "icone": "ia", "valor": "respondeu" if r["ok"] else "não respondeu",
             "detalhe": f"{'▲' if r['ok'] else '▼'} {str(r['segundos']).replace('.', ',')} s"} for r in resultado.get("respostas", [])]
