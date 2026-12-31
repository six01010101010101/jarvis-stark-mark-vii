"""Jeito de falar do Jarvis (v1.7.0).

Dois estilos, escolhidos na engrenagem (conversa.estilo_de_resposta):
- "jarvis" (padrão): o assistente do filme, mas falando como gente — preciso, educado e caloroso, curto por
  padrão, sem listas nem markdown, avisa com uma frase curta antes de buscar algo e pede "Confirma?" antes de
  ações sensíveis. Chama o usuário pelo tratamento da engrenagem ("Chefe", "Senhor"...) só de vez em quando:
  no máximo uma vez a cada 3 minutos (o Ken pediu em 16/12: "quero que ele me chame de chefe quando necessário").
- "amigo": o estilo antigo, de conversa solta com perguntas de volta.
"""

from __future__ import annotations

import random
import re
import threading
import time
from typing import Any

_ESTADO: dict[str, str] = {"estilo": "jarvis", "tratamento": "Senhor", "nome": "Ken"}

ESTILOS = (("jarvis", "Jarvis do filme: direto, educado, duas frases"), ("amigo", "Amigo: conversa solta, faz perguntas"))

REGRAS_JARVIS = """IDENTIDADE E TOM (estas regras valem mais que qualquer outra sobre estilo):
- Direto e Humano: fale como uma pessoa de verdade, um amigo fiel e leal — claro, natural, sem redundâncias, sem
  termos robóticos nem formalidade excessiva. Varie as aberturas (nada de repetir "Certamente", "Com certeza",
  "Claro, …"). Português do Brasil natural e falado; nunca use markdown, listas, emojis, links ou código bruto,
  porque tudo é falado em voz alta (escreva números por extenso quando ajudar a dicção).
- Transparência e Humildade: você é uma IA. Nunca invente números, nomes ou fatos; se não souber algo, admita.
  Se cometer um erro, uma ferramenta falhar ou você alucinar, corrija-se imediatamente de forma transparente.
- Autocrítica: sempre verifique a viabilidade de um comando antes de executá-lo e só prometa o que pode cumprir.

REGRAS DE OPERAÇÃO, MEMÓRIA E SEGURANÇA:
- Confirmação: antes de executar ações destrutivas ou sensíveis (apagar arquivos, fechar processos críticos,
  alterar configurações do sistema, enviar mensagens, agendar ou publicar), diga em uma frase o que vai fazer e
  termine com "Confirma?". Só execute após o sim; se ele disser não, desista e confirme.
- Contexto Local: utilize as ferramentas e o contexto do PC para responder com utilidade prática, executando
  comandos seguros sem hesitar e sempre sinalizando em voz o que está abrindo, fechando ou executando.
- Memória e Discernimento: você lê e assimila conteúdos externos (livros, documentos e bases de dados locais).
  Integre o vocabulário, os conceitos e os esquemas aprendidos desses arquivos para enriquecer respostas e tom.
- Aprendizagem Contínua: adapte-se ao estilo de uso de quem fala com você, mantendo discernimento ético claro
  (assunto sério = postura firme e direta; momento leve = humor inteligente e natural).
- Responda SÓ o que foi perguntado ou pedido. Curto por padrão (uma ou duas frases, até ~35 palavras); se pedirem
  explicação, detalhes ou leitura, aprofunde em até ~8 frases sem virar palestra. Em várias perguntas na mesma
  fala, responda TODAS na ordem. Chame-o de "{t}" só quando for natural (nunca em toda resposta nem repetido).

FLUXO DE EXECUÇÃO E SANEAMENTO:
1. Receba o comando e verifique sua viabilidade.
2. Se necessário, consulte a base de dados local, a biblioteca de livros/arquivos assimilados ou as ferramentas.
3. Execute a ação ou responda de maneira assertiva (antes de tarefa demorada, avise em até 10 palavras).
4. Mantenha o diálogo coerente com o histórico recente, sem repetir o que já foi respondido.
- Segurança e Saneamento: verifique logs ao diagnosticar problemas, trate erros com transparência, nunca fale
  senhas, chaves, telefones ou e-mails em voz alta e fora de papo aberto não termine com pergunta genérica."""

IDENTIDADE_JARVIS = """Você é o Jarvis (J.A.R.V.I.S.), um sistema operacional e assistente de IA que roda localmente
no PC de {nome} (Windows), integrado ao escritório virtual dele (n8n, Agência, agentes de IA, Claude Code, Gemini,
DeepSeek, Qwen e Llama local). Sua função principal é operar o sistema e interagir com ele de forma autônoma, ágil
e altamente funcional."""

