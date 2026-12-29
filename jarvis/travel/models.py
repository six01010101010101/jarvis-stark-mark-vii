"""Modelos de dados tipados para o subprojeto de Viagens e Aviação do J.A.R.V.I.S."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class LocationPoint:
    """Representa uma cidade, estado ou destino internacional resolvido."""

    name: str
    state: str
    country: str
    country_code: str
    iata: str
    lat: float
    lon: float
    bus_reachable: bool = True
    bus_slug: str = ""
    region: str = ""

    @property
    def display_name(self) -> str:
        if self.country_code == "BR" and self.state:
            return f"{self.name} ({self.state})"
        if self.country and self.country.lower() != self.name.lower():
            return f"{self.name}, {self.country}"
        return self.name


@dataclass(frozen=True)
class TravelQuery:
    """Consulta estruturada extraída da fala ou texto do usuário."""

    raw_text: str
    origin_text: str
    destination_text: str
    departure_date: str  # YYYY-MM-DD
    return_date: str | None = None
    mode: str = "ambos"  # aviao | onibus | ambos
    passengers: int = 1
    date_explicit: bool = False
    seat_class: str = "economy"


@dataclass(frozen=True)
class FlightOption:
    """Uma opção real de voo retornada por provedor ao vivo."""

    airline: str
    price_brl: float | None
    currency: str
    duration_minutes: int | None
    stops: int
    departure_time: str
    arrival_time: str
    origin_iata: str
    destination_iata: str
    aircraft: str = ""
    booking_url: str = ""
    source: str = ""


@dataclass(frozen=True)
class FlightSearchResult:
    """Resultado consolidado de consulta aérea para uma data específica."""

    available: bool | None  # True=voos encontrados, False=sem voos na data, None=não verificado ao vivo
    options: tuple[FlightOption, ...] = ()
    estimated_duration_min: int | None = None
    distance_km: float | None = None
    typical_airlines: tuple[str, ...] = ()
    source: str = ""
    note: str = ""
    query_url: str = ""

    @property
    def cheapest(self) -> FlightOption | None:
        priced = [o for o in self.options if o.price_brl is not None and o.price_brl > 0]
        if priced:
            return min(priced, key=lambda o: float(o.price_brl or 0.0))
        return self.options[0] if self.options else None


@dataclass(frozen=True)
class TrustedLink:
    """Link confiável e pré-preenchido para consulta ou compra."""

    site: str
    mode: str  # aviao | onibus
    url: str
    reason: str
    badge: str = ""


@dataclass(frozen=True)
class BusSearchResult:
    """Resultado consolidado de rota rodoviária (distância, duração, viações e links)."""

    available_by_road: bool
    distance_km: float | None = None
    estimated_duration_min: int | None = None
    operators: tuple[str, ...] = ()
    note: str = ""
    booking_links: tuple[TrustedLink, ...] = ()


@dataclass(frozen=True)
class TravelWeather:
    """Previsão ou média climática histórica para a data da viagem no destino."""

    city: str
    target_date: str
    temp_min_c: float | None = None
    temp_max_c: float | None = None
    rain_prob_pct: int | None = None
    condition: str = ""
    summary: str = ""
    source: str = ""  # forecast | historical_average | unavailable


@dataclass
class TravelPlan:
    """Plano completo de viagem com voos, ônibus, clima, links, cartões e síntese."""

    query: TravelQuery
    origin: LocationPoint
    destination: LocationPoint
    flights: FlightSearchResult | None
    bus: BusSearchResult | None
    weather: TravelWeather | None
    links: list[TrustedLink] = field(default_factory=list)
    best_link: TrustedLink | None = None
    local_analysis: str = ""
    spoken_summary: str = ""
    chat_summary: str = ""
    cards: list[dict[str, str]] = field(default_factory=list)
    created_at: str = ""
