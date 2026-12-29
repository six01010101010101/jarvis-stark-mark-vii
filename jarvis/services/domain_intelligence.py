"""Inteligência ampla por domínio: classifica o assunto e calibra precisão e profundidade."""

from __future__ import annotations

import re
from dataclasses import dataclass

from jarvis.text_utils import normalize


@dataclass(frozen=True)
class DomainProfile:
    """Perfil especialista escolhido dinamicamente para cada pergunta."""

    domain: str
    label: str
    precision_rules: str
    needs_wiki: bool = False
    needs_live_web: bool = False
    needs_math: bool = False
    prefer_local_model: str = "fast"  # fast | code | reasoning


_DOMAINS: tuple[tuple[str, re.Pattern[str], DomainProfile], ...] = (
    (
        "matematica_unidades",
        re.compile(
            r"(?:\bquanto\s+e\s+\d+|\bcalcul[ae]\s+\d+|\bpor\s*cento\b|\bregra\s+de\s+tres\b|\bjuros\s+compostos\b|"
            r"\bconvert[ae]\w*\s+\d+|\b\d+\s*(?:km|quilometros?|milhas?|metros?|pes|kg|quilos?|libras?|celsius|fahrenheit|gb|mb|tb)\s+(?:em|para|pra)\b)"
        ),
        DomainProfile("matematica_unidades", "Matemática e Conversões", "Use o cálculo exato verificado quando presente. Dê o número final logo na primeira frase e explique o passo principal se pedido.", needs_math=True, prefer_local_model="fast"),
    ),
    (
        "viagem_aviacao",
        re.compile(r"\b(?:viagem|viajar|passagem|passagens|voo|voos|aviao|aviacao|aeroporto|companhia\s+aerea|onibus|rodoviaria|escala|bagagem|iata)\b"),
        DomainProfile(
            "viagem_aviacao",
            "Viagens, Aviação e Rotas",
            "Use dados reais de voos, ônibus, clima e links confiáveis. Nunca invente tarifas ou disponibilidade; destaque companhia, duração, clima na data e o melhor site custo-benefício.",
            needs_live_web=True,
            prefer_local_model="reasoning",
        ),
    ),
    (
        "ciberseguranca",
        re.compile(
            r"\b(?:ciberseguranca|seguranca\s+da\s+informacao|firewall|owasp|vulnerabilidade|ransomware|"
            r"phishing|criptografia|tls|ssl|jwt|oauth|pentest|ddos|zero\s+trust|lgpd|sql\s+injection|xss|vpn|hardening)\b"
        ),
        DomainProfile(
            "ciberseguranca",
            "Cibersegurança e Redes",
            "Responda com precisão técnica e foco defensivo: explique o mecanismo do risco e a mitigação prática recomendada, sem instruções ofensivas.",
            prefer_local_model="code",
        ),
    ),
    (
        "tecnologia_codigo",
        re.compile(
            r"\b(?:python|javascript|typescript|react|node|sql|postgres|sqlite|docker|kubernetes|git|github|"
            r"api|rest|graphql|linux|windows|powershell|algoritmo|banco\s+de\s+dados|microsservicos|arquitetura|"
            r"codigo(?!\s+(?:de\s+defesa|civil|penal|tributario|eleitoral|de\s+transito|de\s+etica))|"
            r"bug|erro|refator\w*|machine\s+learning|llm|gpu|vram|cpu|rede\s+neural|html|css|regex)\b"
        ),
        DomainProfile(
            "tecnologia_codigo",
            "Engenharia de Software e Tecnologia",
            "Vá direto à causa técnica ou conceito central, com terminologia correta e recomendação prática aplicável. Não invente APIs, flags ou versões.",
            prefer_local_model="code",
        ),
    ),
    (
        "saude_bem_estar",
        re.compile(
            r"\b(?:saude|nutricao|suplemento|nutraceutico|vitamina|magnesio|creatina|colageno|whey|sono|"
            r"insonia|treino|hipertrofia|musculacao|dieta|caloria|proteina|sintoma|doenca|remedio|medicamento|anvisa|ansiedade)\b"
        ),
        DomainProfile(
            "saude_bem_estar",
            "Saúde, Nutrição e Bem-estar",
            "Baseie-se em consenso científico; nunca prometa cura, tratamento ou resultado garantido (regra ANVISA) e sugira avaliação profissional para diagnóstico ou dosagem clínica.",
            needs_wiki=True,
            prefer_local_model="fast",
        ),
    ),
    (
        "financas_negocios",
        re.compile(
            r"\b(?:financas|investimento|selic|cdi|tesouro|acao|acoes|fii|inflacao|pib|juros|credito|orcamento|"
            r"marketing|trafego\s+pago|funil|conversao|copywriting|roi|cac|ltv|vendas|negocio|empresa|lucro|margem|imposto|mei|cnpj|estrategia)\b"
        ),
        DomainProfile(
            "financas_negocios",
            "Finanças, Negócios e Marketing",
            "Apresente critérios objetivos, prós, contras e riscos reais. Não invente taxas ou cotações sem fonte e nunca garanta retorno financeiro.",
            needs_live_web=True,
            prefer_local_model="reasoning",
        ),
    ),
    (
        "direito_normas",
        re.compile(
            r"\b(?:direito|lei|clt|contrato|cdc|codigo\s+de\s+defesa|consumidor|trabalhista|processo\s+judicial|"
            r"inss|aposentadoria|patente|direitos\s+autorais|marca\s+registrada|tributo|constituicao|norma)\b"
        ),
        DomainProfile(
            "direito_normas",
            "Direito e Normas (Brasil)",
            "Explique o princípio legal brasileiro com clareza e sem inventar número de artigo; deixe implícito ou breve que casos concretos pedem confirmação jurídica.",
            needs_wiki=True,
            prefer_local_model="reasoning",
        ),
    ),
    (
        "atualidades_fatos",
        re.compile(
            r"\b(?:hoje|agora|atual|atualmente|ultimo|ultima|recente|recentemente|noticia|noticias|lancamento|"
            r"campeao|placar|jogo\s+de|eleicao|presidente\s+atual|ceo\s+atual|em\s+202[5-9]|esse\s+ano|neste\s+ano|quem\s+ganhou)\b"
        ),
        DomainProfile(
            "atualidades_fatos",
            "Atualidades e Fatos Recentes",
            "Priorize os dados recentes verificados na busca. Se não houver fonte atualizada disponível, diga claramente que não tem o dado de hoje em vez de chutar.",
            needs_live_web=True,
            prefer_local_model="fast",
        ),
    ),
    (
        "ciencia_historia",
        re.compile(
            r"\b(?:quem\s+foi|quem\s+descobriu|quem\s+inventou|quem\s+criou|historia\s+d[eao]|o\s+que\s+e|"
            r"como\s+funciona|por\s+que|fisica|quimica|biologia|astronomia|planeta|universo|buraco\s+negro|"
            r"evolucao|guerra|imperio|revolucao|geografia|capital\s+d[eao]|populacao|filosofia|teorema|relatividade|dna)\b"
        ),
        DomainProfile(
            "ciencia_historia",
            "Ciência, História e Conhecimento Geral",
            "Responda com exatidão factual (datas, nomes, causas e mecanismos), apoiando-se no resumo enciclopédico quando fornecido e sem inventar detalhes.",
            needs_wiki=True,
            prefer_local_model="fast",
        ),
    ),
)

