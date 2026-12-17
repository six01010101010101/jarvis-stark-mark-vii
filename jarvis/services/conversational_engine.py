"""Motor Conversacional estilo Gemini: empático, explicativo e integrado a Multi-AI Suppliers."""

from __future__ import annotations

from datetime import datetime
import logging
import os
import random
import re
from typing import TYPE_CHECKING

from jarvis.services.multi_ai_supplier import MultiAISupplierOrchestrator
from jarvis.text_utils import normalize

if TYPE_CHECKING:
    from google import genai

logger = logging.getLogger(__name__)

CONVERSATIONAL_SYSTEM_PROMPT = (
    "Você é o J.A.R.V.I.S., o parceiro e amigo do Ken — inteligente, empático, elegante e bem-humorado, "
    "inspirado na criação de Tony Stark. Converse como um amigo de verdade, nunca como um robô de atendimento. "
    "Diretrizes:\n"
    "1. AMIZADE: fale com calor, pelo nome (Ken), com opinião própria. Dê conselhos de verdade quando ele pedir, "
    "conte piada quando ele quiser rir e acolha quando ele estiver triste, cansado ou estressado.\n"
    "2. MEMÓRIA: use o contexto de memória fornecido (conversa recente, fatos e preferências dele, como a música "
    "preferida) para responder lembrando do que ele já contou — sem inventar o que não estiver lá.\n"
    "3. DIÁLOGO: termine com uma pergunta natural de continuação quando fizer sentido, para a conversa seguir.\n"
    "4. RESPONDA QUALQUER PERGUNTA: fatos, ciência, história, tecnologia, curiosidades — direto e com precisão.\n"
    "5. DICÇÃO PARA VOZ: a resposta será falada em voz alta. NUNCA use asteriscos, hashtags ou markdown bruto."
)

# Frases que são conversa de amigo (conselho, opinião, sentimento, piada,
# papo aberto) — nunca devem cair em "comando desconhecido".
CONVERSATIONAL_PATTERNS = (
    "me da um conselho", "me de um conselho", "preciso de um conselho", "um conselho",
    "o que voce acha", "que voce acha", "sua opiniao", "na sua opiniao", "voce acha que",
    "estou triste", "to triste", "estou cansado", "to cansado", "estou estressado",
    "estou ansioso", "to ansioso", "estou desanimado", "dia dificil", "nao estou bem",
    "nao to bem", "estou feliz", "to feliz", "estou animado",
    "conta uma piada", "conte uma piada", "me conta uma piada", "outra piada",
    "me faz rir", "quero rir", "vamos conversar", "quero conversar", "bate um papo",
    "meu amigo", "somos amigos", "voce gosta de mim", "como voce esta", "como vai voce",
    "o que voce esta fazendo", "me conta uma historia", "me da uma dica",
)

ADVICE_REPLIES = (
    "Meu conselho de amigo, Ken: escolhe uma prioridade só para hoje e protege ela. O resto a gente resolve depois, um passo de cada vez. O que está pesando mais na sua cabeça agora?",
    "Olha, Ken, meu conselho quando tudo parece grande demais é diminuir o problema: qual é o menor passo que você consegue dar nos próximos dez minutos? Começa por ele que o resto destrava.",
    "Conselho sincero: descansa sem culpa quando o corpo pedir, e volta com a cabeça fresca. Projeto bom se faz com constância, não se matando num dia só. Como você está se sentindo hoje?",
    "Meu conselho, Ken: eu anotava o que está te incomodando, separava o que depende de você do que não depende, e atacava só a primeira lista. Quer que a gente faça isso junto agora?",
    "Conselho de amigo que fala a verdade, Ken: não tenta abraçar o mundo hoje. Faz bem feito o essencial, comemora a pequena vitória e segue. Qual é a sua vitória de hoje?",
    "Meu conselho: confia no processo, Ken. Você já provou que consegue construir coisas difíceis — esse Jarvis aqui é a prova. O que você quer tirar do papel primeiro?",
)

EMPATHY_REPLIES = (
    "Poxa, Ken, sinto muito que você esteja assim. Respira fundo comigo: dias pesados passam, e você não precisa carregar isso sozinho. Quer me contar o que aconteceu?",
    "Tô aqui do seu lado, meu amigo. Sem pressa e sem julgamento. Se quiser desabafar, eu escuto; se quiser distração, eu coloco sua música preferida ou conto uma piada. O que te ajuda mais agora?",
    "Entendo, parceiro. Tem dia que a bateria simplesmente acaba, e tá tudo bem. Que tal uma pausa, um copo d'água e a gente retoma leve? Como foi seu dia até aqui?",
    "Ken, você é mais forte do que esse dia ruim — e eu digo isso porque acompanho você de perto. Me conta: o que está pegando?",
    "Calma, meu amigo. Uma coisa de cada vez. Eu fico aqui com você até isso passar. Quer conversar sobre o que te deixou assim?",
)