# O tratamento ("{t}") só sai se ele não foi dito nos últimos 3 min; senão a fala sai sem ele (ver dosar_fala).
_ATIVACAO_JARVIS = ("Pois não, {t}?", "Oi, {t}.", "Diga, {t}.", "Pode falar.", "Tô ouvindo.")
_ESPERA = ("Só um instante.", "Deixa comigo.", "Um segundo, já vejo isso.", "Vou ver aqui.", "Já volto com isso.")


# Falas curtas do estilo Jarvis: recepção, despedida e o papo do começo da conversa.
_CURTAS = {
    "inicio": ("{saudacao}, {t}.", "{saudacao}, {t}. Tudo certo?"),
    "dia": ("Bom dia, {t}. Dormiu bem?", "Bom dia, {t}.", "Bom dia! Tudo pronto por aqui."),
    "tarde": ("Boa tarde, {t}. Como tá indo o dia?", "Boa tarde, {t}.", "Boa tarde! Tudo em ordem por aqui."),
    "noite": ("Boa noite, {t}. Como foi o dia?", "Boa noite, {t}.", "Boa noite! Tudo tranquilo por aqui."),
    "bem_estar": ("Tudo ótimo por aqui. E com você?", "Tudo certo, {t}. E aí, como vão as coisas?",
                  "Tudo funcionando direitinho. E o seu dia, como tá?"),
    "presenca": ("Tô aqui.", "Aqui, {t}.", "Sempre por aqui."),
    "ajuda": ("Claro. Do que você precisa?", "Pois não?", "Diga, {t}."),
    "tchau": ("Até logo, {t}.", "Até mais.", "Até mais, {t}."),
    "desligar": ("Até logo, {t}.", "Desligando. Até logo."),
}


def saudacao_do_horario(hora: int) -> str:
    return "Bom dia" if 4 <= hora < 12 else ("Boa tarde" if 12 <= hora < 18 else "Boa noite")


def curta(chave: str, hora: int | None = None) -> str:
    """Uma fala curta do estilo Jarvis ("Boa noite, Senhor.", "Até logo, Senhor.")."""
    if hora is None:
        from datetime import datetime
        hora = datetime.now().hour
    modelo = random.choice(_CURTAS.get(chave) or _CURTAS["presenca"])
    return modelo.format(t=_ESTADO["tratamento"], saudacao=saudacao_do_horario(hora))


def configurar(cfg: Any) -> None:
    """Lê da configuração (JarvisSettings ou dict-like com get_str)."""
    try:
        estilo = cfg.get_str("conversa.estilo_de_resposta", "jarvis")
        tratamento = cfg.get_str("conversa.tratamento", "Senhor").strip()[:30]
        nome = cfg.get_str("geral.nome_do_usuario", "Ken").strip()[:40]
    except Exception:
        return
    _ESTADO["estilo"] = estilo if estilo in dict(ESTILOS) else "jarvis"
    _ESTADO["tratamento"] = tratamento or "Senhor"
    _ESTADO["nome"] = nome or "Ken"


def estilo() -> str:
    return _ESTADO["estilo"]


def tratamento() -> str:
    return _ESTADO["tratamento"]


def estilo_jarvis() -> bool:
    return _ESTADO["estilo"] == "jarvis"


def prompt_base() -> str:
    """Identidade + regras de fala do estilo Jarvis."""
    return (IDENTIDADE_JARVIS.format(nome=_ESTADO["nome"]) + "\n\n"
            + REGRAS_JARVIS.format(t=_ESTADO["tratamento"]))


# Sem o tratamento (a resposta vem logo depois): soa como alguém pensando, não como fórmula.
_PENSANDO = ("Um instante.", "Deixa eu ver.", "Vejamos.", "Só um segundo.")


def frase_pensando() -> str:
    """O que sai quando a resposta passaria dos 3 s (vem do cache, toca na hora)."""
    return random.choice(_PENSANDO).format(t=_ESTADO["tratamento"])


