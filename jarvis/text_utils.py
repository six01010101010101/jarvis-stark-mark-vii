"""Utilitários de normalização de texto, reconhecimento fonético de wake words e comandos."""

from __future__ import annotations

from dataclasses import dataclass
import difflib
import re
import unicodedata

WAKE_ROOTS = ("jarv", "iarv", "jarb", "iarb", "javi", "chav", "xav")
# Chaves fonéticas aceitas para "Jarvis" (ver phonetic_engine.phonetic_key).
WAKE_PHONETIC_KEYS = frozenset({
    "jarvis", "jarvi", "xavis", "xavi", "javis", "javi",
    "davis", "davi", "xarles", "zavis", "jarbas",
})
# Limiar fuzzy v1.3.3 (era 0.75): 0.65 para tokens com >= 4 letras, SEMPRE
# combinado com a exigência da consoante /v/ (ver is_wake_word) — sem ela,
# "jardim" (ratio 0.67) passaria e "java" ficaria no limite.
FUZZY_WAKE_RATIO = 0.65
WAKE_WORDS = {
    # Nomes canônicos e variações diretas
    "jarvis", "jarbas", "iarvis", "iarbas", "jarves", "jervis",
    "jarvi", "jarviz", "garvis", "iarve", "jarve", "jar", "jari",
    # Transcrições fonéticas frequentes em PT-BR pelo Google STT
    "chave", "chaves", "chavez", "xave", "xaves", "xavez",
    "javi", "javis", "javes", "jabes", "jardis",
    "charles", "charle", "xarles", "davis", "davi", "daviz", "david",
    "travis", "traves", "arvis",
}
# v1.3.3 — FORA do WAKE_WORDS de propósito (decisão documentada):
# - "java": palavra comum (linguagem, café). Ratio p/ "jarvis" é 0.60 e não
#   tem /v/, então NÃO dispara mais como wake.
# - "servico"/"serviço": palavra comum ("serviço de quarto"). Só conta como
#   wake quando vier ACOMPANHADA de um gatilho de comando (ver
#   SERVICO_TOKENS/COMMAND_TRIGGERS + diagnose_wake): "serviço abrir
#   calculadora" vale; "serviço de quarto" sozinho, não.
SERVICO_TOKENS = frozenset({"servico", "service"})
# Verbos de ação + interrogativos: o que precisa vir depois de "serviço"
# para ele valer como "Jarvis" mal transcrito (e não como a palavra comum).
COMMAND_TRIGGERS = frozenset({
    "abrir", "abre", "abri", "fechar", "fecha", "tocar", "toca", "colocar",
    "coloca", "pesquisar", "pesquisa", "buscar", "busca", "ligar", "liga",
    "desligar", "desliga", "iniciar", "inicia", "executar", "executa",
    "mostrar", "mostra", "ler", "le", "falar", "fala", "dizer",
    "diz", "contar", "conta", "criar", "cria", "anotar", "anota",
    "lembrar", "lembra", "que", "qual", "quais", "quem", "como", "onde",
    "quando", "quanto", "quantos", "horas",
})
GREETING_PREFIXES = (
    "oi", "ola", "olá", "e", "ai", "aí", "ei", "opa", "fala", "olha",
    "por", "favor", "por favor", "por gentileza", "bom", "dia", "boa", "tarde", "noite",
)


