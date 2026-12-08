"""Feasibility screen: separate from the opportunity score, and never optimistic about gaps."""

import pytest

from airport_agent.analytics.feasibility import (
    PRESSURE_PERCENTILE,
    FeasibilityStatus,
    classify,
)
from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.scoring import Weights, rank_airports

HIGH, LOW = 0.9, 0.4


def pcts(**overrides: float | None) -> dict[str, float | None]:
    base: dict[str, float | None] = {
        "load_factor": HIGH,
        "growth_yoy": LOW,
        "fare_premium": LOW,
        "taxi_out_min": LOW,
        "delayed_15_share": LOW,
        "departures_per_runway": LOW,
    }
    return base | overrides


def test_high_demand_with_airfield_pressure_is_a_potential_airfield_constraint() -> None:
    result = classify(pcts(taxi_out_min=HIGH, departures_per_runway=HIGH))
    assert result.status is FeasibilityStatus.POTENTIAL_AIRFIELD_CONSTRAINT
    assert "terminal-only expansion may not resolve" in result.implication
    assert any("runway" in d for d in result.due_diligence)


def test_high_demand_without_airfield_pressure_is_a_terminal_candidate() -> None:
    result = classify(pcts(taxi_out_min=HIGH))  # one elevated airfield signal is not enough
    assert result.status is FeasibilityStatus.INVESTIGATE_TERMINAL_EXPANSION
    assert "not established" in result.implication  # terminal capacity is never claimed


def test_weak_demand_with_complete_data() -> None:
    result = classify(pcts(load_factor=LOW, growth_yoy=HIGH))
    assert result.status is FeasibilityStatus.WEAK_DEMAND_SIGNAL
    assert "even though growth is high" in result.implication


def test_growth_and_fare_premium_together_count_as_high_demand() -> None:
    result = classify(pcts(load_factor=LOW, growth_yoy=HIGH, fare_premium=HIGH))
    assert result.status is FeasibilityStatus.INVESTIGATE_TERMINAL_EXPANSION


def test_fare_premium_alone_is_only_supporting_evidence() -> None:
    result = classify(pcts(load_factor=LOW, fare_premium=HIGH))
    assert result.status is FeasibilityStatus.WEAK_DEMAND_SIGNAL


def test_missing_airfield_signals_give_insufficient_evidence() -> None:
    result = classify(pcts(taxi_out_min=None, delayed_15_share=None))
    assert result.status is FeasibilityStatus.INSUFFICIENT_EVIDENCE
    assert "1 usable airfield signal" in result.implication


def test_missing_load_factor_gives_insufficient_evidence() -> None:
    result = classify(pcts(load_factor=None, growth_yoy=HIGH, fare_premium=HIGH))
    assert result.status is FeasibilityStatus.INSUFFICIENT_EVIDENCE
    assert "load factor is unavailable" in result.implication


@pytest.mark.parametrize(("value", "elevated"), [(PRESSURE_PERCENTILE, True), (0.7499, False)])
def test_threshold_is_inclusive(value: float, elevated: bool) -> None:
    result = classify(pcts(load_factor=value))
    signal = next(s for s in result.signals if s.signal == "load_factor")
    assert signal.elevated is elevated


def test_inflated_departures_are_not_used_as_airfield_evidence() -> None:
    # Cargo or small aircraft: departures per runway is dropped, leaving two usable signals.
    kept = classify(pcts(taxi_out_min=HIGH, departures_per_runway=HIGH))
    dropped = classify(
        pcts(taxi_out_min=HIGH, departures_per_runway=HIGH), departures_inflated=True
    )
    assert kept.status is FeasibilityStatus.POTENTIAL_AIRFIELD_CONSTRAINT
    assert dropped.status is FeasibilityStatus.INVESTIGATE_TERMINAL_EXPANSION
    runway = next(s for s in dropped.signals if s.signal == "departures_per_runway")
    assert runway.percentile is None and runway.note and "inflate" in runway.note


NEW_ENGLAND = ["BOS", "PVD", "PWM", "XSM"]


