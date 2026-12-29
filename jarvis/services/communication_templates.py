"""Catálogo de falas naturais do J.A.R.V.I.S. para entrada, conversa e despedida."""

from __future__ import annotations

ENTRY_OPENERS_AMIGO: dict[str, tuple[str, ...]] = {
    "Bom dia": (
        "Bom dia, {t}! Tudo pronto por aqui.",
        "Bom dia, {t}! Sistemas no ar e prontos por aqui.",
    ),
    "Boa tarde": (
        "Boa tarde, {t}! Tudo em ordem por aqui.",
        "Boa tarde, {t}! Sistemas prontos por aqui pro resto do dia.",
    ),
    "Boa noite": (
        "Boa noite, {t}! Tudo tranquilo e pronto por aqui.",
        "Boa noite, {t}! Tô na escuta por aqui.",
    ),
}

ENTRY_OPENERS_JARVIS: tuple[str, ...] = (
    "{saudacao}, {t}. Tudo pronto por aqui.",
    "{saudacao}, {t}. Sistemas em ordem por aqui.",
)

ENTRY_INVITES: tuple[str, ...] = (
    "Por onde a gente começa?",
    "O que temos pra agora?",
    "É só falar quando precisar.",
)

PRESENCE_AMIGO: dict[str, tuple[str, ...]] = {
    "presenca": (
        "Sempre por aqui, {t}. Tudo online e pronto pro que você precisar.",
        "Tô na escuta, {t}! Sistemas online e prontos.",
    ),
    "acorda": (
        "De volta à ativa, {t}! Tudo calibrado e pronto por aqui.",
        "Tô ligado, {t}! Pode mandar o que precisar.",
    ),
    "dia": (
        "Bom dia, {t}! Espero que tenha descansado bem. Por onde a gente começa?",
        "Bom dia, {t}! Tudo pronto por aqui pra começar o dia com tudo.",
    ),
    "tarde": (
        "Boa tarde, {t}! Como tá indo a sua tarde até agora?",
        "Boa tarde, {t}! Tudo em ordem por aqui — o que manda?",
    ),
    "noite": (
        "Boa noite, {t}! Como foi o seu dia? Tô por aqui pro que precisar.",
        "Boa noite, {t}! Tudo tranquilo por aqui — o que temos pra esta noite?",
    ),
    "bem_estar": (
        "Tudo ótimo por aqui, {t}! Sistemas estáveis e prontos. E com você, como tá o dia?",
        "Tô excelente, {t}! Sempre bom conversar com você. Como tão as coisas por aí?",
    ),
    "ajuda": (
        "Claro, {t}! Me conta o que você precisa que eu já vou atrás.",
        "Tô aqui pra isso, {t}. Pode falar o que precisa.",
    ),
}

FAREWELL_DAY: tuple[str, ...] = (
    "Combinado, {t}. Bom trabalho — quando precisar, é só chamar.",
    "Beleza, {t}. Qualquer coisa, tô por aqui.",
    "Até mais, {t}. Sigo de plantão se precisar.",
)

FAREWELL_NIGHT: tuple[str, ...] = (
    "Combinado, {t}. Bom descanso — quando precisar, é só chamar.",
    "Até logo, {t}. Descansa bem, qualquer coisa tô por aqui.",
    "Fechado, {t}. Boa noite e até mais.",
)

OFFLINE_FALLBACKS: tuple[str, ...] = (
    "Peguei a ideia, {t}, mas me conta um pouco mais sobre \"{u}\" pra eu te ajudar melhor.",
    "Sobre \"{u}\": me dá um pouquinho mais de contexto, {t}, que eu já acompanho você.",
    "Tô contigo nisso, {t}. Me explica um detalhe a mais sobre \"{u}\"?",
)
