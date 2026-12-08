"""Grounding check: one test per extraction, ignore and matching rule."""

from __future__ import annotations

from typing import Any

import pytest

from airport_agent.agent import FinalEvent, Grounding, LLMError
from airport_agent.agent import core as agent_core
from airport_agent.agent.grounding import check_grounding as check_numbers
from airport_agent.agent.grounding import evidence_numbers, extract_numbers
from airport_agent.agent.testing import fake_agent, offline_registry, tool_call
from airport_agent.analytics.kpis import KpiTable


def check_grounding(text: str, evidence: list[Any]) -> Grounding:
    return check_numbers(text, evidence_numbers(evidence))


def _values(text: str) -> list[float]:
    return [m.value for m in extract_numbers(text) if not m.ignored]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("20,984,982 passengers", [20_984_982]),
        ("load factor 81.7%", [81.7]),
        ("81.7 percent", [81.7]),
        ("up 2.5 pp", [2.5]),
        ("about 67k seats", [67_000]),
        ("21M passengers", [21_000_000]),
        ("21.0 million passengers", [21_000_000]),
        ("$1.2B programme", [1_200_000_000]),
        ("2 bn", [2_000_000_000]),
        ("growth of -1.9%", [-1.9]),
        ("growth of \u22121.9%", [-1.9]),
        ("the 87th percentile", [87]),
        ("index 66.4 / 100", [66.4, 100]),
        ("0.817", [0.817]),
        ("a 5% weight", [5]),
    ],
)
def test_extraction_handles_units_and_formats(text: str, expected: list[float]) -> None:
    assert _values(text) == pytest.approx(expected)


@pytest.mark.parametrize(
    "text",
    [
        "T-100 2025-09 to 2026-08",  # dataset name and data period
        "On-Time 2025-10-01",  # full date
        "in 2019 and 2026",  # plain years
        "the top 3 airports, 5 indicators, 12 months",  # small counts
        "1. BGR\n2. BOS",  # list numbers
        "Q3 and B737 and I-95",  # numbers glued to letters
        "3x the volume",  # glued suffix
    ],
)
def test_ignored_numbers(text: str) -> None:
    assert _values(text) == []


def test_small_numbers_with_a_unit_or_decimals_are_checked() -> None:
    assert _values("5% and 3.5 and 10,000") == [5, 3.5, 10_000]


def test_years_with_commas_or_units_are_checked() -> None:
    assert _values("2,019 flights and 2019% and 2019.5") == [2019, 2019, 2019.5]


def test_evidence_includes_numbers_inside_text() -> None:
    evidence = [
        {"method": "airports with at least 100,000 passengers", "share": 0.817, "ok": True},
        ["85%", 3],
    ]
    # A percentage in text is kept as a fraction, the unit tool values use.
    assert evidence_numbers(evidence) == {0.817, 3, 0.85, 100_000}


def test_fraction_matches_percent_at_displayed_precision() -> None:
    evidence = [{"load_factor": 0.81724}]
    assert check_grounding("Load factor 81.7%.", evidence).ok
    assert check_grounding("Load factor 82%.", evidence).ok
    result = check_grounding("Load factor 81.9%.", evidence)
    assert not result.ok and result.unsupported_numbers == ["81.9%"]


def test_percent_in_the_data_matches_a_fraction_in_the_answer() -> None:
    assert check_grounding("Target 0.85.", [{"note": "85% ceiling"}]).ok


def test_exact_counts_must_match() -> None:
    evidence = [{"seat_shortfall": 67_382}]
    assert check_grounding("67,382 seats", evidence).ok
    assert not check_grounding("67,392 seats", evidence).ok


def test_trailing_zeros_count_as_rounding_within_two_percent() -> None:
    evidence = [{"extra_departures": 396, "passengers": 20_984_982}]
    assert check_grounding("about 400 departures", evidence).ok  # 1% off
    assert check_grounding("about 21,000,000 passengers", evidence).ok
    assert not check_grounding("about 500 departures", evidence).ok


