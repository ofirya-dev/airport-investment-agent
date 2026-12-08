from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from airport_agent.agent.events import ErrorEvent, TextDeltaEvent
from airport_agent.api.agent_port import ChatAgent, default_agent_factory
from airport_agent.api.app import create_app
from airport_agent.api.settings import Settings
from tests.api.conftest import MakeClient, StubAgent, parse_sse, scripted_turn

CHAT = {"message": "Unmet demand at SFO and why?"}


def test_chat_streams_every_event_as_sse(client: TestClient, stub_agent: StubAgent) -> None:
    response = client.post("/api/chat", json=CHAT)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(response.text)
    assert [e["type"] for e in events] == [
        "tool_call",
        "tool_result",
        "text_delta",
        "text_delta",
        "final",
    ]
    assert events[1]["result"] == {"airport": "SFO", "load_factor_t12m": 0.817}
    assert events[-1]["trace"]["tool_calls"] == ["unmet_demand"]
    session_id = response.headers["x-session-id"]
    assert len(session_id) >= 32
    assert stub_agent.calls == [(session_id, "Unmet demand at SFO and why?")]


def test_follow_ups_continue_the_issued_session(client: TestClient, stub_agent: StubAgent) -> None:
    first = client.post("/api/chat", json=CHAT).headers["x-session-id"]
    second = client.post("/api/chat", json={"session_id": first, "message": "And BOS?"})
    assert second.status_code == 200
    assert second.headers["x-session-id"] == first
    assert [c[0] for c in stub_agent.calls] == [first, first]
    other = client.post("/api/chat", json=CHAT).headers["x-session-id"]
    assert other != first


def test_session_ids_the_server_did_not_issue_are_rejected(
    client: TestClient, stub_agent: StubAgent
) -> None:
    guessed = {"session_id": "A" * 32, "message": "hi"}
    assert client.post("/api/chat", json=guessed).status_code == 404
    assert stub_agent.calls == []


def test_stream_ends_at_the_final_event(make_client: MakeClient) -> None:
    agent = StubAgent([*scripted_turn(), TextDeltaEvent(text="never sent")])
    events = parse_sse(make_client(agent).post("/api/chat", json=CHAT).text)
    assert events[-1]["type"] == "final"
    assert all(e.get("text") != "never sent" for e in events)


def test_agent_error_event_ends_the_stream(make_client: MakeClient) -> None:
    agent = StubAgent([ErrorEvent(message="model unavailable"), TextDeltaEvent(text="x")])
    events = parse_sse(make_client(agent).post("/api/chat", json=CHAT).text)
    assert events == [{"type": "error", "message": "model unavailable"}]


def test_agent_crash_becomes_a_generic_error_event(make_client: MakeClient) -> None:
    class Crashing(StubAgent):
        def run(self, session_id: str, message: str) -> Iterator[BaseModel]:
            yield TextDeltaEvent(text="partial")
            raise RuntimeError("secret internals")

    events = parse_sse(make_client(Crashing()).post("/api/chat", json=CHAT).text)
    assert events[-1]["type"] == "error"
    assert "secret" not in events[-1]["message"]


def test_stream_without_final_reports_an_error(make_client: MakeClient) -> None:
    events = parse_sse(
        make_client(StubAgent([TextDeltaEvent(text="hi")])).post("/api/chat", json=CHAT).text
    )
    assert [e["type"] for e in events] == ["text_delta", "error"]


@pytest.mark.parametrize(
    "body",
    [
        {"message": "   "},
        {"message": "x" * 2_001},
        {"session_id": "s-1", "message": "hi"},  # too short to be an issued id
        {"session_id": "../" + "a" * 40, "message": "hi"},
        {"message": "hi", "extra": 1},
    ],
)
def test_chat_rejects_bad_input(client: TestClient, body: dict[str, object]) -> None:
    assert client.post("/api/chat", json=body).status_code == 422


