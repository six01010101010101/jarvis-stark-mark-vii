"""Gerador e ranqueador de links confiáveis custo-benefício (voos e ônibus) pré-preenchidos."""

from __future__ import annotations

import urllib.parse

from jarvis.travel.models import FlightSearchResult, LocationPoint, TravelQuery, TrustedLink

_AIRLINE_SITES: dict[str, tuple[str, str]] = {
    "latam": ("LATAM Airlines", "https://www.latamairlines.com/br/pt"),
    "gol": ("GOL Linhas Aéreas", "https://www.voegol.com.br/"),
    "azul": ("Azul Linhas Aéreas", "https://www.voeazul.com.br/br/pt/home"),
    "tap": ("TAP Air Portugal", "https://www.flytap.com/pt-br/"),
    "iberia": ("Iberia", "https://www.iberia.com/br/"),
    "air france": ("Air France", "https://wwws.airfrance.com.br/"),
    "emirates": ("Emirates", "https://www.emirates.com/br/portuguese/"),
    "copa": ("Copa Airlines", "https://www.copaair.com/pt-br/"),
}


def is_safe_https_url(url: str) -> bool:
    """Valida que o link usa estritamente HTTPS com domínio válido."""
    try:
        parsed = urllib.parse.urlparse((url or "").strip())
    except Exception:
        return False
    return parsed.scheme == "https" and bool(parsed.netloc) and "." in parsed.netloc


def build_google_flights_url(origin: LocationPoint, dest: LocationPoint, query: TravelQuery) -> str:
    """Gera link exato do Google Flights (protobuf via fast-flights com fallback limpo)."""
    try:
        import fast_flights as ff

        legs = [ff.FlightQuery(date=query.departure_date, from_airport=origin.iata, to_airport=dest.iata)]
        trip = "one-way"
        if query.return_date:
            legs.append(ff.FlightQuery(date=query.return_date, from_airport=dest.iata, to_airport=origin.iata))
            trip = "round-trip"
        seat = query.seat_class if query.seat_class in ("economy", "premium-economy", "business", "first") else "economy"
        q = ff.create_query(
            flights=legs,
            seat=seat,
            trip=trip,
            passengers=ff.Passengers(adults=max(1, query.passengers)),
            language="pt-BR",
            currency="BRL",
        )
        url = str(q.url())
        if is_safe_https_url(url):
            return url
    except Exception:
        pass
    q_text = f"Flights to {dest.iata} from {origin.iata} on {query.departure_date}"
    if query.return_date:
        q_text += f" through {query.return_date}"
    return "https://www.google.com/travel/flights?" + urllib.parse.urlencode(
        {"q": q_text, "hl": "pt-BR", "curr": "BRL"}
    )


def build_flight_links(
    origin: LocationPoint,
    dest: LocationPoint,
    query: TravelQuery,
    flights: FlightSearchResult | None = None,
) -> list[TrustedLink]:
    """Monta lista ordenada de sites confiáveis para passagens aéreas na data exata."""
    dep = query.departure_date
    yymmdd = dep[2:4] + dep[5:7] + dep[8:10]
    g_url = (flights.query_url if flights and is_safe_https_url(flights.query_url) else "") or build_google_flights_url(
        origin, dest, query
    )
    ret_sky = f"/{query.return_date[2:4]}{query.return_date[5:7]}{query.return_date[8:10]}" if query.return_date else ""
    ret_kayak = f"/{query.return_date}" if query.return_date else ""
    trip_dec = f"roundtrip/{origin.iata}/{dest.iata}/{dep}/{query.return_date}" if query.return_date else f"oneway/{origin.iata}/{dest.iata}/{dep}"

    links = [
        TrustedLink(
            site="Google Flights",
            mode="aviao",
            url=g_url,
            reason="Compara direto nas cias aéreas sem taxa extra e mostra calendário de datas.",
            badge="Melhor custo-benefício",
        ),
        TrustedLink(
            site="Skyscanner",
            mode="aviao",
            url=f"https://www.skyscanner.com.br/transporte/passagens-aereas/{origin.iata.lower()}/{dest.iata.lower()}/{yymmdd}{ret_sky}/",
            reason="Excelente para cruzar companhias e alertas de queda de preço.",
            badge="Comparador global",
        ),
        TrustedLink(
            site="Kayak",
            mode="aviao",
            url=f"https://www.kayak.com.br/flights/{origin.iata}-{dest.iata}/{dep}{ret_kayak}?sort=bestflight_a",
            reason="Ordena automaticamente pelo melhor equilíbrio entre preço e duração.",
            badge="Custo x tempo",
        ),
        TrustedLink(
            site="Decolar",
            mode="aviao",
            url=f"https://www.decolar.com/shop/flights/results/{trip_dec}/{max(1, query.passengers)}/0/0",
            reason="Opção consolidada no Brasil com parcelamento em reais.",
            badge="Parcelamento BR",
        ),
    ]

    cheapest = flights.cheapest if flights else None
    top_airline = (cheapest.airline if cheapest else (flights.typical_airlines[0] if flights and flights.typical_airlines else "")).lower()
    for key, (label, site_url) in _AIRLINE_SITES.items():
        if key in top_airline:
            links.insert(
                1,
                TrustedLink(
                    site=f"{label} (Direto)",
                    mode="aviao",
                    url=site_url,
                    reason="Emissão direta com a companhia aérea sem intermediário.",
                    badge="Site oficial",
                ),
            )
            break

    return [lk for lk in links if is_safe_https_url(lk.url)]


