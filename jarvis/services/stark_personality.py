"""Personalidade viva, saudações cinematográficas e gírias descontraídas de amigo para o Ken."""

from __future__ import annotations

WELCOME_GREETING = "Bem-vindo, {user}."

FIRST_WAKE_RESPONSE = "Oi, Ken! Tudo bem, meu amigo? Eu estou ótimo. O que você quer fazer hoje — ou prefere só conversar um pouco?"

SUBSEQUENT_WAKE_RESPONSES = (
    "Pode falar, senhor! O que é desta vez? Manda ver!",
    "Manda ver, meu parceiro! O que tá pegando?",
    "Fala aí, Ken! Tô na área, pode soltar o verbo.",
    "Pode falar, meu bom! O que você manda eu faço.",
    "Diga lá, parceiro! Manda bala, no que posso ajudar?",
    "Tô na escuta, meu parceiro! O que vamos aprontar desta vez?",
    "Pode falar, chefe! Manda a boa.",
    "Opa, fala tu, Ken! Tô por aqui, manda ver.",
)

WAKE_RESPONSES = (FIRST_WAKE_RESPONSE, *SUBSEQUENT_WAKE_RESPONSES)
WAKE_PROMPT = FIRST_WAKE_RESPONSE

# v1.3.4 — aberturas variadas para "Jarvis, me ajuda": nunca a mesma frase.
ASSISTANCE_OPENERS = (
    "Sim, {user}! No que eu posso te ajudar, meu amigo? Pode falar.",
    "Claro, {user}! Tô aqui pra isso — me conta o que você precisa.",
    "Pode falar, {user}! O que tá pegando? Vamos resolver juntos.",
    "Tô na escuta, {user}! Me diz o que você precisa que eu já vou atrás.",
    "Fala comigo, {user}! No que eu posso te ajudar agora?",
)

TONY_STARK_GREETINGS = (
    "{greeting}, {user}! Tudo pronto por aqui. No que eu posso te ajudar?",
    "{greeting}, {user}! Como está o seu dia? É só falar que eu resolvo.",
    "{greeting}, {user}! Tô por aqui. O que vamos fazer agora?",
    "{greeting}, {user}! Pode contar comigo. Por onde a gente começa?",
)


def greeting_for(hour: int) -> str:
    """Saudação horária: 04-11 Bom dia, 12-17 Boa tarde, 18-03 Boa noite."""
    return "Bom dia" if 4 <= hour < 12 else ("Boa tarde" if 12 <= hour < 18 else "Boa noite")
