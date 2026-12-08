"""Events the agent streams to its caller (API, CLI, evals). Each serialises to one JSON object."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, TypeAdapter


class Grounding(BaseModel):
    """Result of checking the answer's numbers against the session's tool outputs."""

    ok: bool
    unsupported_numbers: list[str]
    checked_numbers: int
    # Numbers found only in the user's own messages: allowed, but not verified by any tool.
    user_supplied_numbers: list[str] = []


class Trace(BaseModel):
    turn_id: str
    model: str
    steps: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    latency_ms: int
    tool_calls: list[str]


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


class ReasoningEvent(BaseModel):
    """Part of the model's reasoning summary, shown as progress while the answer is worked out.
    Not part of the answer and not checked by grounding."""

    type: Literal["reasoning"] = "reasoning"
    text: str


class FinalEvent(BaseModel):
    type: Literal["final"] = "final"
    text: str
    grounding: Grounding
    trace: Trace


class ErrorEvent(BaseModel):
    type: Literal["error"] = "error"
    message: str


AgentEvent = Annotated[
    ToolCallEvent | ToolResultEvent | TextDeltaEvent | ReasoningEvent | FinalEvent | ErrorEvent,
    Field(discriminator="type"),
]

# Parses a serialised event back into its class, e.g. in API tests.
AGENT_EVENT: TypeAdapter[AgentEvent] = TypeAdapter(AgentEvent)
