"""The per-turn trace line must reach the process output under uvicorn."""

from __future__ import annotations

import logging

import pytest

from airport_agent.api.app import configure_logging


def test_app_loggers_emit_info_once(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()
    configure_logging()  # idempotent
    logging.getLogger("airport_agent.trace").info('{"event":"agent_turn"}')
    err = capsys.readouterr().err
    assert err.count('{"event":"agent_turn"}') == 1