def test_a_thread_can_be_reopened_with_its_turns(client: TestClient) -> None:
    response = client.post("/api/chat", json={"message": "Unmet demand at SFO?"})
    thread_id = response.headers["x-session-id"]
    client.post("/api/chat", json={"session_id": thread_id, "message": "and why?"})

    thread = client.get(f"/api/threads/{thread_id}").json()
    assert thread["title"] == "Unmet demand at SFO?"
    assert [t["message"] for t in thread["turns"]] == ["Unmet demand at SFO?", "and why?"]
    types = [e["type"] for e in thread["turns"][0]["events"]]
    assert types == ["tool_call", "tool_result", "final"]  # text deltas are not stored


def test_a_deleted_thread_is_hidden_and_cannot_continue(client: TestClient) -> None:
    thread_id = client.post("/api/chat", json=CHAT).headers["x-session-id"]
    assert client.delete(f"/api/threads/{thread_id}").status_code == 204
    assert client.get(f"/api/threads/{thread_id}").status_code == 404
    follow_up = {"session_id": thread_id, "message": "and BOS?"}
    assert client.post("/api/chat", json=follow_up).status_code == 404


def test_unknown_threads_look_like_deleted_ones(client: TestClient) -> None:
    assert client.get("/api/threads/" + "B" * 40).status_code == 404
    assert client.delete("/api/threads/" + "B" * 40).status_code == 204  # no probing
    assert client.get("/api/threads/..%2F" + "a" * 40).status_code in (404, 422)


def test_a_failed_turn_is_stored_with_its_error(make_client: MakeClient) -> None:
    client = make_client(agent=StubAgent([TextDeltaEvent(text="partial")]))
    thread_id = client.post("/api/chat", json=CHAT).headers["x-session-id"]
    events = client.get(f"/api/threads/{thread_id}").json()["turns"][0]["events"]
    assert [e["type"] for e in events] == ["error"]


def test_unconfigured_agent_returns_503_with_the_setting_name(tmp_path: Path) -> None:
    class ConfigError(Exception):
        pass

    def factory() -> ChatAgent:
        raise ConfigError("OPENAI_API_KEY is not set")

    app = create_app(factory, Settings(), web_dist=None)
    response = TestClient(app).post("/api/chat", json=CHAT)
    assert response.status_code == 503
    assert response.json()["detail"] == "OPENAI_API_KEY is not set"


def test_other_factory_failures_stay_generic() -> None:
    def factory() -> ChatAgent:
        raise RuntimeError("sk-should-not-leak")

    response = TestClient(create_app(factory, Settings(), web_dist=None)).post(
        "/api/chat", json=CHAT
    )
    assert response.status_code == 503
    assert "sk-" not in response.text


def test_a_session_answers_one_turn_at_a_time(make_client: MakeClient) -> None:
    class Reentrant(StubAgent):
        """Sends a second message to the same session while the first is still streaming."""

        def __init__(self) -> None:
            super().__init__()
            self.nested_status = 0

        def run(self, session_id: str, message: str) -> Iterator[BaseModel]:
            if not self.calls:
                self.calls.append((session_id, message))
                same = {"session_id": session_id, "message": "again"}
                self.nested_status = client.post("/api/chat", json=same).status_code
            yield from scripted_turn()

    agent = Reentrant()
    client = make_client(agent)
    session_id = client.post("/api/chat", json=CHAT).headers["x-session-id"]
    assert agent.nested_status == 409
    again = {"session_id": session_id, "message": "again"}
    assert client.post("/api/chat", json=again).status_code == 200  # released afterwards


def test_default_factory_loads_the_agent_module_lazily(monkeypatch: pytest.MonkeyPatch) -> None:
    module = ModuleType("airport_agent.agent")
    sentinel = StubAgent()
    module.build_agent = lambda: sentinel  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "airport_agent.agent", module)
    assert default_agent_factory() is sentinel
