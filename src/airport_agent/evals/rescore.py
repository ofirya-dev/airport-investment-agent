"""Re-score saved eval results with the current scorer, offline.

    uv run python -m airport_agent.evals.rescore            # list verdicts that would change
    uv run python -m airport_agent.evals.rescore --write    # and rewrite the reports

Every saved result keeps the full answer, so a scorer change can be checked against past runs
without calling a model. A test runs this on the committed results: if a scorer change flips a
recorded verdict, CI fails until the results are re-scored and the change is reported.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.store import Store
from airport_agent.evals.models import DEFAULT_JSON as MODELS_JSON
from airport_agent.evals.models import DEFAULT_MD as MODELS_MD
from airport_agent.evals.models import ModelsReport
from airport_agent.evals.models import render_markdown as render_models
from airport_agent.evals.run import (
    DEFAULT_JSON,
    DEFAULT_MD,
    Report,
    Result,
    render_markdown,
    summarise,
)
from airport_agent.evals.scorer import score
from airport_agent.evals.truth import case_truth


def _rescore(results: list[Result], table: KpiTable, label: str) -> tuple[list[Result], list[str]]:
    out, changes = [], []
    for r in results:
        new = score(r.case, case_truth(r.case, table), r.record)
        if new.passed != r.score.passed:
            before, after = (
                ("pass" if r.score.passed else "FAIL"),
                ("pass" if new.passed else "FAIL"),
            )
            changes.append(f"{label} {r.case.id} ({r.record.system}): {before} -> {after}")
        out.append(r.model_copy(update={"score": new}))
    return out, changes


def rescore_report(report: Report, table: KpiTable) -> tuple[Report, list[str]]:
    results, changes = _rescore(report.results, table, report.model)
    summaries = [
        summarise(s.system, [r for r in results if r.record.system == s.system])
        for s in report.summaries
    ]
    return report.model_copy(update={"results": results, "summaries": summaries}), changes


def rescore_models(report: ModelsReport, table: KpiTable) -> tuple[ModelsReport, list[str]]:
    """Rows saved with their per-case results are re-scored; older rows are left as they are."""
    rows, changes = [], []
    for row in report.results:
        if not row.results:
            rows.append(row)
            continue
        results, row_changes = _rescore(row.results, table, f"{row.candidate.model}/{row.system}")
        changes += row_changes
        rows.append(
            row.model_copy(
                update={
                    "results": results,
                    "summary": summarise(row.system, results),
                    "failed_cases": [r.case.id for r in results if not r.score.passed],
                }
            )
        )
    return report.model_copy(update={"results": rows}), changes


def main(argv: Sequence[str] | None = None, table: KpiTable | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m airport_agent.evals.rescore", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--write", action="store_true", help="rewrite the reports")
    parser.add_argument("--results-json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--results-md", type=Path, default=DEFAULT_MD)
    parser.add_argument("--models-json", type=Path, default=MODELS_JSON)
    parser.add_argument("--models-md", type=Path, default=MODELS_MD)
    args = parser.parse_args(argv)
    table = table or KpiTable(Store())

    changes: list[str] = []
    if args.results_json.exists():
        report = Report.model_validate_json(args.results_json.read_text(encoding="utf-8"))
        report, found = rescore_report(report, table)
        changes += found
        if args.write and found:
            args.results_json.write_text(
                json.dumps(report.model_dump(mode="json"), indent=2), encoding="utf-8"
            )
            args.results_md.write_text(render_markdown(report), encoding="utf-8")
    if args.models_json.exists():
        models = ModelsReport.model_validate_json(args.models_json.read_text(encoding="utf-8"))
        models, found = rescore_models(models, table)
        changes += found
        if args.write and found:
            args.models_json.write_text(
                json.dumps(models.model_dump(mode="json"), indent=2), encoding="utf-8"
            )
            args.models_md.write_text(render_models(models), encoding="utf-8")
    for line in changes:
        print(line)
    print(f"{len(changes)} verdict(s) change", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
