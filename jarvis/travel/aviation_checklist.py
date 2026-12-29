"""Checklist inteligente de aviação, bagagem (ANAC), vistos, passaporte, vacinas e clima."""

from __future__ import annotations

from dataclasses import dataclass

from jarvis.travel.models import LocationPoint, TravelWeather

_SCHENGEN = frozenset({"PT", "ES", "FR", "IT", "DE", "NL", "CH", "BE", "AT", "GR", "SE", "NO", "DK", "PL", "CZ"})
_MERCOSUL_RG = frozenset({"AR", "UY", "PY", "CL", "CO", "PE", "BO", "EC"})
_YELLOW_FEVER_ALERT = frozenset({"PA", "CO", "PE", "BO", "ZA", "AU", "TH", "CR", "EC"})


@dataclass(frozen=True)
class TravelChecklist:
    """Checklist estruturado de documentos, bagagem, embarque e mala climática."""

    destination_label: str
    is_international: bool
    documents: tuple[str, ...]
    baggage: tuple[str, ...]
    boarding: tuple[str, ...]
    packing: tuple[str, ...]
    spoken_summary: str
    cards: tuple[dict[str, str], ...]


def _doc_rules(dest: LocationPoint) -> tuple[str, ...]:
    cc = dest.country_code.upper()
    if cc == "BR":
        return (
            "Documento oficial com foto válido (RG, CNH digital/física ou Passaporte).",
            "Cartão de embarque no celular (check-in online abre 48h a 72h antes).",
        )
    if cc in _MERCOSUL_RG:
        return (
            f"Passaporte válido OU RG brasileiro emitido há menos de 10 anos em bom estado (CNH não vale para entrar em {dest.country}).",
            "Isenção de visto de turismo para brasileiros (estadia curta); seguro viagem fortemente recomendado.",
        )
    if cc in _SCHENGEN:
        return (
            f"Passaporte válido (mínimo 3 meses após o retorno de {dest.country}) — sem visto de turismo até 90 dias.",
            "Seguro viagem obrigatório com cobertura mínima de 30.000 euros (Tratado de Schengen).",
            "Comprovante de hospedagem, passagem de volta e comprovação financeira; confirme regras vigentes do ETIAS antes do embarque.",
        )
    if cc == "GB":
        return (
            "Passaporte válido + autorização eletrônica ETA do Reino Unido (solicitar no site oficial gov.uk antes do voo).",
            "Comprovante de hospedagem, retorno e seguro viagem recomendados.",
        )
    if cc == "US":
        return (
            "Passaporte válido + visto americano (B1/B2) válido obrigatório antes do embarque.",
            "Comprovante de endereço da hospedagem nos EUA e passagem de retorno para a imigração.",
        )
    if cc == "CA":
        return (
            "Passaporte válido + visto canadense (ou eTA eletrônico se tiver visto americano válido ou visto canadense recente).",
            "Seguro viagem e comprovante de hospedagem/retorno.",
        )
    if cc == "JP":
        return (
            "Passaporte brasileiro eletrônico válido (isenção de visto de curta duração até 90 dias; confirmar vigência oficial).",
            "Preencher o Visit Japan Web antes do voo para agilizar imigração e alfândega.",
        )
    if cc == "MX":
        return (
            "Passaporte válido + visto mexicano (isento se você possuir visto válido dos EUA, Canadá, Reino Unido, Japão ou Schengen).",
            "Comprovante de hospedagem e passagem de volta.",
        )
    base = [
        f"Passaporte válido (mínimo 6 meses de validade) — confirme exigência atual de visto/e-visa no consulado de {dest.country}.",
        "Seguro viagem internacional e comprovantes de hospedagem e retorno.",
    ]
    if cc in _YELLOW_FEVER_ALERT:
        base.append("Certificado Internacional de Vacinação contra Febre Amarela (CIVP pelo Meu SUS Digital, vacina >= 10 dias antes).")
    return tuple(base)


