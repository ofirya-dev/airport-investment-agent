import pytest

from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.store import Store
from airport_agent.evals.golden import REPO_ROOT

SNAPSHOT = REPO_ROOT / "data" / "snapshot"


def test_t12m_kpis_match_hand_calculation(table: KpiTable) -> None:
    bos = table.get("bos")
    assert bos is not None
    assert bos.passengers_t12m == 14_400_000  # 1.2M x 12
    assert bos.passengers_prior_t12m == 12_000_000
    assert bos.growth_yoy == pytest.approx(0.20)
    assert bos.vs_2019 == pytest.approx(0.20)
    assert bos.load_factor == pytest.approx(0.80)  # 14.4M / 18M seats
    assert bos.departures_per_runway == pytest.approx(36_000)  # 144k / 4 runways
    assert bos.hub_class == "large"


def test_ontime_kpis_are_flight_weighted(table: KpiTable) -> None:
    anc = table.get("ANC")
    assert anc is not None
    assert anc.ontime_flights_t12m == 350 * 12
    assert anc.taxi_out_min == pytest.approx(15.0)
    assert anc.intl_departure_share == pytest.approx(1_000 / 9_000)


def test_fare_premium_flags_markets_priced_above_the_distance_curve(table: KpiTable) -> None:
    sna, lax = table.get("SNA"), table.get("LAX")
    assert sna is not None and lax is not None
    assert sna.fare_premium is not None and lax.fare_premium is not None
    assert sna.fare_premium > 0
    assert sna.fare_premium > lax.fare_premium
    pwm = table.get("PWM")
    assert pwm is not None and pwm.fare_premium is None  # no DOT markets


def test_universe_excludes_airports_below_the_size_threshold(table: KpiTable) -> None:
    assert "XSM" in table.rows
    assert "XSM" not in {k.airport for k in table.universe}
    assert len(table.universe) == 8


def test_percentile_counts_ties_as_half(table: KpiTable) -> None:
    # Growth across the universe: BOS (20%) is above six airports and ties only with itself.
    bos = table.get("BOS")
    assert bos is not None
    assert table.percentile("growth_yoy", bos.growth_yoy) == pytest.approx(6.5 / 8)
    assert table.percentile("growth_yoy", None) is None
    assert table.percentile("fare_premium", 10.0) == pytest.approx(1.0)


def test_period_labels_cover_twelve_months(table: KpiTable) -> None:
    assert table.t12m_label == "2025-09 to 2026-08"
    assert table.ontime_label == "2025-09 to 2026-08"


def test_average_distance_skips_months_without_a_recorded_distance() -> None:
    # Snapshots built before missing distances were kept NULL hold them as 0 (e.g. SUU, a few
    # months in 2026); averaging them as 0 miles would pull the mean down.
    real_table = KpiTable(Store(SNAPSHOT))
    suu = real_table.get("SUU")
    assert suu is not None and suu.avg_distance_mi is not None
    row = real_table.store.query(
        "SELECT sum(avg_distance_mi * departures) / sum(departures) AS d "
        "FROM t100_airport_month WHERE airport = 'SUU' AND avg_distance_mi > 0 "
        "AND month > ?::DATE - INTERVAL 12 MONTH",
        [real_table.t100_month],
    )[0]
    assert suu.avg_distance_mi == pytest.approx(row["d"])
