"""The agent-against-generic comparison end to end with stubs: no network, no API key."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from airport_agent.analytics.kpis import KpiTable
from airport_agent.evals.models import MODELS_PATH, Candidate, load_candidates, main
from airport_agent.evals.scorer import RunRecord
from tests.evals.test_run import GOLDEN, StubAgent, StubBaseline

MODELS = """
benchlm_as_of: "2026-12-06"
benchlm_source: https://benchlm.example/agentic
models:
  - {model: ours, name: Ours, systems: [agent, generic], agentic_score: 80, agentic_rank: 10,
     price_input: 2, price_output: 10, effort: low, url: https://benchlm.example/ours}
  - {model: strong, name: Strong, provider: bedrock, systems: [generic], agentic_score: 95,
     agentic_rank: 1, price_input: 8, price_output: 40, url: https://benchlm.example/strong}
  - {model: later, name: Later, provider: google, systems: [generic], agentic_score: 90,
     agentic_rank: 3, price_input: 3, price_output: 15, url: https://benchlm.example/later,
     skip: no key yet}
"""


class Decliner(StubBaseline):
    """A generic model that declines everything, so it passes only the decline case."""

    def answer(self, case_id: str, turns: list[str]) -> RunRecord:
        record = super().answer(case_id, turns)
        record.answer = "I don't have that data, so I can't answer."
        return record


@pytest.fixture
def files(tmp_path: Path) -> tuple[Path, Path]:
    golden, models = tmp_path / "golden.yaml", tmp_path / "models.yaml"
    golden.write_text(GOLDEN, encoding="utf-8")
    models.write_text(MODELS, encoding="utf-8")
    return golden, models


def test_agent_and_generic_rows_are_scored_priced_and_skips_listed(
    tmp_path: Path,
    files: tuple[Path, Path],
    real_table: KpiTable,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    golden, models = files
    efforts: list[str | None] = []

    def agent_factory(model: str, effort: str | None) -> StubAgent:
        efforts.append(effort)
        return StubAgent(real_table)

    def generic_factory(candidate: Candidate) -> StubBaseline:
        return Decliner() if candidate.model == "strong" else StubBaseline()

    code = main(
        [
            *("--golden", str(golden), "--models-file", str(models)),
            *("--out-md", str(tmp_path / "m.md"), "--out-json", str(tmp_path / "m.json")),
        ],
        agent_factory=agent_factory,
        generic_factory=generic_factory,
        table=real_table,
    )

    assert code == 0
    assert efforts == ["low"]  # the agent runs at the row's effort
    report = json.loads((tmp_path / "m.json").read_text(encoding="utf-8"))
    passed = {
        (r["candidate"]["model"], r["system"]): r["summary"]["passed"] for r in report["results"]
    }
    assert passed == {("ours", "agent"): 2, ("ours", "generic"): 0, ("strong", "generic"): 1}
    markdown = (tmp_path / "m.md").read_text(encoding="utf-8")
    assert "| Agent, with tools | low | 80 (10) | 2 / 10 | 2/2 |" in markdown
    assert "| Generic, no tools | no extended thinking | 95 (1) |" in markdown
    assert "not run: no key yet" in markdown
    assert "- `strong` (generic): anc" in markdown


def test_a_model_not_in_the_file_is_refused(
    tmp_path: Path, files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    _, models = files

    assert main(["--models-file", str(models), "--model", "nope"]) == 2


def test_the_committed_rows_are_valid() -> None:
    rows = load_candidates(MODELS_PATH).models
    assert [c.model for c in rows][:4] == [
        "gpt-6.2-sol",
        "gpt-6.2-astra",
        "gpt-6.1-terra",
        "gpt-6-luna",
    ]
    assert all(c.effort for c in rows if c.provider == "openai")  # never the model's default
    assert all(c.skip for c in rows if c.provider == "google")  # no client for it yet
    assert all(c.region for c in rows if c.provider == "bedrock" and not c.skip)


def _run_main(tmp_path: Path, golden: Path, models: Path, real_table: KpiTable, *extra: str) -> int:
    return main(
        [
            *("--golden", str(golden), "--models-file", str(models)),
            *("--out-md", str(tmp_path / "m.md"), "--out-json", str(tmp_path / "m.json")),
            *extra,
        ],
        agent_factory=lambda model, effort: StubAgent(real_table),
        generic_factory=lambda candidate: StubBaseline(),
        table=real_table,
    )


def test_merge_replaces_the_rows_run_and_keeps_the_rest(
    tmp_path: Path,
    files: tuple[Path, Path],
    real_table: KpiTable,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    golden, models = files
    assert _run_main(tmp_path, golden, models, real_table) == 0
    first = json.loads((tmp_path / "m.json").read_text(encoding="utf-8"))

    assert _run_main(tmp_path, golden, models, real_table, "--model", "strong", "--merge") == 0

    merged = json.loads((tmp_path / "m.json").read_text(encoding="utf-8"))
    rows = [(r["candidate"]["model"], r["system"]) for r in merged["results"]]
    assert sorted(rows) == [("ours", "agent"), ("ours", "generic"), ("strong", "generic")]
    assert merged["generated_at"] >= first["generated_at"]
    assert [c["model"] for c in merged["skipped"]] == ["later"]
    assert "| Agent, with tools |" in (tmp_path / "m.md").read_text(encoding="utf-8")


def test_merge_is_refused_before_running_when_the_case_set_differs(
    tmp_path: Path,
    files: tuple[Path, Path],
    real_table: KpiTable,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    golden, models = files
    assert _run_main(tmp_path, golden, models, real_table) == 0
    stale = json.loads((tmp_path / "m.json").read_text(encoding="utf-8"))
    stale["cases"] = 99
    (tmp_path / "m.json").write_text(json.dumps(stale), encoding="utf-8")

    def must_not_run(candidate: Candidate) -> StubBaseline:
        raise AssertionError("ran before refusing the merge")

    code = main(
        [
            *("--golden", str(golden), "--models-file", str(models), "--merge"),
            *("--out-md", str(tmp_path / "m.md"), "--out-json", str(tmp_path / "m.json")),
            *("--model", "strong"),
        ],
        generic_factory=must_not_run,
        table=real_table,
    )
    assert code == 2


def test_an_unranked_model_renders_as_not_ranked(
    tmp_path: Path,
    files: tuple[Path, Path],
    real_table: KpiTable,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    golden, models = files
    models.write_text(
        MODELS
        + """  - {model: plain, name: Plain, provider: bedrock, systems: [generic], price_input: 1,
     price_output: 2, url: https://benchlm.example/plain}
""",
        encoding="utf-8",
    )
    assert _run_main(tmp_path, golden, models, real_table, "--model", "plain") == 0
    assert "| Generic, no tools | no extended thinking | not ranked | 1 / 2 |" in (
        tmp_path / "m.md"
    ).read_text(encoding="utf-8")


def test_a_bedrock_row_is_called_in_its_own_region(monkeypatch: pytest.MonkeyPatch) -> None:
    import boto3

    from airport_agent.evals.baseline import BedrockBaseline
    from airport_agent.evals.models import default_generic_factory

    regions: list[str] = []
    monkeypatch.setattr(boto3, "client", lambda service, region_name: regions.append(region_name))
    monkeypatch.setenv("BEDROCK_REGION", "eu-central-1")
    row = {"name": "X", "provider": "bedrock", "price_input": 1, "price_output": 1, "url": "u"}

    baseline = default_generic_factory(Candidate(model="x", region="us-east-1", **row))
    default_generic_factory(Candidate(model="y", **row))

    assert isinstance(baseline, BedrockBaseline)
    assert regions == ["us-east-1", "eu-central-1"]


def test_system_filter_runs_only_that_kind_of_row(
    tmp_path: Path,
    files: tuple[Path, Path],
    real_table: KpiTable,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    golden, models = files
    assert _run_main(tmp_path, golden, models, real_table, "--system", "generic") == 0
    report = json.loads((tmp_path / "m.json").read_text(encoding="utf-8"))
    rows = [(r["candidate"]["model"], r["system"]) for r in report["results"]]
    assert rows == [("ours", "generic"), ("strong", "generic")]
