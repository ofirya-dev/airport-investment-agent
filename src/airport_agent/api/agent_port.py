"""The slice of the agent that the API depends on, and a lazy loader for the real one.

The API codes against this Protocol rather than importing `airport_agent.agent` directly, so it
can be tested with a stub agent and started (health, snapshot, voice) without an LLM key.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Iterator
from typing import Protocol, cast

from pydantic import BaseModel


class ChatAgent(Protocol):
    """Runs one user turn and yields events; each event is a pydantic model with a `type` field
    (`tool_call`, `tool_result`, `text_delta`, `final` or `error`)."""

    def run(self, session_id: str, message: str) -> Iterator[BaseModel]: ...

    def reset(self, session_id: str) -> None: ...


AgentFactory = Callable[[], ChatAgent]


def default_agent_factory() -> ChatAgent:
    """Build the production agent (`airport_agent.agent.build_agent`), imported on first use."""
    module = importlib.import_module("airport_agent.agent")
    build = cast(AgentFactory, module.build_agent)
    return build()
