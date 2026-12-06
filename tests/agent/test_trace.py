"""Trace: cost from env prices, latency, and one privacy-safe JSON log line per turn."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from typing import Any

import pytest

from airport_agent.agent import AgentSettings, ConfigError, FinalEvent, LLMError
from airport_agent.agent.config import settings_from_env
from airport_agent.agent.core import Agent
from airport_agent.agent.testing import FakeLLM, FakeResponse, FakeStep, offline_registry, tool_call
from airport_agent.agent.trace import Pricing, pricing_from_env
from airport_agent.analytics.kpis import KpiTable

PRIVATE_QUESTION = "What about my client's secret deal at SFO worth 123456?"


def test_cost_uses_input_cached_and_output_prices() -> None:
    pricing = Pricing(input_per_mtok=2.0, output_per_mtok=10.0, cached_input_per_mtok=0.1)
    # 1,000 uncached input + 1,000 cached input + 500 output tokens
    assert pricing.cost(2_000, 1_000, 500) == pytest.approx(0.002 + 0.0001 + 0.005)
    no_cache_price = Pricing(input_per_mtok=2.0, output_per_mtok=10.0)
    assert no_cache_price.cost(2_000, 1_000, 0) == pytest.approx(0.004)


def test_pricing_needs_both_input_and_output_prices() -> None:
    assert pricing_from_env({}) is None
    assert pricing_from_env({"OPENAI_PRICE_INPUT_PER_MTOK": "2"}) is None
    pricing = pricing_from_env(
        {
            "OPENAI_PRICE_INPUT_PER_MTOK": "2",
            "OPENAI_PRICE_OUTPUT_PER_MTOK": "10",
            "OPENAI_PRICE_CACHED_INPUT_PER_MTOK": "0.1",
        }
    )
    assert pricing == Pricing(2.0, 10.0, 0.1)


def test_bad_prices_are_config_errors() -> None:
    env = {
        "OPENAI_API_KEY": "k",
        "OPENAI_MODEL": "m",
        "OPENAI_PRICE_INPUT_PER_MTOK": "cheap",
        "OPENAI_PRICE_OUTPUT_PER_MTOK": "10",
    }
    with pytest.raises(ConfigError, match="OPENAI_PRICE_INPUT_PER_MTOK"):
        settings_from_env(env)
    with pytest.raises(ConfigError, match="negative"):
        settings_from_env({**env, "OPENAI_PRICE_INPUT_PER_MTOK": "-1"})


def _ticking_clock() -> Iterator[float]:
    t = 0.0
    while True:
        yield t
        t += 0.25


def _agent(script: list[FakeStep], table: KpiTable, pricing: Pricing | None) -> Agent:
    clock = _ticking_clock()
    return Agent(
        FakeLLM(script),
        offline_registry(table),
        AgentSettings(model="gpt-test", pricing=pricing),
        clock=lambda: next(clock),
    )


def _trace_lines(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    return [json.loads(r.getMessage()) for r in caplog.records if r.name == "airport_agent.trace"]


def test_trace_sums_steps_and_logs_counts_only(
    table: KpiTable, caplog: pytest.LogCaptureFixture
) -> None:
    script: list[FakeStep] = [
        FakeResponse(
            tool_calls=[tool_call("airport_profile", airport="SFO"), tool_call("airport_profile")],
            input_tokens=1_000,
            output_tokens=50,
            cached_input_tokens=800,
        ),
        FakeResponse(text="SFO answer.", input_tokens=2_000, output_tokens=100),
    ]
    agent = _agent(script, table, Pricing(2.0, 10.0, 0.1))
    with caplog.at_level(logging.INFO, logger="airport_agent.trace"):
        final = list(agent.run("session-x", PRIVATE_QUESTION))[-1]

    assert isinstance(final, FinalEvent)
    trace = final.trace
    assert (trace.steps, trace.input_tokens, trace.output_tokens) == (2, 3_000, 150)
    assert trace.tool_calls == ["airport_profile", "airport_profile"]
    assert trace.latency_ms == 250  # one clock tick between start and end
    expected_cost = (2_200 * 2.0 + 800 * 0.1 + 150 * 10.0) / 1_000_000
    assert trace.cost_usd == pytest.approx(expected_cost)

    (line,) = _trace_lines(caplog)
    assert line["event"] == "agent_turn" and line["outcome"] == "final"
    assert line["turn_id"] == trace.turn_id
    assert line["cached_input_tokens"] == 800
    assert line["tool_errors"] == 1
    assert line["grounding_ok"] is True
    raw = caplog.text
    assert "secret" not in raw and "123456" not in raw and "session-x" not in raw
    assert "SFO answer" not in raw


def test_cost_is_none_without_prices(table: KpiTable) -> None:
    final = list(_agent(["hi"], table, None).run("s", "hi"))[-1]
    assert isinstance(final, FinalEvent)
    assert final.trace.cost_usd is None


def test_failed_turns_are_logged_too(table: KpiTable, caplog: pytest.LogCaptureFixture) -> None:
    agent = _agent([LLMError("busy", kind="rate_limit")], table, None)
    with caplog.at_level(logging.INFO, logger="airport_agent.trace"):
        list(agent.run("s", PRIVATE_QUESTION))
    (line,) = _trace_lines(caplog)
    assert line["outcome"] == "error" and line["error_kind"] == "rate_limit"
    assert line["grounding_ok"] is None