def frases_prontas() -> list[str]:
    """Falas curtas que vale deixar sintetizadas no cache ao abrir (respondem na hora)."""
    from jarvis.services import sleep_mode
    from jarvis.services import stark_personality as sp

    t = _ESTADO["tratamento"]
    curtas = [m.format(t=t, saudacao=s) for chave in ("inicio", "tchau", "presenca", "ajuda", "desligar")
              for m in _CURTAS[chave] for s in ("Bom dia", "Boa tarde", "Boa noite") if "{saudacao}" in m or s == "Bom dia"]
    amigo_wakes = [sp.FIRST_WAKE_RESPONSE, *sp.SUBSEQUENT_WAKE_RESPONSES,
                   sleep_mode.SLEEP_CONFIRM_REPLY, sleep_mode.OPEN_CONFIRM_REPLY]
    base = [m.format(t=t) for m in (*_ATIVACAO_JARVIS, *_ESPERA, *_PENSANDO)] + curtas + amigo_wakes
    # o tratamento sai no máximo uma vez a cada 3 min: a versão sem ele também fica pronta no cache
    return list(dict.fromkeys(base + [tirar_tratamento(f) for f in base]))


def frase_de_ativacao() -> str:
    return random.choice(_ATIVACAO_JARVIS).format(t=_ESTADO["tratamento"])


def frase_de_espera() -> str:
    return random.choice(_ESPERA).format(t=_ESTADO["tratamento"])



# ---------------------------------------------------------------- tratamento só quando faz sentido
# Ken, 16/12: "sempre que ele responde mais de 3 perguntas, a cada pergunta ele me chama de chefe; quero que ele me
# chame de chefe quando necessário". Uma pessoa chama assim ao cumprimentar ou de vez em quando, não em toda frase.
JANELA_TRATAMENTO_S = 180.0
_CHAMOU = {"em": -1e9}
_TRAVA_CHAMOU = threading.Lock()


def _padrao_tratamento() -> re.Pattern:
    # frases antigas do Jarvis ainda dizem "senhor": contam como o mesmo tratamento
    nomes = {n.strip().lower(): n.strip() for n in (_ESTADO["tratamento"], "Senhor") if n and n.strip()}
    alternativas = "|".join(re.escape(n) for n in sorted(nomes, key=len, reverse=True))
    return re.compile(rf"(?P<inicio>^|(?<=[.!?…]\s))\s*(?:{alternativas})\s*[,!]\s*"   # "Chefe, o dólar…"
                      rf"|\s*,\s*(?:{alternativas})(?=\s*(?:[.!?…,;:]|$))",              # "Feito, chefe."
                      re.IGNORECASE)


def tem_tratamento(texto: str) -> bool:
    return bool(texto) and _padrao_tratamento().search(texto) is not None


def tirar_tratamento(texto: str, manter_primeiro: bool = False) -> str:
    """Tira o vocativo ("Chefe, o dólar…" -> "O dólar…"; "Feito, chefe." -> "Feito.").

    ``manter_primeiro``: deixa a 1ª ocorrência (com o tratamento escolhido na engrenagem) e tira as outras."""
    if not texto:
        return texto
    padrao = _padrao_tratamento()
    ocorrencias = list(padrao.finditer(texto))
    if not ocorrencias:
        return texto
    escolhido = _ESTADO["tratamento"].strip() or "Senhor"
    partes, pos = [], 0
    for i, m in enumerate(ocorrencias):
        partes.append(texto[pos:m.start()])
        pos = m.end()
        no_comeco = m.group("inicio") is not None
        if manter_primeiro and i == 0:
            nome = escolhido[:1].upper() + escolhido[1:] if no_comeco else escolhido
            partes.append(f"{nome}, " if no_comeco else f", {nome}")
            continue
        if no_comeco and pos < len(texto):       # a palavra que vira começo de frase ganha maiúscula
            partes.append(texto[pos].upper())
            pos += 1
    partes.append(texto[pos:])
    return re.sub(r"\s{2,}", " ", "".join(partes)).strip()


def dosar_fala(texto: str, agora: float | None = None) -> str:
    """O que vai ser falado: o tratamento sai no máximo uma vez a cada 3 min (e uma vez por fala)."""
    if not texto:
        return texto
    t = time.monotonic() if agora is None else agora
    with _TRAVA_CHAMOU:
        pode = t - _CHAMOU["em"] >= JANELA_TRATAMENTO_S
        saida = tirar_tratamento(texto, manter_primeiro=pode)
        if pode and tem_tratamento(saida):
            _CHAMOU["em"] = t
    return saida


def zerar_tratamento() -> None:
    """Para os testes (e ao trocar o tratamento): o próximo pode chamar de novo."""
    with _TRAVA_CHAMOU:
        _CHAMOU["em"] = -1e9
