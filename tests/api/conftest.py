"""A stub agent that yields events shaped exactly like the agent's AgentEvent contract."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Literal

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from airport_agent.api.agent_port import ChatAgent
from airport_agent.api.app import create_app
from airport_agent.api.settings import Settings


class ToolCallEvent(BaseModel):
    type: Literal["tool_call"] = "tool_call"
    id: str
    name: str
    arguments: dict[str, Any]


class ToolResultEvent(BaseModel):
    type: Literal["tool_result"] = "tool_result"
    id: str
    name: str
    ok: bool
    result: dict[str, Any] | None
    error: str | None


class TextDeltaEvent(BaseModel):
    type: Literal["text_delta"] = "text_delta"
    text: str


class Grounding(BaseModel):
    ok: bool
    unsupported_numbers: list[str]
    checked_numbers: int


class Trace(BaseModel):
    turn_id: str
    model: str
    steps: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    latency_ms: int
    tool_calls: list[str]


class FinalEvent(BaseModel):
    type: Literal["final"] = "final"
    text: str
    grounding: Grounding
    trace: Trace


class ErrorEvent(BaseModel):
    type: Literal["error"] = "error"
    message: str


Event = ToolCallEvent | ToolResultEvent | TextDeltaEvent | FinalEvent | ErrorEvent


def scripted_turn(answer: str = "SFO runs at 81.7% load factor.") -> list[BaseModel]:
    return [
        ToolCallEvent(id="c1", name="unmet_demand", arguments={"airport": "SFO"}),
        ToolResultEvent(
            id="c1",
            name="unmet_demand",
            ok=True,
            result={"airport": "SFO", "load_factor_t12m": 0.817},
            error=None,
        ),
        TextDeltaEvent(text=answer[:10]),
        TextDeltaEvent(text=answer[10:]),
        FinalEvent(
            text=answer,
            grounding=Grounding(ok=True, unsupported_numbers=[], checked_numbers=1),
            trace=Trace(
                turn_id="t1",
                model="stub",
                steps=2,
                input_tokens=100,
                output_tokens=20,
                cost_usd=0.0001,
                latency_ms=5,
                tool_calls=["unmet_demand"],
            ),
        ),
    ]


class StubAgent:
    """Replays a fixed list of events per turn and records what it was asked."""

    def __init__(self, events: list[BaseModel] | None = None) -> None:
        self.events = events if events is not None else scripted_turn()
        self.calls: list[tuple[str, str]] = []
        self.resets: list[str] = []

    def run(self, session_id: str, message: str) -> Iterator[BaseModel]:
        self.calls.append((session_id, message))
        yield from self.events

    def reset(self, session_id: str) -> None:
        self.resets.append(session_id)


def parse_sse(body: str) -> list[dict[str, Any]]:
    return [
        json.loads(line.removeprefix("data: "))
        for line in body.splitlines()
        if line.startswith("data: ")
    ]


MakeClient = Callable[..., TestClient]


@pytest.fixture
def stub_agent() -> StubAgent:
    return StubAgent()


@pytest.fixture
def make_client(stub_agent: StubAgent, tmp_path: Path) -> MakeClient:
    def make(agent: ChatAgent | None = None, **settings: Any) -> TestClient:
        chosen: ChatAgent = agent if agent is not None else stub_agent
        app = create_app(lambda: chosen, Settings(**settings), web_dist=tmp_path / "no-dist")
        return TestClient(app)

    return make


@pytest.fixture
def client(make_client: MakeClient) -> TestClient:
    return make_client()
