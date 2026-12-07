"""Tool-calling agent over the airport analytics: OpenAI Responses API, own orchestration."""

from __future__ import annotations

import os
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
    snapshot once (``default_registry``) unless a registry is given. Conversations are saved
    (SQLite, or DynamoDB with THREADS_TABLE), so they continue after a restart.
    """
    api_key, settings = settings_from_env(env)
    return Agent(
        OpenAIResponsesClient.from_api_key(api_key),
        registry or default_registry(),
        settings,
        sessions=_sessions(env),
    )


def _sessions(env: Mapping[str, str] | None) -> SessionStore | None:
    """Where conversations' model context is kept. THREADS_TABLE (DynamoDB) wins; otherwise the
    process environment uses the THREADS_DB file (see config), and an explicit `env`, as in
    tests, keeps sessions in memory unless it names a file or table."""
    table = (os.environ if env is None else env).get("THREADS_TABLE")
    if table:
        from airport_agent.dynamo import DynamoSessionBackend  # boto3 only when it is used

        return SessionStore(backend=DynamoSessionBackend(table))
    path = threads_db() if env is None else env.get("THREADS_DB")
    return SessionStore(backend=SqliteSessionBackend(path)) if path else None
