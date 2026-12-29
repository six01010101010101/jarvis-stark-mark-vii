"""Guarda de idioma único (PT-BR travado — só muda por ordem explícita) e higienização fonética."""

from __future__ import annotations

import re

SUPPORTED_LANGS = frozenset({"pt", "es", "en", "fr", "de", "it", "ja"})
_QWEN_LANG_MAP = {"pt": "Portuguese", "es": "Spanish", "en": "English", "fr": "French", "de": "German", "it": "Italian", "ja": "Japanese"}
_LANG_LABELS = {"pt": "português do Brasil", "es": "espanhol", "en": "inglês", "fr": "francês", "de": "alemão", "it": "italiano", "ja": "japonês"}

# Só muda de idioma quando o usuário MANDAR explicitamente (nunca por detecção acidental).
_EXPLICIT_SWITCH: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:fala(?:r)?|fale|responda|responde|conversa(?:r)?|volta(?:r)?|volte|muda(?:r)?|mude|troca(?:r)?|troque)\b.{0,28}\b(?:portugu[eê]s|pt[\s-]?br|portuguese)\b", re.I), "pt"),
    (re.compile(r"\b(?:fala(?:r)?|fale|habla(?:r)?|responda|responde|conversa(?:r)?|muda(?:r)?|mude|troca(?:r)?|troque)\b.{0,28}\b(?:espanhol|espa[ñn]ol|spanish)\b", re.I), "es"),
    (re.compile(r"\b(?:fala(?:r)?|fale|responda|responde|conversa(?:r)?|muda(?:r)?|mude|troca(?:r)?|troque|speak)\b.{0,28}\b(?:ingl[eê]s|english)\b", re.I), "en"),
    (re.compile(r"\b(?:fala(?:r)?|fale|parle(?:r)?|responda|muda(?:r)?|troca(?:r)?)\b.{0,28}\b(?:franc[eê]s|fran[çc]ais|french)\b", re.I), "fr"),
    (re.compile(r"\b(?:fala(?:r)?|fale|sprich|responda|muda(?:r)?|troca(?:r)?)\b.{0,28}\b(?:alem[aã]o|deutsch|german)\b", re.I), "de"),
    (re.compile(r"\b(?:fala(?:r)?|fale|parla|responda|muda(?:r)?|troca(?:r)?)\b.{0,28}\b(?:italiano|italian)\b", re.I), "it"),
    (re.compile(r"\b(?:fala(?:r)?|fale|responda|muda(?:r)?|troca(?:r)?)\b.{0,28}\b(?:japon[eê]s|japanese)\b", re.I), "ja"),
)

