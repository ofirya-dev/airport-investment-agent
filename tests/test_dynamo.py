"""The DynamoDB stores against moto's in-process DynamoDB: no network, no AWS account."""

from __future__ import annotations

import json
from collections.abc import Iterator

import boto3
import pytest
from moto import mock_aws

from airport_agent.agent.session import Session, SessionStore
from airport_agent.api.threads import MAX_TITLE_CHARS
from airport_agent.dynamo import MAX_ITEM_BYTES, DynamoSessionBackend, DynamoThreadStore

TABLE = "airport-agent-threads-test"
DAY = 86_400.0


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def table(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name, value in {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_DEFAULT_REGION": "eu-central-1",
    }.items():
        monkeypatch.setenv(name, value)
    with mock_aws():
        boto3.client("dynamodb").create_table(
            TableName=TABLE,
            KeySchema=[
                {"AttributeName": "pk", "KeyType": "HASH"},
                {"AttributeName": "sk", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "pk", "AttributeType": "S"},
                {"AttributeName": "sk", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        yield


def test_threads_survive_a_new_store_like_a_restart() -> None:
    store = DynamoThreadStore(TABLE)
    thread_id = store.create("Which New England airports should expand?")
    store.add_turn(thread_id, "Which New England airports should expand?", [{"type": "final"}])
    store.add_turn(thread_id, "And Portland?", [{"type": "final", "text": "PWM"}])

    reopened = DynamoThreadStore(TABLE).get(thread_id)

    assert reopened is not None
    assert [t["message"] for t in reopened["turns"]] == [
        "Which New England airports should expand?",
        "And Portland?",
    ]
    assert reopened["turns"][1]["events"] == [{"type": "final", "text": "PWM"}]


def test_ids_are_unguessable_and_titles_short() -> None:
    store = DynamoThreadStore(TABLE)
    a, b = store.create("x" * 500), store.create("hi")
    assert a != b and len(a) == 32
    thread = store.get(a)
    assert thread is not None and len(thread["title"]) == MAX_TITLE_CHARS


def test_delete_hides_the_thread_but_keeps_its_items() -> None:
    store = DynamoThreadStore(TABLE)
    thread_id = store.create("q")
    store.add_turn(thread_id, "q", [])

    assert store.delete(thread_id) and not store.delete(thread_id)
    assert store.get(thread_id) is None and not store.is_open(thread_id)
    items = boto3.resource("dynamodb").Table(TABLE).scan()["Items"]
    assert len(items) == 2  # kept for analysis until they expire


def test_unknown_threads_cannot_take_turns_or_be_deleted() -> None:
    store = DynamoThreadStore(TABLE)
    assert store.get("nope") is None and not store.delete("nope")
    with pytest.raises(Exception, match="ConditionalCheckFailed"):
        store.add_turn("nope", "q", [])


def test_items_expire_after_the_retention_period() -> None:
    clock = Clock()
    store = DynamoThreadStore(TABLE, retention_days=30, clock=clock)
    thread_id = store.create("q")
    store.add_turn(thread_id, "q", [])
    items = boto3.resource("dynamodb").Table(TABLE).scan()["Items"]
    assert {int(i["expires_at"]) for i in items} == {int(clock.now + 30 * DAY)}

    clock.now += 31 * DAY  # TTL may not have deleted them yet: reads treat them as gone

    assert store.get(thread_id) is None and not store.is_open(thread_id)


def test_oversized_tool_results_are_dropped_to_fit_an_item() -> None:
    store = DynamoThreadStore(TABLE)
    thread_id = store.create("q")
    noise = [{"n": i, "v": str(i * 7919)} for i in range(200_000)]  # compresses poorly enough
    store.add_turn(
        thread_id,
        "q",
        [{"type": "tool_result", "result": {"rows": noise}}, {"type": "final", "text": "ok"}],
    )

    thread = store.get(thread_id)

    assert thread is not None
    events = thread["turns"][0]["events"]
    assert events[0]["result"] is None and events[0]["error"] == "Result too large to keep."
    assert events[1] == {"type": "final", "text": "ok"}
    assert len(json.dumps(noise)) > MAX_ITEM_BYTES


def test_sessions_restore_history_and_evidence() -> None:
    backend = DynamoSessionBackend(TABLE)
    store = SessionStore(backend=backend)
    session = store.get("thread-1")
    session.add_turn([{"role": "user", "content": "LAX?"}])
    session.add_evidence([66.4, 0.819])
    store.save("thread-1", session)

    restored = SessionStore(backend=DynamoSessionBackend(TABLE)).get("thread-1")

    assert restored.turns == [[{"role": "user", "content": "LAX?"}]]
    assert restored.evidence == {66.4, 0.819}


def test_expired_and_missing_sessions_load_as_none() -> None:
    clock = Clock()
    backend = DynamoSessionBackend(TABLE, clock=clock)
    backend.save("s", Session(turns=[[{"role": "user", "content": "q"}]]))

    assert backend.load("missing") is None
    clock.now += 31 * DAY
    assert backend.load("s") is None


def test_threads_table_setting_chooses_dynamodb_for_threads_and_sessions() -> None:
    from airport_agent.agent import _sessions
    from airport_agent.api.app import open_threads
    from airport_agent.api.settings import Settings
    from airport_agent.api.threads import ThreadStore

    assert isinstance(open_threads(Settings(threads_table=TABLE)), DynamoThreadStore)
    assert isinstance(open_threads(Settings()), ThreadStore)
    sessions = _sessions({"THREADS_TABLE": TABLE})
    assert sessions is not None and isinstance(sessions._backend, DynamoSessionBackend)
    assert _sessions({}) is None  # an explicit env with neither keeps sessions in memory


def test_threads_are_kept_per_access_label() -> None:
    store = DynamoThreadStore(TABLE)
    mine = store.create("q", owner="reviewer")
    assert store.is_open(mine, owner="reviewer") and store.get(mine, owner="reviewer")
    assert not store.is_open(mine) and store.get(mine) is None
    assert not store.delete(mine)
    assert store.delete(mine, owner="reviewer")


def test_threads_stored_without_a_label_belong_to_the_main_code() -> None:
    store = DynamoThreadStore(TABLE)
    boto3.resource("dynamodb").Table(TABLE).put_item(
        Item={
            "pk": "old",
            "sk": "thread",
            "title": "t",
            "created_at": "1",
            "updated_at": "1",
            "turns": 0,
            "expires_at": 9_999_999_999,
        }
    )
    assert store.is_open("old") and not store.is_open("old", owner="reviewer")
    assert not store.delete("old", owner="reviewer")
    assert store.delete("old")