def build_bus_links(origin: LocationPoint, dest: LocationPoint, query: TravelQuery) -> list[TrustedLink]:
    """Monta lista ordenada de portais rodoviários confiáveis já filtrados na rota e data."""
    if not (origin.bus_reachable and dest.bus_reachable):
        return []
    orig_slug = origin.bus_slug or "sao-paulo-sp"
    dest_slug = dest.bus_slug or ""
    dep = query.departure_date
    if not dest_slug:
        return [
            TrustedLink(
                site="ClickBus",
                mode="onibus",
                url="https://www.clickbus.com.br/",
                reason="Maior comparador de rodoviárias e viações oficiais do Brasil.",
                badge="Rodoviária oficial",
            ),
        ]

    links = [
        TrustedLink(
            site="ClickBus",
            mode="onibus",
            url=f"https://www.clickbus.com.br/onibus/{orig_slug}/{dest_slug}?departureDate={dep}",
            reason="Maior cobertura de viações oficiais com seleção de poltrona na data exata.",
            badge="Melhor cobertura",
        ),
        TrustedLink(
            site="Quero Passagem",
            mode="onibus",
            url=f"https://queropassagem.com.br/onibus/{orig_slug}-para-{dest_slug}",
            reason="Compara horários de rodoviária com tarifas competitivas.",
            badge="Comparador BR",
        ),
        TrustedLink(
            site="Buson",
            mode="onibus",
            url=f"https://www.buson.com.br/passagem-de-onibus/{orig_slug}/{dest_slug}",
            reason="Forte em rotas intermunicipais e interestaduais do Brasil.",
            badge="Confiável",
        ),
        TrustedLink(
            site="Buser",
            mode="onibus",
            url=f"https://www.buser.com.br/onibus/{orig_slug}/{dest_slug}",
            reason="Costuma oferecer tarifas promocionais competitivas em trechos populares.",
            badge="Custo-benefício",
        ),
    ]
    return [lk for lk in links if is_safe_https_url(lk.url)]


def rank_trusted_links(
    origin: LocationPoint,
    dest: LocationPoint,
    query: TravelQuery,
    flights: FlightSearchResult | None,
    bus_links: list[TrustedLink],
) -> tuple[list[TrustedLink], TrustedLink | None]:
    """Combina e escolhe o melhor link confiável de acordo com o modo e a oferta."""
    flight_links = build_flight_links(origin, dest, query, flights) if query.mode in ("aviao", "ambos") else []
    if query.mode == "onibus" and bus_links:
        combined = bus_links + flight_links[:1]
    elif query.mode == "aviao" or not bus_links:
        combined = flight_links
    else:
        combined = flight_links[:2] + bus_links[:2] + flight_links[2:3]
    best = combined[0] if combined else None
    return combined, best
