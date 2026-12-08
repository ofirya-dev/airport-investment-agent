"""The committed results must agree with the current scorer (no paid calls: answers are saved)."""

from __future__ import annotations

from pathlib import Path

import pytest

from airport_agent.analytics.kpis import KpiTable
from airport_agent.evals.golden import REGRESSION_PATH
from airport_agent.evals.rescore import main, rescore_report
from airport_agent.evals.run import DEFAULT_JSON, Report


def test_committed_results_match_the_current_scorer(real_table: KpiTable) -> None:
    report = Report.model_validate_json(DEFAULT_JSON.read_text(encoding="utf-8"))
    _, changes = rescore_report(report, real_table)
    assert changes == [], "re-score with `python -m airport_agent.evals.rescore --write`"


def test_cases_option_scores_against_current_definitions(real_table: KpiTable) -> None:
    from airport_agent.evals.golden import Case

    saved = Report.model_validate_json(DEFAULT_JSON.read_text(encoding="utf-8"))
    first = saved.results[0]
    # A corrected case (here: an extra required phrase the answer lacks) replaces the saved one.
    corrected = Case.model_validate(
        {**first.case.model_dump(), "mentions": ["a phrase no answer contains"]}
    )
    report, _ = rescore_report(saved, real_table, {corrected.id: corrected})
    assert report.results[0].case.mentions == ["a phrase no answer contains"]
    assert report.results[0].score.semantic_ok is False
    for r, s in zip(report.results, saved.results, strict=True):
        if r.case.id == corrected.id:  # every system's result for that case
            assert r.case.mentions == corrected.mentions
        else:
            assert r.case == s.case


def test_a_case_with_no_saved_answer_is_reported_and_changes_nothing(
    real_table: KpiTable, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    saved = REGRESSION_PATH.parent / "results" / "regression.json"
    copy = tmp_path / "regression.json"
    copy.write_bytes(saved.read_bytes())
    md = tmp_path / "regression.md"
    cases = tmp_path / "cases.yaml"  # the current cases plus one added after the saved run
    cases.write_text(
        REGRESSION_PATH.read_text(encoding="utf-8")
        + "\n- {id: reg-not-run-yet, category: regression, turns: [hi]}\n",
        encoding="utf-8",
    )

    args = ["--write", "--cases", str(cases), "--results-json", str(copy), "--results-md", str(md)]
    code = main(args, real_table)

    out = capsys.readouterr()
    assert code == 0
    assert out.out == ""  # no saved verdict changes
    assert "0 verdict(s) change" in out.err
    assert "no saved answer (not re-scored): " in out.err
    assert "reg-not-run-yet" in out.err
    assert copy.read_bytes() == saved.read_bytes()
    assert not md.exists()