_PT_PHONETIC_SUBS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bJ\.A\.R\.V\.I\.S\.?\b|\bJARVIS\b", re.I), "Járvis"),
    (re.compile(r"\bRTX\s*4060\b", re.I), "érre tê xis quatro mil e sessenta"),
    (re.compile(r"\bVS\s*Code\b|\bVSCode\b", re.I), "vê ésse côude"),
    (re.compile(r"\bPT[-\s]?BR\b", re.I), "português do Brasil"),
    (re.compile(r"\bWi[-\s]?Fi\b", re.I), "uai-fai"),
    (re.compile(r"\bn8n\b", re.I), "êne oito êne"),
    (re.compile(r"\bLiteLLM\b", re.I), "láite éle éle ême"),
    (re.compile(r"\bClaude\s+Code\b", re.I), "Clôude Côude"),
    (re.compile(r"\bClaude\b", re.I), "Clôude"),
    (re.compile(r"\bGemini\b", re.I), "Gêmini"),
    (re.compile(r"\bOllama\b", re.I), "Olâma"),
    (re.compile(r"\bQwen\d?-?TTS\b|\bQwen\b", re.I), "Quên"),
    (re.compile(r"\bWhisper\b", re.I), "Uísper"),
    (re.compile(r"\bAntigravity\b", re.I), "Antigráviti"),
    (re.compile(r"\bAds\s*Power\b", re.I), "Éds-Páuer"),
    (re.compile(r"\bDolphin\s*Anty\b|\bDolphin\b", re.I), "Dólfin Ânti"),
    (re.compile(r"\bYouTube\b", re.I), "Iutúbi"),
    (re.compile(r"\bWhatsApp\b", re.I), "Uáts-ápi"),
    (re.compile(r"\bSpotify\b", re.I), "Espotifái"),
    (re.compile(r"\bChrome\b", re.I), "Crôme"),
    (re.compile(r"\bWindows\b", re.I), "Uíndous"),
    (re.compile(r"\bGitHub\b", re.I), "Guíti-râbi"),
    (re.compile(r"\bDocker\b", re.I), "Dóquer"),
    (re.compile(r"\bPython\b", re.I), "Páiton"),
    (re.compile(r"\bPowerShell\b", re.I), "Páuer-chél"),
    (re.compile(r"\bExplorer\b", re.I), "Éksplorer"),
    (re.compile(r"\bstreaming\b", re.I), "tempo real"),
    (re.compile(r"\bbackup\b", re.I), "becâpi"),
    (re.compile(r"\bbenchmark\b", re.I), "teste de desempenho"),
    (re.compile(r"\bscreenshot\b|\bprint\b", re.I), "captura de tela"),
    (re.compile(r"\bdownload\b", re.I), "daunlôude"),
    (re.compile(r"\boffline\b", re.I), "sem internet"),
    (re.compile(r"\bonline\b", re.I), "no ar"),
    (re.compile(r"\bVRAM\b"), "memória de vídeo"),
    (re.compile(r"\bPDFs?\b"), "pê dê éfe"),
    (re.compile(r"\bEPUBs?\b"), "e-pub"),
    (re.compile(r"\bTXTs?\b"), "tê xis tê"),
    (re.compile(r"\bTTS\b"), "síntese de voz"),
    (re.compile(r"\bGPU\b"), "placa de vídeo"),
    (re.compile(r"\bCPU\b"), "processador"),
    (re.compile(r"\bRAM\b"), "memória ran"),
    (re.compile(r"\bURLs?\b"), "endereço"),
    (re.compile(r"\bAPIs?\b"), "á pê i"),
    (re.compile(r"\bSQL\b"), "ésse quê éle"),
    (re.compile(r"\bNoSQL\b", re.I), "nôu ésse quê éle"),
    (re.compile(r"\bHD\b"), "agá dê"),
    (re.compile(r"\bQA\b"), "qualidade"),
    (re.compile(r"\bPC\b"), "computador"),
    (re.compile(r"\bIAs\b"), "inteligências artificiais"),
    (re.compile(r"\bIA\b"), "inteligência artificial"),
    (re.compile(r"\bOK\b|\bok\b"), "certo"),
)


def normalize_lang_code(lang_code: str | None) -> str:
    code = str(lang_code or "pt").strip().lower().split("-")[0].split("_")[0]
    return code if code in SUPPORTED_LANGS else "pt"


def qwen_language_name(lang_code: str | None) -> str:
    return _QWEN_LANG_MAP.get(normalize_lang_code(lang_code), "Portuguese")


def detect_strict_language(text: str, current: str = "pt") -> str:
    """Mantém 100% PT-BR; SÓ troca de idioma quando o usuário mandar explicitamente."""
    raw = (text or "").strip()
    base = normalize_lang_code(current)
    if not raw:
        return base
    for pat, target in _EXPLICIT_SWITCH:
        if pat.search(raw):
            return target
    return base


def normalize_for_tts(text: str, lang: str = "pt") -> str:
    """Limpa siglas, símbolos e estrangeirismos para pronúncia limpa e sem sílabas bugadas."""
    out = re.sub(r"_+", " ", re.sub(r"[()\[\]{}|/\\<>]+", " ", " ".join((text or "").split()).strip()))
    if not out:
        return ""
    if normalize_lang_code(lang) == "pt":
        for pat, repl in _PT_PHONETIC_SUBS:
            out = pat.sub(repl, out)
    out = re.sub(r"([,.!?]){2,}", r"\1", re.sub(r"\s+([,.!?;:])", r"\1", out))
    return re.sub(r"\s{2,}", " ", out).strip()


def language_instruction(lang_code: str | None = "pt") -> str:
    """Diretriz rígida de idioma único para o cérebro (Ollama, Gemini e Claude)."""
    code = normalize_lang_code(lang_code)
    nome = _LANG_LABELS.get(code, "português do Brasil")
    if code == "pt":
        return (
            "[IDIOMA OBRIGATÓRIO: APENAS PORTUGUÊS DO BRASIL] Responda 100% em português do Brasil claro, "
            "natural e correto. NUNCA misture espanhol, inglês ou portunhol (ex.: use 'li', nunca 'levi'). "
            "Você só fala em outro idioma se o usuário mandar explicitamente."
        )
    return f"[IDIOMA ÚNICO: {nome.upper()}] O usuário mandou falar em {nome}. Responda 100% em {nome} puro e natural, sem misturar outros idiomas."
