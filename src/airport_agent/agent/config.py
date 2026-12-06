"""Agent settings from environment variables. Keys are read here and never logged."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

from airport_agent.agent.trace import Pricing, PricingError, pricing_from_env

MAX_STEPS = 8
MAX_MESSAGE_CHARS = 4_000  # a question, not a document; bounds history and cost


class ConfigError(RuntimeError):
    """A required setting is missing or invalid."""


@dataclass(frozen=True)
class AgentSettings:
    model: str
    max_steps: int = MAX_STEPS
    max_message_chars: int = MAX_MESSAGE_CHARS
    temperature: float | None = None  # sent only when set; current reasoning models reject it
    reasoning_effort: str | None = None
    max_output_tokens: int | None = 8_000  # per model step; reasoning tokens count towards it
    pricing: Pricing | None = None  # None: cost is not estimated


def _optional_float(env: Mapping[str, str], name: str) -> float | None:
    raw = env.get(name, "").strip()
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a number") from None


def settings_from_env(env: Mapping[str, str] | None = None) -> tuple[str, AgentSettings]:
    """Return ``(api_key, settings)``; raise ``ConfigError`` naming what is missing."""
    env = os.environ if env is None else env
    api_key = env.get("OPENAI_API_KEY", "").strip()
    model = env.get("OPENAI_MODEL", "").strip()
    missing = [
        name for name, value in (("OPENAI_API_KEY", api_key), ("OPENAI_MODEL", model)) if not value
    ]
    if missing:
        raise ConfigError(f"missing environment variable(s): {', '.join(missing)}")
    max_tokens = _optional_float(env, "OPENAI_MAX_OUTPUT_TOKENS")
    try:
        pricing = pricing_from_env(env)
    except PricingError as exc:
        raise ConfigError(str(exc)) from None
    settings = AgentSettings(
        model=model,
        temperature=_optional_float(env, "OPENAI_TEMPERATURE"),
        reasoning_effort=env.get("OPENAI_REASONING_EFFORT", "").strip() or None,
        max_output_tokens=int(max_tokens) if max_tokens else AgentSettings.max_output_tokens,
        pricing=pricing,
    )
    return api_key, settings
