"""The golden set resolves against the committed snapshot, to the same values the CLI prints."""

from __future__ import annotations

from pathlib import Path

import pytest

from airport_agent.analytics.congestion import compare_congestion
from airport_agent.analytics.geography import airports_in_states, region_states
from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.long_haul import long_haul_share
from airport_agent.analytics.payback import payback_screen
from airport_agent.analytics.scoring import rank_airports
from airport_agent.analytics.unmet_demand import unmet_demand
from airport_agent.evals.golden import REGRESSION_PATH, Case, Check, load_cases
from airport_agent.evals.truth import GroundTruthError, case_truth, numbers_in, resolve_check


def test_golden_set_loads_and_covers_every_category() -> None:
    cases = load_cases()
    assert len(cases) == 24
    assert len({c.id for c in cases}) == len(cases)
    assert {c.category for c in cases} == {
        "brief",
        "follow-up",
        "name-resolution",
        "out-of-scope",
        "missing-data",
        "adversarial",
        "chain",
        "combined",
        "trick",
        "comparison",
        "weights",
        "parameters",
    }


def test_every_golden_check_resolves(real_table: KpiTable) -> None:
    for case in load_cases():
        truth = case_truth(case, real_table)
        assert len(truth.expected) == len(case.checks), case.id


def test_every_regression_case_resolves(real_table: KpiTable) -> None:
    cases = load_cases(REGRESSION_PATH)
    assert len(cases) == 11
    for case in cases:
        truth = case_truth(case, real_table)
        assert len(truth.expected) == len(case.checks), case.id
        assert len(truth.associations) == len(case.associations), case.id
        assert all(a.value is not None for a in truth.associations), case.id


def test_brief_values_match_the_analytics(real_table: KpiTable) -> None:
    anc = long_haul_share("ANC", real_table, 3000)
    sfo = unmet_demand("SFO", real_table)
    congestion = compare_congestion(["LAX", "SNA"], real_table)
    ranking = rank_airports(
        airports_in_states(region_states("new-england") or [], real_table), real_table
    )
    assert anc is not None and sfo is not None

    def value(**kwargs: object) -> float | None:
        return resolve_check(Check.model_validate(kwargs), real_table)[0].value

    assert value(metric="long_haul.domestic_long_haul_share", airport="ANC", threshold=3000) == (
        anc.domestic_long_haul_share
    )
    assert value(metric="unmet_demand.seat_shortfall_t12m", airport="SFO") == (
        sfo.seat_shortfall_t12m
    )
    by_code = {a.airport: a.index for a in congestion.airports}
    assert value(metric="congestion.index", airport="SNA") == pytest.approx(by_code["SNA"])
    assert value(metric="ranking.score", region="new-england", airport="BOS") == next(
        s.score for s in ranking.scores if s.airport == "BOS"
    )


def test_payback_checks_match_the_payback_screen(real_table: KpiTable) -> None:
    target = payback_screen("BOS", real_table, capex_usd=200e6, target_payback_years=20)
    added = payback_screen("BOS", real_table, capex_usd=200e6, added_annual_enplanements=1_000_000)
    assert target is not None and added is not None

    expected, pool = resolve_check(
        Check(
            metric="payback.required_added_annual_enplanements",
            airport="BOS",
            capex_usd=200e6,
            target_payback_years=20,
        ),
        real_table,
    )
    assert expected.value == target.required_added_annual_enplanements
    assert expected.value is not None and expected.value > 0
    # The range and the share the answer is told to quote count as supported numbers.
    assert target.required_range is not None
    assert float(target.required_range[0]) in pool
    assert target.required_share_of_t12m in pool

    expected, _ = resolve_check(
        Check(
            metric="payback.payback_years",
            airport="BOS",
            capex_usd=200e6,
            added_annual_enplanements=1_000_000,
        ),
        real_table,
    )
    assert expected.value == added.payback_years


def test_regression_set_covers_the_payback_tool(real_table: KpiTable) -> None:
    case = next(c for c in load_cases(REGRESSION_PATH) if c.id == "reg-payback-target")
    assert case.tools == ["payback_screen"]
    truth = case_truth(case, real_table)
    screen = payback_screen("BOS", real_table, capex_usd=200e6, target_payback_years=20)
    assert screen is not None
    assert truth.expected[0].value == screen.required_added_annual_enplanements


def test_codes_checks_carry_city_aliases(real_table: KpiTable) -> None:
    expected, _ = resolve_check(Check(metric="ranking.top", region="new-england", n=3), real_table)
    assert expected.kind == "codes"
    assert len(expected.codes) == 3
    assert all(expected.aliases[c] for c in expected.codes)

    expected, _ = resolve_check(Check(metric="resolve.top", query="Orange County"), real_table)
    assert expected.codes == ["SNA"]


def test_reference_pool_holds_every_number_of_the_result(real_table: KpiTable) -> None:
    _, pool = resolve_check(
        Check(metric="long_haul.combined_estimate_share", airport="ANC"), real_table
    )
    anc = long_haul_share("ANC", real_table)
    assert anc is not None
    assert float(anc.domestic_flights) in pool
    assert float(anc.top_long_routes[0].distance_mi) in pool


@pytest.mark.parametrize(
    ("check", "message"),
    [
        (Check(metric="absent", airport="BOS"), "stale"),
        (Check(metric="kpi.nonsense", airport="BOS"), "unknown field"),
        (Check(metric="kpi.load_factor"), "needs `airport`"),
        (Check(metric="ranking.score", region="atlantis", airport="BOS"), "unknown region"),
        (Check(metric="weather.today", airport="BOS"), "unknown metric"),
        (Check(metric="long_haul.domestic_flights", airport="ZZZ"), "not in the snapshot"),
        (Check(metric="payback.payback_years", airport="BOS"), "needs `capex_usd`"),
        (Check(metric="payback.payback_years", airport="ZZZ", capex_usd=1e8), "not in the snap"),
        # Capex alone computes no payback: the screen asks for the traffic input instead.
        (Check(metric="payback.payback_years", airport="BOS", capex_usd=1e8), "no numeric value"),
        (
            Check(
                metric="payback.required_added_annual_enplanements",
                airport="BOS",
                capex_usd=1e8,
                target_payback_years=0,
            ),
            "greater than 0",
        ),
    ],
)
def test_bad_checks_fail_loudly(real_table: KpiTable, check: Check, message: str) -> None:
    with pytest.raises(GroundTruthError, match=message):
        resolve_check(check, real_table)


def test_load_cases_rejects_duplicate_ids(tmp_path: Path) -> None:
    path = tmp_path / "golden.yaml"
    path.write_text("- {id: a, category: x, turns: [hi]}\n- {id: a, category: x, turns: [hi]}\n")
    with pytest.raises(ValueError, match="duplicate"):
        load_cases(path)


def test_numbers_in_skips_booleans() -> None:
    assert list(numbers_in({"a": 1, "b": [2.5, True, "3"], "c": None})) == [1.0, 2.5]


def test_case_truth_adds_expected_values_to_the_reference(real_table: KpiTable) -> None:
    case = Case(
        id="x",
        category="t",
        turns=["q"],
        checks=[Check(metric="kpi.load_factor", airport="LAX")],
    )
    truth = case_truth(case, real_table)
    assert truth.expected[0].value in truth.reference