def test_scaled_numbers_match_at_their_precision() -> None:
    evidence = [{"passengers": 20_984_982}]
    assert check_grounding("21M passengers", evidence).ok
    assert check_grounding("21.0 million", evidence).ok
    assert not check_grounding("20.5 million", evidence).ok


@pytest.mark.parametrize(
    "text",
    [
        "growth of -1.9%",
        "a decline of 1.9%",
        "a decrease of 1.9%",
        "passengers fell 1.9%",
        "1.9% below the year before",
        "a 1.9% traffic decline",
        "a **1.9%** traffic decline",
        "traffic fell **1.9%**",
    ],
)
def test_declines_match_negative_evidence(text: str) -> None:
    assert check_grounding(text, [{"growth_yoy": -0.0187}]).ok


@pytest.mark.parametrize("text", ["growth of 1.9%", "growth of +1.9%"])
def test_a_decline_written_as_growth_is_flagged(text: str) -> None:
    assert not check_grounding(text, [{"growth_yoy": -0.0187}]).ok


def test_comparison_words_accept_either_sign() -> None:
    assert check_grounding("81.7%, below the 85% target", [{"lf": 0.817, "t": 0.85}]).ok
    assert check_grounding("4.4% below 2019", [{"vs_2019": -0.0436}]).ok


def test_growth_written_as_a_decline_is_flagged() -> None:
    assert not check_grounding("a decline of 5.2%", [{"growth_yoy": 0.052}]).ok


def test_ratio_matches_percent_but_a_count_does_not() -> None:
    assert check_grounding("load factor 85%", [{"load_factor": 0.85}]).ok
    assert not check_grounding("load factor 85%", [{"passengers": 85}]).ok
    assert check_grounding("85 passengers", [{"passengers": 85}]).ok


def test_ordinal_percentiles_match_fractions() -> None:
    assert check_grounding("the 87th percentile", [{"percentile": 0.8706}]).ok
    assert not check_grounding("the 87th percentile", [{"rank": 87}]).ok


def test_small_facility_counts_are_checked() -> None:
    assert _values("4 runways and 3 airlines") == [4, 3]
    assert not check_grounding("SFO has 5 runways.", [{"runways": 4}]).ok
    assert check_grounding("SFO has 4 runways.", [{"runways": 4}]).ok
    assert check_grounding("the top 3 airports, 2. BOS", []).ok  # structure, not facts


def test_derived_numbers_are_flagged() -> None:
    evidence = [{"index": 66.4}, {"index": 53.6}]
    result = check_grounding("LAX scores 66.4, 12.8 points above SNA's 53.6.", evidence)
    assert result.unsupported_numbers == ["12.8"]
    assert result.checked_numbers == 3


def test_unsupported_numbers_are_listed_once() -> None:
    result = check_grounding("99.9% and again 99.9%", [])
    assert result.unsupported_numbers == ["99.9%"]
    assert result.checked_numbers == 2


def test_numbers_from_the_user_pass_but_are_not_verified() -> None:
    said = evidence_numbers(["2,500 miles"])
    result = check_numbers("At a 2,500 mile threshold...", set(), said)
    assert result.ok and result.user_supplied_numbers == ["2,500"]
    assert result.unsupported_numbers == []


def test_a_user_statistic_is_not_verified_evidence() -> None:
    tools = evidence_numbers([{"load_factor": 0.8165}])
    said = evidence_numbers(["I read SFO's load factor is 95%"])
    result = check_numbers("SFO's load factor is 95%, and 81.7% in the data.", tools, said)
    assert result.user_supplied_numbers == ["95%"]
    assert result.ok  # passes, but the UI shows it as from the user, not verified


def test_answer_without_numbers_is_grounded() -> None:
    result = check_grounding("No data for that airport.", [])
    assert result.ok and result.checked_numbers == 0


