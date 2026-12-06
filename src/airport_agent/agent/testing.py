"""Offline test doubles: a scripted LLM and an agent built on it. No key, no network.

    from airport_agent.agent.testing import fake_agent, tool_call

    agent = fake_agent([
        [tool_call("unmet_demand", airport="SFO")],   # step 1: the model calls a tool
        "SFO is short of about 396 departures.",      # step 2: the model answers
    ])
    events = list(agent.run("session-1", "Unmet demand at SFO?"))

Each script entry is one model response: a string (final text), a list of tool calls (run in
parallel), a ``FakeResponse`` (text and/or tool calls, token counts), or an exception to raise.
"""

from __future__ import annotations

import functools
import json
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

from airport_agent.agent.config import AgentSettings
from airport_agent.agent.core import Agent
from airport_agent.agent.llm import (
    LLMCompleted,
    LLMError,
    LLMEvent,
    LLMReasoningDelta,
    LLMRequest,
    LLMTextDelta,
)
from airport_agent.agent.session import SessionStore
from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.store import Store
from airport_agent.data.faa_status import StatusReport
from airport_agent.tools import ToolContext, ToolRegistry, default_registry

__all__ = ["FakeLLM", "FakeResponse", "FakeToolCall", "fake_agent", "tool_call"]


@dataclass(frozen=True)
class FakeToolCall:
    name: str
    arguments: dict[str, Any]
    call_id: str | None = None


def tool_call(name: str, call_id: str | None = None, **arguments: Any) -> FakeToolCall:
    return FakeToolCall(name=name, arguments=arguments, call_id=call_id)


@dataclass(frozen=True)
class FakeResponse:
    text: str = ""
    reasoning: str = ""  # streamed as a reasoning summary before the text
    tool_calls: list[FakeToolCall] = field(default_factory=list)
    input_tokens: int = 100
    output_tokens: int = 20
    cached_input_tokens: int = 0


FakeStep = str | list[FakeToolCall] | FakeResponse | BaseException


class FakeLLM:
    """Plays back a script, one entry per model call, and records every request it gets."""

    def __init__(self, script: Sequence[FakeStep]) -> None:
        self.script = list(script)
        self.requests: list[LLMRequest] = []
        self._calls = 0

    def stream(self, request: LLMRequest) -> Iterator[LLMEvent]:
        self.requests.append(request)
        if not self.script:
            raise LLMError("fake script exhausted", kind="fake_exhausted")
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        response = self._as_response(step)
        output: list[dict[str, Any]] = []
        if response.reasoning:
            yield LLMReasoningDelta(response.reasoning)
        if response.text:
            # stream word by word, like the real API's text deltas
            yield from (LLMTextDelta(chunk) for chunk in re.findall(r"\S+\s*|\s+", response.text))
            output.append(
                {
                    "type": "message",
                    "role": "assistant",
                    "status": "completed",
                    "content": [{"type": "output_text", "text": response.text, "annotations": []}],
                }
            )
        for call in response.tool_calls:
            self._calls += 1
            output.append(
                {
                    "type": "function_call",
                    "call_id": call.call_id or f"call_{self._calls}",
                    "name": call.name,
                    "arguments": json.dumps(call.arguments),
                    "status": "completed",
                }
            )
        yield LLMCompleted(
            output=output,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            cached_input_tokens=response.cached_input_tokens,
        )

    @staticmethod
    def _as_response(step: str | list[FakeToolCall] | FakeResponse) -> FakeResponse:
        if isinstance(step, str):
            return FakeResponse(text=step)
        if isinstance(step, list):
            return FakeResponse(tool_calls=step)
        return step


def _offline_status() -> StatusReport:
    raise ConnectionError("live status is disabled in tests")


@functools.cache
def _snapshot_table() -> KpiTable:
    return KpiTable(Store())


def offline_registry(table: KpiTable | None = None) -> ToolRegistry:
    """All tools over ``table`` (default: the committed snapshot), with the live feed off."""
    return default_registry(
        ToolContext(table=table or _snapshot_table(), fetch_status=_offline_status)
    )


def fake_agent(
    script: Sequence[FakeStep],
    *,
    registry: ToolRegistry | None = None,
    settings: AgentSettings | None = None,
    sessions: SessionStore | None = None,
) -> Agent:
    """An ``Agent`` driven by ``FakeLLM(script)``; ``agent.llm.requests`` shows what was sent."""
    return Agent(
        FakeLLM(script),
        registry or offline_registry(),
        settings or AgentSettings(model="fake-model"),
        sessions=sessions,
    )