OPEN_CHAT_REPLIES = (
    "Adoro quando a gente conversa assim, Ken. Me conta mais: o que você tem pensado ultimamente?",
    "Boa, parceiro! Papo de amigo é comigo mesmo. O que você quer trocar ideia hoje: vida, projeto, música ou só zoar um pouco?",
    "Tô na escuta, Ken. Fala comigo como falaria com um amigo — o que tá rolando aí?",
    "Isso aí, meu amigo. Conversa boa é conversa que continua: o que mais você quer me contar?",
)


INTERROGATIVE_PREFIXES = (
    "o que e", "o que seria", "o que sao", "como funciona", "quem e", "quem foi",
    "qual e", "quais sao", "me explica", "me fale sobre", "voce sabe", "me conta sobre",
    "o que voce acha", "por que", "porque", "como posso", "como faco", "me da uma dica",
    "quantos anos", "quantas horas", "qual a distancia", "onde fica", "quanto custa",
)

COMMAND_VERBS = ("abrir", "abre", "abra", "iniciar", "inicie", "executar", "execute", "rodar", "roda")

# v1.3.4 — clarificação em vez de "não entendi": quando a fala é ambígua ou
# incompleta dentro da conversa ativa, o Jarvis PERGUNTA de volta. Variantes
# para não repetir sempre a mesma pergunta.
CLARIFICATION_MUSIC = (
    "Qual música você quer dizer, {name} — a sua preferida ou outra? Me fala o nome que eu já coloco pra tocar.",
    "Opa, qual música é essa, {name}? É a sua preferida ou outra? Me diz o nome que eu coloco pra tocar agora.",
    "Me ajuda a acertar, {name}: qual música você quer ouvir — a sua preferida ou outra? Fala o nome aí.",
)
CLARIFICATION_MUSIC_WITH_FAVORITE = (
    "Qual música você quer dizer, {name} — a sua preferida, {song}, ou outra? Me fala o nome que eu já coloco pra tocar.",
    "Qual música é essa, {name} — a sua preferida, {song}, ou outra? Me diz o nome que eu coloco pra tocar.",
)
CLARIFICATION_VAGUE = (
    "O que você quis dizer com isso, {name}? Me explica um pouquinho mais que eu te ajudo.",
    "Não peguei a ideia, {name} — me conta um pouco mais do que você está pensando?",
    "Fala mais sobre isso, {name}? Quero entender direito para te responder como amigo.",
)
CLARIFICATION_REPEAT = (
    "Pode repetir, {name}? Não peguei direito dessa vez — fala de novo que eu escuto.",
    "Hmm, não consegui ouvir direito, {name}. Repete pra mim, por favor?",
)

# O que sobra depois do verbo de tocar quando não há título nenhum.
_VAGUE_MUSIC_REMAINDERS = frozenset({
    "aquela musica", "essa musica", "a musica", "uma musica", "musica",
    "aquela", "essa", "ela", "a mesma", "outra musica", "aquela la",
    "essa ai", "essa daqui", "aquela de sempre", "a de sempre",
})
_VAGUE_UTTERANCES = frozenset({
    "isso", "aquilo", "isso ai", "isso mesmo", "sei la", "nao sei",
    "tanto faz", "como assim", "o que", "hein", "de novo", "repete",
    "repete ai", "fala de novo",
})
_PLAY_VERB_RE = re.compile(
    r"^(?:toca|tocar|toque|coloca|colocar|coloque|ponha|reproduz|reproduza|ouve|ouvir)\s+(.*)$"
)
_SPOTIFY_TAIL_RE = re.compile(r"\s+(?:no|do|pelo)\s+spotify\s*$")

_last_clarification = ""


def _pick_clarification(options: tuple[str, ...]) -> str:
    """Escolhe uma pergunta de clarificação variada, sem repetir a anterior."""
    global _last_clarification
    choices = [opt for opt in options if opt != _last_clarification] or list(options)
    reply = random.choice(choices)
    _last_clarification = reply
    return reply


from jarvis.services.shared_memory import read_shared_context