def _baggage_rules(is_intl: bool, mode: str) -> tuple[str, ...]:
    if mode == "onibus":
        return (
            "Bagagem de porão gratuita padrão ANTT: até 30 kg (confira política específica na FlixBus/Buser).",
            "Bagagem de mão na cabine: até 5 kg com documento, carregador e casaco leve (ar-condicionado forte).",
        )
    rules = [
        "Mala de mão padrão ANAC: até 10 kg (máx. 55 × 35 × 25 cm) + 1 item pessoal sob o assento (mochila/bolsa).",
        "Baterias de lítio, power banks e notebooks vão SOMENTE na bagagem de mão (proibido despachar).",
    ]
    if is_intl:
        rules.append("Líquidos na cabine internacional: frascos de até 100 ml dentro de saco plástico transparente de até 1 litro.")
    return tuple(rules)


def _boarding_rules(is_intl: bool, mode: str) -> tuple[str, ...]:
    if mode == "onibus":
        return ("Chegar à rodoviária com 30 a 40 minutos de antecedência com documento original com foto.",)
    if is_intl:
        return (
            "Chegar ao aeroporto com 3 horas de antecedência (despacho + controle de passaporte).",
            "Conexões internacionais: reserve ao menos 2h de folga entre voos para imigração/alfândega.",
        )
    return (
        "Chegar ao aeroporto com 1h30 a 2h de antecedência (portão fecha ~20 min antes da decolagem).",
        "Conexões nacionais: prefira ao menos 1h de intervalo entre trechos.",
    )


def _packing_from_weather(weather: TravelWeather | None) -> tuple[str, ...]:
    if weather is None or weather.source == "unavailable":
        return ("Confira o clima 3 dias antes de fechar a mala e leve uma camada extra para o ar-condicionado do transporte.",)
    items: list[str] = []
    if (weather.rain_prob_pct or 0) >= 45:
        items.append(f"Chuva provável ({weather.rain_prob_pct}%): leve capa impermeável ou guarda-chuva compacto e calçado resistente à água.")
    if weather.temp_min_c is not None and weather.temp_min_c <= 14.0:
        items.append(f"Mínima fria ({weather.temp_min_c:.0f}°C): leve casaco corta-vento, blusa térmica/segunda pele e meias quentes.")
    if weather.temp_max_c is not None and weather.temp_max_c >= 29.0:
        items.append(f"Calor previsto ({weather.temp_max_c:.0f}°C): roupas leves, protetor solar, óculos escuros e garrafa de água.")
    if not items:
        items.append(f"Clima ameno ({weather.temp_min_c:.0f}°–{weather.temp_max_c:.0f}°C): leve roupas versáteis em camadas.")
    return tuple(items)


def build_travel_checklist(
    dest: LocationPoint,
    *,
    mode: str = "aviao",
    weather: TravelWeather | None = None,
) -> TravelChecklist:
    """Monta checklist completo de documentos, bagagem, embarque e mala climática."""
    is_intl = dest.country_code.upper() != "BR"
    docs = _doc_rules(dest)
    bags = _baggage_rules(is_intl, mode)
    boarding = _boarding_rules(is_intl, mode)
    packing = _packing_from_weather(weather)

    tipo = "internacional" if is_intl else "nacional"
    spoken = (
        f"Checklist de viagem {tipo} para {dest.display_name}. "
        f"Documentos: {docs[0]} "
        f"Bagagem: {bags[0]} "
        f"Embarque: {boarding[0]} "
        f"Mala: {packing[0]}"
    )
    cards = (
        {"nome": f"Documentos · {dest.name}", "valor": "Internacional" if is_intl else "Nacional", "detalhe": docs[0][:76], "icone": "viagem"},
        {"nome": "Bagagem (ANAC)" if mode != "onibus" else "Bagagem (Ônibus)", "valor": "10 kg + item" if mode != "onibus" else "30 kg + mão", "detalhe": bags[0][:76], "icone": "aviao" if mode != "onibus" else "onibus"},
        {"nome": "Mala e Clima", "valor": f"{weather.temp_min_c:.0f}°–{weather.temp_max_c:.0f}°C" if weather and weather.temp_min_c is not None and weather.temp_max_c is not None else "Conferir", "detalhe": packing[0][:76], "icone": "clima"},
    )
    return TravelChecklist(dest.display_name, is_intl, docs, bags, boarding, packing, spoken, cards)
