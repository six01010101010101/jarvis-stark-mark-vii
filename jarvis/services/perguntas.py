"""Várias perguntas numa fala só (v1.7.0): separa e responde uma de cada vez, na ordem.

"Quanto está o dólar e a hora exata?" vira "quanto está o dólar" (comando de mercado) e "me diz a hora
exata" (comando de hora). Cada pedaço que tem comando próprio roda sozinho; os pedaços que vão para a IA
seguem juntos, na ordem, para ela não perder o contexto ("qual a capital da França e quantos habitantes ela
tem" é uma pergunta só para a IA, que responde as duas partes).

Só separa no " e " / vírgula quando o lado direito é claramente outra pergunta: começa com palavra de
pergunta ("qual", "quanto", "que horas"...) ou é assunto de outro comando. "Dólar e euro" continua junto
(o comando de mercado responde os dois); "cansado e triste" continua junto.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from jarvis.text_utils import normalize

MAX_PERGUNTAS = 8

# Fim de pergunta: sempre separa (os pedaços da IA voltam a se juntar depois).
_FORTES = re.compile(r"(\s*[?!;]+\s*|(?<=[^\d\s])\.\s+)")
# Ligações fracas: só separam quando o lado direito é outra pergunta.
_FRACOS = re.compile(r"(,\s*(?:e\s+)?(?:tamb[eé]m\s+)?|\s+e\s+(?:tamb[eé]m\s+|depois\s+|ainda\s+)?|\s+al[eé]m\s+disso,?\s+)", re.I)

_INICIOS = (
    "qual", "quais", "quanto", "quanta", "quantos", "quantas", "quando", "onde", "aonde", "como", "quem",
    "por que", "porque", "pq", "o que", "oque", "que horas", "que hora", "que dia", "em que", "sera que",
    "me diz", "me diga", "me fala", "me fale", "me conta", "me conte", "me mostra", "me mostre", "me lembra",
    "me explica", "me explique", "voce sabe", "sabe me dizer", "tem como", "pode me dizer",
    "abre", "abrir", "abra", "fecha", "fechar", "toca", "tocar", "pesquisa", "pesquise", "procura", "procure",
    "consulte", "consulta", "verifica", "verifique", "liga", "desliga", "cria", "crie",
)
# Para um assunto solto ("a hora exata", "a data", "o clima"): tenta como pergunta completa.
_COMPLETAR = ("me diz ", "qual ")

Achar = Callable[[str], Any]


def _comeca_com_pergunta(texto_normalizado: str) -> bool:
    return any(texto_normalizado == i or texto_normalizado.startswith(i + " ") for i in _INICIOS)


def _nome(comando: Any) -> str | None:
    return getattr(comando, "name", None) if comando is not None else None


def _completar(direita: str, achar: Achar) -> tuple[str, Any] | None:
    """'a hora exata' -> ('me diz a hora exata', <comando hora>)."""
    if len(normalize(direita).split()) > 4:
        return None
    for prefixo in _COMPLETAR:
        candidato = prefixo + direita
        comando = achar(candidato)
        if comando is not None:
            return candidato, comando
    return None


def _independente(esquerda: str, direita: str, achar: Achar) -> tuple[bool, str]:
    """O lado direito é outra pergunta? Devolve (separa?, texto do lado direito a usar)."""
    nd = normalize(direita)
    if not nd:
        return False, direita
    if _comeca_com_pergunta(nd):
        return True, direita
    ce, cd = _nome(achar(esquerda)), _nome(achar(direita))
    if cd is not None and cd != ce:
        return True, direita
    if cd is None and (ce is not None or _comeca_com_pergunta(normalize(esquerda))):
        completo = _completar(direita, achar)
        if completo is not None and _nome(completo[1]) != ce:
            return True, completo[0]
    return False, direita


# Perguntas coladas sem ligação nenhuma (o reconhecimento de voz não põe "?"):
# "que horas são qual é o valor do dólar". Só separa antes destas palavras, e só
# quando os dois lados são comandos diferentes.
_COLADOS = ("qual", "quais", "quanto", "quanta", "quantos", "quantas", "que horas", "que dia", "quando",
            "onde", "quem", "como esta", "como ta", "me diz", "me diga", "me fala", "me fale")


def _colados(trecho: str, achar: Achar) -> list[str]:
    """'que horas são qual é o valor do dólar' -> ['que horas são', 'qual é o valor do dólar']."""
    palavras = trecho.split()
    for k in range(2, len(palavras) - 1):
        direita_n = normalize(" ".join(palavras[k:]))
        if not any(direita_n.startswith(c + " ") for c in _COLADOS):
            continue
        esquerda, direita = " ".join(palavras[:k]), " ".join(palavras[k:])
        ce, cd = _nome(achar(esquerda)), _nome(achar(direita))
        if ce is not None and cd is not None and ce != cd:
            return [esquerda, *_colados(direita, achar)]
    return [trecho]


def _com_colados(ligacao: str, trecho: str, achar: Achar) -> list[tuple[str, str]]:
    partes = _colados(trecho.strip(), achar)
    return [(ligacao if i == 0 else "", parte.strip()) for i, parte in enumerate(partes)]


def dividir(texto: str, achar: Achar) -> list[str]:
    """Separa a fala em pedidos, na ordem. Pedaços sem comando (vão para a IA) ficam juntos."""
    texto = (texto or "").strip()
    if not texto:
        return []
    pedacos: list[tuple[str, str]] = []          # (ligação antes, texto)
    partes_fortes = _FORTES.split(texto)
    sep_forte = ""
    for i, frase in enumerate(partes_fortes):
        if i % 2 == 1:
            sep_forte = frase
            continue
        frase = frase.strip(" ,.")
        if not frase:
            continue
        partes = _FRACOS.split(frase)
        atual, ligacao = partes[0], sep_forte
        for j in range(1, len(partes) - 1, 2):
            sep, prox = partes[j], partes[j + 1]
            separa, prox_usado = _independente(atual, prox, achar)
            if separa:
                pedacos.extend(_com_colados(ligacao, atual, achar))
                atual, ligacao = prox_usado, sep
            else:
                atual = atual + sep + prox
        pedacos.extend(_com_colados(ligacao, atual, achar))
    pedacos = [(lig, t) for lig, t in pedacos if t]
    if len(pedacos) <= 1:
        return [texto]

    # Junta de novo os pedaços seguidos que vão para a IA (sem comando próprio).
    final: list[tuple[str, bool]] = []
    for ligacao, trecho in pedacos:
        tem_comando = achar(trecho) is not None
        if final and not tem_comando and not final[-1][1]:
            j = ligacao.strip()
            juncao = ", " if not j else (j + " " if j[0] in "?!;.," else f" {j} ")
            final[-1] = (f"{final[-1][0]}{juncao}{trecho}", False)
        else:
            final.append((trecho, tem_comando))
    if len(final) <= 1:
        return [texto]
    return [t for t, _ in final[:MAX_PERGUNTAS]]
