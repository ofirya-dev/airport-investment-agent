"""Agent loop with a scripted model: streaming, tool dispatch, sessions, limits and errors."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from airport_agent.agent import (
    AGENT_EVENT,
    AgentEvent,
    AgentSettings,
    ErrorEvent,
    FinalEvent,
    LLMError,
    ReasoningEvent,
    TextDeltaEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from airport_agent.agent.core import Agent
from airport_agent.agent.prompt import SYSTEM_PROMPT
from airport_agent.agent.session import SessionStore, SqliteSessionBackend
from airport_agent.agent.testing import (
    FakeLLM,
    FakeResponse,
    FakeStep,
    fake_agent,
    offline_registry,
    tool_call,
)
from airport_agent.analytics.kpis import KpiTable
from airport_agent.tools import ToolRegistry


@pytest.fixture
def registry(table: KpiTable) -> ToolRegistry:
    return offline_registry(table)


def _agent(script: list[FakeStep], registry: ToolRegistry, max_steps: int = 8) -> Agent:
    settings = AgentSettings(model="m", max_steps=max_steps)
    return fake_agent(script, registry=registry, settings=settings)


def _llm(agent: Agent) -> FakeLLM:
    assert isinstance(agent.llm, FakeLLM)
    return agent.llm


def _final(events: list[AgentEvent]) -> FinalEvent:
    assert isinstance(events[-1], FinalEvent), events[-1]
    return events[-1]


def test_plain_answer_streams_text_then_final(registry: ToolRegistry) -> None:
    agent = _agent(["Hello there, analyst."], registry)
    events = list(agent.run("s1", "hi"))

    deltas = [e.text for e in events if isinstance(e, TextDeltaEvent)]
    assert len(deltas) > 1
    final = _final(events)
    assert "".join(deltas) == final.text == "Hello there, analyst."
    assert final.trace.steps == 1
    assert final.trace.tool_calls == []
    assert final.trace.model == "m"
    assert final.trace.input_tokens == 100 and final.trace.output_tokens == 20


def test_reasoning_summary_streams_as_progress_not_answer(registry: ToolRegistry) -> None:
    script: list[FakeStep] = [FakeResponse(text="BOS leads.", reasoning="Ranking 42 airports")]
    events = list(_agent(script, registry).run("s1", "hi"))
    assert [e.text for e in events if isinstance(e, ReasoningEvent)] == ["Ranking 42 airports"]
    final = _final(events)
    assert final.text == "BOS leads."
    assert final.grounding.ok  # the 42 in the reasoning is not part of the answer


def test_tool_call_then_answer(registry: ToolRegistry) -> None:
    agent = _agent(
        [
            [tool_call("unmet_demand", call_id="c1", airport="SFO", target_load_factor=None)],
            "Answer about SFO.",
        ],
        registry,
    )
    events = list(agent.run("s1", "Unmet demand at SFO?"))

    call = next(e for e in events if isinstance(e, ToolCallEvent))
    assert call.id == "c1" and call.name == "unmet_demand"
    assert call.arguments == {"airport": "SFO", "target_load_factor": None}
    result = next(e for e in events if isinstance(e, ToolResultEvent))
    assert result.ok and result.result is not None and result.result["airport"] == "SFO"
    final = _final(events)
    assert final.trace.steps == 2
    assert final.trace.tool_calls == ["unmet_demand"]

    second = _llm(agent).requests[1].input
    output = next(i for i in second if i.get("type") == "function_call_output")
    assert output["call_id"] == "c1"
    assert json.loads(output["output"])["airport"] == "SFO"


def test_parallel_tool_calls_all_run_before_the_next_step(registry: ToolRegistry) -> None:
    agent = _agent(
        [
            [
                tool_call("compare_congestion", airports=["LAX", "SNA"]),
                tool_call("long_haul_share", airport="ANC", threshold_mi=None),
            ],
            "Both done.",
        ],
        registry,
    )
    events = list(agent.run("s1", "two things"))
    kinds = [e.type for e in events if e.type in {"tool_call", "tool_result"}]
    assert kinds == ["tool_call", "tool_result", "tool_call", "tool_result"]
    outputs = [i for i in _llm(agent).requests[1].input if i.get("type") == "function_call_output"]
    assert [o["call_id"] for o in outputs] == ["call_1", "call_2"]
    assert _final(events).trace.tool_calls == ["compare_congestion", "long_haul_share"]


def test_tool_errors_go_back_to_the_model(registry: ToolRegistry) -> None:
    agent = _agent([[tool_call("airport_profile", airport="ZZZ")], "Not found."], registry)
    events = list(agent.run("s1", "ZZZ?"))
    result = next(e for e in events if isinstance(e, ToolResultEvent))
    assert not result.ok and result.error and "resolve_airports" in result.error
    sent = next(i for i in _llm(agent).requests[1].input if i.get("type") == "function_call_output")
    assert json.loads(sent["output"])["ok"] is False
    assert isinstance(events[-1], FinalEvent)


def test_malformed_arguments_do_not_crash(registry: ToolRegistry) -> None:
    llm_output = FakeResponse(tool_calls=[tool_call("airport_profile")])
    agent = _agent([llm_output, "ok"], registry)
    events = list(agent.run("s1", "x"))
    result = next(e for e in events if isinstance(e, ToolResultEvent))
    assert not result.ok


def test_prompt_and_tools_form_a_stable_prefix(registry: ToolRegistry) -> None:
    agent = _agent(["first", "second"], registry)
    list(agent.run("s1", "q1"))
    list(agent.run("s1", "q2"))
    first, second = _llm(agent).requests
    assert first.input[0] == {"role": "developer", "content": SYSTEM_PROMPT}
    assert second.input[: len(first.input)] == first.input  # history only grows at the end
    assert first.tools == second.tools == registry.openai_schemas()


def test_follow_up_questions_see_the_history(registry: ToolRegistry) -> None:
    agent = _agent(
        [[tool_call("airport_profile", airport="SFO")], "SFO profile.", "Follow-up answer."],
        registry,
    )
    list(agent.run("s1", "Tell me about SFO"))
    list(agent.run("s1", "And its growth?"))
    follow_up = _llm(agent).requests[-1].input
    types = [i.get("type", i.get("role")) for i in follow_up]
    assert types == [
        "developer",
        "user",
        "function_call",
        "function_call_output",
        "message",
        "user",
    ]


def test_sessions_are_isolated_and_resettable(registry: ToolRegistry) -> None:
    agent = _agent(["a", "b", "c"], registry)
    list(agent.run("s1", "one"))
    list(agent.run("s2", "two"))
    assert len(_llm(agent).requests[1].input) == 2  # developer + user, nothing from s1
    agent.reset("s1")
    list(agent.run("s1", "three"))
    assert len(_llm(agent).requests[2].input) == 2


def test_last_step_forces_an_answer(registry: ToolRegistry) -> None:
    call = [tool_call("airport_profile", airport="SFO")]
    agent = _agent([call, call, "Final with what I have."], registry, max_steps=3)
    events = list(agent.run("s1", "loop"))
    choices = [r.tool_choice for r in _llm(agent).requests]
    assert choices == ["auto", "auto", "none"]
    assert _final(events).trace.steps == 3


def test_step_limit_is_an_error_if_the_model_ignores_it(registry: ToolRegistry) -> None:
    call = [tool_call("airport_profile", airport="SFO")]
    agent = _agent([call, call], registry, max_steps=2)
    events = list(agent.run("s1", "loop"))
    assert isinstance(events[-1], ErrorEvent)
    assert "more than 2 steps" in events[-1].message
    # a failed turn leaves no history behind
    agent_llm = _llm(agent)
    agent_llm.script.append("fresh")
    list(agent.run("s1", "again"))
    assert len(agent_llm.requests[-1].input) == 2


def test_llm_errors_become_safe_error_events(registry: ToolRegistry) -> None:
    agent = _agent([LLMError("The service is busy.", kind="rate_limit")], registry)
    events = list(agent.run("s1", "hi"))
    assert events == [ErrorEvent(message="The service is busy.")]


def test_unexpected_errors_do_not_leak_details(registry: ToolRegistry) -> None:
    agent = _agent([RuntimeError("sk-secret internal detail")], registry)
    events = list(agent.run("s1", "hi"))
    assert isinstance(events[-1], ErrorEvent)
    assert "secret" not in events[-1].message


def test_events_round_trip_through_json(registry: ToolRegistry) -> None:
    agent = _agent([[tool_call("compare_congestion", airports=["LAX"])], "done"], registry)
    for event in agent.run("s1", "x"):
        parsed = AGENT_EVENT.validate_json(event.model_dump_json())
        assert parsed == event


def test_fake_agent_defaults_to_the_committed_snapshot() -> None:
    agent = fake_agent([[tool_call("live_airport_status", airports=["SFO"])], "No live data."])
    events = list(agent.run("s1", "Any delays at SFO now?"))
    result = next(e for e in events if isinstance(e, ToolResultEvent))
    assert result.ok and result.result is not None
    assert result.result["available"] is False  # offline: the live feed is disabled


def test_overlong_messages_are_rejected_before_the_model(registry: ToolRegistry) -> None:
    agent = fake_agent(
        ["unused"], registry=registry, settings=AgentSettings(model="m", max_message_chars=10)
    )
    events = list(agent.run("s1", "x" * 11))
    assert len(events) == 1 and isinstance(events[0], ErrorEvent)
    assert "too long" in events[0].message
    assert _llm(agent).requests == []
    assert agent.sessions.get("s1").turns == []
    assert isinstance(list(agent.run("s1", "x" * 10))[-1], FinalEvent)


def test_a_conversation_continues_after_a_restart(registry: ToolRegistry, tmp_path: Path) -> None:
    def agent(script: list[FakeStep]) -> Agent:
        backend = SqliteSessionBackend(tmp_path / "threads.sqlite")
        return fake_agent(
            script,
            registry=registry,
            settings=AgentSettings(model="m"),
            sessions=SessionStore(backend=backend),
        )

    list(agent(["Noted."]).run("t1", "Assume a 64.0 score for BOS."))
    restarted = agent(["BOS scores 64.0."])
    final = _final(list(restarted.run("t1", "What does BOS score?")))
    sent = _llm(restarted).requests[0].input
    assert {"role": "user", "content": "Assume a 64.0 score for BOS."} in sent  # history is back
    assert final.grounding.ok  # and so is the evidence: 64.0 came from the first turn
