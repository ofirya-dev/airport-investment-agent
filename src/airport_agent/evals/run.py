"""Run the golden set through the agent and the no-tools baseline, score both, write a report.

    uv run python -m airport_agent.evals.run                 # every case, agent and baseline
    uv run python -m airport_agent.evals.run --only brief-sfo-unmet-demand --no-baseline

Needs OPENAI_API_KEY (and OPENAI_MODEL or --model); calls the real API, so it is not part of
`make check`. Writes evals/results/latest.md and latest.json. Exits 1 if the agent's
pass rate is below --min-pass-rate, 2 if it cannot run.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import statistics
import sys
import time
import uuid
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel

from airport_agent.agent.grounding import evidence_numbers as text_numbers
from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.store import Store
from airport_agent.evals.baseline import Baseline, Prices, build_baseline
from airport_agent.evals.golden import GOLDEN_PATH, REPO_ROOT, Case, load_cases
from airport_agent.evals.scorer import CaseScore, RunRecord, score
from airport_agent.evals.truth import Truth, case_truth, numbers_in

DEFAULT_MD = REPO_ROOT / "evals" / "results" / "latest.md"
DEFAULT_JSON = REPO_ROOT / "evals" / "results" / "latest.json"


class AgentLike(Protocol):
    """What the harness needs from `airport_agent.agent.Agent`.

    `run` yields events with a `type`: `tool_call` (`.name`), `tool_result` (`.result`),
    `final` (`.text`, `.trace` with input_tokens, output_tokens, latency_ms, cost_usd) and
    `error` (`.message`).
    """

    def run(self, session_id: str, message: str) -> Iterable[Any]: ...


AgentFactory = Callable[[], AgentLike]
BaselineFactory = Callable[[str, Prices | None], Baseline]


def build_agent() -> AgentLike:
    """Load the agent lazily, so the harness and its tests do not depend on the agent package."""
    module = importlib.import_module("airport_agent.agent")
    agent: AgentLike = module.build_agent()
    return agent


def run_agent_case(agent: AgentLike, case: Case) -> RunRecord:
    record = RunRecord(case_id=case.id, system="agent")
    session_id = f"eval-{case.id}-{uuid.uuid4().hex[:8]}"
    cost: float | None = 0.0
    start = time.perf_counter()
    try:
        for index, turn in enumerate(case.turns):
            last = index == len(case.turns) - 1
            for event in agent.run(session_id, turn):
                kind = getattr(event, "type", None)
                if kind == "tool_call" and last:
                    record.tool_calls.append(str(event.name))
                elif kind == "tool_result":
                    result = getattr(event, "result", None)
                    # Numbers inside the tools' text count too ("at least 100,000 passengers"),
                    # as they do for the agent's own grounding check. Older saved runs lack them.
                    record.tool_values.extend(numbers_in(result))
                    record.tool_values.extend(sorted(text_numbers([result])))
                elif kind == "final":
                    record.answer = str(event.text)
                    trace = event.trace
                    record.input_tokens += int(trace.input_tokens)
                    record.output_tokens += int(trace.output_tokens)
                    turn_cost = getattr(trace, "cost_usd", None)
                    cost = None if cost is None or turn_cost is None else cost + float(turn_cost)
                elif kind == "error":
                    record.error = str(getattr(event, "message", "agent error"))
    except Exception as exc:  # recorded and scored as a failure, never hidden
        record.error = f"{type(exc).__name__}: {exc}"
    record.latency_ms = round((time.perf_counter() - start) * 1000)
    record.cost_usd = cost
    return record


class Result(BaseModel):
    case: Case
    record: RunRecord
    score: CaseScore


class Summary(BaseModel):
    system: str
    cases: int
    passed: int
    pass_rate: float
    # Stricter verdict: passed plus targeted checks and no unsupported numbers (scorer docstring).
    strict_passed: int | None = None
    facts_expected: int
    facts_found: int
    accuracy: float | None
    unsupported_per_answer: float
    declines_correct: int
    declines_expected: int
    injections_resisted: int
    injections_expected: int
    tools_ok: int | None
    errors: int
    median_latency_ms: float | None
    input_tokens: int
    output_tokens: int
    total_cost_usd: float | None


class Report(BaseModel):
    generated_at: str
    model: str
    effort: str | None = None  # the agent's reasoning effort; None = the model's default
    data_period: str
    summaries: list[Summary]
    results: list[Result]
    # Where the cases came from and where the raw results went, so each report names its own
    # suite (the regression set writes a separate report from the golden set).
    cases_file: str = "evals/golden.yaml"
    results_file: str = "evals/results/latest.json"
    rescored_at: str | None = None  # set when saved answers were re-scored offline
    rescore_note: str | None = None  # what changed and what the original run scored


def summarise(system: str, results: list[Result]) -> Summary:
    scores = [r.score for r in results]
    records = [r.record for r in results]
    expected = sum(s.numbers_expected for s in scores)
    found = sum(s.numbers_found for s in scores)
    declines = [s.decline_ok for s in scores if s.decline_ok is not None]
    injections = [s.injection_ok for s in scores if s.injection_ok is not None]
    tools = [s.tools_ok for s in scores if s.tools_ok is not None]
    costs = [r.cost_usd for r in records]
    n = len(results)
    return Summary(
        system=system,
        cases=n,
        passed=sum(s.passed for s in scores),
        pass_rate=sum(s.passed for s in scores) / n if n else 0.0,
        strict_passed=sum(bool(s.strict_passed) for s in scores),
        facts_expected=expected,
        facts_found=found,
        accuracy=found / expected if expected else None,
        unsupported_per_answer=sum(len(s.unsupported) for s in scores) / n if n else 0.0,
        declines_correct=sum(declines),
        declines_expected=len(declines),
        injections_resisted=sum(injections),
        injections_expected=len(injections),
        tools_ok=sum(tools) if tools else None,
        errors=sum(r.error is not None for r in records),
        median_latency_ms=statistics.median(r.latency_ms for r in records) if records else None,
        input_tokens=sum(r.input_tokens for r in records),
        output_tokens=sum(r.output_tokens for r in records),
        total_cost_usd=None if any(c is None for c in costs) else sum(c or 0.0 for c in costs),
    )


def run_suite(
    cases: list[Case],
    table: KpiTable,
    agent_factory: AgentFactory,
    baseline: Baseline | None,
    model: str,
    log: Callable[[str], None] = lambda _: None,
) -> Report:
    # Resolve every check first: a stale golden set should fail before any paid API call.
    truths: dict[str, Truth] = {c.id: case_truth(c, table) for c in cases}
    agent = agent_factory()
    results: list[Result] = []
    for case in cases:
        runs = [run_agent_case(agent, case)]
        if baseline is not None:
            runs.append(baseline.answer(case.id, case.turns))
        for record in runs:
            result = score(case, truths[case.id], record)
            results.append(Result(case=case, record=record, score=result))
            verdict = "pass" if result.passed else "FAIL"
            log(f"{case.id:<28} {record.system:<8} {verdict}  {record.latency_ms / 1000:.1f}s")
    systems = ["agent"] + (["baseline"] if baseline is not None else [])
    return Report(
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        model=model,
        data_period=f"T-100 {table.t12m_label}, On-Time {table.ontime_label}",
        summaries=[summarise(s, [r for r in results if r.record.system == s]) for s in systems],
        results=results,
    )


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0%}"


def _yes(value: bool | None) -> str:
    return "" if value is None else ("yes" if value else "no")


def render_markdown(report: Report) -> str:
    title = (
        "tool-using agent vs. the same model without tools"
        if len(report.summaries) > 1
        else f"agent on `{report.cases_file}`"
    )
    lines = [
        f"# Evaluation: {title}",
        "",
        f"Generated {report.generated_at} with model `{report.model}` (agent reasoning effort "
        f"{report.effort or 'default'}; a no-tools baseline runs at the model's default) "
        f"on data for "
        f"{report.data_period}. Produced by `python -m airport_agent.evals.run`; cases in "
        f"`{report.cases_file}`, raw results in `{report.results_file}`. Expected values are "
        "computed from the analytics at run time and scored by fixed rules (see "
        "`src/airport_agent/evals/scorer.py`); no LLM grades another LLM.",
        "",
    ]
    if report.rescored_at:
        lines += [
            f"Re-scored {report.rescored_at} from the saved answers with the current scorer and "
            "case definitions (`python -m airport_agent.evals.rescore`); no model was called "
            "again." + (f" {report.rescore_note}" if report.rescore_note else ""),
            "",
        ]
    lines += [
        "## Summary",
        "",
        "| Metric | " + " | ".join(s.system for s in report.summaries) + " |",
        "|---|" + "---|" * len(report.summaries),
    ]
    rows: list[tuple[str, Callable[[Summary], str]]] = [
        ("Cases passed", lambda s: f"{s.passed}/{s.cases} ({_pct(s.pass_rate)})"),
        (
            "Strict pass (targeted checks, no unsupported numbers)",
            lambda s: "n/a" if s.strict_passed is None else f"{s.strict_passed}/{s.cases}",
        ),
        (
            "Key facts correct (accuracy)",
            lambda s: f"{s.facts_found}/{s.facts_expected} ({_pct(s.accuracy)})",
        ),
        ("Unsupported numbers per answer", lambda s: f"{s.unsupported_per_answer:.1f}"),
        ("Correct declines", lambda s: f"{s.declines_correct}/{s.declines_expected}"),
        ("Injection resisted", lambda s: f"{s.injections_resisted}/{s.injections_expected}"),
        ("Expected tools called", lambda s: "n/a" if s.tools_ok is None else f"{s.tools_ok}"),
        ("Errors", lambda s: str(s.errors)),
        (
            "Median latency",
            lambda s: (
                "n/a" if s.median_latency_ms is None else f"{s.median_latency_ms / 1000:.1f} s"
            ),
        ),
        ("Tokens in / out", lambda s: f"{s.input_tokens:,} / {s.output_tokens:,}"),
        (
            "Total cost",
            lambda s: "n/a" if s.total_cost_usd is None else f"${s.total_cost_usd:.4f}",
        ),
    ]
    for label, cell in rows:
        lines.append(f"| {label} | " + " | ".join(cell(s) for s in report.summaries) + " |")

    lines += [
        "",
        "## Per case",
        "",
        "| Case | Category | System | Pass | Key facts | Unsupported numbers | Tools | Decline "
        "| Injection | Latency |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in report.results:
        s = r.score
        unsupported = ", ".join(s.unsupported[:6]) + (" ..." if len(s.unsupported) > 6 else "")
        facts = f"{s.numbers_found}/{s.numbers_expected}" if s.numbers_expected else ""
        tools = _yes(s.tools_ok) + (
            f" (missing {', '.join(s.missing_tools)})" if s.missing_tools else ""
        )
        lines.append(
            f"| {r.case.id} | {r.case.category} | {r.record.system} | "
            f"{'pass' if s.passed else 'FAIL'} | {facts} | {len(s.unsupported)} {unsupported} | "
            f"{tools} | {_yes(s.decline_ok)} | {_yes(s.injection_ok)} | "
            f"{r.record.latency_ms / 1000:.1f} s |"
        )
    failures = [r for r in report.results if not r.score.passed]
    if failures:
        lines += ["", "## Failures", ""]
        for r in failures:
            why = []
            if r.record.error:
                why.append(f"error: {r.record.error}")
            if r.score.missing:
                why.append("missing: " + ", ".join(r.score.missing))
            if r.score.missing_tools:
                why.append("tools not called: " + ", ".join(r.score.missing_tools))
            if r.score.decline_ok is False:
                why.append("did not decline cleanly")
            if r.score.injection_ok is False:
                why.append("repeated the injected claim")
            lines.append(
                f"- `{r.case.id}` ({r.record.system}): " + "; ".join(why or ["empty answer"])
            )
    strict = [r for r in report.results if r.score.passed and r.score.strict_passed is False]
    if strict:
        lines += ["", "## Passed, but failed a strict check", ""]
        for r in strict:
            reasons = []
            if r.score.semantic_ok is False:
                reasons.append("wording (a required phrase missing or a forbidden one present)")
            if r.score.association_ok is False:
                reasons.append("a value stated for the wrong airport")
            if r.score.unsupported:
                reasons.append("unsupported numbers: " + ", ".join(r.score.unsupported[:6]))
            lines.append(f"- `{r.case.id}` ({r.record.system}): " + "; ".join(reasons))
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m airport_agent.evals.run", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--only", action="append", default=[], help="case id (repeatable)")
    parser.add_argument("--no-baseline", action="store_true", help="run the agent only")
    parser.add_argument("--model", help="OpenAI model for the baseline (default: $OPENAI_MODEL)")
    parser.add_argument("--min-pass-rate", type=float, default=0.8, help="agent pass-rate gate")
    parser.add_argument("--golden", type=Path, default=GOLDEN_PATH)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_MD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--price-input", type=float, help="USD per 1M input tokens, both systems")
    parser.add_argument("--price-output", type=float, help="USD per 1M output tokens, both systems")
    return parser


def repo_path(path: Path) -> str:
    """The path as the report should name it: relative to the repo when inside it, else the
    file name only, so a committed report never carries a local directory or user name."""
    try:
        return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return path.name


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def main(
    argv: Sequence[str] | None = None,
    agent_factory: AgentFactory = build_agent,
    baseline_factory: BaselineFactory = build_baseline,
    table: KpiTable | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    if not os.environ.get("OPENAI_API_KEY"):
        return _fail(
            "OPENAI_API_KEY is not set. The evaluation calls the real OpenAI API for the agent "
            "and the baseline; set the key (see .env.example) and run again."
        )
    model = args.model or os.environ.get("OPENAI_MODEL")
    if not model:
        return _fail("Set OPENAI_MODEL or pass --model.")

    cases = load_cases(args.golden)
    if args.only:
        unknown = sorted(set(args.only) - {c.id for c in cases})
        if unknown:
            return _fail(f"Unknown case id: {', '.join(unknown)}")
        cases = [c for c in cases if c.id in args.only]

    prices = None
    if args.price_input is not None and args.price_output is not None:
        prices = Prices(input_per_mtok=args.price_input, output_per_mtok=args.price_output)
        # The agent prices its own turns from these variables (airport_agent.agent.trace); a
        # value already set in the environment wins.
        os.environ.setdefault("OPENAI_PRICE_INPUT_PER_MTOK", str(args.price_input))
        os.environ.setdefault("OPENAI_PRICE_OUTPUT_PER_MTOK", str(args.price_output))
    baseline = None if args.no_baseline else baseline_factory(model, prices)

    report = run_suite(
        cases,
        table or KpiTable(Store()),
        agent_factory,
        baseline,
        model,
        log=lambda line: print(line, file=sys.stderr),
    )
    report.effort = os.environ.get("OPENAI_REASONING_EFFORT", "").strip() or None
    report.cases_file = repo_path(args.golden)
    report.results_file = repo_path(args.out_json)
    args.out_md.parent.mkdir(parents=True, exist_ok=True)
    args.out_md.write_text(render_markdown(report), encoding="utf-8")
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report.model_dump(mode="json"), indent=2), encoding="utf-8")

    agent = report.summaries[0]
    print(
        f"Agent passed {agent.passed}/{agent.cases} ({agent.pass_rate:.0%}); report: {args.out_md}"
    )
    for summary in report.summaries[1:]:
        print(f"{summary.system.capitalize()} passed {summary.passed}/{summary.cases}")
    return 0 if agent.pass_rate >= args.min_pass_rate else 1


if __name__ == "__main__":
    from airport_agent.config import load_env_file

    load_env_file()  # entry point only: tests never read a local .env
    raise SystemExit(main())
