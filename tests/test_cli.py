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


def test_chat_turn_streams_tools_text_and_trace(capsys: pytest.CaptureFixture[str]) -> None:
    from airport_agent.agent.testing import fake_agent, tool_call
    from airport_agent.cli import chat_turn

    agent = fake_agent([[tool_call("long_haul_share", airport="ANC")], "About 4.9% domestic."])

    assert chat_turn(agent, "session-0123456789abcdef0123", "Long-haul share at Anchorage?")
    out = capsys.readouterr().out
    assert "[tool] long_haul_share" in out
    assert "About 4.9% domestic." in out
    assert "steps" in out


def test_chat_turn_reports_errors(capsys: pytest.CaptureFixture[str]) -> None:
    from airport_agent.agent.testing import fake_agent
    from airport_agent.cli import chat_turn

    agent = fake_agent([RuntimeError("provider down")])

    assert not chat_turn(agent, "session-0123456789abcdef0123", "hello")
    assert "[error]" in capsys.readouterr().err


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
