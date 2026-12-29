"""Atalhos de resposta rápida (v1.7.0) — a "pré-busca" do protótipo.

Pergunta frequente não precisa passar pela IA: o dado é buscado direto (fontes grátis, sem chave),
a resposta sai pronta em ~1 s e a tela da esfera mostra um cartão com o número.
- mercado: dólar, euro, bitcoin (AwesomeAPI) e Ibovespa, S&P 500, Nasdaq (Yahoo Finance)
- funil: leads do WhatsApp comercial (Agência, só neste PC)
"""

from __future__ import annotations

import json
import logging
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any

from jarvis.text_utils import normalize

logger = logging.getLogger(__name__)
AGENTE = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Jarvis/1.7"
_cache: dict[str, tuple[float, Any]] = {}
CACHE_SEGUNDOS = 60

ATIVOS = {
    "dolar": {"nome": "Dólar", "fonte": "moeda", "codigo": "USDBRL", "icone": "moeda"},
    "euro": {"nome": "Euro", "fonte": "moeda", "codigo": "EURBRL", "icone": "moeda"},
    "bitcoin": {"nome": "Bitcoin", "fonte": "moeda", "codigo": "BTCBRL", "icone": "cripto"},
    "ibovespa": {"nome": "Ibovespa", "fonte": "bolsa", "codigo": "^BVSP", "icone": "bolsa"},
    "sp500": {"nome": "S&P 500", "fonte": "bolsa", "codigo": "^GSPC", "icone": "bolsa"},
    "nasdaq": {"nome": "Nasdaq", "fonte": "bolsa", "codigo": "^IXIC", "icone": "bolsa"},
}
PALAVRAS = [
    ("dolar", ("dolar", "dolares", "usd")), ("euro", ("euro", "euros")), ("bitcoin", ("bitcoin", "btc")),
    ("ibovespa", ("ibovespa", "bovespa", "bolsa", "b3")), ("sp500", ("s p 500", "sp 500", "sp500", "s&p")),
    ("nasdaq", ("nasdaq",)),
]


def _json(url: str, timeout: float = 4.0) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": AGENTE, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _guardado(chave: str, buscar) -> Any:
    agora = time.time()
    if chave in _cache and agora - _cache[chave][0] < CACHE_SEGUNDOS:
        return _cache[chave][1]
    valor = buscar()
    _cache[chave] = (agora, valor)
    return valor


def _moedas() -> dict[str, dict[str, float]]:
    def buscar() -> dict[str, dict[str, float]]:
        d = _json("https://economia.awesomeapi.com.br/json/last/USD-BRL,EUR-BRL,BTC-BRL")
        return {k: {"preco": float(v["bid"]), "variacao": float(v.get("pctChange") or 0)} for k, v in d.items()}
    return _guardado("moedas", buscar)


def _bolsa(codigo: str) -> dict[str, float]:
    def buscar() -> dict[str, float]:
        alvo = urllib.parse.quote(codigo, safe="")
        d = _json(f"https://query1.finance.yahoo.com/v8/finance/chart/{alvo}?range=1d&interval=1d")
        meta = d["chart"]["result"][0]["meta"]
        preco = float(meta["regularMarketPrice"])
        anterior = float(meta.get("chartPreviousClose") or meta.get("previousClose") or preco)
        return {"preco": preco, "variacao": (preco / anterior - 1) * 100 if anterior else 0.0}
    return _guardado(codigo, buscar)


def _num(valor: float, casas: int = 2) -> str:
    return f"{valor:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def cotacao(chave: str) -> dict[str, Any]:
    info = ATIVOS[chave]
    dado = _moedas()[info["codigo"]] if info["fonte"] == "moeda" else _bolsa(info["codigo"])
    preco, var = dado["preco"], dado["variacao"]
    if info["fonte"] == "moeda":
        valor = f"R$ {_num(preco, 0 if preco >= 1000 else 2)}"
    else:
        valor = f"{_num(preco, 0)} pontos"
    sentido = "subindo" if var > 0.005 else "caindo" if var < -0.005 else "estável"
    return {"chave": chave, "nome": info["nome"], "icone": info["icone"], "valor": valor, "variacao": var,
            "sentido": sentido, "detalhe": f"{'▲' if var > 0.005 else '▼' if var < -0.005 else '■'} {_num(abs(var))}% hoje"}


def quais_ativos(pergunta: str) -> list[str]:
    texto = f" {normalize(pergunta).replace('&', ' ')} "
    achados = [chave for chave, palavras in PALAVRAS if any(f" {p} " in texto for p in palavras)]
    if not achados and any(p in texto for p in (" mercado ", " cotacoes ", " cotacao ", " bolsas ")):
        achados = ["dolar", "ibovespa", "bitcoin"]
    return achados


def responder_mercado(pergunta: str) -> tuple[str, list[dict[str, Any]]]:
    ativos = quais_ativos(pergunta) or ["dolar", "ibovespa", "bitcoin"]
    with ThreadPoolExecutor(max_workers=4) as ex:
        futuros = {a: ex.submit(cotacao, a) for a in ativos}
    cartoes, frases = [], []
    for a, f in futuros.items():
        try:
            c = f.result()
        except Exception as exc:
            logger.info("Cotação de %s indisponível: %s", a, exc)
            continue
        cartoes.append(c)
        artigo = "o" if a in ("dolar", "euro", "bitcoin", "ibovespa", "sp500") else "a"
        nome = c["nome"].lower() if ATIVOS[a]["fonte"] == "moeda" else c["nome"]
        if c["sentido"] == "estável":
            frases.append(f"{artigo} {nome} está em {c['valor']}, estável hoje")
        else:
            frases.append(f"{artigo} {nome} está em {c['valor']}, {c['sentido']} {_num(abs(c['variacao']))}% hoje")
    if not frases:
        return "Não consegui buscar as cotações agora. Tenta de novo em instantes.", []
    fala = frases[0] if len(frases) == 1 else "; ".join(frases[:-1]) + " e " + frases[-1]
    return fala[0].upper() + fala[1:] + ".", cartoes


def responder_leads(agencia: str = "http://127.0.0.1:5680") -> tuple[str, list[dict[str, Any]]]:
    try:
        leads = _json(f"{agencia}/funil/leads", timeout=3)
    except Exception:
        return "A Agência não respondeu agora, então não consigo ver os leads.", []
    hoje = datetime.now().strftime("%Y-%m-%d")
    total = len(leads)
    de_hoje = sum(1 for l in leads if str(l.get("atualizado", "")).startswith(hoje))
    quentes = sum(1 for l in leads if int(l.get("pontos") or 0) >= 50 and l.get("etapa") not in ("cliente", "pos_venda", "saiu"))
    clientes = sum(1 for l in leads if l.get("etapa") in ("cliente", "pos_venda"))
    cartoes = [{"chave": "leads", "nome": "Leads", "icone": "funil", "valor": str(total), "detalhe": f"{de_hoje} falaram hoje"},
               {"chave": "quentes", "nome": "Quentes", "icone": "funil", "valor": str(quentes), "detalhe": f"{clientes} já são clientes"}]
    if total == 0:
        return "Ainda não chegou nenhum lead no WhatsApp comercial.", cartoes
    return (f"Você tem {total} {'lead' if total == 1 else 'leads'}: {de_hoje} falaram hoje, "
            f"{quentes} {'está quente' if quentes == 1 else 'estão quentes'} e {clientes} já "
            f"{'é cliente' if clientes == 1 else 'são clientes'}."), cartoes
