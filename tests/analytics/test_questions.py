"""Congestion, long-haul and unmet demand: the analytics behind three of the brief's questions."""

import pytest

from airport_agent.analytics.congestion import compare_congestion
from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.long_haul import long_haul_share
from airport_agent.analytics.unmet_demand import unmet_demand


def test_congestion_compares_two_airports_on_a_national_scale(table: KpiTable) -> None:
    result = compare_congestion(["SNA", "LAX", "ZZZ"], table)

    assert [a.airport for a in result.airports] == ["LAX", "SNA"]  # LAX busier on every metric
    assert result.unknown == ["ZZZ"]
    lax, sna = result.airports
    assert lax.index is not None and sna.index is not None
    assert 0 <= sna.index < lax.index <= 100
    per_runway = {i.metric: i.value for i in sna.indicators}["departures_per_runway"]
    assert per_runway == pytest.approx(42_000)  # 3,500 x 12 on one runway


def test_long_haul_share_combines_domestic_and_international(table: KpiTable) -> None:
    result = long_haul_share("ANC", table, threshold_mi=3_000)
    assert result is not None

    assert result.domestic_flights == 350 * 12
    assert result.domestic_long_haul_flights == 20 * 12  # ATL and IAH only; ORD is 2,846 mi
    assert result.domestic_long_haul_share == pytest.approx(20 / 350)
    assert result.international_departures == 12_000
    assert result.international_counted_as_long_haul
    domestic_deps = 108_000 - 12_000
    expected = (20 / 350 * domestic_deps + 12_000) / 108_000
    assert result.combined_estimate_share == pytest.approx(expected)
    # The estimate rests on an extrapolation, and says so.
    assert any("cargo flights included" in a for a in result.assumptions)
    assert result.top_long_routes[0].dest == "ATL"


def test_long_haul_reports_both_common_definitions(table: KpiTable) -> None:
    result = long_haul_share("ANC", table)
    assert result is not None

    assert [t.threshold_mi for t in result.by_definition] == [3_000, 2_485]  # 2,485 mi = 4,000 km
    at_3000, at_2485 = result.by_definition
    assert at_3000.passenger_flights_share == result.domestic_long_haul_share
    assert at_3000.all_departures_share == result.combined_estimate_share
    # ORD (2,846 mi) is long-haul only under the shorter definition.
    assert at_2485.passenger_flights_share is not None
    assert at_3000.passenger_flights_share is not None
    assert at_2485.passenger_flights_share > at_3000.passenger_flights_share


def test_long_haul_threshold_is_a_parameter(table: KpiTable) -> None:
    result = long_haul_share("ANC", table, threshold_mi=5_000)
    assert result is not None
    assert result.domestic_long_haul_flights == 0
    assert not result.international_counted_as_long_haul
    assert result.combined_estimate_share == 0
    assert long_haul_share("ZZZ", table) is None


def test_unmet_demand_sums_monthly_shortfalls_above_the_target(table: KpiTable) -> None:
    result = unmet_demand("SFO", table, target_load_factor=0.85)
    assert result is not None

    # Only July and August (2.3M passengers on 2.4M seats) exceed 85%:
    # each needs 2.3M / 0.85 = 2,705,882 seats, a shortfall of 305,882.
    assert result.months_above_target == 2
    assert result.seat_shortfall_t12m == 2 * 305_882
    # 28.8M seats over 204k departures = 141.18 seats each.
    assert result.extra_departures_t12m == round(2 * 305_882 / (28_800_000 / 204_000))
    assert {e.signal for e in result.evidence} >= {"load_factor", "fare_premium", "taxi_out_min"}


def test_unmet_demand_is_zero_when_planes_have_room(table: KpiTable) -> None:
    result = unmet_demand("PVD", table)  # 75% load factor all year
    assert result is not None
    assert result.seat_shortfall_t12m == 0
    assert result.extra_departures_t12m == 0


def test_headroom_deficit_is_not_rejected_demand(table: KpiTable) -> None:
    # Every observed passenger flew, yet the deficit is positive: it measures how full flights
    # ran against the target, so the result must not present it as travellers turned away.
    result = unmet_demand("SFO", table)
    assert result is not None
    assert result.seat_shortfall_t12m > 0
    assert all(m.passengers <= m.seats for m in result.months)
    assert "not rejected demand" in result.measure
    text = " ".join(result.caveats + result.assumptions).lower()
    assert "rejected demand is unknown" in text
    assert "not a lower bound of rejected demand" in text
    assert "is a lower bound" not in text.replace("not a lower bound", "")


def test_no_deficit_when_the_target_equals_the_fullest_month(table: KpiTable) -> None:
    fullest = max(2_300_000 / 2_400_000, 2_000_000 / 2_400_000)
    result = unmet_demand("SFO", table, target_load_factor=fullest)
    assert result is not None
    assert result.months_above_target == 0
    assert result.seat_shortfall_t12m == 0


def test_a_lower_target_raises_the_deficit(table: KpiTable) -> None:
    deficits = [unmet_demand("SFO", table, t) for t in (0.95, 0.85, 0.80)]
    values = [d.seat_shortfall_t12m for d in deficits if d is not None]
    assert values == sorted(values) and values[0] < values[-1]
    # At 80% every month (83% normal, 96% peak) is above the target.
    assert deficits[-1] is not None and deficits[-1].months_above_target == 12


def test_unmet_demand_reports_the_deficit_as_a_range_over_targets(table: KpiTable) -> None:
    result = unmet_demand("SFO", table, target_load_factor=0.87)
    assert result is not None

    targets = [t.target_load_factor for t in result.target_sensitivity]
    assert targets == [0.80, 0.85, 0.87, 0.90]  # the standard three plus the one asked for
    asked = result.target_sensitivity[2]
    assert asked.seat_shortfall_t12m == result.seat_shortfall_t12m
    assert asked.months_above_target == result.months_above_target
    deficits = [t.seat_shortfall_t12m for t in result.target_sensitivity]
    assert deficits == sorted(deficits, reverse=True)


def test_deficit_sums_months_rather_than_averaging_the_year(table: KpiTable) -> None:
    result = unmet_demand("SFO", table, 0.85)
    assert result is not None
    passengers = sum(m.passengers for m in result.months)
    seats = sum(m.seats for m in result.months)
    annual = max(0, round(passengers / 0.85 - seats))
    assert result.seat_shortfall_t12m > annual  # quiet months do not offset the peak


def test_missing_months_are_reported_not_counted_as_zero(
    table: KpiTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    query = table.store.query

    def first_nine(sql: str, params: list[object] | None = None) -> list[dict[str, object]]:
        rows = query(sql, params)
        return rows[:9] if "t100_airport_month" in sql else rows

    monkeypatch.setattr(table.store, "query", first_nine)
    result = unmet_demand("SFO", table)
    assert result is not None
    assert result.months_covered == 9
    assert any("9 of 12 months" in c and "unknown, not zero" in c for c in result.caveats)
