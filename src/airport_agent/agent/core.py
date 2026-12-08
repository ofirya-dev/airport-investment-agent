"""The agent loop: model step, run the requested tools, repeat, then a final answer.

One turn is at most ``max_steps`` model calls. The last allowed step is made with
``tool_choice="none"``, so the model has to answer with what it has rather than stop mid-way.
Tool calls in one response (parallel calls) all run before the next model step. A turn's items
join the session history only when the turn finishes, so a failed turn leaves no dangling
function calls behind.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Callable, Generator, Iterator
from typing import Any

from airport_agent.agent.config import AgentSettings
from airport_agent.agent.events import (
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
from airport_agent.agent.grounding import check_grounding, evidence_numbers, user_numbers
from airport_agent.agent.llm import (
    LLMClient,
    LLMCompleted,
    LLMError,
    LLMReasoningDelta,
    LLMRequest,
    LLMTextDelta,
)
from airport_agent.agent.prompt import developer_message
from airport_agent.agent.session import Session, SessionStore
from airport_agent.agent.trace import log_turn
from airport_agent.tools import ToolRegistry

log = logging.getLogger(__name__)

UNEXPECTED_ERROR = "Something went wrong while answering. Please try again."


class _TurnState:
    def __init__(self, turn_id: str) -> None:
        self.turn_id = turn_id
        self.items: list[dict[str, Any]] = []
        self.texts: list[str] = []
        self.tool_calls: list[str] = []
        self.steps = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.cached_input_tokens = 0
        self.tool_errors = 0
        self.evidence: set[float] = set()  # joins the session only if the turn succeeds


def _parse_arguments(raw: str) -> dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {"_unparsed": raw}
    return value if isinstance(value, dict) else {"_unparsed": raw}


def _message_text(output: list[dict[str, Any]]) -> str:
    parts = []
    for item in output:
        if item.get("type") == "message":
            for content in item.get("content", []):
                if content.get("type") == "output_text":
                    parts.append(content.get("text", ""))
    return "".join(parts)


class Agent:
    def __init__(
        self,
        llm: LLMClient,
        registry: ToolRegistry,
        settings: AgentSettings,
        *,
        sessions: SessionStore | None = None,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.llm = llm
        self.registry = registry
        self.settings = settings
        self.sessions = sessions if sessions is not None else SessionStore()  # empty is falsy
        self._clock = clock
        # Built once: the prompt and tool list form the same prefix on every request.
        self._prefix = [developer_message()]
        self._tools = registry.openai_schemas()

    def reset(self, session_id: str) -> None:
        self.sessions.reset(session_id)

    def run(self, session_id: str, message: str) -> Iterator[AgentEvent]:
        started = self._clock()
        if len(message) > self.settings.max_message_chars:
            yield ErrorEvent(
                message=f"The message is too long ({len(message):,} characters; the limit is "
                f"{self.settings.max_message_chars:,}). Please shorten it."
            )
            return
        session = self.sessions.get(session_id)
        turn = _TurnState(uuid.uuid4().hex[:12])
        turn.items.append({"role": "user", "content": message})
        try:
            yield from self._loop(session, turn)
        except LLMError as exc:
            log.warning("agent turn %s failed: %s", turn.turn_id, exc.kind)
            self._log(turn, self._trace(turn, started), outcome="error", error_kind=exc.kind)
            yield ErrorEvent(message=exc.safe_message)
            return
        except Exception:
            log.exception("agent turn %s failed unexpectedly", turn.turn_id)
            self._log(turn, self._trace(turn, started), outcome="error", error_kind="unexpected")
            yield ErrorEvent(message=UNEXPECTED_ERROR)
            return

        text = "\n\n".join(t for t in turn.texts if t.strip())
        session.add_turn(turn.items)
        session.add_evidence(turn.evidence)
        self.sessions.save(session_id, session)
        grounding = self._ground(turn, text, session)
        trace = self._trace(turn, started)
        self._log(turn, trace, outcome="final", grounding=grounding)
        yield FinalEvent(text=text, grounding=grounding, trace=trace)

    @staticmethod
    def _ground(turn: _TurnState, text: str, session: Session) -> Grounding:
        """Check the answer against the session's numbers (including this turn's, even if the
        session's evidence cap is reached). A failing check reports "not verified"; it never
        costs the user the answer."""
        try:
            said = [
                str(item.get("content", ""))
                for item in [*session.items, *turn.items]
                if item.get("role") == "user"
            ]
            return check_grounding(text, session.evidence | turn.evidence, user_numbers(said))
        except Exception:
            log.exception("grounding check failed in turn %s", turn.turn_id)
            return Grounding(ok=False, unsupported_numbers=[], checked_numbers=0)

    def _trace(self, turn: _TurnState, started: float) -> Trace:
        pricing = self.settings.pricing
        cost = (
            pricing.cost(turn.input_tokens, turn.cached_input_tokens, turn.output_tokens)
            if pricing
            else None
        )
        return Trace(
            turn_id=turn.turn_id,
            model=self.settings.model,
            steps=turn.steps,
            input_tokens=turn.input_tokens,
            output_tokens=turn.output_tokens,
            cost_usd=cost,
            latency_ms=round((self._clock() - started) * 1000),
            tool_calls=list(turn.tool_calls),
        )

    @staticmethod
    def _log(
        turn: _TurnState,
        trace: Trace,
        *,
        outcome: str,
        error_kind: str | None = None,
        grounding: Grounding | None = None,
    ) -> None:
        log_turn(
            {
                **trace.model_dump(),
                "outcome": outcome,
                "error_kind": error_kind,
                "cached_input_tokens": turn.cached_input_tokens,
                "tool_errors": turn.tool_errors,
                "grounding_ok": grounding.ok if grounding else None,
                "checked_numbers": grounding.checked_numbers if grounding else None,
                "unsupported_numbers": len(grounding.unsupported_numbers) if grounding else None,
            }
        )

    def _loop(self, session: Session, turn: _TurnState) -> Iterator[AgentEvent]:
        history = session.items
        for step in range(1, self.settings.max_steps + 1):
            turn.steps = step
            last_step = step == self.settings.max_steps
            completed = yield from self._model_step(history, turn, last_step)
            turn.items.extend(completed.output)
            calls = [item for item in completed.output if item.get("type") == "function_call"]
            if not calls:
                return
            if last_step:
                raise LLMError(
                    f"The question needed more than {self.settings.max_steps} steps. Try "
                    "asking for less at once.",
                    kind="max_steps",
                )
            for call in calls:
                yield from self._run_tool(call, session, turn)
        raise AssertionError("unreachable: the last step either answers or raises")

    def _model_step(
        self, history: list[dict[str, Any]], turn: _TurnState, last_step: bool
    ) -> Generator[AgentEvent, None, LLMCompleted]:
        request = LLMRequest(
            model=self.settings.model,
            input=[*self._prefix, *history, *turn.items],
            tools=self._tools,
            tool_choice="none" if last_step else "auto",
            temperature=self.settings.temperature,
            reasoning_effort=self.settings.reasoning_effort,
            max_output_tokens=self.settings.max_output_tokens,
        )
        streamed: list[str] = []
        completed: LLMCompleted | None = None
        for event in self.llm.stream(request):
            if isinstance(event, LLMTextDelta):
                if event.text:
                    streamed.append(event.text)
                    yield TextDeltaEvent(text=event.text)
            elif isinstance(event, LLMReasoningDelta):
                if event.text:
                    yield ReasoningEvent(text=event.text)
            else:
                completed = event
        if completed is None:
            raise LLMError("The model response ended unexpectedly. Try again.", kind="no_response")
        turn.input_tokens += completed.input_tokens
        turn.output_tokens += completed.output_tokens
        turn.cached_input_tokens += completed.cached_input_tokens
        turn.texts.append(_message_text(completed.output) or "".join(streamed))
        return completed

    def _run_tool(
        self, call: dict[str, Any], session: Session, turn: _TurnState
    ) -> Iterator[AgentEvent]:
        call_id = str(call.get("call_id", ""))
        name = str(call.get("name", ""))
        raw_arguments = str(call.get("arguments", ""))
        turn.tool_calls.append(name)
        yield ToolCallEvent(id=call_id, name=name, arguments=_parse_arguments(raw_arguments))
        result = self.registry.call(name, raw_arguments)
        if result.content is not None:
            # Both the exact values and the rounded ones the model actually saw count as support.
            shown = json.loads(result.model_text())
            turn.evidence.update(evidence_numbers([result.content, shown]))
        if not result.ok:
            turn.tool_errors += 1
        yield ToolResultEvent(
            id=call_id, name=name, ok=result.ok, result=result.content, error=result.error
        )
        turn.items.append(
            {"type": "function_call_output", "call_id": call_id, "output": result.model_text()}
        )
