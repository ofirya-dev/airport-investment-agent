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
