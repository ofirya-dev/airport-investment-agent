"""OpenAI adapter: request shape, stream translation and error mapping, with a fake SDK."""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import httpx2
import openai
import pytest
from openai import omit

from airport_agent.agent import ConfigError, build_agent
from airport_agent.agent.config import settings_from_env
from airport_agent.agent.llm import (
    LLMCompleted,
    LLMError,
    LLMReasoningDelta,
    LLMRequest,
    LLMTextDelta,
    OpenAIResponsesClient,
)


class _Item:
    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    def model_dump(self, **_kwargs: Any) -> dict[str, Any]:
        return dict(self.data)


def _completed(output: list[dict[str, Any]]) -> SimpleNamespace:
    usage = SimpleNamespace(
        input_tokens=1200,
        output_tokens=80,
        input_tokens_details=SimpleNamespace(cached_tokens=1024),
    )
    response = SimpleNamespace(output=[_Item(o) for o in output], usage=usage)
    return SimpleNamespace(type="response.completed", response=response)


class _FakeResponses:
    def __init__(self, events: list[Any] | Exception) -> None:
        self.events = events
        self.kwargs: dict[str, Any] = {}

    def create(self, **kwargs: Any) -> Iterator[Any]:
        self.kwargs = kwargs
        if isinstance(self.events, Exception):
            raise self.events
        return iter(self.events)


def _client(events: list[Any] | Exception) -> tuple[OpenAIResponsesClient, _FakeResponses]:
    responses = _FakeResponses(events)
    fake = SimpleNamespace(responses=responses)
    return OpenAIResponsesClient(fake), responses  # type: ignore[arg-type]


REQUEST = LLMRequest(model="gpt-test", input=[{"role": "user", "content": "hi"}], tools=[])


def test_stream_translates_deltas_and_completion() -> None:
    output: list[dict[str, Any]] = [
        {"type": "reasoning", "id": "rs_1", "encrypted_content": "xyz", "summary": []},
        {"type": "function_call", "id": "fc_1", "call_id": "c1", "name": "t", "arguments": "{}"},
        {"type": "message", "id": "msg_1", "role": "assistant", "content": []},
    ]
    client, responses = _client(
        [
            SimpleNamespace(type="response.created"),
            SimpleNamespace(type="response.reasoning_summary_text.delta", delta="Ranking"),
            SimpleNamespace(type="response.output_text.delta", delta="Hel"),
            SimpleNamespace(type="response.output_text.delta", delta="lo"),
            _completed(output),
        ]
    )
    events = list(client.stream(REQUEST))

    assert events[:3] == [LLMReasoningDelta("Ranking"), LLMTextDelta("Hel"), LLMTextDelta("lo")]
    done = events[3]
    assert isinstance(done, LLMCompleted)
    assert (done.input_tokens, done.output_tokens, done.cached_input_tokens) == (1200, 80, 1024)
    assert done.output[0]["id"] == "rs_1"  # reasoning keeps its id and encrypted content
    assert "id" not in done.output[1] and done.output[1]["call_id"] == "c1"
    assert "id" not in done.output[2]

    sent = responses.kwargs
    assert sent["stream"] is True and sent["store"] is False
    assert sent["include"] == ["reasoning.encrypted_content"]
    assert sent["parallel_tool_calls"] is True
    assert sent["temperature"] is omit and sent["reasoning"] is omit


def test_optional_settings_are_sent_only_when_set() -> None:
    client, responses = _client([_completed([])])
    request = LLMRequest(
        model="m",
        input=[],
        tools=[],
        tool_choice="none",
        temperature=0.0,
        reasoning_effort="low",
        max_output_tokens=500,
    )
    list(client.stream(request))
    sent = responses.kwargs
    assert sent["temperature"] == 0.0
    assert sent["reasoning"] == {"effort": "low", "summary": "auto"}
    assert sent["max_output_tokens"] == 500
    assert sent["tool_choice"] == "none"


