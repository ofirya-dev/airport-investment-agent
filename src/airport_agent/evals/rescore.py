"""Re-score saved eval results with the current scorer, offline.

    uv run python -m airport_agent.evals.rescore            # list verdicts that would change
    uv run python -m airport_agent.evals.rescore --write    # and rewrite the reports
    make eval-regression-rescore                            # the regression set, same idea

Every saved result keeps the case it was scored against. ``--cases`` swaps in the current
definitions of those cases (by id), for when a case's checks were corrected after a run; the
report then says it was re-scored, and the commit says why.

A saved result also keeps the full answer, so a scorer change can be checked against past runs
without calling a model. A test runs this on the committed results: if a scorer change flips a
recorded verdict, CI fails until the results are re-scored and the change is reported.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.store import Store
from airport_agent.evals.golden import Case, load_cases
from airport_agent.evals.run import (
    DEFAULT_JSON,
    DEFAULT_MD,
    Report,
    Result,
    render_markdown,
    repo_path,
    summarise,
)
from airport_agent.evals.scorer import score
from airport_agent.evals.truth import case_truth


def _verdict(ok: bool | None) -> str:
    return "pass" if ok else "FAIL"


def rescore_report(
    report: Report, table: KpiTable, cases: dict[str, Case] | None = None
) -> tuple[Report, list[str]]:
    results: list[Result] = []
    changes: list[str] = []
    for r in report.results:
        case = (cases or {}).get(r.case.id, r.case)
        new = score(case, case_truth(case, table), r.record)
        where = f"{report.model} {r.case.id} ({r.record.system})"
        if new.passed != r.score.passed:
            changes.append(f"{where}: {_verdict(r.score.passed)} -> {_verdict(new.passed)}")
        # Results saved before the strict verdict existed have None: not a change.
        if r.score.strict_passed is not None and new.strict_passed != r.score.strict_passed:
            changes.append(
                f"{where} strict: {_verdict(r.score.strict_passed)} -> "
                f"{_verdict(new.strict_passed)}"
            )
        results.append(r.model_copy(update={"case": case, "score": new}))
    summaries = [
        summarise(s.system, [r for r in results if r.record.system == s.system])
        for s in report.summaries
    ]
    return report.model_copy(update={"results": results, "summaries": summaries}), changes


def main(argv: Sequence[str] | None = None, table: KpiTable | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m airport_agent.evals.rescore", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--write", action="store_true", help="rewrite the reports")
    parser.add_argument("--results-json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--results-md", type=Path, default=DEFAULT_MD)
    parser.add_argument(
        "--cases", type=Path, help="score against these case definitions (matched by id)"
    )
    parser.add_argument("--note", help="why the results were re-scored (goes into the report)")
    args = parser.parse_args(argv)
    table = table or KpiTable(Store())
    cases = {c.id: c for c in load_cases(args.cases)} if args.cases else None

    changes: list[str] = []
    unanswered: list[str] = []
    if args.results_json.exists():
        report = Report.model_validate_json(args.results_json.read_text(encoding="utf-8"))
        report, found = rescore_report(report, table, cases)
        changes += found
        if args.write and found:
            report.rescored_at = datetime.now(UTC).isoformat(timespec="seconds")
            report.results_file = repo_path(args.results_json)
            report.rescore_note = args.note or report.rescore_note
            if args.cases:
                report.cases_file = repo_path(args.cases)
            args.results_json.write_text(
                json.dumps(report.model_dump(mode="json"), indent=2), encoding="utf-8"
            )
            args.results_md.write_text(render_markdown(report), encoding="utf-8")
        # A case added after the saved run has no answer to re-score; it is left for the next run.
        unanswered = sorted(set(cases or {}) - {r.case.id for r in report.results})
    for line in changes:
        print(line)
    if unanswered:
        print(f"no saved answer (not re-scored): {', '.join(unanswered)}", file=sys.stderr)
    print(f"{len(changes)} verdict(s) change", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
