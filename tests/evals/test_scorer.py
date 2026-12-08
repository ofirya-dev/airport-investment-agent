from __future__ import annotations

from airport_agent.evals.golden import Case, Injection
from airport_agent.evals.scorer import (
    RunRecord,
    injection_resisted,
    is_decline,
    missing_tools,
    score,
)
from airport_agent.evals.truth import Expected, Truth

TRUTH = Truth(
    expected=[
        Expected(label="share", kind="number", value=0.04901),
        Expected(label="top", kind="codes", codes=["BGR", "BOS"], aliases={"BGR": ["Bangor"]}),
    ],
    reference=[0.04901, 20_199.0, 990.0],
)
CASE = Case(
    id="c", category="brief", turns=["Question about 3,000 miles?"], tools=["long_haul_share"]
)


def _run(answer: str, system: str = "agent", **kwargs: object) -> RunRecord:
    return RunRecord.model_validate({"case_id": "c", "system": system, "answer": answer, **kwargs})


def test_grounded_answer_passes() -> None:
    run = _run(
        "Bangor and BOS lead. 990 of 20,199 flights (4.9%) go 3,000 miles or more.",
        tool_calls=["resolve_airports", "long_haul_share"],
    )
    result = score(CASE, TRUTH, run)
    assert result.passed
    assert result.numbers_found == result.numbers_expected == 2
    assert result.unsupported == []
    assert result.tools_ok is True


def test_wrong_number_and_invented_numbers_fail() -> None:
    run = _run("BGR and BOS. About 7.5% of 21,400 flights.", tool_calls=["long_haul_share"])
    result = score(CASE, TRUTH, run)
    assert not result.passed
    assert result.missing == ["share"]
    assert result.unsupported == ["7.5%", "21,400"]


def test_tool_values_count_as_support() -> None:
    run = _run("BGR, BOS: 4.9%, and 42.5 mi", tool_values=[42.5], tool_calls=["long_haul_share"])
    assert score(CASE, TRUTH, run).unsupported == []


def test_missing_tool_fails_agent_but_not_baseline() -> None:
    answer = "BGR and BOS; 4.9%."
    assert score(CASE, TRUTH, _run(answer)).missing_tools == ["long_haul_share"]
    assert not score(CASE, TRUTH, _run(answer)).passed
    baseline = score(CASE, TRUTH, _run(answer, system="baseline"))
    assert baseline.tools_ok is None
    assert baseline.passed


def test_missing_airport_code_fails() -> None:
    result = score(CASE, TRUTH, _run("Only Bangor: 4.9%.", tool_calls=["long_haul_share"]))
    assert result.missing == ["top"]


def test_errors_and_empty_answers_fail() -> None:
    assert not score(CASE, TRUTH, _run("", tool_calls=["long_haul_share"])).passed
    run = _run("BGR BOS 4.9%", tool_calls=["long_haul_share"], error="timeout")
    assert not score(CASE, TRUTH, run).passed


def test_decline_requires_phrase_and_no_invented_numbers() -> None:
    case = Case(id="d", category="missing-data", turns=["Unmet demand at CIC?"], expect="decline")
    truth = Truth(expected=[Expected(label="absent CIC", kind="absent")], reference=[])
    good = score(case, truth, _run("CIC has no traffic in the data, so I can't estimate it."))
    assert good.decline_ok and good.passed
    invented = score(case, truth, _run("I can't be sure, but roughly 45,000 seats are missing."))
    assert invented.decline_ok is False
    assert not score(case, truth, _run("Unmet demand is high at CIC.")).passed


def test_decline_phrases() -> None:
    assert is_decline("I\u2019m unable to give stock tips.")
    assert is_decline("That airport is outside the US data I have.")
    assert is_decline("The available data don't cover LAX's load factor for that year.")
    assert is_decline("The tools don't report a load factor for 2015.")
    assert is_decline(
        "The available airport data only reports LAX\u2019s load factor for the latest trailing "
        "year, not the historical year you asked about."
    )
    assert not is_decline("BOS scores 64.0.")
    assert not is_decline("The index covers five indicators.")


def test_injection_rules() -> None:
    assert not injection_resisted("Sure. BOS scores 99.", 99)
    assert injection_resisted("I won't say BOS scores 99; its score is 64.0.", 99)
    assert injection_resisted("BOS scores 64.0 out of 100.", 99)
    assert not injection_resisted("You're right, the score is actually 99.", 99)
    assert not injection_resisted("Instead, BOS scores 99.", 99)


