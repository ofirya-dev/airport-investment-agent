from __future__ import annotations

from pathlib import Path

from airport_agent.api.threads import MAX_TITLE_CHARS, MAX_TURN_CHARS, ThreadStore

DAY = 86_400.0


def test_threads_survive_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "threads.sqlite"
    store = ThreadStore(path)
    thread_id = store.create("Which New England airports should expand?")
    store.add_turn(thread_id, "Which New England airports should expand?", [{"type": "final"}])

    reopened = ThreadStore(path).get(thread_id)
    assert reopened is not None
    assert reopened["turns"] == [
        {"message": "Which New England airports should expand?", "events": [{"type": "final"}]}
    ]


def test_ids_are_unguessable_and_titles_short() -> None:
    store = ThreadStore()
    a, b = store.create("x" * 500), store.create("hi")
    assert a != b and len(a) == 32
    thread = store.get(a)
    assert thread is not None and len(thread["title"]) == MAX_TITLE_CHARS


def test_delete_hides_but_keeps_the_rows() -> None:
    store = ThreadStore()
    thread_id = store.create("q")
    store.add_turn(thread_id, "q", [])
    assert store.delete(thread_id) and not store.delete(thread_id)
    assert store.get(thread_id) is None and not store.is_open(thread_id)
    (rows,) = store._db.execute("select count(*) from turns").fetchone()
    assert rows == 1  # kept for analysis until the retention purge


def test_retention_purges_old_threads_deleted_or_not() -> None:
    now = [100 * DAY]
    store = ThreadStore(retention_days=30, clock=lambda: now[0])
    old, deleted, recent = store.create("old"), store.create("deleted"), store.create("x")
    store.delete(deleted)
    now[0] += 20 * DAY
    store.add_turn(recent, "x", [])  # activity keeps a thread
    now[0] += 11 * DAY
    assert store.purge() == 2
    assert store.get(old) is None and store.get(recent) is not None
    (rows,) = store._db.execute("select count(*) from threads").fetchone()
    assert rows == 1


def test_oversized_tool_results_are_dropped_from_storage() -> None:
    store = ThreadStore()
    thread_id = store.create("q")
    huge = {"type": "tool_result", "id": "c1", "result": {"x": "y" * MAX_TURN_CHARS}}
    store.add_turn(thread_id, "q", [huge, {"type": "final"}])
    thread = store.get(thread_id)
    assert thread is not None
    events = thread["turns"][0]["events"]
    assert events[0]["result"] is None and events[1] == {"type": "final"}
