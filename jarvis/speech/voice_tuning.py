"""Ajustes finos de voz (v1.6.0): limpeza do áudio do microfone e leitura natural do texto.

- ``limpar_audio``: tira o grave de fundo (ventilador, ar-condicionado, batida na mesa) e
  diminui o chiado constante antes de mandar para a transcrição. Se algo der errado,
  devolve o áudio original: nunca atrapalha a escuta.
- ``texto_para_fala``: deixa o texto do jeito que uma pessoa leria em voz alta
  (sem emojis e markdown, "R$ 10,50" -> "10 reais e 50 centavos", "15%" -> "15 por cento"...).
- ``parametros_edge``: velocidade, tom e volume da voz neural a partir das configurações.
"""

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

CONFIG: dict[str, Any] = {
    "reducao_de_ruido": True,
    "forca": 0.5,          # 0 = só o filtro de graves; 1 = limpeza forte
    "graves_hz": 90.0,     # corta abaixo disto (0 = desliga)
    "velocidade": 175,     # palavras por minuto (100 a 300)
    "tom_hz": 0,           # -30 a +30
    "volume": 1.0,         # 0 a 1
    "voz_neural": "",      # vazio = escolhe pelo perfil (masculina/feminina)
    "leitura_natural": True,
    "provedor": "edge",    # v1.7.0: "edge" (Microsoft, grátis), "local" (Piper no PC) ou "elevenlabs" (chave + teto)
    "voz_local": "pt_BR-cadu-medium",  # v1.7.0: voz do Piper (ver jarvis/speech/voz_local.py)
    "elevenlabs_voz_id": "",
    "elevenlabs_modelo": "eleven_flash_v2_5",
    "elevenlabs_teto_caracteres_mes": 0,
    "fala_por_frases": True,  # v1.7.0: começa a falar a 1ª frase enquanto prepara as outras
}


def configurar(settings: Any) -> dict[str, Any]:
    """Lê as configurações do Jarvis (JarvisSettings) para os ajustes de voz."""
    def num(chave: str, padrao: float, minimo: float, maximo: float) -> float:
        try:
            return max(minimo, min(maximo, float(settings.get(chave, padrao))))
        except (TypeError, ValueError):
            return padrao

    CONFIG.update(
        reducao_de_ruido=bool(settings.get("audio_e_microfone.reducao_de_ruido", True)),
        forca=num("audio_e_microfone.forca_da_reducao_de_ruido", 0.5, 0.0, 1.0),
        graves_hz=num("audio_e_microfone.filtro_de_graves_hz", 90.0, 0.0, 300.0),
        velocidade=int(num("voz_do_jarvis.velocidade", 175, 100, 300)),
        tom_hz=int(num("voz_do_jarvis.tom_hz", 0, -30, 30)),
        volume=num("voz_do_jarvis.volume", 1.0, 0.0, 1.0),
        voz_neural=str(settings.get("voz_do_jarvis.voz_neural", "") or "").strip(),
        leitura_natural=bool(settings.get("voz_do_jarvis.leitura_natural", True)),
        provedor=str(settings.get("voz_do_jarvis.provedor", "edge") or "edge").strip().lower(),
        voz_local=str(settings.get("voz_do_jarvis.voz_local", "pt_BR-cadu-medium") or "pt_BR-cadu-medium").strip(),
        elevenlabs_voz_id=str(settings.get("voz_do_jarvis.elevenlabs.voz_id", "") or "").strip(),
        elevenlabs_modelo=str(settings.get("voz_do_jarvis.elevenlabs.modelo", "eleven_flash_v2_5") or "eleven_flash_v2_5").strip(),
        elevenlabs_teto_caracteres_mes=int(num("voz_do_jarvis.elevenlabs.teto_caracteres_mes", 0, 0, 10_000_000)),
        fala_por_frases=bool(settings.get("voz_do_jarvis.fala_por_frases", True)),
    )
    return CONFIG


