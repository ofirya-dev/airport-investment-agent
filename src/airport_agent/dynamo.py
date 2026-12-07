"""Conversation threads and agent sessions in DynamoDB, for hosts without a persistent disk.

Same behaviour as the SQLite stores (`api.threads.ThreadStore`, `agent.session.
SqliteSessionBackend`); used when THREADS_TABLE names a table. One table, keyed by thread id:

    pk = <thread id>   sk = "thread"          title, created_at, updated_at, turns, deleted_at
    pk = <thread id>   sk = "turn#000001"     message, events (zlib JSON), created_at
    pk = <thread id>   sk = "session"         state (zlib JSON): the agent's model context

Retention is DynamoDB's TTL on `expires_at`: each item is removed RETENTION_DAYS after it was
last written (TTL deletes within a few days of that time; reads treat expired items as gone).
A deleted thread is hidden at once and its items expire on the same schedule. Payloads are
compressed because an item holds at most 400 KB; an oversized turn keeps its text and drops its
tool results, like the SQLite store.
"""

from __future__ import annotations

import json
import secrets
import time
import zlib
from collections.abc import Callable
from typing import Any

import boto3
from botocore.exceptions import ClientError

from airport_agent.agent.session import RETENTION_DAYS, Session
from airport_agent.api.threads import OWNER, _title

THREAD = "thread"
SESSION = "session"
MAX_ITEM_BYTES = 350_000  # under DynamoDB's 400 KB item limit, leaving room for the other fields


def _pack(value: Any) -> bytes:
    return zlib.compress(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode())


def _unpack(blob: Any) -> Any:
    return json.loads(zlib.decompress(bytes(blob)))


def _pack_events(events: list[dict[str, Any]]) -> bytes:
    packed = _pack(events)
    if len(packed) <= MAX_ITEM_BYTES:
        return packed
    return _pack(
        [
            {**e, "result": None, "error": "Result too large to keep."}
            if e.get("type") == "tool_result"
            else e
            for e in events
        ]
    )


def _table(name: str, region: str | None) -> Any:
    return boto3.resource("dynamodb", region_name=region).Table(name)


class _Base:
    def __init__(
        self,
        table: str,
        *,
        region: str | None = None,
        retention_days: int = RETENTION_DAYS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._table = _table(table, region)
        self._clock = clock
        self._retention_s = retention_days * 86_400

    def _expires(self, now: float) -> int:
        return int(now + self._retention_s)

    def _live(self, item: dict[str, Any] | None) -> bool:
        return item is not None and int(item.get("expires_at", 0)) > self._clock()


class DynamoThreadStore(_Base):
    """Threads and their turns in DynamoDB. Thread-safe: every call is one or two requests."""

    def create(self, first_message: str, *, owner: str = OWNER) -> str:
        thread_id = secrets.token_urlsafe(24)
        now = self._clock()
        self._table.put_item(
            Item={
                "pk": thread_id,
                "sk": THREAD,
                "title": _title(first_message),
                "created_at": str(now),
                "updated_at": str(now),
                "turns": 0,
                "owner": owner,
                "expires_at": self._expires(now),
            },
            ConditionExpression="attribute_not_exists(pk)",
        )
        return thread_id

    def _meta(self, thread_id: str, owner: str) -> dict[str, Any] | None:
        item = self._table.get_item(Key={"pk": thread_id, "sk": THREAD}, ConsistentRead=True).get(
            "Item"
        )
        if item is None or not self._live(item) or "deleted_at" in item:
            return None
        # Threads stored before access labels have none and belong to the main code.
        return item if item.get("owner", OWNER) == owner else None

    def is_open(self, thread_id: str, *, owner: str = OWNER) -> bool:
        return self._meta(thread_id, owner) is not None

    def add_turn(self, thread_id: str, message: str, events: list[dict[str, Any]]) -> None:
        now = self._clock()
        # Taking the next sequence number and touching the thread is one atomic update.
        seq = self._table.update_item(
            Key={"pk": thread_id, "sk": THREAD},
            UpdateExpression="ADD turns :one SET updated_at = :now, expires_at = :exp",
            ConditionExpression="attribute_exists(pk)",
            ExpressionAttributeValues={":one": 1, ":now": str(now), ":exp": self._expires(now)},
            ReturnValues="UPDATED_NEW",
        )["Attributes"]["turns"]
        self._table.put_item(
            Item={
                "pk": thread_id,
                "sk": f"turn#{int(seq):06d}",
                "message": message,
                "events": _pack_events(events),
                "created_at": str(now),
                "expires_at": self._expires(now),
            }
        )

    def get(self, thread_id: str, *, owner: str = OWNER) -> dict[str, Any] | None:
        meta = self._meta(thread_id, owner)
        if meta is None:
            return None
        items: list[dict[str, Any]] = []
        kwargs: dict[str, Any] = {
            "KeyConditionExpression": "pk = :pk AND begins_with(sk, :turn)",
            "ExpressionAttributeValues": {":pk": thread_id, ":turn": "turn#"},
            "ConsistentRead": True,
        }
        while True:
            page = self._table.query(**kwargs)
            items += page["Items"]
            if "LastEvaluatedKey" not in page:
                break
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        return {
            "id": thread_id,
            "title": meta["title"],
            "created_at": float(meta["created_at"]),
            "updated_at": float(meta["updated_at"]),
            "turns": [
                {"message": t["message"], "events": _unpack(t["events"])}
                for t in sorted(items, key=lambda t: str(t["sk"]))
                if self._live(t)
            ],
        }

    def delete(self, thread_id: str, *, owner: str = OWNER) -> bool:
        """Hide the thread. Its items stay until they expire."""
        mine = "#owner = :owner"
        if owner == OWNER:
            mine = f"({mine} OR attribute_not_exists(#owner))"
        try:
            self._table.update_item(
                Key={"pk": thread_id, "sk": THREAD},
                UpdateExpression="SET deleted_at = :now",
                ConditionExpression=(
                    f"attribute_exists(pk) AND attribute_not_exists(deleted_at) AND {mine}"
                ),
                ExpressionAttributeNames={"#owner": "owner"},  # OWNER is a reserved word
                ExpressionAttributeValues={":now": str(self._clock()), ":owner": owner},
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise
        return True

    def purge(self) -> int:
        """Nothing to do: DynamoDB's TTL removes expired items."""
        return 0


class DynamoSessionBackend(_Base):
    """The agent's model context per thread, so a conversation continues after a restart."""

    def load(self, session_id: str) -> Session | None:
        item = self._table.get_item(Key={"pk": session_id, "sk": SESSION}).get("Item")
        if item is None or not self._live(item):
            return None
        state = _unpack(item["state"])
        return Session(turns=state["turns"], evidence=set(state["evidence"]))

    def save(self, session_id: str, session: Session) -> None:
        now = self._clock()
        self._table.put_item(
            Item={
                "pk": session_id,
                "sk": SESSION,
                "state": _pack({"turns": session.turns, "evidence": sorted(session.evidence)}),
                "updated_at": str(now),
                "expires_at": self._expires(now),
            }
        )