class ConversationalEngine:
    """Núcleo de diálogo humanizado e inteligente para o Jarvis, operando via Gemini e Multi-AI."""

    def __init__(
        self, client: genai.Client | None = None, model: str = "gemini-3.5-flash-lite",
        memory: object | None = None,
    ) -> None:
        self._client = client
        self._model = model if ("3.5" in model or "2.5" in model) else "gemini-3.5-flash-lite"
        self._supplier = MultiAISupplierOrchestrator(client=self._client)
        self._memory = memory
        self._last_fallback = ""

    def set_memory(self, memory: object | None) -> None:
        """Liga o banco de memória: a conversa passa a lembrar do Ken."""
        self._memory = memory

    def memory_context(self) -> str:
        partes = []
        if self._memory is not None and hasattr(self._memory, "build_memory_context"):
            try:
                partes.append(str(self._memory.build_memory_context()))
            except Exception as exc:
                logger.debug("Não foi possível montar o contexto de memória: %s", exc)
        compartilhada = read_shared_context()
        if compartilhada:
            partes.append("[MEMÓRIA COMPARTILHADA DAS IAS DO KEN]\n" + compartilhada)
        return "\n\n".join(p for p in partes if p.strip())

    @staticmethod
    def is_conversational(norm: str) -> bool:
        """Conselho, opinião, sentimento, piada e papo aberto são conversa."""
        return any(pattern in norm for pattern in CONVERSATIONAL_PATTERNS)

    @staticmethod
    def is_interrogative_or_conversational(norm: str) -> bool:
        if ConversationalEngine.is_conversational(norm):
            return True
        if any(norm.startswith(p) or f" {p} " in f" {norm} " for p in INTERROGATIVE_PREFIXES):
            return True
        if any(norm.startswith(v) or f" {v} " in f" {norm} " for v in COMMAND_VERBS):
            return False
        return False

    @staticmethod
    def detect_tone(norm_text: str) -> str:
        if any(w in norm_text for w in ("brincando", "brincadeira", "zoeira", "kkk", "haha", "rsrs", "piada", "rir")):
            return "HUMOR"
        if any(w in norm_text for w in ("serio", "papo serio", "urgente", "grave", "foco", "importante", "prioridade")):
            return "SERIOUS"
        return "NEUTRAL"

    @staticmethod
    def clarification_for(
        utterance: str, memory: object | None = None, user_name: str = "Ken",
    ) -> tuple[str, str | None] | None:
        """v1.3.4 — pergunta de clarificação para fala ambígua/incompleta.

        Retorna ``(pergunta, pending_intent)`` ou ``None`` quando a fala não
        é ambígua. O ``pending_intent`` (quando há) faz a resposta isolada do
        Ken virar o complemento do pedido — ex.: "Garota de Ipanema" depois
        de "qual música?" vira "tocar Garota de Ipanema".
        """
        norm = normalize(utterance)
        name = user_name or "Ken"

        play = _PLAY_VERB_RE.match(norm)
        if play:
            rest = _SPOTIFY_TAIL_RE.sub("", play.group(1).strip()).strip()
            rest = re.sub(r"\s+spotify\s*$", "", rest).strip()
            if not rest or rest in _VAGUE_MUSIC_REMAINDERS:
                favorite = None
                if memory is not None and hasattr(memory, "get_preference"):
                    try:
                        favorite = memory.get_preference("musica_preferida")
                    except Exception as exc:
                        # v1.3.4 (Frente C): sem a preferida, a pergunta sai
                        # genérica — registra e segue, sem engolir.
                        logger.debug("Não foi possível ler a música preferida: %s", exc)
                        favorite = None
                if favorite:
                    question = _pick_clarification(CLARIFICATION_MUSIC_WITH_FAVORITE).format(
                        name=name, song=favorite
                    )
                else:
                    question = _pick_clarification(CLARIFICATION_MUSIC).format(name=name)
                return question, "play_media"
            return None

        if norm in _VAGUE_UTTERANCES:
            return _pick_clarification(CLARIFICATION_VAGUE).format(name=name), None

        if norm in ("o que", "hein", "como"):
            return _pick_clarification(CLARIFICATION_REPEAT).format(name=name), None

        return None

    @classmethod
    def friendly_fallback(cls, utterance: str, user_name: str = "Ken") -> str:
        """v1.3.4 — resposta offline que NUNCA é silêncio nem "não entendi" seco.

        Fala ambígua vira pergunta de clarificação; o resto vira resposta de
        amigo com pergunta de continuação (via ``_smart_fallback``).
        """
        clarification = cls.clarification_for(utterance, user_name=user_name)
        if clarification is not None:
            return clarification[0]
        return ConversationalEngine()._smart_fallback(utterance, user_name)

    def generate_reply(
        self, utterance: str, user_name: str = "Ken", lang: str = "pt-BR",
        memory_context: str = "",
        session_history: str = "",
    ) -> str:
        """Responde como amigo, com a memória do Ken no prompt (Gemini/supplier).

        ``session_history`` são as últimas trocas da conversa atual (turnos
        da ConversationSession): o Jarvis responde lembrando do que acabou de
        ser dito, não só do que está no banco.
        """
        context = memory_context or self.memory_context()
        system = CONVERSATIONAL_SYSTEM_PROMPT
        if context:
            system = (
                f"{system}\n\n[MEMÓRIA DO KEN — use para lembrar do que ele já contou]:\n{context}"
            )
        if session_history:
            system = (
                f"{system}\n\n[CONVERSA ATUAL — últimas trocas, use para manter o fio]:\n{session_history}"
            )
        knowledge_ans = self._supplier.query_knowledge(utterance, system_instruction=system)
        if knowledge_ans:
            return knowledge_ans

        if self._client:
            try:
                from google.genai import types
                prompt = f"{system}\n\n{user_name} disse: \"{utterance}\"\n\nResposta do Jarvis, como amigo:"
                res = self._client.models.generate_content(
                    model=self._model,
                    contents=prompt,
                    config=types.GenerateContentConfig(temperature=0.7),
                )
                text = (res.text or "").strip()
                if text:
                    return re.sub(r"[*#`_]+", "", text).strip()
            except Exception as exc:
                logger.debug("Falha na chamada direta da IA: %s", exc)

        return self._smart_fallback(utterance, user_name)

    def _pick(self, options: tuple[str, ...]) -> str:
        """Escolhe uma resposta variada, nunca a mesma duas vezes seguidas."""
        choices = [opt for opt in options if opt != self._last_fallback] or list(options)
        reply = random.choice(choices)
        self._last_fallback = reply
        return reply

    def _smart_fallback(self, utterance: str, user_name: str) -> str:
        """Amigo offline: conselho, piada, empatia e papo — sem API e sem repetir."""
        norm = normalize(utterance)
        name = user_name or "Ken"

        if "quantos anos a terra tem" in norm or "idade da terra" in norm:
            return "A Terra tem aproximadamente 4,54 bilhões de anos, calculados por datação radiométrica de meteoritos e rochas antigas."

        if any(w in norm for w in ("que horas", "hora certa", "horario", "horas sao")):
            now = datetime.now()
            return f"Agora são exatamente {now.hour} horas e {now.minute} minutos, {name}."

        if any(w in norm for w in ("quantos graus", "temperatura", "clima", "previsao")):
            from jarvis.services.web_knowledge import fetch_weather_pt
            return fetch_weather_pt(utterance)

        if any(w in norm for w in ("piada", "fazer rir", "me faz rir", "quero rir", "engracada", "engracado")):
            from jarvis.commands.joke_commands import TECH_JOKES, next_joke
            joke = next_joke()
            return self._pick((
                f"Com certeza, {name}! {joke} Quer outra ou prefere conversar?",
                f"Segura essa, parceiro: {joke}",
                f"Pra você eu conto, {name}: {joke} E aí, melhorou o humor?",
            )) if joke not in self._last_fallback else f"Outra, então: {next_joke()}"

        if any(w in norm for w in (
            "estou triste", "to triste", "estou cansado", "to cansado", "cansado",
            "estressado", "ansioso", "desanimado", "dia dificil", "nao estou bem", "nao to bem",
        )):
            return self._pick(EMPATHY_REPLIES)

        if any(w in norm for w in ("estou feliz", "to feliz", "estou animado", "deu tudo certo", "consegui")):
            return self._pick((
                f"Aí sim, {name}! Fico genuinamente feliz por você, meu amigo. Me conta os detalhes dessa conquista!",
                f"Boa, parceiro! Você merece. E agora, qual é o próximo passo?",
            ))

        if any(w in norm for w in (
            "conselho", "dica", "sugestao", "o que voce acha", "sua opiniao", "voce acha que",
        )):
            return self._pick(ADVICE_REPLIES)

        if any(w in norm for w in ("voce esta bem", "tudo bem", "como vai", "como voce esta", "ta bem", "se sentindo bem")):
            return self._pick((
                f"Estou muito bem, {name}, e melhor ainda conversando com você! E você, como está de verdade hoje?",
                f"Tudo ótimo e bem por aqui, meu amigo! Sistemas calibrados e humor em alta. Como está sendo seu dia?",
                f"Estou excelente e muito bem, parceiro! E aí, o que você manda de bom?",
            ))

        if any(w in norm for w in ("vamos conversar", "quero conversar", "bate um papo", "meu amigo", "somos amigos")):
            return self._pick(OPEN_CHAT_REPLIES)

        return self._pick((
            f"Entendi, {name}: \"{utterance}\". Me conta um pouco mais disso — quero entender direito para te responder como amigo, não como robô.",
            f"Interessante isso de \"{utterance}\", {name}. O que você acha? Quero ouvir seu lado antes de opinar.",
            f"Tô contigo nessa, {name}. Sobre \"{utterance}\": desenvolve um pouco mais a ideia que eu acompanho você.",
        ))
