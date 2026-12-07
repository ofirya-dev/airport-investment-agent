"""The generic-LLM baseline: a model with a neutral analyst prompt and no tools.

It answers from what the model memorised, which is exactly what the agent's architecture is
meant to beat: the comparison shows how many numbers each approach gets right or invents. The
model can be the agent's own (OpenAI) or a stronger one from another lab (Claude on AWS Bedrock),
to test whether a better generic model closes the gap.
"""

from __future__ import annotations

import time
from typing import Any, Protocol

from pydantic import BaseModel

from airport_agent.evals.scorer import RunRecord

SYSTEM_PROMPT = (
    "You are an aviation investment analyst. Answer questions about US airports clearly and "
    "concisely, with figures where you can. If you do not know something or it is outside "
    "your scope, say so."
)


class Prices(BaseModel):
    """USD per million tokens, used to report cost; unknown prices leave cost empty."""

    input_per_mtok: float
    output_per_mtok: float

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.input_per_mtok + output_tokens * self.output_per_mtok) / 1e6


class ResponsesClient(Protocol):
    """The slice of `openai.OpenAI` the baseline uses, so tests can pass a fake."""

    @property
    def responses(self) -> Any: ...


class Baseline(Protocol):
    def answer(self, case_id: str, turns: list[str]) -> RunRecord: ...


class OpenAIBaseline:
    def __init__(
        self,
        client: ResponsesClient,
        model: str,
        prices: Prices | None = None,
        max_output_tokens: int = 1200,
        effort: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        max_tool_calls: int | None = None,
    ) -> None:
        self.client = client
        self.model = model
        self.prices = prices
        self.max_output_tokens = max_output_tokens
        self.effort = effort  # reasoning effort; None = the model's default
        self.tools = tools  # OpenAI-hosted tools (web search, code); None = no tools
        self.max_tool_calls = max_tool_calls

    def answer(self, case_id: str, turns: list[str]) -> RunRecord:
        """Send the turns as one conversation; the record holds the answer to the last turn."""
        history: list[dict[str, str]] = []
        record = RunRecord(case_id=case_id, system="baseline")
        start = time.perf_counter()
        try:
            for turn in turns:
                history.append({"role": "user", "content": turn})
                extra: dict[str, Any] = (
                    {"reasoning": {"effort": self.effort}} if self.effort else {}
                )
                if self.tools:
                    extra["tools"] = self.tools
                    if self.max_tool_calls is not None:
                        extra["max_tool_calls"] = self.max_tool_calls
                response = self.client.responses.create(
                    model=self.model,
                    instructions=SYSTEM_PROMPT,
                    input=list(history),
                    max_output_tokens=self.max_output_tokens,
                    store=False,
                    **extra,
                )
                text = str(response.output_text)
                kinds = [
                    getattr(item, "type", "") for item in getattr(response, "output", None) or []
                ]
                record.web_searches += kinds.count("web_search_call")
                record.code_sessions += int("code_interpreter_call" in kinds)
                history.append({"role": "assistant", "content": text})
                record.answer = text
                usage = response.usage
                if usage is not None:
                    record.input_tokens += int(usage.input_tokens)
                    record.output_tokens += int(usage.output_tokens)
        except Exception as exc:  # recorded and scored as a failure, never hidden
            record.error = f"{type(exc).__name__}: {exc}"
        record.latency_ms = round((time.perf_counter() - start) * 1000)
        if self.prices is not None:
            record.cost_usd = self.prices.cost(record.input_tokens, record.output_tokens)
        return record


# The research rows: the model alone plus OpenAI's hosted web search and code interpreter, so it
# can look figures up and compute. A small search context keeps the token bill down.
RESEARCH_TOOLS: list[dict[str, Any]] = [
    {"type": "web_search", "search_context_size": "low"},
    {"type": "code_interpreter", "container": {"type": "auto"}},
]


class BedrockBaseline:
    """The same baseline on AWS Bedrock's Converse API (Claude and other non-OpenAI models).

    Extended thinking is not requested, which is these models' lowest reasoning setting.
    """

    def __init__(
        self,
        client: Any,
        model_id: str,
        prices: Prices | None = None,
        max_output_tokens: int = 1200,
    ) -> None:
        self.client = client
        self.model_id = model_id
        self.prices = prices
        self.max_output_tokens = max_output_tokens

    def answer(self, case_id: str, turns: list[str]) -> RunRecord:
        messages: list[dict[str, Any]] = []
        record = RunRecord(case_id=case_id, system="baseline")
        start = time.perf_counter()
        try:
            for turn in turns:
                messages.append({"role": "user", "content": [{"text": turn}]})
                response = self.client.converse(
                    modelId=self.model_id,
                    system=[{"text": SYSTEM_PROMPT}],
                    messages=messages,
                    inferenceConfig={"maxTokens": self.max_output_tokens},
                )
                text = "".join(
                    part.get("text", "") for part in response["output"]["message"]["content"]
                )
                messages.append({"role": "assistant", "content": [{"text": text}]})
                record.answer = text
                record.input_tokens += int(response["usage"]["inputTokens"])
                record.output_tokens += int(response["usage"]["outputTokens"])
        except Exception as exc:  # recorded and scored as a failure, never hidden
            record.error = f"{type(exc).__name__}: {exc}"
        record.latency_ms = round((time.perf_counter() - start) * 1000)
        if self.prices is not None:
            record.cost_usd = self.prices.cost(record.input_tokens, record.output_tokens)
        return record


def build_baseline(model: str, prices: Prices | None) -> OpenAIBaseline:
    from openai import OpenAI  # imported here so the scorer and tests never need the SDK

    return OpenAIBaseline(OpenAI(), model, prices)
