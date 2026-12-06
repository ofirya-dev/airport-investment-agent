"""The one seam between the agent loop and a model provider.

``LLMClient`` streams one model response: text deltas, then a single ``LLMCompleted`` with the
response's output items (messages, reasoning, function calls) as plain dicts, ready to be sent
back as input on the next step. ``OpenAIResponsesClient`` implements it with the OpenAI
Responses API; ``airport_agent.agent.testing.FakeLLM`` implements it from a script.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Literal, Protocol, cast

import openai
from openai import OpenAI, omit

log = logging.getLogger(__name__)

ToolChoice = Literal["auto", "none"]


@dataclass(frozen=True)
class LLMRequest:
    model: str
    input: list[dict[str, Any]]
    tools: list[dict[str, Any]]
    tool_choice: ToolChoice = "auto"
    temperature: float | None = None
    reasoning_effort: str | None = None
    max_output_tokens: int | None = None


@dataclass(frozen=True)
class LLMTextDelta:
    text: str


@dataclass(frozen=True)
class LLMReasoningDelta:
    """Part of the model's reasoning summary: a short, readable account of what it is doing."""

    text: str


@dataclass(frozen=True)
class LLMCompleted:
    output: list[dict[str, Any]]
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0


LLMEvent = LLMTextDelta | LLMReasoningDelta | LLMCompleted


class LLMError(Exception):
    """A model/API failure. ``safe_message`` can be shown to the user; ``kind`` goes to logs."""

    def __init__(self, safe_message: str, *, kind: str = "api_error") -> None:
        super().__init__(safe_message)
        self.safe_message = safe_message
        self.kind = kind


class LLMClient(Protocol):
    def stream(self, request: LLMRequest) -> Iterator[LLMEvent]: ...


# --- OpenAI Responses API ---------------------------------------------------------------------

PROMPT_CACHE_KEY = "airport-agent-v1"  # same prefix for every session, so they share the cache


def _input_item(item: dict[str, Any]) -> dict[str, Any]:
    """An output item as it should be sent back as input.

    Messages and function calls are re-sent without their server ids: with ``store=False`` the
    server keeps nothing to look ids up in. Reasoning items keep theirs and carry their
    encrypted content, which is how reasoning survives across stateless requests.
    """
    if item.get("type") in {"message", "function_call"}:
        return {k: v for k, v in item.items() if k != "id"}
    return item


def _safe_error(exc: Exception) -> LLMError:
    if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError):
        return LLMError(
            "The language model service rejected the API key. Check OPENAI_API_KEY.",
            kind="auth",
        )
    if isinstance(exc, openai.RateLimitError):
        return LLMError(
            "The language model service is rate-limiting requests. Try again in a minute.",
            kind="rate_limit",
        )
    if isinstance(exc, openai.NotFoundError):
        return LLMError(
            "The configured model was not found. Check OPENAI_MODEL.", kind="model_not_found"
        )
    if isinstance(exc, openai.BadRequestError):
        return LLMError(
            "The language model service rejected the request. Check OPENAI_MODEL and the "
            "model settings.",
            kind="bad_request",
        )
    if isinstance(exc, openai.APITimeoutError):
        return LLMError("The language model service timed out. Try again.", kind="timeout")
    if isinstance(exc, openai.APIConnectionError):
        return LLMError("Could not reach the language model service. Try again.", kind="connection")
    return LLMError("The language model service returned an error. Try again.", kind="api_error")


class OpenAIResponsesClient:
    """Streams one response from the Responses API with function calling.

    Requests are stateless (``store=False``): the agent keeps the history and sends it each step,
    including encrypted reasoning items, so nothing about the conversation is stored server-side
    beyond OpenAI's standard abuse-monitoring retention.
    """

    def __init__(self, client: OpenAI) -> None:
        self._client = client

    @classmethod
    def from_api_key(cls, api_key: str, *, timeout: float = 60.0) -> OpenAIResponsesClient:
        return cls(OpenAI(api_key=api_key, timeout=timeout, max_retries=2))

    def stream(self, request: LLMRequest) -> Iterator[LLMEvent]:
        try:
            events = self._client.responses.create(
                model=request.model,
                input=cast(Any, request.input),
                tools=cast(Any, request.tools),
                tool_choice=request.tool_choice,
                parallel_tool_calls=True,
                store=False,
                include=["reasoning.encrypted_content"],
                prompt_cache_key=PROMPT_CACHE_KEY,
                temperature=omit if request.temperature is None else request.temperature,
                reasoning=(
                    omit
                    if request.reasoning_effort is None
                    # "auto" asks for a reasoning summary, streamed so the UI can show progress.
                    else cast(Any, {"effort": request.reasoning_effort, "summary": "auto"})
                ),
                max_output_tokens=(
                    omit if request.max_output_tokens is None else request.max_output_tokens
                ),
                stream=True,
            )
            yield from self._translate(events)
        except openai.APIError as exc:
            status = getattr(exc, "status_code", None)
            log.warning("openai request failed: %s status=%s", type(exc).__name__, status)
            raise _safe_error(exc) from exc

    @staticmethod
    def _translate(events: Any) -> Iterator[LLMEvent]:
        for event in events:
            kind = getattr(event, "type", "")
            if kind == "response.output_text.delta":
                yield LLMTextDelta(event.delta)
            elif kind == "response.reasoning_summary_text.delta":
                yield LLMReasoningDelta(event.delta)
            elif kind == "response.completed":
                response = event.response
                usage = response.usage
                details = getattr(usage, "input_tokens_details", None) if usage else None
                yield LLMCompleted(
                    output=[
                        _input_item(item.model_dump(mode="json", exclude_none=True))
                        for item in response.output
                    ],
                    input_tokens=usage.input_tokens if usage else 0,
                    output_tokens=usage.output_tokens if usage else 0,
                    cached_input_tokens=getattr(details, "cached_tokens", 0) or 0,
                )
                return
            elif kind == "response.incomplete":
                details = getattr(event.response, "incomplete_details", None)
                reason = getattr(details, "reason", None) or "unknown reason"
                raise LLMError(
                    f"The model stopped before finishing its answer ({reason}).",
                    kind="incomplete",
                )
            elif kind in {"response.failed", "error"}:
                raise LLMError(
                    "The language model service failed to produce a response. Try again.",
                    kind="response_failed",
                )
        raise LLMError("The model response ended unexpectedly. Try again.", kind="stream_ended")
