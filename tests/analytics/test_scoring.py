import pytest
from pydantic import ValidationError

from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.scoring import Weights, rank_airports

NEW_ENGLAND = ["BOS", "PVD", "PWM", "XSM"]


def test_scores_are_the_weighted_sum_of_percentiles(table: KpiTable) -> None:
    ranking = rank_airports(NEW_ENGLAND, table)

    assert sum(ranking.weights.values()) == pytest.approx(1.0)
    for s in ranking.scores:
        assert s.score == pytest.approx(sum(c.points for c in s.components), abs=0.1)
    pwm = next(s for s in ranking.scores if s.airport == "PWM")
    growth = next(c for c in pwm.components if c.name == "growth")
    assert growth.percentile == pytest.approx(7.5 / 8)  # highest growth in the universe
    assert growth.points == pytest.approx(100 * 0.30 * 7.5 / 8, abs=0.01)


def test_ranking_is_sorted_and_excludes_small_airports(table: KpiTable) -> None:
    ranking = rank_airports(NEW_ENGLAND, table)

    assert [s.rank for s in ranking.scores] == [1, 2, 3]
    assert [s.score for s in ranking.scores] == sorted(
        (s.score for s in ranking.scores), reverse=True
    )
    assert [e.airport for e in ranking.excluded] == ["XSM"]
    assert "below the 100,000 threshold" in ranking.excluded[0].reason


def test_unknown_airports_are_reported_not_dropped(table: KpiTable) -> None:
    ranking = rank_airports(["BOS", "ZZZ"], table)
    assert ranking.excluded[0].airport == "ZZZ"


def test_complete_data_has_point_bounds(table: KpiTable) -> None:
    for s in rank_airports(["BOS", "PVD"], table).scores:
        assert s.weighted_coverage == 1.0 and not s.provisional
        assert s.score_lower_bound == s.score_upper_bound == s.score


def test_missing_component_widens_the_bounds(table: KpiTable) -> None:
    pwm = rank_airports(["PWM"], table).scores[0]
    pricing = next(c for c in pwm.components if c.name == "pricing")
    assert pricing.imputed  # no DOT fare data for PWM in the fixture
    assert pwm.weighted_coverage == pytest.approx(0.85)
    assert pwm.score_lower_bound is not None and pwm.score_upper_bound is not None
    assert pwm.score_lower_bound <= pwm.score <= pwm.score_upper_bound
    assert pwm.score_upper_bound - pwm.score_lower_bound == pytest.approx(15.0, abs=0.2)
    assert not pwm.provisional  # 85% coverage is above the 80% threshold


def test_low_coverage_is_provisional(table: KpiTable) -> None:
    # With pricing carrying most of the weight, a missing fare leaves little evidence.
    weights = Weights(growth=0.1, utilisation=0.1, scale=0.1, pricing=0.6, airfield=0.1)
    pwm = rank_airports(["PWM"], table, weights).scores[0]
    assert pwm.weighted_coverage == pytest.approx(0.4)
    assert pwm.provisional
    lower, upper = pwm.score_lower_bound, pwm.score_upper_bound
    assert lower is not None and upper is not None
    assert 0 <= lower <= pwm.score <= upper <= 100


def test_zero_weight_missing_component_keeps_full_coverage(table: KpiTable) -> None:
    weights = Weights(growth=0.4, utilisation=0.3, scale=0.2, pricing=0, airfield=0.1)
    pwm = rank_airports(["PWM"], table, weights).scores[0]
    assert pwm.weighted_coverage == 1.0
    assert pwm.score_lower_bound == pwm.score_upper_bound == pwm.score


def test_bounds_do_not_change_scores_or_robustness(table: KpiTable) -> None:
    ranking = rank_airports(["BOS", "PVD", "PWM"], table)
    for s in ranking.scores:
        assert s.score == pytest.approx(sum(c.points for c in s.components), abs=0.1)
    assert [s.rank for s in ranking.scores] == [1, 2, 3]


def test_missing_kpis_are_imputed_and_flagged(table: KpiTable) -> None:
    ranking = rank_airports(["PWM"], table)
    pricing = next(c for c in ranking.scores[0].components if c.name == "pricing")
    assert pricing.imputed and pricing.percentile == 0.5
    assert any("fare_premium unavailable" in f for f in ranking.scores[0].flags)


