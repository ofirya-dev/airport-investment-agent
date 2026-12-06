from airport_agent.analytics.geography import (
    airports_in_states,
    region_states,
    resolve_airport,
)
from airport_agent.analytics.kpis import KpiTable


def test_region_names_are_forgiving() -> None:
    assert region_states("New England") == ["CT", "MA", "ME", "NH", "RI", "VT"]
    assert region_states("new_england") == region_states("new-england")
    assert region_states("atlantis") is None


def test_airports_in_states_are_ordered_by_traffic(table: KpiTable) -> None:
    assert airports_in_states(["MA", "RI", "ME"], table) == ["BOS", "PVD", "PWM", "XSM"]


def test_resolve_codes_aliases_and_cities(table: KpiTable) -> None:
    assert resolve_airport("sfo", table).candidates[0].airport == "SFO"
    la = resolve_airport("LA", table)
    assert [c.airport for c in la.candidates] == ["LAX"]
    assert resolve_airport("Santa Ana", table).candidates[0].airport == "SNA"
    assert resolve_airport("Orange County", table).candidates[0].airport == "SNA"


def test_resolve_reports_ambiguity_and_misses(table: KpiTable) -> None:
    many = resolve_airport("International", table)
    assert many.ambiguous and len(many.candidates) == 5
    assert many.candidates[0].airport == "LAX"  # ordered by traffic
    assert resolve_airport("Atlantis", table).candidates == []
