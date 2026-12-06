"""Session history: size cap, trimming order and LRU eviction."""

from __future__ import annotations

from typing import Any

from airport_agent.agent.session import TRIMMED_OUTPUT, Session, SessionStore


def _turn(n: int, output_size: int) -> list[dict[str, Any]]:
    return [
        {"role": "user", "content": f"question {n}"},
        {"type": "function_call", "call_id": f"c{n}", "name": "t", "arguments": "{}"},
        {"type": "function_call_output", "call_id": f"c{n}", "output": "x" * output_size},
        {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "a"}]},
    ]


def test_small_history_is_left_alone() -> None:
    session = Session()
    for n in range(3):
        session.add_turn(_turn(n, 100), max_chars=10_000)
    assert len(session.turns) == 3
    assert all(i.get("output") != TRIMMED_OUTPUT for i in session.items)


def test_oldest_tool_outputs_are_trimmed_first() -> None:
    session = Session()
    for n in range(3):
        session.add_turn(_turn(n, 1_000), max_chars=2_600)
    outputs = [i["output"] for i in session.items if i.get("type") == "function_call_output"]
    assert outputs[0] == TRIMMED_OUTPUT
    assert outputs[-1] == "x" * 1_000  # the latest turn is never trimmed
    assert len(session.turns) == 3  # trimming outputs was enough


def test_whole_turns_are_dropped_when_trimming_is_not_enough() -> None:
    session = Session()
    for n in range(4):
        session.add_turn(_turn(n, 7_000), max_chars=6_000)
    assert len(session.turns) == 1
    assert session.items[0]["content"] == "question 3"


def test_turn_count_is_capped() -> None:
    session = Session()
    for n in range(5):
        session.add_turn(_turn(n, 10), max_turns=2)
    assert [t[0]["content"] for t in session.turns] == ["question 3", "question 4"]


def test_store_evicts_least_recently_used() -> None:
    store = SessionStore(max_sessions=2)
    a = store.get("a")
    store.get("b")
    assert store.get("a") is a  # touch a, so b is now the oldest
    store.get("c")
    assert len(store) == 2
    assert store.get("a") is a
    store.reset("a")
    assert store.get("a") is not a
