from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

from airport_agent.api.app import create_app
from airport_agent.api.security import (
    FAILED_CODES_PER_MINUTE,
    Guard,
    RateLimiter,
    SessionRegistry,
)
from airport_agent.api.settings import Settings
from tests.api.conftest import MakeClient, StubAgent

CHAT = {"message": "hello"}
CODE = "open-sesame-2026"


def test_health_reports_optional_features(make_client: MakeClient) -> None:
    body = make_client(openai_api_key="k", elevenlabs_api_key="k", access_code=CODE).get(
        "/api/health"
    )
    assert body.status_code == 200
    assert body.json()["access_code_required"] is True
    assert body.json()["voice"] == {"transcribe": True, "speak": False}  # no voice id


def test_access_code_guards_every_api_route_but_health(make_client: MakeClient) -> None:
    client = make_client(access_code=CODE)
    assert client.post("/api/chat", json=CHAT).status_code == 401
    assert client.post("/api/reset", json={"session_id": "s" * 32}).status_code == 401
    assert client.get("/api/snapshot").status_code == 401
    right = {"X-Access-Code": CODE}
    assert client.post("/api/chat", json=CHAT, headers=right).status_code == 200


def test_wrong_access_codes_are_throttled(make_client: MakeClient) -> None:
    client = make_client(access_code=CODE, rate_limit_per_minute=100)
    wrong = {"X-Access-Code": "not-the-code-at-all"}
    for _ in range(5):
        assert client.get("/api/snapshot", headers=wrong).status_code == 401
    locked = client.get("/api/snapshot", headers={"X-Access-Code": CODE})
    assert locked.status_code == 429  # even the right code waits out the lockout
    assert "retry-after" in locked.headers


def test_concurrent_wrong_codes_never_exceed_the_failure_limit() -> None:
    guard = Guard(CODE, per_minute=0)
    scope = {
        "type": "http",
        "headers": [(b"x-access-code", b"not-the-code-at-all")],
        "client": ("203.0.113.9", 1),
    }

    def attempt(_: int) -> int:
        try:
            guard(Request(scope))
        except HTTPException as exc:
            return exc.status_code
        return 200

    with ThreadPoolExecutor(max_workers=16) as pool:
        statuses = list(pool.map(attempt, range(200)))
    assert statuses.count(401) == FAILED_CODES_PER_MINUTE
    assert statuses.count(429) == 200 - FAILED_CODES_PER_MINUTE


def test_correct_codes_do_not_use_up_failure_slots(make_client: MakeClient) -> None:
    client = make_client(access_code=CODE, rate_limit_per_minute=100)
    for _ in range(10):
        assert client.get("/api/snapshot", headers={"X-Access-Code": CODE}).status_code != 429
    wrong = {"X-Access-Code": "not-the-code-at-all"}
    assert client.get("/api/snapshot", headers=wrong).status_code == 401


def test_rate_limit_runs_before_the_access_check(make_client: MakeClient) -> None:
    client = make_client(access_code=CODE, rate_limit_per_minute=1)
    assert client.get("/api/snapshot").status_code == 401
    assert client.get("/api/snapshot").status_code == 429


def test_short_access_codes_refuse_to_start() -> None:
    with pytest.raises(ValueError, match="at least 12"):
        create_app(StubAgent, Settings(access_code="1234"), web_dist=None)


def test_rate_limit_returns_429_with_retry_after(make_client: MakeClient) -> None:
    client = make_client(rate_limit_per_minute=2)
    for _ in range(2):
        assert client.post("/api/chat", json=CHAT).status_code == 200
    blocked = client.post("/api/chat", json=CHAT)
    assert blocked.status_code == 429
    assert 1 <= int(blocked.headers["retry-after"]) <= 60
    assert client.get("/api/health").status_code == 200  # health is never limited


def test_rate_limiter_window_slides() -> None:
    now = [0.0]
    limiter = RateLimiter(2, clock=lambda: now[0])
    assert limiter.check("a") is None
    now[0] = 30.0
    assert limiter.check("a") is None
    assert limiter.check("a") == pytest.approx(30.0)
    assert limiter.check("b") is None  # per client
    now[0] = 60.0
    assert limiter.check("a") is None  # the first hit left the window
    assert RateLimiter(0).check("a") is None  # 0 disables the limit
    limiter.refund("a")
    assert limiter.check("a") is None  # the refunded slot is free again


def test_snapshot_returns_the_manifest(
    client: TestClient, snapshot_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AIRPORT_AGENT_DATA_DIR", str(snapshot_dir.parent))
    body = client.get("/api/snapshot").json()
    assert "built_at" in body
    assert {t["table"] for t in body["tables"]} >= {"t100_airport_month", "airports"}


def test_snapshot_missing_is_404(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AIRPORT_AGENT_DATA_DIR", str(tmp_path))
    assert client.get("/api/snapshot").status_code == 404


def test_serves_the_built_web_ui(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<!doctype html><title>Airport agent</title>")
    client = TestClient(create_app(StubAgent, Settings(), web_dist=tmp_path))
    assert "Airport agent" in client.get("/").text
    assert client.get("/api/health").status_code == 200


def test_settings_read_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ACCESS_CODE", " code ")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "5")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "")
    settings = Settings.from_env()
    assert settings.access_code == "code"
    assert settings.rate_limit_per_minute == 5
    assert settings.elevenlabs_api_key is None


def test_session_registry_evicts_the_least_recently_used() -> None:
    registry = SessionRegistry(max_sessions=2)
    a, b = registry.issue(), registry.issue()
    assert registry.touch(a)  # a is now the most recent
    c = registry.issue()
    assert registry.touch(a) and registry.touch(c)
    assert not registry.touch(b)
    assert registry.forget(a) and not registry.forget(a)