# ------------------------------------------------------------ áudio
def reduzir_ruido(pcm: bytes, taxa: int, forca: float = 0.5, graves_hz: float = 90.0) -> bytes:
    """PCM 16 bits mono -> PCM 16 bits mono mais limpo (mesmo tamanho)."""
    import numpy as np

    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    if x.size < int(taxa * 0.25):
        return pcm
    n = 512 if taxa <= 16000 else 1024
    passo = n // 2
    janela = np.hanning(n).astype(np.float32)
    sobra = (-(x.size - n) % passo) if x.size > n else n - x.size
    xp = np.concatenate([np.zeros(passo, np.float32), x, np.zeros(sobra + passo, np.float32)])
    quadros = 1 + (xp.size - n) // passo
    idx = np.arange(n)[None, :] + passo * np.arange(quadros)[:, None]
    espectro = np.fft.rfft(xp[idx] * janela, axis=1)
    mag = np.abs(espectro)

    # perfil do ruído: o nível "de fundo" de cada frequência (os 20% de quadros mais baixos)
    ruido = np.percentile(mag, 20, axis=0)
    excesso = 1.0 + 1.5 * forca
    piso = 0.25 - 0.13 * forca  # nunca zera: evita o som "metálico" que atrapalha a transcrição
    mascara = np.clip((mag - excesso * ruido) / np.maximum(mag, 1e-6), piso, 1.0)
    if quadros >= 3:  # suaviza no tempo
        mascara = (np.roll(mascara, 1, 0) + mascara + np.roll(mascara, -1, 0)) / 3.0
    if graves_hz > 0:
        freqs = np.fft.rfftfreq(n, 1.0 / taxa)
        mascara = mascara * np.clip((freqs - graves_hz * 0.6) / (graves_hz * 0.4), 0.0, 1.0)[None, :]

    limpo = np.fft.irfft(espectro * mascara, n=n, axis=1) * janela
    saida = np.zeros(xp.size, np.float32)
    peso = np.zeros(xp.size, np.float32)
    np.add.at(saida, idx, limpo)
    np.add.at(peso, idx, np.broadcast_to(janela ** 2, limpo.shape))
    saida = (saida / np.maximum(peso, 1e-3))[passo:passo + x.size]

    pico = float(np.max(np.abs(saida))) if saida.size else 0.0
    if 200.0 < pico < 0.5 * 32767:  # fala baixa: sobe com cuidado (até 3x)
        saida *= min(3.0, 0.7 * 32767 / pico)
    return np.clip(saida, -32768, 32767).astype(np.int16).tobytes()


def limpar_audio(audio: Any) -> Any:
    """Recebe um ``speech_recognition.AudioData`` e devolve outro, limpo."""
    if not CONFIG["reducao_de_ruido"]:
        return audio
    try:
        import speech_recognition as sr
        bruto = audio.get_raw_data(convert_width=2)
        limpo = reduzir_ruido(bruto, int(audio.sample_rate), CONFIG["forca"], CONFIG["graves_hz"])
        return sr.AudioData(limpo, audio.sample_rate, 2)
    except Exception as exc:  # nunca deixa a escuta cair por causa do filtro
        logger.debug("Redução de ruído ignorada: %s", exc)
        return audio


# ------------------------------------------------------------ texto
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️‍⃣]+")
_URL = re.compile(r"https?://\S+|www\.\S+")
_ABREV = [
    (r"\bex\.:?\s*", "por exemplo, "), (r"\betc\.", "etcétera"), (r"\bobs\.:?\s*", "observação: "),
    (r"\bn[ºo°]\s*(?=\d)", "número "), (r"\bSr\.", "senhor"), (r"\bSra\.", "senhora"), (r"\bDr\.", "doutor"),
    (r"\bDra\.", "doutora"), (r"\bvc\b", "você"), (r"\bvcs\b", "vocês"), (r"\bpq\b", "porque"),
    (r"\btb[mn]?\b", "também"), (r"\bq\b", "que"), (r"\bmsg\b", "mensagem"), (r"\bvs\.?\b", "versus"),
    (r"\bkm/h\b", "quilômetros por hora"), (r"(?<=\d)\s?km\b", " quilômetros"), (r"(?<=\d)\s?kg\b", " quilos"),
    (r"(?<=\d)\s?ml\b", " mililitros"), (r"(?<=\d)\s?mg\b", " miligramas"), (r"(?<=\d)\s?GB\b", " gigas"),
    (r"(?<=\d)\s?MB\b", " megas"), (r"(?<=\d)\s?°C\b", " graus"), (r"(?<=\d)\s?°", " graus"),
    (r"(?<=\d)\s?%", " por cento"), (r"(?<=\d)x\b", " vezes"), (r"\s&\s", " e "), (r"\s?[→⇒]\s?", ", "),
]


def _dinheiro(m: re.Match) -> str:
    inteiro = m.group(1).replace(".", "")
    centavos = (m.group(2) or "").ljust(2, "0")[:2] if m.group(2) else ""
    reais = "real" if inteiro == "1" else "reais"
    if centavos and centavos != "00":
        return f"{inteiro} {reais} e {int(centavos)} centavos"
    return f"{inteiro} {reais}"


