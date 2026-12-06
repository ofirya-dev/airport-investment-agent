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
    TextDeltaEvent,
    ToolCallEvent,
    ToolResultEvent,
    Trace,
)
from airport_agent.agent.llm import LLMClient, LLMError, OpenAIResponsesClient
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
    snapshot once (``default_registry``) unless a registry is given.
    """
    api_key, settings = settings_from_env(env)
    return Agent(
        OpenAIResponsesClient.from_api_key(api_key),
        registry or default_registry(),
        settings,
    )
