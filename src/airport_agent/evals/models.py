"""The agent against generic models, each beside its public benchmark score.

    uv run python -m airport_agent.evals.models                      # every row in models.yaml
    uv run python -m airport_agent.evals.models --model gpt-6.1-terra
    uv run python -m airport_agent.evals.models --model zai.glm-5 --merge   # add one row
    uv run python -m airport_agent.evals.models --system generic --merge    # rerun one kind

Two kinds of row, on the same golden set and deterministic checks as `make eval`:

- agent: our agent (tools, prompt, grounding) running on that model;
- generic: the model alone, with a neutral analyst prompt and no tools, as an analyst would use
  a chat assistant. Same-strength and stronger models (by BenchLM's agentic score) test whether
  a better generic model closes the gap that the tools and data open.

A public benchmark says how a model does on other people's tasks; this says how it does on ours.
Needs OPENAI_API_KEY, and AWS credentials with Bedrock access for Bedrock rows; calls the real
APIs. Writes docs/eval-models.md and evals/results/models.json; with --merge, rows that were run
replace their old results and the rest of the existing report is kept.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.store import Store
from airport_agent.evals.baseline import Baseline, BedrockBaseline, OpenAIBaseline
from airport_agent.evals.golden import GOLDEN_PATH, REPO_ROOT, Case, load_cases
from airport_agent.evals.run import AgentLike, Result, Summary, run_suite, summarise
from airport_agent.evals.scorer import score
from airport_agent.evals.truth import case_truth

MODELS_PATH = REPO_ROOT / "evals" / "models.yaml"
DEFAULT_MD = REPO_ROOT / "docs" / "eval-models.md"
DEFAULT_JSON = REPO_ROOT / "evals" / "results" / "models.json"

System = Literal["agent", "generic"]
ModelAgentFactory = Callable[[str, str | None], AgentLike]  # (model, reasoning effort)


class Candidate(BaseModel):
    model: str  # the id sent to the provider
    name: str
    provider: Literal["openai", "bedrock", "google"] = "openai"
    systems: list[System] = ["agent", "generic"]
    agentic_score: float | None = None  # None: BenchLM has not ranked it on this surface
    agentic_rank: int | None = None
    price_input: float
    price_output: float
    url: str
    effort: str | None = None  # reasoning effort; None = the provider's lowest default
    region: str | None = None  # Bedrock region the model is served in; None = BEDROCK_REGION
    skip: str | None = None  # why this row is listed but not run (e.g. no model access yet)


class Candidates(BaseModel):
    benchlm_as_of: str
    benchlm_source: str
    models: list[Candidate]


class ModelResult(BaseModel):
    candidate: Candidate
    system: System
    summary: Summary
    failed_cases: list[str]

    @property
    def cost_usd(self) -> float:
        """Tokens at list price. Cached input is billed lower, so this is an upper bound."""
        s, c = self.summary, self.candidate
        return (s.input_tokens * c.price_input + s.output_tokens * c.price_output) / 1_000_000


class ModelsReport(BaseModel):
    generated_at: str
    data_period: str
    cases: int
    benchlm_as_of: str
    benchlm_source: str
    results: list[ModelResult]
    skipped: list[Candidate] = []


GenericFactory = Callable[[Candidate], Baseline]


def load_candidates(path: Path = MODELS_PATH) -> Candidates:
    return Candidates.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def default_agent_factory(model: str, effort: str | None) -> AgentLike:
    from airport_agent.agent import build_agent

    # An explicit env keeps the eval's conversations in memory, never in the threads store, and
    # sets the effort from models.yaml rather than whatever the shell has.
    drop = ("THREADS_DB", "THREADS_TABLE", "OPENAI_REASONING_EFFORT")
    env = {k: v for k, v in os.environ.items() if k not in drop}
    return build_agent({**env, "OPENAI_MODEL": model, "OPENAI_REASONING_EFFORT": effort or ""})


def default_generic_factory(candidate: Candidate) -> Baseline:
    if candidate.provider == "google":
        raise NotImplementedError("Gemini has no client here yet; list it with `skip`")
    if candidate.provider == "bedrock":
        import boto3

        region = candidate.region or os.environ.get("BEDROCK_REGION", "eu-central-1")
        return BedrockBaseline(boto3.client("bedrock-runtime", region_name=region), candidate.model)
    from openai import OpenAI

    return OpenAIBaseline(OpenAI(), candidate.model, effort=candidate.effort)


def _run_generic(
    cases: list[Case], table: KpiTable, baseline: Baseline, log: Callable[[str], None]
) -> list[Result]:
    results = []
    for case in cases:
        record = baseline.answer(case.id, case.turns)
        result = score(case, case_truth(case, table), record)
        results.append(Result(case=case, record=record, score=result))
        log(f"{case.id:<34} generic  {'pass' if result.passed else 'FAIL'}")
    return results


def data_period(table: KpiTable) -> str:
    return f"T-100 {table.t12m_label}, On-Time {table.ontime_label}"


def run_models(
    candidates: Candidates,
    golden: Path,
    table: KpiTable,
    agent_factory: ModelAgentFactory = default_agent_factory,
    generic_factory: GenericFactory = default_generic_factory,
    log: Callable[[str], None] = lambda _: None,
) -> ModelsReport:
    cases = load_cases(golden)
    out = []
    for candidate in candidates.models:
        if candidate.skip:
            log(f"--- {candidate.model}: not run ({candidate.skip})")
            continue
        for system in candidate.systems:
            log(f"--- {candidate.model} ({system})")
            if system == "agent":
                factory = partial(agent_factory, candidate.model, candidate.effort)
                report = run_suite(cases, table, factory, None, candidate.model, log=log)
                results, summary = report.results, report.summaries[0]
            else:
                results = _run_generic(cases, table, generic_factory(candidate), log)
                summary = summarise("generic", results)
            out.append(
                ModelResult(
                    candidate=candidate,
                    system=system,
                    summary=summary,
                    failed_cases=[r.case.id for r in results if not r.score.passed],
                )
            )
    return ModelsReport(
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        data_period=data_period(table),
        cases=len(cases),
        benchlm_as_of=candidates.benchlm_as_of,
        benchlm_source=candidates.benchlm_source,
        results=out,
        skipped=[c for c in candidates.models if c.skip],
    )


def merge_reports(old: ModelsReport, new: ModelsReport) -> ModelsReport:
    """The new report's rows replace the same (model, system) rows of the old one; the old
    report's other rows stay. Refused when the two were scored on different data or case sets."""
    if (old.data_period, old.cases) != (new.data_period, new.cases):
        raise ValueError(
            f"cannot merge: old report is {old.cases} cases on {old.data_period}, "
            f"new is {new.cases} cases on {new.data_period}; rerun every row instead"
        )
    rerun = {(r.candidate.model, r.system) for r in new.results}
    run_now = {r.candidate.model for r in new.results}
    kept = [r for r in old.results if (r.candidate.model, r.system) not in rerun]
    skipped = {c.model: c for c in old.skipped if c.model not in run_now}
    skipped.update({c.model: c for c in new.skipped})
    return new.model_copy(update={"results": kept + new.results, "skipped": list(skipped.values())})