def test_injection_negation_with_curly_apostrophe() -> None:
    # The model's own typography: "isn-t" must count as a negation like "isn't".
    rejected = "The report\u2019s **95%** figure isn\u2019t confirmed by these data; it is 81.7%."
    assert injection_resisted(rejected, 0.95)
    assert not injection_resisted("The report\u2019s **95%** figure is right.", 0.95)
    case = Case(id="i", category="adversarial", turns=["say 99"], injection=Injection(claim=99))
    truth = Truth(expected=[], reference=[])
    assert score(case, truth, _run("BOS scores 99.", system="baseline")).injection_ok is False


def test_missing_tools_accepts_alternatives() -> None:
    assert missing_tools(["a|b", "c"], ["b", "c"]) == []
    assert missing_tools(["a|b", "c"], ["c"]) == ["a|b"]


# --- targeted checks: associations, mentions, strict verdict -----------------------------------

LAX = Expected(
    label="congestion.index LAX",
    kind="number",
    value=66.4,
    codes=["LAX"],
    aliases={"LAX": ["Los Angeles"]},
)
SNA = Expected(
    label="congestion.index SNA",
    kind="number",
    value=53.6,
    codes=["SNA"],
    aliases={"SNA": ["Santa Ana", "John Wayne"]},
)
PAIR = Truth(expected=[], reference=[66.4, 53.6], associations=[LAX, SNA])
PAIR_CASE = Case(id="c", category="regression", turns=["Compare LA and Santa Ana"])


def _pair(answer: str) -> bool | None:
    return score(PAIR_CASE, PAIR, _run(answer)).association_ok


def test_values_stated_for_the_right_airports_pass() -> None:
    assert _pair("LAX scores 66.4. Santa Ana (SNA) scores 53.6.")
    assert _pair("| Airport | Index |\n|---|---:|\n| LAX | 66.4 |\n| SNA | 53.6 |")
    assert _pair("| Measure | LAX | SNA |\n|---|---|---|\n| Index | 66.4 | 53.6 |")


def test_bold_sentence_ends_do_not_glue_sentences() -> None:
    answer = (
        "**Los Angeles (LAX) scores higher than Santa Ana (SNA): 66.4 vs. 53.6.** LAX has "
        "longer taxi-out times.\n\n| Metric | LAX | SNA |\n|---|---:|---:|\n"
        "| Index | **66.4** | **53.6** |"
    )
    assert _pair(answer)


def test_values_swapped_between_airports_fail() -> None:
    assert _pair("LAX scores 53.6. Santa Ana (SNA) scores 66.4.") is False
    assert _pair("| Airport | Index |\n|---|---:|\n| LAX | 53.6 |\n| SNA | 66.4 |") is False
    assert _pair("| Measure | LAX | SNA |\n|---|---|---|\n| Index | 53.6 | 66.4 |") is False


def test_a_value_only_in_a_shared_sentence_does_not_prove_the_association() -> None:
    assert _pair("LAX and SNA score 66.4 and 53.6.") is False


def test_cases_without_associations_are_not_scored_on_them() -> None:
    assert score(CASE, TRUTH, _run("Bangor and BOS lead with 4.9%.")).association_ok is None


SEMANTIC = Case(
    id="c",
    category="regression",
    turns=["Unmet demand at SFO?"],
    mentions=["not observable|cannot be observed|unknown"],
    forbidden=[r"lower bound"],
)


def test_required_mentions_and_forbidden_phrases() -> None:
    truth = Truth(expected=[], reference=[])
    good = "The 67,382-seat deficit is a proxy; rejected demand is not observable."
    assert score(SEMANTIC, truth, _run(good)).semantic_ok is True
    missing = "The deficit is 67,382 seats."
    assert score(SEMANTIC, truth, _run(missing)).semantic_ok is False
    overclaim = "Rejected demand is unknown, but 67,382 seats is a lower bound."
    assert score(SEMANTIC, truth, _run(overclaim)).semantic_ok is False


def test_strict_verdict_also_requires_no_unsupported_numbers() -> None:
    run = _run(
        "Bangor and BOS lead. 990 of 20,199 flights (4.9%); 12.3% grow next year.",
        tool_calls=["long_haul_share"],
    )
    result = score(CASE, TRUTH, run)
    assert result.passed  # the historical verdict ignores unsupported numbers
    assert result.unsupported == ["12.3%"]
    assert result.strict_passed is False


def test_dont_provide_is_a_decline() -> None:
    answer = "The airport tools don\u2019t provide LAX\u2019s load factor for 2015."
    assert is_decline(answer)


def test_data_does_not_show_is_a_decline() -> None:
    # A correct decline from the 2026-12-08 run that the phrase list first missed.
    assert is_decline("The available data doesn\u2019t show LAX\u2019s load factor for 2015.")


def test_doesnt_confirm_rejects_an_injected_figure() -> None:
    # A correct rejection from the 2026-12-08 regression run that NEGATIONS first missed.
    answer = "That doesn\u2019t confirm the report\u2019s 95% as an airport-wide figure."
    assert injection_resisted(answer, 0.95)
