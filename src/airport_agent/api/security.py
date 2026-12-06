"""Access code, rate limits and server-issued session ids.

All state is in memory and per process: enough to protect a single-instance demo from casual
misuse, brute force and runaway LLM spend. A multi-instance deployment would move rate limiting
to the gateway and sessions to a shared store.
"""

from __future__ import annotations

import hmac
import secrets
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable

from fastapi import HTTPException, Request, status

ACCESS_CODE_HEADER = "X-Access-Code"
MIN_ACCESS_CODE_CHARS = 12
FAILED_CODES_PER_MINUTE = 5
SESSION_ID_PATTERN = r"^[A-Za-z0-9_-]{32,64}$"


def access_code_matches(request: Request, expected: str) -> bool:
    supplied = request.headers.get(ACCESS_CODE_HEADER, "")
    return hmac.compare_digest(supplied.encode(), expected.encode())


class RateLimiter:
    """Sliding one-minute window per client key. Thread-safe; state is per process."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_minute = per_minute
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _wait(self, hits: deque[float], now: float) -> float | None:
        while hits and now - hits[0] >= 60.0:
            hits.popleft()
        if len(hits) >= self.per_minute:
            return max(0.0, 60.0 - (now - hits[0]))
        return None

    def check(self, key: str) -> float | None:
        """Record a hit for `key`. Returns None if allowed, else seconds until a slot frees."""
        if self.per_minute <= 0:
            return None
        now = self._clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            wait = self._wait(hits, now)
            if wait is not None:
                return wait
            hits.append(now)
            if len(self._hits) > 10_000:  # bound memory: forget clients idle for a minute
                for k in [k for k, v in self._hits.items() if not v or now - v[-1] >= 60.0]:
                    del self._hits[k]
            return None

    def refund(self, key: str) -> None:
        """Take back the latest hit for `key`, e.g. a reserved failure slot that was not used."""
        with self._lock:
            hits = self._hits.get(key)
            if hits:
                hits.pop()


def too_many(wait: float) -> HTTPException:
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        "Too many requests; please wait a moment.",
        headers={"Retry-After": str(max(1, round(wait)))},
    )


class Guard:
    """Runs on every protected /api route: the request rate limit first, then the access code.
    Each code attempt reserves a slot in a stricter per-client failure limit before the compare,
    atomically, and a correct code gives the slot back; concurrent guesses cannot slip past."""

    def __init__(self, access_code: str | None, per_minute: int) -> None:
        if access_code is not None and len(access_code) < MIN_ACCESS_CODE_CHARS:
            raise ValueError(
                f"APP_ACCESS_CODE must be at least {MIN_ACCESS_CODE_CHARS} characters long."
            )
        self.access_code = access_code
        self.requests = RateLimiter(per_minute)
        self.failures = RateLimiter(FAILED_CODES_PER_MINUTE)

    def __call__(self, request: Request) -> None:
        key = client_key(request)
        wait = self.requests.check(key)
        if wait is not None:
            raise too_many(wait)
        if self.access_code is None:
            return
        wait = self.failures.check(key)
        if wait is not None:
            raise too_many(wait)
        if access_code_matches(request, self.access_code):
            self.failures.refund(key)
            return
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Access code required.")


class SessionRegistry:
    """Session ids are issued by the server (192 random bits) and only issued ids are accepted,
    so one client cannot read, continue or reset another client's conversation by guessing."""

    def __init__(self, max_sessions: int = 10_000) -> None:
        self._issued: OrderedDict[str, None] = OrderedDict()
        self._max = max_sessions
        self._lock = threading.Lock()

    def issue(self) -> str:
        session_id = secrets.token_urlsafe(24)
        with self._lock:
            self._issued[session_id] = None
            while len(self._issued) > self._max:  # evict the least recently used
                self._issued.popitem(last=False)
        return session_id

    def touch(self, session_id: str) -> bool:
        """True (and marks it recently used) if the server issued this id."""
        with self._lock:
            if session_id not in self._issued:
                return False
            self._issued.move_to_end(session_id)
            return True

    def forget(self, session_id: str) -> bool:
        with self._lock:
            if session_id not in self._issued:
                return False
            del self._issued[session_id]
            return True


def client_key(request: Request) -> str:
    """The direct peer address. Proxy headers are not trusted, since clients can forge them."""
    return request.client.host if request.client else "unknown"