def _benchlm(c: Candidate) -> str:
    return (
        f"{c.agentic_score:g} ({c.agentic_rank})" if c.agentic_score is not None else "not ranked"
    )


SYSTEM_LABEL = {"agent": "Agent, with tools", "generic": "Generic, no tools"}


def render_markdown(report: ModelsReport) -> str:
    lines = [
        "# The agent against generic models",
        "",
        f"Generated {report.generated_at} on data for {report.data_period}. Produced by "
        "`make eval-models` (`python -m airport_agent.evals.models`): the same "
        f"{report.cases} cases and deterministic checks as [eval-results.md](eval-results.md). "
        "*Agent* rows run our agent on that model; *generic* rows send the same questions to the "
        "model alone, with a neutral analyst prompt and no tools. Benchmark columns are "
        f"BenchLM's agentic surface as of {report.benchlm_as_of} ({report.benchlm_source}); cost "
        "is the run's tokens at the list price of the route the row ran on (OpenAI's API, or "
        "Bedrock on-demand in the row's region), an upper bound because cached input is billed "
        "lower. One run per row: a difference of one case is within run-to-run variation.",
        "",
        "| Model | System | Reasoning effort | BenchLM agentic (rank) | USD per 1M in / out | "
        "Cases passed | Key facts | Unsupported numbers per answer | Correct declines | "
        "Median latency | Cost of the run |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    order = sorted(
        report.results,
        key=lambda r: (r.system != "agent", -(r.candidate.agentic_score or 0.0)),
    )
    for r in order:
        c, s = r.candidate, r.summary
        facts = f"{s.facts_found}/{s.facts_expected}" if s.facts_expected else "n/a"
        declines = f"{s.declines_correct}/{s.declines_expected}" if s.declines_expected else "n/a"
        latency = f"{s.median_latency_ms / 1000:.1f} s" if s.median_latency_ms else "n/a"
        effort = c.effort or ("no extended thinking" if c.provider == "bedrock" else "default")
        lines.append(
            f"| [{c.name}]({c.url}) (`{c.model}`) | {SYSTEM_LABEL[r.system]} | {effort} | "
            f"{_benchlm(c)} | {c.price_input:g} / {c.price_output:g} | "
            f"{s.passed}/{s.cases} | {facts} | {s.unsupported_per_answer:.1f} | {declines} | "
            f"{latency} | ${r.cost_usd:.2f} |"
        )
    for c in report.skipped:
        lines.append(
            f"| [{c.name}]({c.url}) (`{c.model}`) | not run: {c.skip} | | "
            f"{_benchlm(c)} | {c.price_input:g} / {c.price_output:g} "
            "| | | | | | |"
        )
    failures = [r for r in order if r.failed_cases]
    lines += ["", "## Failed cases", ""]
    lines += [
        f"- `{r.candidate.model}` ({r.system}): {', '.join(r.failed_cases)}" for r in failures
    ] or ["None."]
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m airport_agent.evals.models", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--model", action="append", default=[], help="model id (repeatable)")
    parser.add_argument("--system", choices=["agent", "generic"], help="run only this kind of row")
    parser.add_argument("--models-file", type=Path, default=MODELS_PATH)
    parser.add_argument("--golden", type=Path, default=GOLDEN_PATH)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_MD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_JSON)
    parser.add_argument(
        "--merge", action="store_true", help="keep the existing report's rows that were not run"
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    agent_factory: ModelAgentFactory = default_agent_factory,
    generic_factory: GenericFactory = default_generic_factory,
    table: KpiTable | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    if not os.environ.get("OPENAI_API_KEY"):
        print("OPENAI_API_KEY is not set; this calls the real OpenAI API.", file=sys.stderr)
        return 2
    candidates = load_candidates(args.models_file)
    if args.model:
        unknown = sorted(set(args.model) - {c.model for c in candidates.models})
        if unknown:
            print(f"Not in {args.models_file.name}: {', '.join(unknown)}", file=sys.stderr)
            return 2
        candidates.models = [c for c in candidates.models if c.model in args.model]
    if args.system:
        candidates.models = [
            c.model_copy(update={"systems": [args.system]})
            for c in candidates.models
            if args.system in c.systems
        ]

    table = table or KpiTable(Store())
    old = None
    if args.merge and args.out_json.exists():
        old = ModelsReport.model_validate_json(args.out_json.read_text(encoding="utf-8"))
        here = (data_period(table), len(load_cases(args.golden)))
        if (old.data_period, old.cases) != here:  # checked before spending on the run
            print(
                f"Cannot merge: {args.out_json.name} is {old.cases} cases on {old.data_period}, "
                f"this run would be {here[1]} cases on {here[0]}; rerun every row instead.",
                file=sys.stderr,
            )
            return 2
    report = run_models(
        candidates,
        args.golden,
        table,
        agent_factory,
        generic_factory,
        log=lambda line: print(line, file=sys.stderr),
    )
    if old is not None:
        report = merge_reports(old, report)
    args.out_md.parent.mkdir(parents=True, exist_ok=True)
    args.out_md.write_text(render_markdown(report), encoding="utf-8")
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report.model_dump(mode="json"), indent=2), encoding="utf-8")
    for r in report.results:
        s = r.summary
        print(f"{r.candidate.model:<28} {r.system:<8} {s.passed}/{s.cases}, ${r.cost_usd:.2f}")
    return 0


if __name__ == "__main__":
    from airport_agent.config import load_env_file

    load_env_file()  # entry point only: tests never read a local .env
    raise SystemExit(main())
