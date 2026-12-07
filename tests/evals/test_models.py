"""The model comparison end to end with a stub agent: no network, no API key."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from airport_agent.analytics.kpis import KpiTable
from airport_agent.evals.models import MODELS_PATH, load_candidates, main
from tests.evals.test_run import GOLDEN, StubAgent

MODELS = """
benchlm_as_of: "2026-12-06"
benchlm_source: https://benchlm.example/agentic
models:
  - {model: strong, name: Strong, agentic_score: 90, agentic_rank: 1, price_input: 2,
     price_output: 10, url: https://benchlm.example/strong}
  - {model: weak, name: Weak, agentic_score: 60, agentic_rank: 50, price_input: 0.1,
     price_output: 0.5, url: https://benchlm.example/weak}
"""


class ForgetfulAgent(StubAgent):
    """Declines everything, so the Anchorage case fails."""

    def run(self, session_id: str, message: str):  # type: ignore[no-untyped-def]
        return super().run(session_id, "unrelated")


@pytest.fixture
def files(tmp_path: Path) -> tuple[Path, Path]:
    golden, models = tmp_path / "golden.yaml", tmp_path / "models.yaml"
    golden.write_text(GOLDEN, encoding="utf-8")
    models.write_text(MODELS, encoding="utf-8")
    return golden, models


def test_each_model_is_scored_and_priced(
    tmp_path: Path,
    files: tuple[Path, Path],
    real_table: KpiTable,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    golden, models = files
    agents = {"strong": StubAgent, "weak": ForgetfulAgent}

    code = main(
        [
            *("--golden", str(golden), "--models-file", str(models)),
            *("--out-md", str(tmp_path / "m.md"), "--out-json", str(tmp_path / "m.json")),
        ],
        agent_factory=lambda model: agents[model](real_table),
        table=real_table,
    )

    assert code == 0
    report = json.loads((tmp_path / "m.json").read_text(encoding="utf-8"))
    passed = {r["candidate"]["model"]: r["summary"]["passed"] for r in report["results"]}
    assert passed == {"strong": 2, "weak": 1}
    markdown = (tmp_path / "m.md").read_text(encoding="utf-8")
    assert "| 90 (1) | 2 / 10 | 2/2 |" in markdown
    assert "- `weak`: anc" in markdown
    # Two cases x (100 in, 50 out) tokens at 2 / 10 USD per million.
    assert "$0.00 |" in markdown


def test_a_model_not_in_the_file_is_refused(
    tmp_path: Path, files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    _, models = files

    assert main(["--models-file", str(models), "--model", "nope"]) == 2


def test_the_committed_candidate_list_is_valid() -> None:
    names = [c.model for c in load_candidates(MODELS_PATH).models]
    assert names == ["gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"]
