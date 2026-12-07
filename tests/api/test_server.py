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
    assert client.get("/api/threads/" + "s" * 32).status_code == 401
    assert client.delete("/api/threads/" + "s" * 32).status_code == 401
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


REVIEWER_CODE = "reviewer-code-0123456789"


def test_each_access_code_sees_only_its_own_threads(make_client: MakeClient) -> None:
    client = make_client(access_code=CODE, reviewer_access_code=REVIEWER_CODE)
    owner, reviewer = {"X-Access-Code": CODE}, {"X-Access-Code": REVIEWER_CODE}
    chat = {"message": "Unmet demand at SFO?"}

    started = client.post("/api/chat", json=chat, headers=reviewer)
    assert started.status_code == 200
    thread = started.headers["X-Session-Id"]
    assert client.get(f"/api/threads/{thread}", headers=reviewer).status_code == 200

    # The other code cannot read, continue or delete it: the thread looks unknown.
    assert client.get(f"/api/threads/{thread}", headers=owner).status_code == 404
    follow_up = {**chat, "session_id": thread}
    assert client.post("/api/chat", json=follow_up, headers=owner).status_code == 404
    assert client.delete(f"/api/threads/{thread}", headers=owner).status_code == 204
    assert client.get(f"/api/threads/{thread}", headers=reviewer).status_code == 200
    assert client.post("/api/chat", json=follow_up, headers=reviewer).status_code == 200


def test_the_log_names_the_label_never_the_code(
    make_client: MakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    client = make_client(access_code=CODE, reviewer_access_code=REVIEWER_CODE)
    with caplog.at_level("INFO", logger="airport_agent.api.security"):
        for _ in range(2):
            client.get("/api/snapshot", headers={"X-Access-Code": REVIEWER_CODE})
    lines = [r.getMessage() for r in caplog.records if r.name == "airport_agent.api.security"]
    assert lines == ["first request with the reviewer access code"]
    assert REVIEWER_CODE not in caplog.text


def test_short_reviewer_codes_refuse_to_start() -> None:
    with pytest.raises(ValueError, match="REVIEWER_ACCESS_CODE"):
        create_app(
            StubAgent, Settings(access_code=CODE, reviewer_access_code="short"), web_dist=None
        )


def test_rate_limits_use_the_balancer_address_only_when_trusted(make_client: MakeClient) -> None:
    trusted = make_client(rate_limit_per_minute=1, trust_proxy=True)
    first = {"X-Forwarded-For": "1.1.1.1, 10.0.0.1"}
    second = {"X-Forwarded-For": "1.1.1.1, 10.0.0.2"}
    assert trusted.get("/api/snapshot", headers=first).status_code != 429
    # Same forged first entry, different balancer-added last entry: a different client.
    assert trusted.get("/api/snapshot", headers=second).status_code != 429
    assert trusted.get("/api/snapshot", headers=first).status_code == 429

    untrusted = make_client(rate_limit_per_minute=1)
    assert untrusted.get("/api/snapshot", headers=first).status_code != 429
    assert untrusted.get("/api/snapshot", headers=second).status_code == 429  # header ignored


def test_security_headers_on_every_response(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_api_docs_only_without_an_access_code(make_client: MakeClient) -> None:
    assert make_client().get("/openapi.json").status_code == 200
    protected = make_client(access_code=CODE)
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert protected.get(path).status_code == 404
