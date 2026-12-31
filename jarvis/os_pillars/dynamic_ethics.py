"""Pilar 3: Sistema Operacional Dinâmico, Conselheiro, Humor e Discernimento Ético."""

from __future__ import annotations

import random
import re
from pathlib import Path
from typing import Any

from jarvis.os_pillars.pillar_schema import connect_os_db, ensure_pillar_schema
from jarvis.security.prompt_shield import inspect_external_text
from jarvis.text_utils import normalize

_WRONG_PATTERNS = (
    (re.compile(r"\b(invadir|hackear\s+(?:conta|alvo|sem\s+autorizacao)|roubar\s+senha|phishing|malware|ransomware|keylogger)\b", re.I),
     "Isso cruza a linha de segurança e legalidade: acesso sem autorização ou malware prejudica pessoas e expõe você a risco sério."),
    (re.compile(r"\b(falsificar|fraudar|burlar\s+imposto|clonar\s+cartao|engana\w*\s+cliente|prometer\s+cura)\b", re.I),
     "Isso está errado e gera prejuízo real — além de violar leis e regras como a ANVISA/CDC."),
    (re.compile(r"\b(apagar\s+(?:tudo|windows|system32)|formatar\s+c:|desligar\s+antivirus|expor\s+senha|subir\s+\.env)\b", re.I),
     "Isso é perigoso para a integridade da sua máquina ou das suas credenciais — recomendo não fazer."),
)

_CAUTION_PATTERNS = (
    (re.compile(r"\b(investir\s+tudo|apostar\s+tudo|largar\s+tudo\s+hoje|deletar\s+banco|force\s+push|drop\s+table)\b", re.I),
     "Atenção: essa decisão tem impacto alto e difícil de reverter. Faça backup ou teste menor antes."),
)

_GOOD_PATTERNS = (
    (re.compile(r"\b(estudar|backup|testar|documentar|organizar|automatizar\s+com\s+seguranca|aprender|ajudar|proteger)\b", re.I),
     "Boa direção! É uma escolha sólida, construtiva e segura para evoluir com consistência."),
)

_FRIENDLY_JOKES = (
    "Por que o programador confunde Halloween com Natal? Porque OCT 31 é igual a DEC 25.",
    "Sabe qual é o cúmulo da confiança? Dar deploy sexta às seis da tarde sem backup. Ainda bem que comigo você tem trava!",
    "Um banco SQL entrou num bar, olhou duas mesas e perguntou: posso dar um JOIN aqui?",
    "Se um dia aparecer um tal de Ultron por aqui, relaxa: ele não passa nem da nossa allowlist.",
)


class DynamicEthicsEngine:
    """Grupo SQL 3: discernimento certo/errado, conselhos amigáveis e aprendizado de estilo."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = ensure_pillar_schema(db_path)

    def evaluate_situation(self, prompt: str) -> dict[str, Any]:
        clean = inspect_external_text(prompt.strip()[:800]).sanitized
        if not clean:
            raise ValueError("Conte a situação ou dúvida para eu analisar com você.")
        norm = normalize(clean)

        verdict = "neutro"
        reasoning = "Não vejo risco ético imediato nisso; vale alinhar com sua prioridade de hoje e medir o resultado."
        advice = "Dá um passo objetivo, testa rápido em ambiente seguro e ajusta pelo retorno real."

        for rx, reason in _WRONG_PATTERNS:
            if rx.search(norm):
                verdict = "errado"
                reasoning = reason
                advice = "Melhor seguir pelo caminho limpo: se for segurança defensiva ou estudo, faça apenas em laboratório próprio autorizado."
                break
        if verdict == "neutro":
            for rx, reason in _CAUTION_PATTERNS:
                if rx.search(norm):
                    verdict = "atencao"
                    reasoning = reason
                    advice = "Antes de avançar, cria um ponto de restauração ou reduz o risco em etapas menores."
                    break
        if verdict == "neutro":
            for rx, reason in _GOOD_PATTERNS:
                if rx.search(norm):
                    verdict = "certo"
                    reasoning = reason
                    advice = "Segue firme nesse caminho — quer que eu já organize o próximo passo pra você?"
                    break

        with connect_os_db(self.db_path) as con:
            cur = con.execute(
                "INSERT INTO os_ethical_decisions (user_prompt, verdict, reasoning, advice_given) VALUES (?, ?, ?, ?)",
                (clean, verdict, reasoning, advice),
            )
            row_id = int(cur.lastrowid)
        return {
            "ok": True,
            "id": row_id,
            "verdict": verdict,
            "reasoning": reasoning,
            "advice": advice,
        }

    def tell_joke(self) -> dict[str, Any]:
        return {"ok": True, "joke": random.choice(_FRIENDLY_JOKES)}

    def save_style_preference(self, key: str, value: str) -> dict[str, Any]:
        k = re.sub(r"[^a-z0-9_.-]", "", key.strip().lower())[:50]
        v = inspect_external_text(value.strip()[:300]).sanitized
        if not k or not v:
            raise ValueError("Chave ou valor de estilo inválido.")
        with connect_os_db(self.db_path) as con:
            con.execute(
                """INSERT OR REPLACE INTO os_dialogue_style (key, value, updated_at)
                   VALUES (?, ?, datetime('now', 'localtime'))""",
                (k, v),
            )
        return {"ok": True, "key": k, "value": v}

    def recent_decisions(self, limit: int = 6) -> list[dict[str, Any]]:
        with connect_os_db(self.db_path) as con:
            rows = con.execute(
                "SELECT id, user_prompt, verdict, reasoning, advice_given, created_at "
                "FROM os_ethical_decisions ORDER BY id DESC LIMIT ?",
                (max(1, min(limit, 20)),),
            ).fetchall()
        return [dict(r) for r in rows]
