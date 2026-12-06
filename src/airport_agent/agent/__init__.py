"""Tool-calling agent over the airport analytics: OpenAI Responses API, own orchestration."""

from __future__ import annotations

from collections.abc import Mapping

from airport_agent.agent.config import AgentSettings, ConfigError, settings_from_env
from airport_agent.agent.core import Agent
from airport_agent.agent.events import (
    AGENT_EVENT,
    AgentEvent,
    ErrorEvent,
    FinalEvent,
    Grounding,
    ReasoningEvent,
    TextDeltaEvent,
    ToolCallEvent,
    ToolResultEvent,
    Trace,
)
from airport_agent.agent.llm import LLMClient, LLMError, OpenAIResponsesClient
from airport_agent.agent.session import SessionStore, SqliteSessionBackend
from airport_agent.config import threads_db
from airport_agent.tools import ToolRegistry, default_registry

__all__ = [
    "AGENT_EVENT",
    "Agent",
    "AgentEvent",
    "AgentSettings",
    "ConfigError",
    "ErrorEvent",
    "FinalEvent",
    "Grounding",
    "LLMClient",
    "LLMError",
    "ReasoningEvent",
    "TextDeltaEvent",
    "ToolCallEvent",
    "ToolResultEvent",
    "Trace",
    "build_agent",
]


def build_agent(
    env: Mapping[str, str] | None = None, registry: ToolRegistry | None = None
) -> Agent:
    """Agent backed by OpenAI, configured from the environment.

    Raises ``ConfigError`` when OPENAI_API_KEY or OPENAI_MODEL is missing. Loads the data
    snapshot once (``default_registry``) unless a registry is given. Conversations are saved to
    SQLite, so they continue after a restart.
    """
    api_key, settings = settings_from_env(env)
    # The process environment keeps conversations in the THREADS_DB file (see config); an explicit
    # `env`, as in tests, keeps them in memory unless it names a file.
    path = threads_db() if env is None else env.get("THREADS_DB")
    return Agent(
        OpenAIResponsesClient.from_api_key(api_key),
        registry or default_registry(),
        settings,
        sessions=SessionStore(backend=SqliteSessionBackend(path)) if path else None,
    )
