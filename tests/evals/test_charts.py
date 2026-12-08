"""The README charts are drawn from the stub reports the other eval tests produce."""

from __future__ import annotations

import re
import shutil
from html import unescape
from pathlib import Path

import pytest

from airport_agent.analytics.kpis import KpiTable
from airport_agent.evals import charts
from airport_agent.evals.run import main as run_main
from tests.evals.test_run import GOLDEN, StubAgent, StubBaseline


def _texts(path: Path) -> list[str]:
    svg = path.read_text(encoding="utf-8")
    return [unescape(t) for t in re.findall(r"<text[^>]*>([^<]*)</text>", svg)]


def test_charts_are_drawn_from_the_committed_report_shapes(
    tmp_path: Path, real_table: KpiTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    golden, results = tmp_path / "g.yaml", tmp_path / "results"
    golden.write_text(GOLDEN, encoding="utf-8")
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
    # The version comparison reads two saved reports of the same shape.
    (results / "versions").mkdir()
    for name in ("v1", "v2"):
        shutil.copy(results / "latest.json", results / "versions" / f"{name}.json")

    assert charts.main(["--results", str(results), "--out", str(tmp_path / "img")]) == 0

    categories = _texts(tmp_path / "img" / "eval-categories.svg")
    assert "Agent with tools (test-model)" in categories
    assert "2/2" not in categories  # one case per category in the stub set
    assert categories.count("1/1") + categories.count("0/1") == 4  # 2 categories x 2 systems
    versions = _texts(tmp_path / "img" / "eval-versions.svg")
    assert {"Agent v1 (as submitted)", "Agent v2"} <= set(versions)
    assert any(t.startswith("All 2 cases: no tools 0, v1 2, v2 2.") for t in versions)
