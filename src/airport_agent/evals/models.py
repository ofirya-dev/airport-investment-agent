"""Run the golden set on several models and set the result beside each model's public benchmark.

    uv run python -m airport_agent.evals.models                      # every model in models.yaml
    uv run python -m airport_agent.evals.models --model gpt-6.1-terra

A public benchmark says how a model does on other people's tasks; this says how it does on ours,
with the same deterministic checks as `make eval`. Agent only (the no-tools baseline is in
docs/eval-results.md). Needs OPENAI_API_KEY; calls the real API. Writes docs/eval-models.md and
evals/results/models.json.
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

import yaml
from pydantic import BaseModel

from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.store import Store
from airport_agent.evals.golden import GOLDEN_PATH, REPO_ROOT, load_cases
from airport_agent.evals.run import AgentLike, Summary, run_suite

MODELS_PATH = REPO_ROOT / "evals" / "models.yaml"
DEFAULT_MD = REPO_ROOT / "docs" / "eval-models.md"
DEFAULT_JSON = REPO_ROOT / "evals" / "results" / "models.json"

ModelAgentFactory = Callable[[str], AgentLike]


class Candidate(BaseModel):
    model: str
    name: str
    agentic_score: float
    agentic_rank: int
    price_input: float
    price_output: float
    url: str


class Candidates(BaseModel):
    benchlm_as_of: str
    benchlm_source: str
    models: list[Candidate]


class ModelResult(BaseModel):
    candidate: Candidate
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


def load_candidates(path: Path = MODELS_PATH) -> Candidates:
    return Candidates.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def default_factory(model: str) -> AgentLike:
    from airport_agent.agent import build_agent

    # An explicit env keeps the eval's conversations in memory, never in the threads store.
    env = {k: v for k, v in os.environ.items() if k not in ("THREADS_DB", "THREADS_TABLE")}
    return build_agent({**env, "OPENAI_MODEL": model})


def run_models(
    candidates: Candidates,
    golden: Path,
    table: KpiTable,
    agent_factory: ModelAgentFactory = default_factory,
    log: Callable[[str], None] = lambda _: None,
) -> ModelsReport:
    cases = load_cases(golden)
    results = []
    for candidate in candidates.models:
        log(f"--- {candidate.model}")
        report = run_suite(
            cases, table, partial(agent_factory, candidate.model), None, candidate.model, log=log
        )
        failed = [r.case.id for r in report.results if not r.score.passed]
        results.append(
            ModelResult(candidate=candidate, summary=report.summaries[0], failed_cases=failed)
        )
    return ModelsReport(
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        data_period=f"T-100 {table.t12m_label}, On-Time {table.ontime_label}",
        cases=len(cases),
        benchlm_as_of=candidates.benchlm_as_of,
        benchlm_source=candidates.benchlm_source,
        results=results,
    )


def render_markdown(report: ModelsReport) -> str:
    lines = [
        "# Evaluation by model: public benchmark beside our own cases",
        "",
        f"Generated {report.generated_at} on data for {report.data_period}. Produced by "
        "`make eval-models` (`python -m airport_agent.evals.models`): the same "
        f"{report.cases} cases and deterministic checks as [eval-results.md](eval-results.md), "
        "agent only. Benchmark columns are BenchLM's agentic surface as of "
        f"{report.benchlm_as_of} ({report.benchlm_source}); cost is the run's tokens at list "
        "price, an upper bound because cached input is billed lower. One run per model: a "
        "difference of one case is within run-to-run variation.",
        "",
        "| Model | BenchLM agentic (rank) | USD per 1M in / out | Cases passed | Key facts | "
        "Unsupported numbers per answer | Median latency | Cost of the run |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in report.results:
        c, s = r.candidate, r.summary
        facts = f"{s.facts_found}/{s.facts_expected}" if s.facts_expected else "n/a"
        latency = f"{s.median_latency_ms / 1000:.1f} s" if s.median_latency_ms else "n/a"
        lines.append(
            f"| [{c.name}]({c.url}) (`{c.model}`) | {c.agentic_score:g} ({c.agentic_rank}) | "
            f"{c.price_input:g} / {c.price_output:g} | {s.passed}/{s.cases} | {facts} | "
            f"{s.unsupported_per_answer:.1f} | {latency} | ${r.cost_usd:.2f} |"
        )
    failures = [(r.candidate.model, r.failed_cases) for r in report.results if r.failed_cases]
    lines += ["", "## Failed cases", ""]
    lines += [f"- `{m}`: {', '.join(cases)}" for m, cases in failures] or ["None."]
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m airport_agent.evals.models", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--model", action="append", default=[], help="model id (repeatable)")
    parser.add_argument("--models-file", type=Path, default=MODELS_PATH)
    parser.add_argument("--golden", type=Path, default=GOLDEN_PATH)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_MD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_JSON)
    return parser


def main(
    argv: Sequence[str] | None = None,
    agent_factory: ModelAgentFactory = default_factory,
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

    report = run_models(
        candidates,
        args.golden,
        table or KpiTable(Store()),
        agent_factory,
        log=lambda line: print(line, file=sys.stderr),
    )
    args.out_md.parent.mkdir(parents=True, exist_ok=True)
    args.out_md.write_text(render_markdown(report), encoding="utf-8")
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report.model_dump(mode="json"), indent=2), encoding="utf-8")
    for r in report.results:
        s = r.summary
        print(f"{r.candidate.model:<16} {s.passed}/{s.cases} passed, ${r.cost_usd:.2f}")
    return 0


if __name__ == "__main__":
    from airport_agent.config import load_env_file

    load_env_file()  # entry point only: tests never read a local .env
    raise SystemExit(main())
