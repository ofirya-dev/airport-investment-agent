"""Charts of the eval results, as plain SVG for the README.

    uv run python -m airport_agent.evals.charts

Reads evals/results/latest.json (`make eval`) and evals/results/models.json (`make eval-models`)
and writes docs/images/eval-categories.svg, docs/images/eval-models.svg and
docs/images/eval-unsupported.svg. No network, no API
key, no plotting library: the charts are regenerated from the committed results. Each SVG adapts
to a light or dark page, and the tables in docs/eval-results.md and docs/eval-models.md hold the
same numbers.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from collections.abc import Sequence
from html import escape
from pathlib import Path

from airport_agent.evals.golden import REPO_ROOT
from airport_agent.evals.models import ModelsReport, ordered
from airport_agent.evals.run import Report

RESULTS = REPO_ROOT / "evals" / "results"
IMAGES = REPO_ROOT / "docs" / "images"

# Up to three series: slots 1-3 of the validated categorical palette, stepped for each surface.
STYLE = """
<style>
  .bg { fill: #ffffff; }
  text { font-family: system-ui, -apple-system, "Segoe UI", sans-serif; fill: #191919; }
  .muted { fill: #666666; }
  .track { fill: rgb(0 0 0 / 0.07); }
  .grid { stroke: rgb(0 0 0 / 0.12); stroke-width: 1; }
  .agent { fill: #257de0; }
  .generic { fill: #f47230; }
  .research { fill: #00b894; }
  @media (prefers-color-scheme: dark) {
    .bg { fill: #191919; }
    text { fill: #efefef; }
    .muted { fill: #9c9c9c; }
    .track { fill: rgb(255 255 255 / 0.09); }
    .grid { stroke: rgb(255 255 255 / 0.16); }
    .agent { fill: #338ced; }
    .generic { fill: #e76624; }
    .research { fill: #00a888; }
  }
</style>
"""

BAR = 10  # bar thickness
ROW = 24  # one bar row
LABEL_W = 250  # left column for names
PLOT_W = 300  # bar length at 100%


def _svg(width: int, height: int, title: str, body: list[str]) -> str:
    return "\n".join(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">',
            f"<title>{escape(title)}</title>",
            STYLE,
            f'<rect class="bg" width="{width}" height="{height}" rx="8"/>',
            *body,
            "</svg>",
        ]
    )


def _legend(items: list[tuple[str, str]], y: int = 20) -> tuple[list[str], int]:
    """One legend item per line above the bars; returns the lines and the next free y."""
    out: list[str] = []
    for cls, label in items:
        out.append(f'<rect class="{cls}" x="{LABEL_W}" y="{y - 9}" width="10" height="10" rx="2"/>')
        out.append(f'<text x="{LABEL_W + 16}" y="{y}" font-size="12">{escape(label)}</text>')
        y += 18
    return out, y + 4


def _notes(y: int, lines: list[str]) -> tuple[list[str], int]:
    out = []
    for line in lines:
        out.append(f'<text class="muted" x="16" y="{y}" font-size="11">{escape(line)}</text>')
        y += 15
    return out, y


def _bar(y: int, cls: str, passed: int, total: int) -> list[str]:
    """A track of the full case count with the passed share filled, and the count beside it."""
    length = PLOT_W * passed / total if total else 0
    out = [f'<rect class="track" x="{LABEL_W}" y="{y}" width="{PLOT_W}" height="{BAR}" rx="2"/>']
    if passed:
        out.append(
            f'<rect class="{cls}" x="{LABEL_W}" y="{y}" width="{length:.1f}" '
            f'height="{BAR}" rx="2"/>'
        )
    out.append(
        f'<text x="{LABEL_W + PLOT_W + 8}" y="{y + BAR - 1}" font-size="12">{passed}/{total}</text>'
    )
    return out


PROVIDERS = {"openai": "OpenAI", "bedrock": "AWS Bedrock", "google": "Google"}


def _row_label(y: int, name: str, provider: str) -> list[str]:
    """The model name, right-aligned to the bars, and where it ran, muted at the left edge."""
    return [
        f'<text class="muted" x="16" y="{y + BAR - 1}" font-size="11">'
        f"{escape(PROVIDERS.get(provider, provider))}</text>",
        f'<text x="{LABEL_W - 12}" y="{y + BAR - 1}" font-size="12" text-anchor="end">'
        f"{escape(name)}</text>",
    ]


def categories_chart(report: Report) -> str:
    """Cases passed per golden-set category: the agent against the no-tools baseline."""
    counts: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for r in report.results:
        tally = counts[r.case.category][r.record.system]
        tally[0] += int(r.score.passed)
        tally[1] += 1
    order = sorted(counts, key=lambda c: (-counts[c]["agent"][1], c))
    effort = f", reasoning effort {report.effort}" if report.effort else ""
    body, y = _legend(
        [
            ("agent", f"Agent with tools ({report.model}{effort})"),
            ("generic", f"Same model, no tools ({report.model})"),
        ],
    )
    for category in order:
        group = counts[category]
        body.append(
            f'<text x="{LABEL_W - 12}" y="{y + BAR + 5}" font-size="12" text-anchor="end">'
            f"{escape(category)}</text>"
        )
        body += _bar(y, "agent", *group["agent"])
        body += _bar(y + BAR + 2, "generic", *group["baseline"])
        y += 2 * BAR + 14
    totals = {s.system: s for s in report.summaries}
    agent, base = totals["agent"], totals.get("baseline")
    note = f"All {agent.cases} cases: agent {agent.passed}/{agent.cases}"
    if base is not None:
        note += f", same model without tools {base.passed}/{base.cases}"
    notes, y = _notes(y + 8, [note + ".", f"Data: {report.data_period}."])
    title = f"Golden-set cases passed by category, agent against no tools ({report.model})"
    return _svg(LABEL_W + PLOT_W + 60, y, title, body + notes)


def versions_chart(v1: Report, v2: Report) -> str:
    """Cases passed per category: the same model without tools, the v1 agent and the v2 agent.

    v1's answers are re-scored with the current scorer, so all three bars use the same rules.
    """
    counts: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for name, report in (("v1", v1), ("v2", v2)):
        for r in report.results:
            key = name if r.record.system == "agent" else r.record.system
            tally = counts[r.case.category][key]
            tally[0] += int(r.score.passed)
            tally[1] += 1
    order = sorted(counts, key=lambda c: (-counts[c]["v2"][1], c))
    body, y = _legend(
        [
            ("generic", f"Same model, no tools ({v2.model})"),
            ("research", "Agent v1 (as submitted)"),
            ("agent", "Agent v2"),
        ],
    )
    for category in order:
        group = counts[category]
        body.append(
            f'<text x="{LABEL_W - 12}" y="{y + BAR + 5}" font-size="12" text-anchor="end">'
            f"{escape(category)}</text>"
        )
        body += _bar(y, "generic", *group["baseline"])
        body += _bar(y + BAR + 2, "research", *group["v1"])
        body += _bar(y + 2 * (BAR + 2), "agent", *group["v2"])
        y += 3 * BAR + 18
    s1 = next(s for s in v1.summaries if s.system == "agent")
    s2 = {s.system: s for s in v2.summaries}
    agent, base = s2["agent"], s2["baseline"]
    lines = [
        f"All {agent.cases} cases: no tools {base.passed}, v1 {s1.passed}, v2 {agent.passed}. "
        f"Declines: {base.declines_correct}, {s1.declines_correct}, {agent.declines_correct} "
        f"of {agent.declines_expected}.",
        f"Same model and reasoning effort ({v2.model}, {v2.effort or 'default'}), "
        f"run {v2.generated_at[:10]}; one run each.",
        f"Data: {v2.data_period}.",
    ]
    notes, y = _notes(y + 8, lines)
    title = f"Golden-set cases passed by category: no tools, agent v1 and agent v2 ({v2.model})"
    return _svg(LABEL_W + PLOT_W + 60, y, title, body + notes)


def models_chart(report: ModelsReport, research: ModelsReport | None = None) -> str:
    """Cases passed per model row, agent rows first, each with its BenchLM agentic score.
    Research rows run on a subset of the cases, from their own report, and say so."""
    rows = ordered(report.results + (research.results if research else []))
    legend = [
        ("agent", "Our agent on this model"),
        ("research", "Model alone + web search and code"),
        ("generic", "Model alone, no tools"),
    ]
    present = {r.system for r in rows}
    body, y = _legend([item for item in legend if item[0] in present])
    score_x = LABEL_W + PLOT_W + 70
    body.append(
        f'<text class="muted" x="{score_x}" y="{y - 4}" font-size="11" text-anchor="end">'
        "BenchLM agentic</text>"
    )
    y += 6
    previous = None
    for r in rows:
        if previous is not None and r.system != previous:
            body.append(f'<line class="grid" x1="12" x2="{score_x}" y1="{y - 5}" y2="{y - 5}"/>')
            y += 6
        previous = r.system
        c = r.candidate
        body += _row_label(y, c.name, c.provider)
        body += _bar(y, r.system, r.summary.passed, r.summary.cases)
        if r.stopped_at_cost is not None:
            body.append(
                f'<text class="muted" x="{LABEL_W + PLOT_W + 46}" y="{y + BAR - 1}" '
                f'font-size="11">*</text>'
            )
        score = f"{c.agentic_score:g}" if c.agentic_score is not None else "n/r"
        body.append(
            f'<text class="muted" x="{score_x}" y="{y + BAR - 1}" font-size="12" '
            f'text-anchor="end">{score}</text>'
        )
        y += ROW
    lines = [
        f"{report.cases} golden cases, deterministic checks. BenchLM agentic score as of "
        f"{report.benchlm_as_of}; n/r: not ranked.",
    ]
    if research is not None and research.results:
        lines.append(
            f"Web search + code rows ran {research.cases} of the cases under a shared USD budget "
            "(docs/eval-research.md)."
        )
    if any(r.stopped_at_cost is not None for r in rows):
        lines.append("* Stopped at its cost budget; passed out of the cases it ran.")
    if report.skipped:
        lines.append("Not run yet: " + ", ".join(c.name for c in report.skipped) + ".")
    notes, y = _notes(y + 8, lines)
    title = "Golden-set cases passed: our agent against generic models without tools"
    return _svg(score_x + 16, y, title, body + notes)


def unsupported_chart(report: ModelsReport) -> str:
    """Numbers per answer that appear neither in the data the tools return nor in the question:
    the agent rows against each model alone. Lower is better."""
    rows = [r for r in ordered(report.results) if r.system in ("agent", "generic")]
    top = max((r.summary.unsupported_per_answer for r in rows), default=0.0) or 1.0
    heading = [
        '<text x="16" y="24" font-size="14" font-weight="600">'
        "Numbers with no source, per answer: lower is better</text>",
        '<text class="muted" x="16" y="42" font-size="11">'
        "Shorter bar = fewer figures that are in neither our data nor the question.</text>",
    ]
    legend, y = _legend(
        [("agent", "Our agent on this model"), ("generic", "Model alone, no tools")], y=66
    )
    body = heading + legend
    passed_x = LABEL_W + PLOT_W + 100
    body.append(
        f'<text class="muted" x="{passed_x}" y="{y - 4}" font-size="11" text-anchor="end">'
        "Cases passed</text>"
    )
    y += 6
    previous = None
    for r in rows:
        if previous is not None and r.system != previous:
            right = passed_x
            body.append(f'<line class="grid" x1="12" x2="{right}" y1="{y - 5}" y2="{y - 5}"/>')
            y += 6
        previous = r.system
        value = r.summary.unsupported_per_answer
        body += _row_label(y, r.candidate.name, r.candidate.provider)
        body.append(
            f'<rect class="track" x="{LABEL_W}" y="{y}" width="{PLOT_W}" height="{BAR}" rx="2"/>'
        )
        if value:
            body.append(
                f'<rect class="{r.system}" x="{LABEL_W}" y="{y}" '
                f'width="{PLOT_W * value / top:.1f}" height="{BAR}" rx="2"/>'
            )
        body.append(
            f'<text x="{LABEL_W + PLOT_W + 8}" y="{y + BAR - 1}" font-size="12">{value:.1f}</text>'
        )
        body.append(
            f'<text class="muted" x="{passed_x}" y="{y + BAR - 1}" font-size="12" '
            f'text-anchor="end">{r.summary.passed}/{r.summary.cases}</text>'
        )
        y += ROW
    notes, y = _notes(
        y + 8,
        [
            "The agent is not at zero because the check also counts method constants it quotes",
            "(e.g. the 100,000 cutoff or the 85% load-factor target).",
            "A model that declines quotes few numbers without being right: see cases passed.",
            f"{report.cases} golden cases, one run per row (docs/eval-models.md).",
        ],
    )
    title = "Numbers with no source per answer, lower is better: our agent against models alone"
    return _svg(passed_x + 16, y, title, body + notes)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m airport_agent.evals.charts", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--results", type=Path, default=RESULTS)
    parser.add_argument("--out", type=Path, default=IMAGES)
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    latest = Report.model_validate_json((args.results / "latest.json").read_text("utf-8"))
    (args.out / "eval-categories.svg").write_text(categories_chart(latest), encoding="utf-8")
    v1_json, v2_json = args.results / "versions" / "v1.json", args.results / "versions" / "v2.json"
    if v1_json.exists() and v2_json.exists():
        chart = versions_chart(
            Report.model_validate_json(v1_json.read_text("utf-8")),
            Report.model_validate_json(v2_json.read_text("utf-8")),
        )
        (args.out / "eval-versions.svg").write_text(chart, encoding="utf-8")
    models_json, research_json = args.results / "models.json", args.results / "research.json"
    if models_json.exists():
        models = ModelsReport.model_validate_json(models_json.read_text("utf-8"))
        research = None
        if research_json.exists():
            research = ModelsReport.model_validate_json(research_json.read_text("utf-8"))
        chart = models_chart(models, research)
        (args.out / "eval-models.svg").write_text(chart, encoding="utf-8")
        unsupported = unsupported_chart(models)
        (args.out / "eval-unsupported.svg").write_text(unsupported, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
