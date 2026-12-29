"""Pacote de Planejamento de Viagens e Aviação do J.A.R.V.I.S. (local-first)."""

from __future__ import annotations

from jarvis.travel.aviation_checklist import TravelChecklist, build_travel_checklist
from jarvis.travel.date_comparator import DateCandidate, DateComparisonResult, compare_best_dates
from jarvis.travel.itinerary_builder import TravelItinerary, build_day_by_day_itinerary
from jarvis.travel.models import (
    BusSearchResult,
    FlightOption,
    FlightSearchResult,
    LocationPoint,
    TravelPlan,
    TravelQuery,
    TravelWeather,
    TrustedLink,
)
from jarvis.travel.planner_service import TravelPlannerService
from jarvis.travel.query_parser import parse_travel_query

__all__ = [
    "BusSearchResult",
    "DateCandidate",
    "DateComparisonResult",
    "FlightOption",
    "FlightSearchResult",
    "LocationPoint",
    "TravelChecklist",
    "TravelItinerary",
    "TravelPlan",
    "TravelPlannerService",
    "TravelQuery",
    "TravelWeather",
    "TrustedLink",
    "build_day_by_day_itinerary",
    "build_travel_checklist",
    "compare_best_dates",
    "parse_travel_query",
]
