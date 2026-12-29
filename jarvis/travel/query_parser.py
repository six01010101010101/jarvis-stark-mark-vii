"""Parser natural em PT-BR para consultas de viagem, aviação, ônibus e datas específicas."""

from __future__ import annotations

import calendar
import re
import unicodedata
from datetime import date, timedelta

from jarvis.text_utils import normalize
from jarvis.travel.models import TravelQuery

_MONTHS: dict[str, int] = {
    "janeiro": 1, "jan": 1, "fevereiro": 2, "fev": 2, "marco": 3, "mar": 3,
    "abril": 4, "abr": 4, "maio": 5, "mai": 5, "junho": 6, "jun": 6,
    "julho": 7, "jul": 7, "agosto": 8, "ago": 8, "setembro": 9, "set": 9,
    "outubro": 10, "out": 10, "novembro": 11, "nov": 11, "dezembro": 12, "dez": 12,
}
_WEEKDAYS: dict[str, int] = {
    "segunda": 0, "terca": 1, "quarta": 2, "quinta": 3, "sexta": 4, "sabado": 5, "domingo": 6,
}

_FLIGHT_HINTS = re.compile(r"\b(aviao|voo|voos|aere[oa]s?|aeroporto|companhia\s+aerea|aviacao|passagem\s+aerea)\b")
_BUS_HINTS = re.compile(r"\b(onibus|rodoviaria|viacao|busao|buser|clickbus|flixbus|terrestre)\b")

_MONTH_PAT = "|".join(_MONTHS.keys())
_RANGE_NUM_RE = re.compile(r"\b(?:de|do\s+dia|entre)\s+(\d{1,2})(?:/(\d{1,2}))?\s+(?:a|ate|ao)\s+(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")
_RANGE_WORD_RE = re.compile(rf"\b(?:de|do\s+dia|entre)\s+(\d{{1,2}})\s+(?:a|ate)\s+(\d{{1,2}})\s+de\s+({_MONTH_PAT})(?:\s+de\s+(\d{{4}}))?\b")
_DATE_NUM_RE = re.compile(r"\b(?:no\s+dia|para\s+o\s+dia|pro\s+dia|dia|em)?\s*(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")
_DATE_WORD_RE = re.compile(rf"\b(?:no\s+dia|para\s+o\s+dia|pro\s+dia|dia|em)?\s*(\d{{1,2}})\s+de\s+({_MONTH_PAT})(?:\s+de\s+(\d{{4}}))?\b")
_DAY_ONLY_RE = re.compile(r"\b(?:no\s+dia|para\s+o\s+dia|pro\s+dia|dia)\s+(\d{1,2})\b")

_STOP_CLAUSE = (
    r"(?=\s+(?:no\s+dia|para\s+o\s+dia|pro\s+dia|dia\s+\d+|(?:em|de|do\s+dia|entre|para)\s+\d+|amanha|hoje|"
    r"depois\s+de\s+amanha|proxima|proximo|semana|mes\s+que\s+vem|de\s+aviao|de\s+onibus|por\s+aviao|por\s+onibus|"
    r"aviao|onibus|saindo|partindo|com\s+clima|e\s+ver|e\s+me|e\s+qual|quanto|qual|volta|voltando|"
    r"segunda|terca|quarta|quinta|sexta|sabado|domingo|\d{1,2}/\d{1,2})\b|[?.!,;]|$)"
)


def _norm_keep_slash(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").casefold())
    no_acc = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^\w\s/-]", " ", no_acc).split())


def _safe_date(year: int, month: int, day: int) -> date | None:
    if month < 1 or month > 12:
        return None
    max_day = calendar.monthrange(year, month)[1]
    if day < 1 or day > max_day:
        return None
    return date(year, month, day)


def _resolve_future_date(day: int, month: int, year_raw: str | None, today: date) -> date | None:
    if year_raw:
        y = int(year_raw)
        if y < 100:
            y += 2000
        return _safe_date(y, month, day)
    cand = _safe_date(today.year, month, day)
    if cand is None:
        return None
    if cand < today:
        cand = _safe_date(today.year + 1, month, day) or cand
    return cand