def test_custom_weights_change_the_order(table: KpiTable) -> None:
    growth_only = Weights(growth=1, utilisation=0, scale=0, pricing=0, airfield=0)
    scale_only = Weights(growth=0, utilisation=0, scale=1, pricing=0, airfield=0)

    assert [s.airport for s in rank_airports(NEW_ENGLAND, table, growth_only).scores] == [
        "PWM",
        "BOS",
        "PVD",
    ]
    assert rank_airports(NEW_ENGLAND, table, scale_only).scores[0].airport == "BOS"


def test_weights_must_not_all_be_zero() -> None:
    with pytest.raises(ValidationError):
        Weights(growth=0, utilisation=0, scale=0, pricing=0, airfield=0)
    with pytest.raises(ValidationError):
        Weights(growth=-1)


def test_robustness_reports_weight_sensitivity(table: KpiTable) -> None:
    single = rank_airports(["LAX"], table)
    assert single.robustness.stable and single.robustness.top_n == 1

    ranking = rank_airports(["BOS", "PVD", "PWM", "LAX", "SNA", "LGB", "ANC", "SFO"], table)
    assert ranking.robustness.top_n == 3
    assert ranking.robustness.stable == (not ranking.robustness.changes)


def test_robustness_reports_order_changes_first_places_and_a_near_tie(table: KpiTable) -> None:
    from airport_agent.analytics.geography import airports_in_states, region_states

    states = region_states("new-england") or []
    ranking = rank_airports(airports_in_states(states, table), table)
    robust = ranking.robustness
    top = [s.airport for s in ranking.scores[:3]]
    assert not robust.stable  # the set holds, but the order moves with the weights
    assert robust.variants == 10
    assert sum(robust.leaders.values()) == robust.variants
    scores = {x.airport: x.score for x in ranking.scores}
    assert len(robust.near_tie) >= 2 and robust.near_tie == top[: len(robust.near_tie)]
    assert all(scores[top[0]] - scores[a] < 3.0 for a in robust.near_tie)
    assert any("reorders to" in change for change in robust.changes)


def test_overlapping_provisional_bounds_are_reported(table: KpiTable) -> None:
    weights = Weights(growth=0.1, utilisation=0.1, scale=0.1, pricing=0.6, airfield=0.1)
    ranking = rank_airports(["BOS", "PVD", "PWM"], table, weights)
    pwm = next(s for s in ranking.scores if s.airport == "PWM")
    others = [s for s in ranking.scores if s.airport != "PWM"]
    lower, upper = pwm.score_lower_bound, pwm.score_upper_bound
    assert lower is not None and upper is not None
    overlapping = any(lower <= o.score <= upper for o in others)
    assert ("PWM" in ranking.missing_data_overlap) == overlapping
    assert overlapping  # a 60-point range overlaps the fixture's other scores


def test_complete_data_never_reports_an_overlap(table: KpiTable) -> None:
    assert rank_airports(["BOS", "PVD"], table).missing_data_overlap == []


def test_revenue_per_enplanement_sits_beside_the_score() -> None:
    from airport_agent.analytics.store import Store
    from airport_agent.evals.golden import REPO_ROOT

    table = KpiTable(Store(REPO_ROOT / "data" / "snapshot"))
    ranking = rank_airports(["BGR", "BOS", "PWM"], table)
    by_code = {s.airport: s for s in ranking.scores}
    # Values as filed on FAA Form 127, FY2025 (BOS checked against the CATS report page).
    assert by_code["BOS"].revenue_per_enplanement == pytest.approx(48.69)
    assert by_code["PWM"].revenue_per_enplanement == pytest.approx(27.03)
    assert by_code["BGR"].revenue_fiscal_year == 2025
    assert by_code["BGR"].revenue_percentile is not None
    assert ranking.revenue_note is not None and "not part of it" in ranking.revenue_note
    # The score does not use it: same scores as without the revenue data.
    assert [s.score for s in ranking.scores] == [65.7, 64.0, 63.6]


def test_no_revenue_without_cats_data(table: KpiTable) -> None:
    ranking = rank_airports(["BOS", "LAX"], table)
    assert ranking.revenue_note is None
    assert all(s.revenue_per_enplanement is None for s in ranking.scores)