def test_agent_checks_the_final_answer_against_the_session(table: KpiTable) -> None:
    agent = fake_agent(
        [
            [tool_call("long_haul_share", airport="ANC", threshold_mi=None)],
            "ANC: threshold 3,000 miles; 5.7% of domestic flights; 99,999 made up.",
            "Follow-up repeats 3,000 miles without calling a tool.",
        ],
        registry=offline_registry(table),
    )
    events = list(agent.run("s", "Long-haul share at Anchorage?"))
    final = events[-1]
    assert final.type == "final"
    assert final.grounding.unsupported_numbers == ["99,999"]
    assert final.grounding.checked_numbers == 3

    follow_up = list(agent.run("s", "And the threshold?"))[-1]
    assert follow_up.type == "final" and follow_up.grounding.ok  # earlier tool results count


def test_huge_numeric_strings_neither_crash_nor_count() -> None:
    huge = "1" + "0" * 400
    assert _values(f"{huge} passengers and {huge}.5 and 9{',999' * 200}") == []
    result = check_grounding(f"Answer: {huge} and {'9' * 5000}%", [huge, 10**400])
    assert result.ok and result.checked_numbers == 0
    assert evidence_numbers([10**400, float("inf"), 5]) == {5}


def test_longest_accepted_numbers() -> None:
    assert _values("999,999,999,999,999 and 123456789012345.1234567891") == [
        999_999_999_999_999,
        123456789012345.1234567891,
    ]


def test_a_failing_check_does_not_cost_the_answer(
    table: KpiTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_text: str, _numbers: Any) -> Grounding:
        raise OverflowError("boom")

    monkeypatch.setattr(agent_core, "check_grounding", broken)
    agent = fake_agent(["Answer with 42.5%."], registry=offline_registry(table))
    final = list(agent.run("s", "q"))[-1]
    assert isinstance(final, FinalEvent)
    assert final.text == "Answer with 42.5%."
    assert final.grounding == Grounding(ok=False, unsupported_numbers=[], checked_numbers=0)


def test_failed_turns_add_no_evidence(table: KpiTable) -> None:
    agent = fake_agent(
        [
            [tool_call("airport_profile", airport="SFO")],
            LLMError("down", kind="connection"),
            "Recall 2,500 miles.",
        ],
        registry=offline_registry(table),
    )
    list(agent.run("s", "Use 2,500 miles"))  # tool ran, then the model failed
    session = agent.sessions.get("s")
    assert session.evidence == set()
    final = list(agent.run("s", "and?"))[-1]
    assert isinstance(final, FinalEvent)
    assert final.grounding.unsupported_numbers == ["2,500"]


def test_session_evidence_is_numbers_and_capped(table: KpiTable) -> None:
    agent = fake_agent(
        [[tool_call("airport_profile", airport="SFO")], "Done."],
        registry=offline_registry(table),
    )
    list(agent.run("s", "SFO with 2,500 miles"))
    session = agent.sessions.get("s")
    assert 2_500 not in session.evidence  # the user's numbers are not tool evidence
    assert all(isinstance(n, float) for n in session.evidence)
    cap = len(session.evidence) + 10
    session.add_evidence([1e9 + n for n in range(100_000)], cap=cap)
    assert len(session.evidence) == cap


def test_values_rounded_for_the_model_count_as_support() -> None:
    from airport_agent.agent.testing import fake_agent, tool_call

    # LAX's load factor is 0.81949... in the snapshot; the model receives it rounded to 0.8195
    # and may fairly report "82.0%". That must not be flagged as an invented number.
    agent = fake_agent(
        [[tool_call("compare_congestion", airports=["LAX", "SNA"])], "LAX load factor: 82.0%."]
    )

    final = [
        e
        for e in agent.run("session-0123456789abcdef0123", "Compare LAX and SNA")
        if e.type == "final"
    ]

    assert final and final[0].grounding.ok, final[0].grounding.unsupported_numbers
