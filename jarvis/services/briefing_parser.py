"""Parser natural em português para comandos de voz de agenda, pagamentos e projetos ETC."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from jarvis.text_utils import normalize

_RANGE_RE = re.compile(r"(?:das|de)\s+(\d{1,2})(?:[:h](\d{2}))?\s*(?:as|ate|a)\s+(\d{1,2})(?:[:h](\d{2}))?")
_SINGLE_TIME_RE = re.compile(r"(?:as|a)\s+(\d{1,2})(?:[:h](\d{2}))?(?:\s*h(?:oras?)?)?\b")
_DAY_NUM_RE = re.compile(r"\bdia\s+(\d{1,2})(?:\s*/\s*(\d{1,2}))?\b")
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_BR_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")
_AMOUNT_RE = re.compile(r"(?:r\$\s*|de\s+)?(\d+(?:[.,]\d{1,2})?)\s*(?:reais|real|r\$)\b|r\$\s*(\d+(?:[.,]\d{1,2})?)")


def _fmt_time(hour: int, minute: int = 0) -> str:
    h = max(0, min(23, hour))
    m = max(0, min(59, minute))
    return f"{h:02d}:{m:02d}"


def parse_target_date(utterance: str, today: date | None = None) -> date:
    """Resolve datas faladas ('hoje', 'amanhã', 'depois de amanhã', 'dia 25', '25/12')."""
    base = today or datetime.now().date()
    norm = normalize(utterance)
    if "depois de amanha" in norm:
        return base + timedelta(days=2)
    if "amanha" in norm:
        return base + timedelta(days=1)
    if "hoje" in norm:
        return base
    iso = _ISO_DATE_RE.search(utterance)
    if iso:
        try:
            return date.fromisoformat(iso.group(1))
        except ValueError:
            pass
    br = _BR_DATE_RE.search(utterance)
    if br:
        day, month = int(br.group(1)), int(br.group(2))
        year = int(br.group(3)) if br.group(3) else base.year
        if year < 100:
            year += 2000
        try:
            return date(year, month, day)
        except ValueError:
            pass
    dm = _DAY_NUM_RE.search(norm)
    if dm:
        day = int(dm.group(1))
        month = int(dm.group(2)) if dm.group(2) else base.month
        year = base.year
        if not dm.group(2) and day < base.day:
            month = month + 1 if month < 12 else 1
            year = year + 1 if month == 1 else year
        try:
            return date(year, month, day)
        except ValueError:
            pass
    return base


def _strip_accents(text: str) -> str:
    import unicodedata
    raw = unicodedata.normalize("NFD", (text or "").lower())
    return "".join(c for c in raw if unicodedata.category(c) != "Mn")


def parse_time_range(utterance: str) -> tuple[str, str]:
    """Extrai intervalo ('das 10 às 11:30' ou 'às 14h' -> duração padrão de 1h)."""
    clean = _strip_accents(utterance)
    m_range = _RANGE_RE.search(clean)
    if m_range:
        sh, sm = int(m_range.group(1)), int(m_range.group(2) or 0)
        eh, em = int(m_range.group(3)), int(m_range.group(4) or 0)
        return _fmt_time(sh, sm), _fmt_time(eh, em)
    m_single = _SINGLE_TIME_RE.search(clean)
    if m_single:
        sh, sm = int(m_single.group(1)), int(m_single.group(2) or 0)
        eh = min(23, sh + 1)
        return _fmt_time(sh, sm), _fmt_time(eh, sm)
    return "09:00", "10:00"


def parse_event_details(utterance: str, today: date | None = None) -> dict[str, object]:
    """Extrai título, data, horário, foco e se é reunião de uma frase falada."""
    target_date = parse_target_date(utterance, today).isoformat()
    start_t, end_t = parse_time_range(utterance)
    norm = normalize(utterance)
    is_meeting = any(w in norm for w in ("reuniao", "call", "daily", "alinhamento", "encontro", "entrevista"))
    priority = 1 if any(w in norm for w in ("importante", "urgente", "prioritari", "critica", "principal")) else 2

    focus = ""
    foco_match = re.search(r"\b(?:foco(?:\s+em|\s+no|\s+na)?|assunto|sobre)\s+(.+)$", utterance, re.I)
    base_text = utterance
    if foco_match:
        focus = foco_match.group(1).strip(" .")
        base_text = utterance[: foco_match.start()].strip()

    cleaned = re.sub(
        r"^(?:jarvis\s+)?(?:agendar|agenda|marcar|marca|criar|novo|nova|adicionar|adiciona)\s+"
        r"(?:uma?\s+)?(?:compromisso|evento|reuniao|call)?\s*(?:de\s+|para\s+|com\s+)?",
        "",
        base_text.strip(),
        flags=re.I,
    )
    cleaned = re.sub(
        r"\b(?:hoje|amanha|amanhã|depois de amanh[aã]|dia\s+\d{1,2}(?:/\d{1,2})?|"
        r"das\s+\d{1,2}(?:[:h]\d{2})?\s+(?:as|às|ate|até|a)\s+\d{1,2}(?:[:h]\d{2})?|"
        r"(?:as|às)\s+\d{1,2}(?:[:h]\d{2})?\s*h?(?:oras?)?)\b",
        "",
        cleaned,
        flags=re.I,
    )
    title = " ".join(cleaned.split()).strip(" ,.-") or ("Reunião" if is_meeting else "Compromisso")
    if is_meeting and "reuni" not in normalize(title):
        title = f"Reunião: {title}"
    return {
        "title": title,
        "event_date": target_date,
        "start_time": start_t,
        "end_time": end_t,
        "focus_notes": focus,
        "priority": priority,
        "is_meeting": is_meeting,
    }


def parse_payment_details(utterance: str, today: date | None = None) -> dict[str, object]:
    """Extrai título, valor em reais e data de vencimento de uma fala de pagamento."""
    due = parse_target_date(utterance, today).isoformat()
    norm = normalize(utterance)
    amount = 0.0
    am = _AMOUNT_RE.search(norm)
    if am:
        raw = (am.group(1) or am.group(2) or "0").replace(",", ".")
        try:
            amount = float(raw)
        except ValueError:
            amount = 0.0
    cleaned = re.sub(
        r"^(?:jarvis\s+)?(?:cadastrar|adicionar|adiciona|lembrar|registrar|anotar|novo)\s+"
        r"(?:um\s+)?(?:pagamento|boleto|conta)\s*(?:de\s+|do\s+|da\s+)?",
        "",
        utterance.strip(),
        flags=re.I,
    )
    cleaned = re.sub(r"(?:r\$\s*)?\d+(?:[.,]\d{1,2})?\s*(?:reais|real|r\$)?", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\b(?:vence(?:ndo)?|para|pro|no|em|hoje|amanha|amanhã|dia\s+\d{1,2}(?:/\d{1,2})?|de)\b", "", cleaned, flags=re.I)
    title = " ".join(cleaned.split()).strip(" ,.-") or "Pagamento prioritário"
    return {"title": title, "amount_brl": amount, "due_date": due, "priority": 1}


def parse_project_update(utterance: str) -> dict[str, str]:
    """Extrai nome, squad, Escopo, Tempo, Custo e demandas de atualização de projeto."""
    text = re.sub(
        r"^(?:jarvis\s+)?(?:atualizar|registrar|cadastrar|salvar|definir)\s+(?:status\s+(?:do\s+|da\s+)?)?(?:projeto|etc|squad)\s*",
        "",
        utterance.strip(),
        flags=re.I,
    )
    keys = ("squad", "escopo", "tempo", "custo", "demandas", "demanda")
    pattern = re.compile(r"\b(" + "|".join(keys) + r")\b\s*[:=-]?\s*", re.I)
    matches = list(pattern.finditer(text))
    name = text[: matches[0].start()].strip(" ,.-") if matches else text.strip(" ,.-")
    fields: dict[str, str] = {"name": name or "Projeto Principal"}
    for idx, m in enumerate(matches):
        key = m.group(1).lower()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        val = text[m.end() : end].strip(" ,.-")
        if key in ("demanda", "demandas"):
            fields["active_demands"] = val
        elif key == "escopo":
            fields["scope_status"] = val
        elif key == "tempo":
            fields["time_status"] = val
        elif key == "custo":
            fields["cost_status"] = val
        elif key == "squad":
            fields["squad"] = val
    return fields