@pytest.mark.parametrize(
    ("event", "kind"),
    [
        (
            SimpleNamespace(
                type="response.incomplete",
                response=SimpleNamespace(
                    incomplete_details=SimpleNamespace(reason="max_output_tokens")
                ),
            ),
            "incomplete",
        ),
        (SimpleNamespace(type="response.failed", response=None), "response_failed"),
        (SimpleNamespace(type="error", message="boom"), "response_failed"),
    ],
)
def test_failed_streams_raise_safe_errors(event: Any, kind: str) -> None:
    client, _ = _client([event])
    with pytest.raises(LLMError) as info:
        list(client.stream(REQUEST))
    assert info.value.kind == kind


def test_stream_without_completion_is_an_error() -> None:
    client, _ = _client([SimpleNamespace(type="response.output_text.delta", delta="x")])
    with pytest.raises(LLMError, match="ended unexpectedly"):
        list(client.stream(REQUEST))


def _status_error(cls: type[openai.APIStatusError], code: int) -> openai.APIStatusError:
    request = httpx2.Request("POST", "https://api.openai.com/v1/responses")
    response = httpx2.Response(code, request=request)
    return cls("raw provider message with details", response=response, body=None)


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (_status_error(openai.AuthenticationError, 401), "auth"),
        (_status_error(openai.RateLimitError, 429), "rate_limit"),
        (_status_error(openai.NotFoundError, 404), "model_not_found"),
        (_status_error(openai.BadRequestError, 400), "bad_request"),
        (_status_error(openai.InternalServerError, 500), "api_error"),
    ],
)
def test_api_errors_map_to_safe_messages(error: Exception, kind: str) -> None:
    client, _ = _client(error)
    with pytest.raises(LLMError) as info:
        list(client.stream(REQUEST))
    assert info.value.kind == kind
    assert "raw provider message" not in info.value.safe_message


def test_connection_errors_map_to_safe_messages() -> None:
    request = httpx2.Request("POST", "https://api.openai.com/v1/responses")
    for error, kind in [
        (openai.APITimeoutError(request=request), "timeout"),
        (openai.APIConnectionError(request=request), "connection"),
    ]:
        client, _ = _client(error)
        with pytest.raises(LLMError) as info:
            list(client.stream(REQUEST))
        assert info.value.kind == kind


def test_settings_require_key_and_model() -> None:
    with pytest.raises(ConfigError, match="OPENAI_API_KEY, OPENAI_MODEL"):
        settings_from_env({})
    with pytest.raises(ConfigError, match="OPENAI_MODEL"):
        build_agent({"OPENAI_API_KEY": "test-key"})


def test_settings_parse_optional_values() -> None:
    key, settings = settings_from_env(
        {
            "OPENAI_API_KEY": "test-key",
            "OPENAI_MODEL": "gpt-test",
            "OPENAI_TEMPERATURE": "0",
            "OPENAI_REASONING_EFFORT": "low",
            "OPENAI_MAX_OUTPUT_TOKENS": "3000",
        }
    )
    assert key == "test-key"
    assert settings.model == "gpt-test"
    assert settings.temperature == 0.0
    assert settings.reasoning_effort == "low"
    assert settings.max_output_tokens == 3000
    _, defaults = settings_from_env({"OPENAI_API_KEY": "k", "OPENAI_MODEL": "m"})
    assert defaults.temperature is None and defaults.reasoning_effort is None
    with pytest.raises(ConfigError, match="OPENAI_TEMPERATURE"):
        settings_from_env({"OPENAI_API_KEY": "k", "OPENAI_MODEL": "m", "OPENAI_TEMPERATURE": "x"})


def test_build_agent_wires_an_openai_client(table: Any) -> None:
    from airport_agent.agent.testing import offline_registry

    agent = build_agent(
        {"OPENAI_API_KEY": "test-key", "OPENAI_MODEL": "m"}, offline_registry(table)
    )
    assert isinstance(agent.llm, OpenAIResponsesClient)
    assert agent.settings.model == "m"


def test_build_agent_keeps_conversations_in_the_named_file(table: Any, tmp_path: Any) -> None:
    from airport_agent.agent.testing import offline_registry

    env = {"OPENAI_API_KEY": "k", "OPENAI_MODEL": "m", "THREADS_DB": str(tmp_path / "t.sqlite")}
    agent = build_agent(env, offline_registry(table))
    assert agent.sessions._backend is not None  # an empty store is falsy; it must still be used
