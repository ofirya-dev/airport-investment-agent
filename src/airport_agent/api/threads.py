"""Conversation threads: what the chat UI needs to list, reopen and remove conversations.

A thread is one conversation. Its id is issued by the server (192 random bits) and is the only
key to it: there is no endpoint that lists threads, so a client sees only the threads it started.
Each finished turn stores the user's message and the turn's events (tool calls, tool results, the
final answer, or an error; not the streamed text deltas), so a reopened thread renders exactly as
it did live, cards included.

Deleting a thread hides it (`deleted_at`); the rows are kept, like every thread, until
RETENTION_DAYS after its last activity, for analysing questions and answers, then purged. The
agent's model context for a thread lives in the same SQLite file (agent.session).
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

RETENTION_DAYS = 30
MAX_TITLE_CHARS = 80
MAX_TURN_CHARS = 1_000_000  # stored events per turn; larger tool results are dropped
_PURGE_EVERY = 100  # threads created between retention purges

SCHEMA = """
create table if not exists threads (
    id text primary key,
    title text not null,
    created_at real not null,
    updated_at real not null,
    deleted_at real
);
create table if not exists turns (
    thread_id text not null references threads(id) on delete cascade,
    seq integer not null,
    message text not null,
    events text not null,
    created_at real not null,
    primary key (thread_id, seq)
);
"""


class Threads(Protocol):
    """What the API needs from a thread store (SQLite here, DynamoDB in `airport_agent.dynamo`)."""

    def create(self, first_message: str) -> str: ...

    def is_open(self, thread_id: str) -> bool: ...

    def add_turn(self, thread_id: str, message: str, events: list[dict[str, Any]]) -> None: ...

    def get(self, thread_id: str) -> dict[str, Any] | None: ...

    def delete(self, thread_id: str) -> bool: ...


def _title(message: str) -> str:
    line = " ".join(message.split())
    return line if len(line) <= MAX_TITLE_CHARS else line[: MAX_TITLE_CHARS - 1].rstrip() + "…"


def _compact(events: list[dict[str, Any]]) -> str:
    text = json.dumps(events, separators=(",", ":"), ensure_ascii=False)
    if len(text) <= MAX_TURN_CHARS:
        return text
    slim = [
        {**e, "result": None, "error": "Result too large to keep."}
        if e.get("type") == "tool_result"
        else e
        for e in events
    ]
    return json.dumps(slim, separators=(",", ":"), ensure_ascii=False)


class ThreadStore:
    """Threads and their turns in SQLite. Thread-safe; one connection behind a lock."""

    def __init__(
        self,
        path: str | Path = ":memory:",
        retention_days: int = RETENTION_DAYS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.execute("pragma foreign_keys = on")
        self._db.executescript(SCHEMA)
        self._lock = threading.Lock()
        self._clock = clock
        self._retention_s = retention_days * 86_400
        self._created = 0
        self.purge()

    def create(self, first_message: str) -> str:
        thread_id = secrets.token_urlsafe(24)
        now = self._clock()
        with self._lock:
            self._db.execute(
                "insert into threads (id, title, created_at, updated_at) values (?, ?, ?, ?)",
                (thread_id, _title(first_message), now, now),
            )
            self._created += 1
            due = self._created % _PURGE_EVERY == 0
        if due:
            self.purge()
        return thread_id

    def is_open(self, thread_id: str) -> bool:
        """True if the thread exists and was not deleted."""
        with self._lock:
            row = self._db.execute(
                "select 1 from threads where id = ? and deleted_at is null", (thread_id,)
            ).fetchone()
        return row is not None

    def add_turn(self, thread_id: str, message: str, events: list[dict[str, Any]]) -> None:
        now = self._clock()
        with self._lock:
            self._db.execute("begin")
            try:
                (seq,) = self._db.execute(
                    "select coalesce(max(seq), 0) + 1 from turns where thread_id = ?",
                    (thread_id,),
                ).fetchone()
                self._db.execute(
                    "insert into turns (thread_id, seq, message, events, created_at) "
                    "values (?, ?, ?, ?, ?)",
                    (thread_id, seq, message, _compact(events), now),
                )
                self._db.execute("update threads set updated_at = ? where id = ?", (now, thread_id))
                self._db.execute("commit")
            except Exception:
                self._db.execute("rollback")
                raise

    def get(self, thread_id: str) -> dict[str, Any] | None:
        """The thread and its turns, or None if it does not exist or was deleted."""
        with self._lock:
            row = self._db.execute(
                "select title, created_at, updated_at from threads "
                "where id = ? and deleted_at is null",
                (thread_id,),
            ).fetchone()
            if row is None:
                return None
            turns = self._db.execute(
                "select message, events from turns where thread_id = ? order by seq",
                (thread_id,),
            ).fetchall()
        return {
            "id": thread_id,
            "title": row[0],
            "created_at": row[1],
            "updated_at": row[2],
            "turns": [{"message": m, "events": json.loads(e)} for m, e in turns],
        }

    def delete(self, thread_id: str) -> bool:
        """Hide the thread. Its rows stay until the retention purge."""
        with self._lock:
            cursor = self._db.execute(
                "update threads set deleted_at = ? where id = ? and deleted_at is null",
                (self._clock(), thread_id),
            )
        return cursor.rowcount > 0

    def purge(self) -> int:
        """Remove threads (deleted or not) with no activity for RETENTION_DAYS."""
        cutoff = self._clock() - self._retention_s
        with self._lock:
            cursor = self._db.execute("delete from threads where updated_at < ?", (cutoff,))
        return cursor.rowcount