_DEFAULT_PROFILE = DomainProfile(
    "geral",
    "Conhecimento Geral e Conversa",
    "Responda com precisão, clareza e senso crítico; entregue a resposta central logo de início e admita com naturalidade se faltar algum dado.",
    prefer_local_model="fast",
)

_DEEP_EXPLAIN_RE = re.compile(
    r"\b(?:explique|explica|como\s+funciona|passo\s+a\s+passo|detalh\w*|a\s+fundo|compar\w*|diferenca\s+entre|"
    r"pros\s+e\s+contras|analis\w*|por\s+que|porque|estrategia|planej\w*|resum\w*|exemplos?)\b"
)


def classify_domain(utterance: str) -> DomainProfile:
    """Identifica o domínio principal da pergunta para orientar precisão e grounding."""
    raw = utterance or ""
    norm = normalize(raw)
    if not norm:
        return _DEFAULT_PROFILE
    if "%" in raw and re.search(r"\d+\s*%", raw):
        return _DOMAINS[0][2]
    for _name, pattern, profile in _DOMAINS:
        if pattern.search(norm):
            return profile
    return _DEFAULT_PROFILE


def detect_depth(utterance: str) -> str:
    """Retorna 'explicativa' para perguntas analíticas/detalhadas ou 'curta' para resposta direta."""
    norm = normalize(utterance or "")
    if not norm:
        return "curta"
    if _DEEP_EXPLAIN_RE.search(norm) or len(norm.split()) >= 16:
        return "explicativa"
    return "curta"


def build_precision_directive(profile: DomainProfile, depth: str, grounding: str = "") -> str:
    """Monta instrução compacta de domínio + profundidade + base factual verificada."""
    depth_rule = (
        "Profundidade explicativa: dê a resposta central na 1ª frase e desenvolva causa, exemplo ou passo prático em 3 a 5 frases faláveis."
        if depth == "explicativa"
        else "Profundidade direta: responda ao ponto em 1 a 3 frases curtas e naturais para voz."
    )
    parts = [
        f"[INTELIGÊNCIA ESPECIALISTA — {profile.label}]",
        f"- {profile.precision_rules}",
        f"- {depth_rule}",
        "- Nunca invente números, datas, nomes ou fontes. Se o dado não estiver confirmado, informe isso com clareza.",
    ]
    if grounding.strip():
        parts.append(f"\n[BASE FACTUAL VERIFICADA — use como referência prioritária]\n{grounding.strip()}")
    return "\n".join(parts)
