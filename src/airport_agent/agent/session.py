"""Per-session conversation history, in memory, with a size cap.

History holds every input item of past turns (user messages, model messages, reasoning, function
calls and their outputs), so follow-up questions have full context. Tool outputs dominate the
size; when a session grows past its budget, the oldest outputs are replaced by a short marker
(the model can call the tool again), then the oldest turns are dropped. Trimming only happens
past the budget, so the prompt prefix, and with it the prompt cache, stays stable until then.
"""

from __future__ import annotations

import json
import threading
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

TRIMMED_OUTPUT = '{"trimmed":true,"note":"older tool output removed; call the tool again"}'
MAX_HISTORY_CHARS = 120_000  # roughly 30k tokens of history
MAX_TURNS = 20
MAX_SESSIONS = 500
MAX_EVIDENCE_NUMBERS = 20_000  # distinct numbers kept per session for grounding


def _size(item: dict[str, Any]) -> int:
    return len(json.dumps(item, separators=(",", ":"), ensure_ascii=False))


@dataclass
class Session:
    turns: list[list[dict[str, Any]]] = field(default_factory=list)
    # Numbers from this session's tool results and user messages, for the grounding check.
    # Only numbers are kept (not payloads), deduplicated and capped.
    evidence: set[float] = field(default_factory=set)

    @property
    def items(self) -> list[dict[str, Any]]:
        return [item for turn in self.turns for item in turn]

    def add_evidence(self, numbers: Iterable[float], *, cap: int = MAX_EVIDENCE_NUMBERS) -> None:
        """Remember numbers up to ``cap``. Past the cap new numbers are dropped, so later
        answers can only get more warnings, never fewer."""
        for number in numbers:
            if len(self.evidence) >= cap:
                return
            self.evidence.add(number)

    def add_turn(
        self,
        items: list[dict[str, Any]],
        *,
        max_chars: int = MAX_HISTORY_CHARS,
        max_turns: int = MAX_TURNS,
    ) -> None:
        self.turns.append(items)
        del self.turns[:-max_turns]
        self._trim(max_chars)

    def _trim(self, max_chars: int) -> None:
        total = sum(_size(item) for item in self.items)
        if total <= max_chars:
            return
        # 1) shrink the oldest tool outputs, keeping the latest turn intact
        for turn in self.turns[:-1]:
            for item in turn:
                if item.get("type") == "function_call_output" and item["output"] != TRIMMED_OUTPUT:
                    before = _size(item)
                    item["output"] = TRIMMED_OUTPUT
                    total -= before - _size(item)
                    if total <= max_chars:
                        return
        # 2) drop whole turns, oldest first, never the latest one
        while len(self.turns) > 1 and total > max_chars:
            total -= sum(_size(item) for item in self.turns.pop(0))


class SessionStore:
    """Thread-safe map of session id -> Session, evicting the least recently used."""

    def __init__(self, max_sessions: int = MAX_SESSIONS) -> None:
        self._sessions: OrderedDict[str, Session] = OrderedDict()
        self._lock = threading.Lock()
        self._max = max_sessions

    def get(self, session_id: str) -> Session:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                session = self._sessions[session_id] = Session()
                while len(self._sessions) > self._max:
                    self._sessions.popitem(last=False)
            else:
                self._sessions.move_to_end(session_id)
            return session

    def reset(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)

    def __len__(self) -> int:
        return len(self._sessions)
