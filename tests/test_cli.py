import json
from pathlib import Path

import pytest

from airport_agent.cli import main


@pytest.fixture(autouse=True)
def fixture_snapshot(snapshot_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIRPORT_AGENT_DATA_DIR", str(snapshot_dir.parent))


def test_brief_answers_all_four_questions(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["brief"]) == 0
    out = capsys.readouterr().out
    assert out.count("=== ") == 4
    assert "Expansion-opportunity ranking" in out
    assert "Long-haul departures from ANC" in out


def test_json_output_is_machine_readable(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--json", "long-haul", "ANC", "--threshold", "3000"]) == 0
    assert json.loads(capsys.readouterr().out)["threshold_mi"] == 3000


def test_rank_by_region_with_custom_weights(capsys: pytest.CaptureFixture[str]) -> None:
    weights = "growth=1,utilisation=0,scale=0,pricing=0,airfield=0"
    assert main(["--json", "rank", "--region", "new-england", "--weights", weights]) == 0
    assert json.loads(capsys.readouterr().out)["scores"][0]["airport"] == "PWM"


def test_errors_return_non_zero_codes(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["unmet-demand", "ZZZ"]) == 1
    assert main(["rank"]) == 2
    assert "Give airport codes" in capsys.readouterr().err