def normalize(text: str) -> str:
    """Converte para minúsculas, remove acentos, pontuação e espaços extras."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    without_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^\w\s]", " ", without_accents)
    return " ".join(cleaned.split())


def matches_trigger_phrase(norm: str, triggers: tuple[str, ...] | frozenset[str], extra_allowed: tuple[str, ...] = ()) -> bool:
    """True se a frase normalizada é (quase) só um gatilho.

    Exige ao menos um gatilho por palavra inteira E nenhuma palavra fora do
    vocabulário dos gatilhos (+ preenchimento como "jarvis", "por favor").
    O ``in`` simples ("cancela" in "cancela o timer", "pare" in "parece")
    fechava/parava a conversa no meio de um comando — por isso os gatilhos
    de fechar, retomar e interromper passam todos por aqui (v1.3.4).
    """
    words = [w for w in norm.split() if w != "jarvis"]
    if not words:
        return False
    joined = " ".join(words)
    if not any(re.search(rf"\b{re.escape(trigger)}\b", joined) for trigger in triggers):
        return False
    allowed: set[str] = set(extra_allowed)
    for trigger in triggers:
        allowed.update(trigger.split())
    return all(word in allowed for word in words)


def text_after(text: str, keyword: str) -> str:
    """Retorna o trecho que vem após a palavra-chave (comparação normalizada)."""
    words = text.split()
    key_words = normalize(keyword).split()
    size = len(key_words)
    for index in range(len(words) - size + 1):
        if [normalize(w) for w in words[index:index + size]] == key_words:
            return " ".join(words[index + size:]).strip()
    return ""


def is_wake_word(token: str, fuzzy_ratio: float = FUZZY_WAKE_RATIO) -> bool:
    """Verifica se uma palavra corresponde a variações, fonética ou aproximação de 'Jarvis'.

    v1.3.3: limiar fuzzy 0.65 (era 0.75) para tokens com >= 4 letras, mas o
    fuzzy SÓ vale quando o token tem a consoante /v/ — o som central de
    "Jar-VIS". Sem essa trava, "jardim" (ratio 0.67, sem /v/) passaria e
    "java" (0.60) ficaria perto. "servico" e "java" NÃO estão mais em
    WAKE_WORDS: "servico" só vale com gatilho de comando (ver diagnose_wake).
    """
    norm = normalize(token)
    if not norm:
        return False
    if norm in WAKE_WORDS or any(norm.startswith(root) for root in WAKE_ROOTS):
        return True
    # (a) substring: "jarv"/"iarv"/"jarb" em qualquer lugar do token
    # ("djarvis", "ojarvis", "jharvis").
    if any(root in norm for root in ("jarv", "iarv", "jarb")):
        return True

    # (c) fuzzy com limiar menor, só para tokens >= 4 letras E com /v/.
    if len(norm) >= 4 and "v" in norm:
        ratio = difflib.SequenceMatcher(a="jarvis", b=norm).ratio()
        if ratio >= fuzzy_ratio:
            return True

    try:
        from jarvis.services.phonetic_engine import phonetic_key
        key = phonetic_key(norm)
        if key in WAKE_PHONETIC_KEYS:
            return True
    except ImportError:
        pass
    return False


def _joined_is_wake(joined: str, second_len: int = 3) -> bool:
    """Junção de 2 tokens consecutivos é wake? Versão restrita de is_wake_word.

    Sem a restrição, "oi"+"jarvis" casaria por substring/fuzzy e engoliria a
    saudação no ``matched``. Por isso: no máximo 7 letras (o maior wake
    canônico, "djarvis"/"charles"); junção que é só uma saudação colada num
    wake inteiro ("oijavis" termina em "javis") é rejeitada — o wake de
    verdade é o segundo token, que o laço encontra sozinho; e o fuzzy só
    vale quando o segundo token tem >= 3 letras, senão "davis"+"o" vira
    "daviso" (ratio 0.67) e engole o "o" de "o que eu preciso".
    """
    norm = normalize(joined)
    if not norm or len(norm) > 7:
        return False
    if norm in WAKE_WORDS:
        return True
    try:
        from jarvis.services.phonetic_engine import phonetic_key
        if phonetic_key(norm) in WAKE_PHONETIC_KEYS:
            return True
    except ImportError:
        pass
    if any(norm.endswith(w) and len(norm) > len(w) for w in ("jarvis", "javis", "xavis")):
        return False
    if second_len >= 3 and len(norm) >= 4 and "v" in norm:
        if difflib.SequenceMatcher(a="jarvis", b=norm).ratio() >= FUZZY_WAKE_RATIO:
            return True
    return False


@dataclass(frozen=True)
class WakeDiagnosis:
    """Resultado da decisão de wake + motivo, para a linha 'Ouvi:' na tela/log."""

    has_wake: bool
    command: str = ""
    matched: str = ""  # trecho que soou como "Jarvis" ("javis", "ja vis", ...)
    reason: str = ""  # motivo em pt-BR ("exato", 'juncao "ja vis" -> Jarvis', ...)
    # v1.4.0: True quando o "Jarvis" abre a frase (só saudações antes dele).
    # Falso = o nome apareceu no MEIO ("criar o arquivo teste jarvis txt").
    leading: bool = True


def diagnose_wake(utterance: str, _wake_word: str = "jarvis") -> WakeDiagnosis:
    """Decide se a wake word foi dita (mesmo foneticamente distorcida) e extrai o comando.

    Cobertura v1.3.3, nesta ordem:
    1. par de tokens consecutivos unidos ("ja"+"vis" -> "javis", "jar"+"vis"
       -> "jarvis", "xa"+"vis" -> "xavis") — testado ANTES do token sozinho,
       senão "jar vis" casava só "jar" e sobrava "vis" como comando;
    2. token sozinho (exato, raiz, substring, fuzzy 0.65 c/ /v/, fonética);
    3. "serviço"/"service" SÓ com gatilho de comando depois dele;
    4. fallback sem espaços: substring "jarv"/"iarv"/"jarb" ou chave fonética
       da frase inteira sem espaços ("j arvis", "x a vis").
    """
    norm = normalize(utterance)
    # Trata transcrições fonéticas comuns de duas palavras captadas pelo Google STT
    norm = re.sub(r"\b(?:ja\s+vi|já\s+vi|ja\s+vai|já\s+vai|da\s+vi|dá\s+vi)\b", "jarvis", norm)
    tokens = norm.split()
    if not tokens:
        return WakeDiagnosis(False, "", "", "nada ouvido")

    # Pré-cheque sem espaços (frase curta = só o wake dividido): "j arvis",
    # "ja r vis", "x a vis" — a frase inteira sem espaços É o wake (fonética
    # ou começando pela raiz). Só vale p/ <= 3 tokens E no máximo 7 letras
    # sem espaços (o maior wake canônico): sem o teto de 7, "jarvis abrir
    # calculadora" começaria com "jarv" e perderia o comando.
    if len(tokens) <= 3:
        nospace = "".join(tokens)
        pure_wake = len(nospace) <= 7 and nospace.startswith(("jarv", "iarv", "jarb"))
        if not pure_wake and len(nospace) <= 7:
            try:
                from jarvis.services.phonetic_engine import phonetic_key
                pure_wake = phonetic_key(nospace) in WAKE_PHONETIC_KEYS
            except ImportError:
                pass
        if pure_wake:
            return WakeDiagnosis(True, "", norm, f'fragmento "{norm}" -> Jarvis')

    span: tuple[int, int] | None = None
    matched = ""
    reason = ""
    for i, token in enumerate(tokens):
        # (b) junção de 2 tokens consecutivos, antes do token sozinho.
        if i + 1 < len(tokens):
            joined = token + tokens[i + 1]
            if _joined_is_wake(joined, second_len=len(tokens[i + 1])):
                span = (i, i + 2)
                matched = f"{token} {tokens[i + 1]}"
                reason = (
                    "exato" if joined == "jarvis"
                    else f'juncao "{matched}" -> Jarvis'
                )
                break
        if is_wake_word(token):
            span = (i, i + 1)
            matched = token
            reason = "exato" if token == "jarvis" else f'variacao "{token}" -> Jarvis'
            break
        if token in SERVICO_TOKENS:
            # "serviço" só vale como Jarvis mal transcrito se vier um
            # comando junto ("serviço abrir calculadora"); sozinho ou em
            # frase comum ("serviço de quarto") NÃO é wake.
            if any(t in COMMAND_TRIGGERS for t in tokens[i + 1:]):
                span = (i, i + 1)
                matched = token
                reason = '"servico" + comando -> Jarvis'
                break

    if span is None:
        # (a)+(d) frase inteira sem espaços: cobre divisões exóticas do STT
        # ("j arvis", "x a vis") que o par de tokens não alcançou.
        nospace = "".join(tokens)
        if any(root in nospace for root in ("jarv", "iarv", "jarb")):
            span = (0, len(tokens))
            matched = norm
            reason = f'fragmento "{norm}" -> Jarvis'
        else:
            try:
                from jarvis.services.phonetic_engine import phonetic_key
                if phonetic_key(nospace) in WAKE_PHONETIC_KEYS:
                    span = (0, len(tokens))
                    matched = norm
                    reason = f'fonetica "{norm}" -> Jarvis'
            except ImportError:
                pass

    if span is None:
        if any(t in SERVICO_TOKENS for t in tokens):
            return WakeDiagnosis(False, "", "", '"servico" sozinho, sem comando — nao e wake')
        return WakeDiagnosis(False, "", "", 'sem "jarvis" na frase')

    start, end = span
    after = tokens[end:]
    before = tokens[:start]

    # Se a palavra Jarvis é o sujeito/objeto de pergunta (ex: "o que é o Jarvis?"), não remove a palavra
    is_q = any(q in norm for q in ("o que", "quem", "como", "por que", "qual", "seria", "funciona", "explica", "acha")) or "?" in utterance
    if before and not after and is_q:
        return WakeDiagnosis(True, norm, matched, reason)

    # v1.4.0: antes, com texto dos dois lados, o comando virava só o que vem
    # DEPOIS do nome — "manda pro claude code criar teste jarvis txt" virava
    # o comando "txt". Agora: nome no começo (só saudação antes) -> comando é
    # o resto; nome no meio -> comando é a frase inteira sem o nome.
    leading_words = [t for t in before if t not in GREETING_PREFIXES]
    if not after:
        remaining = list(before)
    elif not leading_words:
        remaining = list(after)
    else:
        remaining = list(before) + list(after)

    while remaining and remaining[0] in GREETING_PREFIXES:
        remaining.pop(0)

    return WakeDiagnosis(
        True, " ".join(remaining).strip(), matched, reason, leading=not leading_words,
    )


def format_heard_line(text: str, diagnosis: WakeDiagnosis | None = None) -> str:
    """Linha única de visibilidade: o que chegou, se é wake e por quê.

    Wake por aproximação mostra o que foi ouvido e o que foi entendido:
    ``Ouvi "javis" → entendi Jarvis ✓``. O resto segue o formato padrão
    ``Ouvi: "<texto>" (wake: sim/não — motivo)``.
    """
    diag = diagnosis if diagnosis is not None else diagnose_wake(text)
    heard = (text or "").strip()
    if diag.has_wake and diag.matched and normalize(diag.matched) != "jarvis":
        return f'Ouvi "{diag.matched}" → entendi Jarvis ✓'
    wake = "sim" if diag.has_wake else "não"
    return f'Ouvi: "{heard}" (wake: {wake} — {diag.reason})'


def extract_wake_and_command(utterance: str, _wake_word: str = "jarvis") -> tuple[bool, str]:
    """Identifica se a wake word foi dita (mesmo foneticamente distorcida) e extrai o comando anexo."""
    diag = diagnose_wake(utterance, _wake_word)
    return diag.has_wake, diag.command


def split_compound_commands(command_str: str) -> list[str]:
    """Divide comandos compostos (ex: 'abrir bloco de notas e calculadora')."""
    action_starts = (
        "abrir", "abre", "iniciar", "inicia", "executar", "executa", "rodar", "roda",
        "fechar", "fecha", "encerrar", "encerra", "tocar", "colocar", "coloca", "toca",
    )
    raw_parts = [command_str]
    for delimiter in (" e tambem ", " e depois ", " e "):
        new_parts = []
        for part in raw_parts:
            if delimiter == " e ":
                # " e " de ligação ("minha música preferida e X", "estou
                # cansado e triste") NÃO é comando composto: só divide
                # quando um dos lados começa com verbo de ação.
                segments = part.split(delimiter)
                merged: list[str] = []
                for segment in segments:
                    seg = segment.strip()
                    left_is_action = bool(merged) and merged[-1].split()[0] in action_starts
                    seg_is_action = bool(seg.split()) and seg.split()[0] in action_starts
                    if merged and not left_is_action and not seg_is_action:
                        merged[-1] = f"{merged[-1]} e {seg}"
                    elif merged and left_is_action and not seg_is_action and any(
                        marker in merged[-1] for marker in ("preferida", "favorita", "preferido", "favorito")
                    ):
                        merged[-1] = f"{merged[-1]} e {seg}"
                    else:
                        merged.append(seg)
                new_parts.extend(merged)
            else:
                new_parts.extend(part.split(delimiter))
        raw_parts = new_parts

    parts: list[str] = []
    current_action = ""
    for part in raw_parts:
        p = part.strip()
        if not p:
            continue
        words = p.split()
        action_verbs = (
            "abrir", "abre", "iniciar", "inicia", "executar", "executa", "lançar", "lança", "rodar", "roda",
            "fechar", "fecha", "encerrar", "encerra", "finalizar", "finaliza", "matar", "mata", "terminar", "termina",
            "tocar", "colocar",
        )
        if words[0] in action_verbs:
            current_action = words[0]
            parts.append(p)
        else:
            if current_action:
                parts.append(f"{current_action} {p}")
            else:
                parts.append(p)
    return parts
