"""Atalhos de resposta rápida (v1.7.0): cotações e leads sem passar pela IA, com cartão na esfera."""

from __future__ import annotations

from jarvis.commands.registry import Command, CommandContext, Outcome
from jarvis.services import atalhos, esfera_bus


def _entregar(ctx: CommandContext, fala: str, cartoes: list, origem: str) -> Outcome:
    if cartoes:
        esfera_bus.publicar("cartoes", origem=origem, itens=cartoes)
    ctx.reply(fala)
    return Outcome.CONTINUE


def _mercado(ctx: CommandContext, utterance: str) -> Outcome:
    fala, cartoes = atalhos.responder_mercado(utterance)
    return _entregar(ctx, fala, cartoes, "mercado")


def _leads(ctx: CommandContext, utterance: str) -> Outcome:
    fala, cartoes = atalhos.responder_leads()
    return _entregar(ctx, fala, cartoes, "funil")


_GATILHOS_CONSELHO = (
    "consulte as ias", "consulta as ias", "pergunte as ias", "pergunta para as ias", "pergunte para todas as ias",
    "pergunta pra todas as ias", "conselho das ias", "conselho de ias", "opiniao das ias", "consulte todas as ias",
)


def _conselho(ctx: CommandContext, utterance: str) -> Outcome:
    from jarvis.services import conselho, persona
    from jarvis.text_utils import normalize
    texto = normalize(utterance)
    pergunta = utterance
    for g in sorted(_GATILHOS_CONSELHO, key=len, reverse=True):
        i = texto.find(g)
        if i >= 0:
            pergunta = texto[i + len(g):].strip(" ,.:?") or utterance
            break
    if hasattr(ctx.speaker, "say"):
        ctx.speaker.say(f"Consultando o conselho, {persona.tratamento()}.")
    resultado = conselho.consultar(pergunta)
    esfera_bus.publicar("cartoes", origem="conselho", itens=conselho.cartoes(resultado))
    if not resultado["texto"]:
        ctx.reply(f"Nenhuma IA do conselho respondeu agora, {persona.tratamento()}.")
        return Outcome.CONTINUE
    # A síntese vem longa: passa pelo estilo de fala (duas frases) antes de falar.
    curta = resultado["texto"]
    answers = getattr(ctx, "answers", None)
    if answers is not None and hasattr(answers, "ask") and len(curta) > 260:
        try:
            curta = answers.ask(f"Resuma para falar em voz alta, mantendo a conclusão: {curta}") or curta
        except Exception:
            pass
    ctx.reply(curta)
    return Outcome.CONTINUE


def atalhos_commands() -> list[Command]:
    return [
        Command("mercado", (
            "dolar", "dolar hoje", "cotacao do dolar", "euro", "cotacao do euro", "bitcoin", "ibovespa", "bovespa",
            "bolsa de valores", "como esta a bolsa", "como ta a bolsa", "a bolsa hoje", "nasdaq", "sp 500", "s p 500",
            "mercado financeiro", "como esta o mercado", "cotacoes", "cotacao",
        ), _mercado),
        Command("conselho_ias", _GATILHOS_CONSELHO, _conselho),
        Command("leads_funil", (
            "leads", "quantos leads", "como estao os leads", "funil de vendas", "funil do whatsapp", "meus leads",
        ), _leads),
    ]
