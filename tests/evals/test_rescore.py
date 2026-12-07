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