def extract_travel_dates(utterance: str, today: date | None = None) -> tuple[str, str | None, bool]:
    """Extrai (ida_iso, volta_iso, foi_explicita) a partir de frase natural PT-BR."""
    ref = today or date.today()
    norm = _norm_keep_slash(utterance)

    if m := _RANGE_WORD_RE.search(norm):
        month = _MONTHS[m.group(3)]
        dep = _resolve_future_date(int(m.group(1)), month, m.group(4), ref)
        ret = _resolve_future_date(int(m.group(2)), month, m.group(4), ref)
        if dep:
            return dep.isoformat(), (ret.isoformat() if ret and ret >= dep else None), True

    if m := _RANGE_NUM_RE.search(norm):
        m_end = int(m.group(4))
        m_start = int(m.group(2)) if m.group(2) else m_end
        dep = _resolve_future_date(int(m.group(1)), m_start, m.group(5), ref)
        ret = _resolve_future_date(int(m.group(3)), m_end, m.group(5), ref)
        if dep:
            return dep.isoformat(), (ret.isoformat() if ret and ret >= dep else None), True

    dates_found: list[date] = []
    for m in _DATE_NUM_RE.finditer(norm):
        d = _resolve_future_date(int(m.group(1)), int(m.group(2)), m.group(3), ref)
        if d:
            dates_found.append(d)
    for m in _DATE_WORD_RE.finditer(norm):
        d = _resolve_future_date(int(m.group(1)), _MONTHS[m.group(2)], m.group(3), ref)
        if d and d not in dates_found:
            dates_found.append(d)
    if dates_found:
        dates_found.sort()
        ret = dates_found[1].isoformat() if len(dates_found) > 1 and dates_found[1] >= dates_found[0] else None
        return dates_found[0].isoformat(), ret, True

    if "depois de amanha" in norm:
        return (ref + timedelta(days=2)).isoformat(), None, True
    if "amanha" in norm:
        return (ref + timedelta(days=1)).isoformat(), None, True
    if re.search(r"\bhoje\b", norm):
        return ref.isoformat(), None, True
    if "mes que vem" in norm or "proximo mes" in norm:
        nxt_month = 1 if ref.month == 12 else ref.month + 1
        nxt_year = ref.year + 1 if ref.month == 12 else ref.year
        return (_safe_date(nxt_year, nxt_month, min(ref.day, 28)) or (ref + timedelta(days=30))).isoformat(), None, True
    if "semana que vem" in norm or "proxima semana" in norm:
        return (ref + timedelta(days=7)).isoformat(), None, True

    for wd_name, wd_idx in _WEEKDAYS.items():
        if re.search(rf"\b{wd_name}\b", norm):
            delta = (wd_idx - ref.weekday()) % 7 or 7
            return (ref + timedelta(days=delta)).isoformat(), None, True

    if m := _DAY_ONLY_RE.search(norm):
        day_num = int(m.group(1))
        cand = _safe_date(ref.year, ref.month, day_num)
        if cand is None or cand < ref:
            nm = 1 if ref.month == 12 else ref.month + 1
            ny = ref.year + 1 if ref.month == 12 else ref.year
            cand = _safe_date(ny, nm, day_num)
        if cand:
            return cand.isoformat(), None, True

    return (ref + timedelta(days=7)).isoformat(), None, False


def detect_transport_mode(utterance: str) -> str:
    """Identifica se o pedido é só 'aviao', só 'onibus' ou 'ambos'."""
    norm = normalize(utterance)
    has_flight, has_bus = bool(_FLIGHT_HINTS.search(norm)), bool(_BUS_HINTS.search(norm))
    return "aviao" if (has_flight and not has_bus) else ("onibus" if (has_bus and not has_flight) else "ambos")


def _clean_place(text: str) -> str:
    cleaned = re.sub(r"^(?:o|a|os|as|ao|aos|pro|pra|para|de|do|da|dos|das)\s+", "", (text or "").strip(), flags=re.I)
    return re.sub(r"\s+(?:de|do|da|em|no|na|por|com|e)$", "", cleaned, flags=re.I).strip(" .,?!;:")


def parse_travel_query(utterance: str, *, default_origin: str = "São Paulo", today: date | None = None) -> TravelQuery:
    """Converte frase natural em TravelQuery estruturada."""
    raw = (utterance or "").strip()
    norm = normalize(raw)
    dep, ret, explicit = extract_travel_dates(raw, today=today)
    mode = detect_transport_mode(raw)
    origin, dest = default_origin, ""

    m_pair = re.search(
        rf"\b(?:saindo\s+d[eoa]|partindo\s+d[eoa]|de)\s+([a-z][a-z\s]{{1,32}}?)\s+(?:para|pra|pro|a)\s+(?:o\s+|a\s+)?([a-z][a-z\s]{{1,36}}?){_STOP_CLAUSE}",
        norm,
    )
    if m_pair:
        cand_orig = _clean_place(m_pair.group(1))
        if cand_orig not in ("aviao", "onibus", "viagem", "passagem", "voo", "ida", "volta"):
            origin = cand_orig
        dest = _clean_place(m_pair.group(2))

    if origin == default_origin:
        if m_orig := re.search(rf"\b(?:saindo|partindo)\s+d[eoa]s?\s+([a-z][a-z\s]{{1,32}}?){_STOP_CLAUSE}", norm):
            origin = _clean_place(m_orig.group(1)) or default_origin

    if not dest:
        if m_dest := re.search(rf"\b(?:para|pra|pro|destino|ir\s+a|voar\s+para|viajar\s+a)\s+(?:o\s+|a\s+)?([a-z][a-z\s]{{1,36}}?){_STOP_CLAUSE}", norm):
            dest = _clean_place(m_dest.group(1))

    pax_m = re.search(r"\b(\d+)\s*(?:pessoas?|passageiros?|adultos?|passagens?)\b", norm)
    passengers = max(1, min(9, int(pax_m.group(1)))) if pax_m else 1
    seat = "business" if re.search(r"\b(executiva|business|primeira\s+classe)\b", norm) else "economy"
    return TravelQuery(raw, origin or default_origin, dest, dep, ret, mode, passengers, explicit, seat)
