"""The README charts are drawn from the stub reports the other eval tests produce."""

from __future__ import annotations

import re
from html import unescape
from pathlib import Path

import pytest

from airport_agent.analytics.kpis import KpiTable
from airport_agent.evals import charts
from airport_agent.evals.models import main as models_main
from airport_agent.evals.run import main as run_main
from tests.evals.test_models import MODELS
from tests.evals.test_run import GOLDEN, StubAgent, StubBaseline


def _texts(path: Path) -> list[str]:
    svg = path.read_text(encoding="utf-8")
    return [unescape(t) for t in re.findall(r"<text[^>]*>([^<]*)</text>", svg)]


def test_charts_are_drawn_from_the_committed_report_shapes(
    tmp_path: Path, real_table: KpiTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    golden, models, results = tmp_path / "g.yaml", tmp_path / "m.yaml", tmp_path / "results"
    golden.write_text(GOLDEN, encoding="utf-8")
    models.write_text(MODELS, encoding="utf-8")
    out = ("--out-md", str(tmp_path / "x.md"))
    assert (
        run_main(
            [
                "--golden",
                str(golden),
                "--model",
                "test-model",
                *out,
                "--out-json",
                str(results / "latest.json"),
            ],
            agent_factory=lambda: StubAgent(real_table),
            baseline_factory=lambda model, prices: StubBaseline(),
            table=real_table,
        )
        == 0
    )
    assert (
        models_main(
            [
                "--golden",
                str(golden),
                "--models-file",
                str(models),
                *out,
                "--out-json",
                str(results / "models.json"),
            ],
            agent_factory=lambda model, effort: StubAgent(real_table),
            generic_factory=lambda candidate, system: StubBaseline(),
            table=real_table,
        )
        == 0
    )

    assert charts.main(["--results", str(results), "--out", str(tmp_path / "img")]) == 0

    categories = _texts(tmp_path / "img" / "eval-categories.svg")
    assert "Agent with tools (test-model)" in categories
    assert "2/2" not in categories  # one case per category in the stub set
    assert categories.count("1/1") + categories.count("0/1") == 4  # 2 categories x 2 systems
    models_svg = _texts(tmp_path / "img" / "eval-models.svg")
    assert {"Ours", "Strong", "80", "95"} <= set(models_svg)
    assert any(t.startswith("Not run yet: Later") for t in models_svg)
    assert {"OpenAI", "AWS Bedrock"} <= set(models_svg)  # where each row ran
    unsupported = _texts(tmp_path / "img" / "eval-unsupported.svg")
    assert {"Ours", "Strong", "AWS Bedrock"} <= set(unsupported)
    assert "Later" not in unsupported  # skipped rows have no numbers to draw
