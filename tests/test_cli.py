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


def test_payback_json_output_is_machine_readable(capsys: pytest.CaptureFixture[str]) -> None:
    args = ["--json", "payback", "BOS", "--capex", "200e6", "--target-payback-years", "20"]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["airport"] == "BOS"


def test_unknown_airport_returns_exit_code_1(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["payback", "ZZZ", "--capex", "200e6", "--added", "100000"]) == 1
    assert "not found" in capsys.readouterr().err


def test_load_env_file_never_overrides_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from airport_agent.config import load_env_file

    env_file = tmp_path / "local.env"
    env_file.write_text("# comment\nEXAMPLE_A='quoted'\nexport EXAMPLE_B=2\nEXAMPLE_C=\n", "utf-8")
    monkeypatch.setenv("EXAMPLE_B", "from-environment")
    monkeypatch.delenv("EXAMPLE_A", raising=False)
    monkeypatch.delenv("EXAMPLE_C", raising=False)

    load_env_file(env_file)

    import os

    assert os.environ["EXAMPLE_A"] == "quoted"
    assert os.environ["EXAMPLE_B"] == "from-environment"
    assert "EXAMPLE_C" not in os.environ
    monkeypatch.delenv("EXAMPLE_A")
