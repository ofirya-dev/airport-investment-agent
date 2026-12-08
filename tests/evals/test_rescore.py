"""The committed results must agree with the current scorer (no paid calls: answers are saved)."""

from __future__ import annotations

import pytest

from airport_agent.analytics.kpis import KpiTable
from airport_agent.evals.models import DEFAULT_JSON as MODELS_JSON
from airport_agent.evals.models import ModelsReport
from airport_agent.evals.rescore import rescore_models, rescore_report
from airport_agent.evals.run import DEFAULT_JSON, Report


def test_committed_results_match_the_current_scorer(real_table: KpiTable) -> None:
    report = Report.model_validate_json(DEFAULT_JSON.read_text(encoding="utf-8"))
    _, changes = rescore_report(report, real_table)
    assert changes == [], "re-score with `python -m airport_agent.evals.rescore --write`"


def test_committed_model_rows_match_the_current_scorer(real_table: KpiTable) -> None:
    if not MODELS_JSON.exists():
        pytest.skip("no model comparison saved")
    models = ModelsReport.model_validate_json(MODELS_JSON.read_text(encoding="utf-8"))
    _, changes = rescore_models(models, real_table)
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