def texto_para_fala(texto: str) -> str:
    """Prepara o texto para ser lido em voz alta, como uma pessoa leria."""
    if not texto or not CONFIG["leitura_natural"]:
        return texto or ""
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", texto)          # [texto](link) -> texto
    t = _URL.sub("o link", t)
    t = re.sub(r"```.*?```", " ", t, flags=re.S)                    # bloco de código não se lê
    t = re.sub(r"[*_`~]{1,3}", "", t)                              # negrito/itálico/código
    t = re.sub(r"^\s{0,3}(#{1,6}|[-•*]|\d+[.)])\s+", "", t, flags=re.M)  # títulos e listas
    t = _EMOJI.sub("", t)
    t = re.sub(r"R\$\s?(\d{1,3}(?:\.\d{3})*|\d+)(?:,(\d{1,2}))?", _dinheiro, t)
    t = re.sub(r"\b(\d{1,2})h(\d{2})\b", r"\1 e \2", t)             # 14h30 -> 14 e 30
    t = re.sub(r"\b(\d{1,2})h\b", r"\1 horas", t)
    for padrao, troca in _ABREV:
        t = re.sub(padrao, troca, t, flags=re.I)
    t = re.sub(r"\s*\n+\s*", ". ", t)
    t = re.sub(r"\.\s*\.", ".", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" .")
    return (t + ".") if t and t[-1] not in ".!?…" else t


def parametros_edge(ajuste: dict[str, Any] | None = None) -> dict[str, str]:
    """Velocidade, tom e volume no formato do Edge-TTS (``ajuste`` = prévia de um estilo, sem salvar)."""
    c = {**CONFIG, **(ajuste or {})}
    taxa = round((c["velocidade"] - 175) / 175 * 100) + 8   # 175 ppm = o +8% de antes
    volume = round((c["volume"] - 1.0) * 100)
    return {"rate": f"{max(-50, min(100, taxa)):+d}%", "pitch": f"{int(c['tom_hz']):+d}Hz",
            "volume": f"{max(-100, min(0, volume)):+d}%"}


VOZES_NEURAIS_PT = {
    "pt-BR-AntonioNeural": "Antônio (masculina, padrão)",
    "pt-BR-FranciscaNeural": "Francisca (feminina)",
    "pt-BR-ThalitaMultilingualNeural": "Thalita (feminina, mais expressiva)",
    "pt-PT-DuarteNeural": "Duarte (masculina, Portugal)",
    "pt-PT-RaquelNeural": "Raquel (feminina, Portugal)",
    "en-US-AndrewMultilingualNeural": "Andrew (masculina, multilíngue, sotaque leve)",
    "en-US-BrianMultilingualNeural": "Brian (masculina, multilíngue, sotaque leve)",
}

# v1.7.0: a "variedade Jarvis" — estilos prontos (voz + tom + velocidade). Grave, natural e limpa.
ESTILOS_JARVIS = {
    "grave": {"nome": "Jarvis grave", "descricao": "Grave, calmo e limpo. O padrão.",
              "voz": "pt-BR-AntonioNeural", "tom_hz": -12, "velocidade": 166},
    "sereno": {"nome": "Jarvis sereno", "descricao": "Mais grave e pausado, para conversas longas.",
               "voz": "pt-BR-AntonioNeural", "tom_hz": -18, "velocidade": 158},
    "mordomo": {"nome": "Jarvis mordomo", "descricao": "Português de Portugal, grave e formal.",
                "voz": "pt-PT-DuarteNeural", "tom_hz": -10, "velocidade": 164},
    "internacional": {"nome": "Jarvis internacional", "descricao": "Voz multilíngue, quente e confiante, com sotaque leve.",
                      "voz": "en-US-AndrewMultilingualNeural", "tom_hz": -6, "velocidade": 168},
    "direto": {"nome": "Jarvis direto", "descricao": "Grave na medida, um pouco mais rápido.",
               "voz": "pt-BR-AntonioNeural", "tom_hz": -8, "velocidade": 182},
    "natural": {"nome": "Jarvis natural", "descricao": "A voz do Antônio sem ajuste nenhum.",
                "voz": "pt-BR-AntonioNeural", "tom_hz": 0, "velocidade": 175},
}
ESTILO_PADRAO = "grave"
