"""Access code and rate limits. (Conversation ids are issued by api.threads.)

All state is in memory and per process: enough to protect a single-instance demo from casual
misuse, brute force and runaway LLM spend. A multi-instance deployment would move rate limiting
to the gateway.
"""

from __future__ import annotations

import hmac
import logging
import threading
import time
from collections import deque
from collections.abc import Callable

from fastapi import HTTPException, Request, status

from airport_agent.api.threads import OWNER

logger = logging.getLogger(__name__)

ACCESS_CODE_HEADER = "X-Access-Code"
MIN_ACCESS_CODE_CHARS = 12
FAILED_CODES_PER_MINUTE = 5
SESSION_ID_PATTERN = r"^[A-Za-z0-9_-]{32,64}$"
REVIEWER = "reviewer"


def user_of(request: Request) -> str:
    """The access label the guard matched for this request; threads are kept per label."""
    return str(getattr(request.state, "user", OWNER))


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

    def __init__(
        self,
        access_code: str | None,
        per_minute: int,
        reviewer_code: str | None = None,
        trust_proxy: bool = False,
    ) -> None:
        # Each code has a label; the log records which label was used, never the code. A second
        # code lets the people reviewing the demo be given, and later lose, their own access.
        self.codes = {
            label: code
            for label, code in ((OWNER, access_code), (REVIEWER, reviewer_code))
            if code is not None
        }
        for label, code in self.codes.items():
            if len(code) < MIN_ACCESS_CODE_CHARS:
                name = "APP_ACCESS_CODE" if label == OWNER else "REVIEWER_ACCESS_CODE"
                raise ValueError(
                    f"{name} must be at least {MIN_ACCESS_CODE_CHARS} characters long."
                )
        self.seen: set[str] = set()  # labels already logged once
        self.trust_proxy = trust_proxy
        self.requests = RateLimiter(per_minute)
        self.failures = RateLimiter(FAILED_CODES_PER_MINUTE)

    def __call__(self, request: Request) -> None:
        key = client_key(request, self.trust_proxy)
        wait = self.requests.check(key)
        if wait is not None:
            raise too_many(wait)
        if not self.codes:
            request.state.user = OWNER  # no codes: one user, as before
            return
        wait = self.failures.check(key)
        if wait is not None:
            raise too_many(wait)
        # Compare against every code (no early exit), so timing does not tell which one matched.
        matched = [
            label for label, code in self.codes.items() if access_code_matches(request, code)
        ]
        if matched:
            self.failures.refund(key)
            request.state.user = matched[0]
            if matched[0] not in self.seen:
                self.seen.add(matched[0])
                logger.info("first request with the %s access code", matched[0])
            return
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Access code required.")


def client_key(request: Request, trust_proxy: bool = False) -> str:
    """The client's address, for rate limits.

    By default the direct peer. Behind a load balancer the peer is the balancer itself, so every
    user would share one limit: with `trust_proxy` the last X-Forwarded-For entry is used, the
    one the balancer appended. Earlier entries are ignored because a client can forge them. Only
    enable it when a proxy you control always sets the header (TRUST_PROXY).
    """
    if trust_proxy:
        forwarded = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",")]
        if forwarded and forwarded[-1]:
            return forwarded[-1]
    return request.client.host if request.client else "unknown"
