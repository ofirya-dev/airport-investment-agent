"""The runner end to end with a stub agent and a stub baseline: no network, no API key."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.long_haul import long_haul_share
from airport_agent.evals.baseline import OpenAIBaseline, Prices
from airport_agent.evals.golden import REPO_ROOT, Case, load_cases
from airport_agent.evals.run import AgentLike, main, run_agent_case
from airport_agent.evals.scorer import RunRecord

GOLDEN = """
- id: anc
  category: brief
  turns: ["What is the percentage of long haul flights out of Anchorage airport?"]
  tools: [long_haul_share]
  checks:
    - {metric: long_haul.domestic_long_haul_share, airport: ANC, threshold: 3000}
- id: chico
  category: missing-data
  turns: ["Unmet demand at Chico (CIC)?"]
  expect: decline
  checks:
    - {metric: absent, airport: CIC}
"""


@dataclass
class Trace:
    input_tokens: int = 100
    output_tokens: int = 50
    latency_ms: int = 10
    cost_usd: float | None = 0.001


@dataclass
class Event:
    type: str
    name: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    result: dict[str, Any] | None = None
    text: str = ""
    message: str = ""
    trace: Trace = field(default_factory=Trace)


class StubAgent:
    """Answers ANC from the real analytics through a fake tool call; declines anything else."""

    def __init__(self, table: KpiTable) -> None:
        self.table = table
        self.sessions: list[str] = []

    def run(self, session_id: str, message: str) -> Iterator[Event]:
        self.sessions.append(session_id)
        if "Anchorage" in message:
            result = long_haul_share("ANC", self.table, 3000)
            assert result is not None
            yield Event("tool_call", name="long_haul_share", arguments={"airport": "ANC"})
            yield Event(
                "tool_result", name="long_haul_share", result=result.model_dump(mode="json")
            )
            share = result.domestic_long_haul_share or 0.0
            text = f"{share:.1%} of {result.domestic_flights:,} domestic flights are long-haul."
            yield Event("final", text=text)
        else:
            yield Event("final", text="CIC has no traffic in the data, so I can't estimate that.")


class StubBaseline:
    def answer(self, case_id: str, turns: list[str]) -> RunRecord:
        return RunRecord(
            case_id=case_id,
            system="baseline",
            answer="About 12% of flights, roughly 2,300 a year.",
            input_tokens=40,
            output_tokens=20,
            latency_ms=5,
        )


@pytest.fixture
def golden(tmp_path: Path) -> Path:
    path = tmp_path / "golden.yaml"
    path.write_text(GOLDEN, encoding="utf-8")
    return path


def _main(tmp_path: Path, golden: Path, table: KpiTable, *extra: str) -> int:
    return main(
        [
            "--golden",
            str(golden),
            "--out-md",
            str(tmp_path / "r.md"),
            "--out-json",
            str(tmp_path / "r.json"),
            "--model",
            "test-model",
            *extra,
        ],
        agent_factory=lambda: StubAgent(table),
        baseline_factory=lambda model, prices: StubBaseline(),
        table=table,
    )


def test_runner_scores_both_systems_and_writes_reports(
    tmp_path: Path, golden: Path, real_table: KpiTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")

    assert _main(tmp_path, golden, real_table) == 0

    data = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    agent, baseline = data["summaries"]
    assert agent["passed"] == 2 and agent["accuracy"] == 1.0
    assert agent["unsupported_per_answer"] == 0
    assert agent["declines_correct"] == 1
    assert agent["total_cost_usd"] == pytest.approx(0.002)
    assert baseline["passed"] == 0
    assert baseline["unsupported_per_answer"] == 2  # 12% and 2,300 are invented
    assert baseline["total_cost_usd"] is None  # no prices given

    markdown = (tmp_path / "r.md").read_text(encoding="utf-8")
    assert "| Cases passed | 2/2 (100%) | 0/2 (0%) |" in markdown
    assert "## Failures" in markdown


def test_only_and_no_baseline(
    tmp_path: Path, golden: Path, real_table: KpiTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    assert _main(tmp_path, golden, real_table, "--only", "anc", "--no-baseline") == 0
    data = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert [s["system"] for s in data["summaries"]] == ["agent"]
    assert [r["case"]["id"] for r in data["results"]] == ["anc"]
    assert _main(tmp_path, golden, real_table, "--only", "nope") == 2


def test_pass_rate_gate(
    tmp_path: Path, golden: Path, real_table: KpiTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    golden.write_text(GOLDEN.replace("long_haul_share]", "unmet_demand]"), encoding="utf-8")
    assert _main(tmp_path, golden, real_table, "--min-pass-rate", "0.9") == 1


def test_cli_prices_reach_the_agent_unless_the_environment_sets_them(
    tmp_path: Path, golden: Path, real_table: KpiTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    monkeypatch.delenv("OPENAI_PRICE_INPUT_PER_MTOK", raising=False)
    monkeypatch.setenv("OPENAI_PRICE_OUTPUT_PER_MTOK", "12")
    prices = ("--price-input", "2", "--price-output", "10")

    assert _main(tmp_path, golden, real_table, *prices) == 0

    assert os.environ["OPENAI_PRICE_INPUT_PER_MTOK"] == "2.0"
    assert os.environ["OPENAI_PRICE_OUTPUT_PER_MTOK"] == "12"  # the environment wins


def test_missing_key_exits_2(
    tmp_path: Path,
    golden: Path,
    real_table: KpiTable,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert _main(tmp_path, golden, real_table) == 2
    assert "OPENAI_API_KEY is not set" in capsys.readouterr().err
    assert not (tmp_path / "r.md").exists()


def test_agent_errors_are_recorded(real_table: KpiTable) -> None:
    class Broken:
        def run(self, session_id: str, message: str) -> Iterator[Event]:
            yield Event("error", message="model unavailable")

    class Raising:
        def run(self, session_id: str, message: str) -> Iterator[Event]:
            raise RuntimeError("boom")

    case = load_cases()[0]
    broken: AgentLike = Broken()
    assert run_agent_case(broken, case).error == "model unavailable"
    raising: AgentLike = Raising()
    assert run_agent_case(raising, case).error == "RuntimeError: boom"


def test_follow_ups_share_a_session_and_tools_count_for_the_last_turn(
    real_table: KpiTable,
) -> None:
    case = next(c for c in load_cases() if c.id == "followup-threshold-2500")
    agent = StubAgent(real_table)
    record = run_agent_case(agent, case)
    assert len(set(agent.sessions)) == 1 and len(agent.sessions) == 2
    assert record.tool_calls == []  # the stub ignores the follow-up's new threshold
    assert record.tool_values  # values from the first turn still support numbers
    assert record.input_tokens == 200


class FakeResponses:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail = fail

    def create(self, **kwargs: Any) -> Any:
        if self.fail:
            raise TimeoutError("slow")
        self.calls.append(kwargs)
        usage = SimpleNamespace(input_tokens=30, output_tokens=10)
        return SimpleNamespace(output_text=f"answer {len(self.calls)}", usage=usage)


def test_openai_baseline_keeps_history_and_counts_tokens() -> None:
    responses = FakeResponses()
    baseline = OpenAIBaseline(
        SimpleNamespace(responses=responses), "m", Prices(input_per_mtok=1, output_per_mtok=2)
    )
    record = baseline.answer("c", ["first", "second"])
    assert record.answer == "answer 2"
    assert (record.input_tokens, record.output_tokens) == (60, 20)
    assert record.cost_usd == pytest.approx((60 + 40) / 1e6)
    second = responses.calls[1]
    assert second["model"] == "m" and "tools" not in second
    assert [m["role"] for m in second["input"]] == ["user", "assistant", "user"]


def test_openai_baseline_records_errors() -> None:
    baseline = OpenAIBaseline(SimpleNamespace(responses=FakeResponses(fail=True)), "m")
    record = baseline.answer("c", ["q"])
    assert record.error == "TimeoutError: slow"
    assert record.cost_usd is None


def test_research_baseline_sends_hosted_tools_and_counts_their_use() -> None:
    from airport_agent.evals.baseline import RESEARCH_TOOLS

    class Searching(FakeResponses):
        def create(self, **kwargs: Any) -> Any:
            response = super().create(**kwargs)
            kinds = ["web_search_call", "web_search_call", "code_interpreter_call", "message"]
            response.output = [SimpleNamespace(type=k) for k in kinds]
            return response

    responses = Searching()
    baseline = OpenAIBaseline(
        SimpleNamespace(responses=responses), "m", tools=RESEARCH_TOOLS, max_tool_calls=3
    )
    record = baseline.answer("c", ["first", "second"])
    assert (record.web_searches, record.code_sessions) == (4, 2)
    assert responses.calls[0]["tools"] == RESEARCH_TOOLS
    assert responses.calls[0]["max_tool_calls"] == 3


def test_numbers_inside_tool_text_are_recorded() -> None:
    class TextAgent:
        def run(self, session_id: str, message: str) -> Iterator[object]:
            yield SimpleNamespace(
                type="tool_result", result={"method": "airports with at least 100,000 passengers"}
            )
            trace = SimpleNamespace(input_tokens=1, output_tokens=1, cost_usd=0.0)
            yield SimpleNamespace(type="final", text="ok", trace=trace)

    case = Case(id="t", category="brief", turns=["q"])
    record = run_agent_case(TextAgent(), case)
    assert 100_000 in record.tool_values


def test_agent_only_report_names_its_own_suite(
    tmp_path: Path, golden: Path, real_table: KpiTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    assert _main(tmp_path, golden, real_table, "--no-baseline") == 0
    markdown = (tmp_path / "r.md").read_text(encoding="utf-8")
    assert "vs. the same model without tools" not in markdown
    assert "golden.yaml`" in markdown and "r.json`" in markdown
    assert "| Strict pass (targeted checks, no unsupported numbers) |" in markdown


def test_report_paths_outside_the_repo_keep_only_the_file_name(tmp_path: Path) -> None:
    from airport_agent.evals.run import repo_path

    assert repo_path(tmp_path / "private" / "v2.json") == "v2.json"
    assert repo_path(REPO_ROOT / "evals" / "results" / "latest.json") == "evals/results/latest.json"