def test_ranking_carries_the_screen_without_changing_scores(table: KpiTable) -> None:
    ranking = rank_airports(NEW_ENGLAND, table)
    for s in ranking.scores:
        assert s.feasibility_status is not None
        assert s.investment_implication and s.required_due_diligence
        assert any("taxi_out_min" in c for c in s.constraint_signals)
        assert s.score == pytest.approx(sum(c.points for c in s.components), abs=0.1)
    assert "not profitability" in ranking.profitability_note


def test_custom_weights_change_the_score_but_not_the_screen(table: KpiTable) -> None:
    default = {s.airport: s for s in rank_airports(NEW_ENGLAND, table).scores}
    custom = rank_airports(
        NEW_ENGLAND, table, Weights(growth=1, utilisation=0, scale=0, pricing=0, airfield=0)
    )
    for s in custom.scores:
        assert s.feasibility_status == default[s.airport].feasibility_status
    assert custom.weights["growth"] == 1.0


def test_terminal_fit_order_groups_by_status_then_score() -> None:
    from airport_agent.analytics.scoring import AirportScore, terminal_fit_order

    def s(rank: int, code: str, status: FeasibilityStatus | None) -> AirportScore:
        return AirportScore(
            rank=rank,
            airport=code,
            name=code,
            state=None,
            hub_class=None,
            score=90 - rank,
            components=[],
            flags=[],
            feasibility_status=status,
        )

    scores = [
        s(1, "WEAK", FeasibilityStatus.WEAK_DEMAND_SIGNAL),
        s(2, "AIR", FeasibilityStatus.POTENTIAL_AIRFIELD_CONSTRAINT),
        s(3, "T1", FeasibilityStatus.INVESTIGATE_TERMINAL_EXPANSION),
        s(4, "UNK", FeasibilityStatus.INSUFFICIENT_EVIDENCE),
        s(5, "T2", FeasibilityStatus.INVESTIGATE_TERMINAL_EXPANSION),
        s(6, "NONE", None),
    ]
    assert terminal_fit_order(scores) == ["T1", "T2", "AIR", "UNK", "WEAK", "NONE"]


def test_terminal_fit_order_on_new_england_leaves_scores_alone() -> None:
    from airport_agent.analytics.geography import airports_in_states
    from airport_agent.analytics.store import Store
    from airport_agent.evals.golden import REPO_ROOT

    table = KpiTable(Store(REPO_ROOT / "data" / "snapshot"))
    ranking = rank_airports(airports_in_states(["CT", "ME", "MA", "NH", "RI", "VT"], table), table)
    assert [s.airport for s in ranking.scores[:3]] == ["BGR", "BOS", "PWM"]
    # Terminal candidates first; BOS (airfield may bind) next; BGR (weak demand) after them.
    assert ranking.terminal_fit_order[:4] == ["PWM", "BDL", "BTV", "BOS"]
    assert ranking.terminal_fit_order.index("BGR") > ranking.terminal_fit_order.index("BOS")
    assert sorted(ranking.terminal_fit_order) == sorted(s.airport for s in ranking.scores)


def test_sourced_caps_move_airports_in_the_terminal_fit_order() -> None:
    from airport_agent.analytics.scoring import AirportScore, terminal_fit_order

    def s(rank: int, code: str, status: FeasibilityStatus) -> AirportScore:
        return AirportScore(
            rank=rank,
            airport=code,
            name=code,
            state=None,
            hub_class=None,
            score=90 - rank,
            components=[],
            flags=[],
            feasibility_status=status,
        )

    investigate = FeasibilityStatus.INVESTIGATE_TERMINAL_EXPANSION
    scores = [
        s(1, "SNA", investigate),  # passenger cap (settlement agreement)
        s(2, "JFK", investigate),  # FAA hourly operations limit
        s(3, "ZZ1", investigate),  # not in the constraints table: not checked
        s(4, "ZZ2", FeasibilityStatus.INSUFFICIENT_EVIDENCE),
    ]
    assert terminal_fit_order(scores) == ["ZZ1", "JFK", "SNA", "ZZ2"]
