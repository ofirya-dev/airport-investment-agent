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
