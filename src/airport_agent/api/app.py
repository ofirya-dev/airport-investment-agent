"""FastAPI app: streaming chat over SSE, snapshot provenance and the built web UI.

    uvicorn airport_agent.api.app:app          # or: make serve

Routes (every /api route except health is rate limited per client and, when APP_ACCESS_CODE is
set, needs the X-Access-Code header). An optional REVIEWER_ACCESS_CODE is a second user: each code
sees only the threads it created; another code's thread answers as unknown (404).
    POST /api/chat       {session_id?, message} -> text/event-stream, one AgentEvent per
                         `data:` line. Omit session_id to start a conversation (a thread): the
                         server issues its id in the X-Session-Id response header. Ids it did not
                         issue, or of deleted threads, get 404. Threads answer independently, so
                         several can stream at once.
    GET  /api/threads/{id}                     -> a conversation's turns, to reopen it (404 if
                                                  unknown or deleted)
    DELETE /api/threads/{id}                   -> hide a conversation (kept until retention ends)
    GET  /api/health                           -> liveness and which optional features are on
    GET  /api/snapshot                         -> the data snapshot manifest (sources, periods)
    POST /api/voice/transcribe  multipart `audio` -> {text}     (OpenAI speech-to-text)
    POST /api/voice/speak       {text}            -> audio/mpeg (ElevenLabs; 501 when not set up)

Voice routes call paid APIs, so they also have a tighter per-client limit and a shared daily
budget (characters of speech, number of transcriptions). Past either they return 429 with
Retry-After; the UI then falls back to the browser's own voice. Repeated text is served from a
small in-memory cache and costs nothing.
"""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
from collections.abc import AsyncGenerator, Generator
from pathlib import Path
from typing import Annotated, Any

import anyio
from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    File,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi import (
    Path as PathParam,
)
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from airport_agent import __version__
from airport_agent.api.agent_port import AgentFactory, ChatAgent, default_agent_factory
from airport_agent.api.security import (
    SESSION_ID_PATTERN,
    Guard,
    RateLimiter,
    client_key,
    too_many,
    user_of,
)
from airport_agent.api.settings import Settings
from airport_agent.api.threads import Threads, ThreadStore
from airport_agent.api.voice import (
    MAX_AUDIO_BYTES,
    MAX_SPEAK_CHARS,
    DailyBudget,
    SpeechCache,
    VoiceError,
    synthesize,
    transcribe,
)
from airport_agent.config import data_dir

logger = logging.getLogger(__name__)

MAX_MESSAGE_CHARS = 2_000
SESSION_HEADER = "X-Session-Id"
TERMINAL_EVENTS = frozenset({"final", "error"})
BUSY_TIMEOUT_S = 300.0
WEB_DIST = Path(__file__).resolve().parents[3] / "web" / "dist"


ThreadId = Annotated[str, PathParam(pattern=SESSION_ID_PATTERN)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ChatRequest(_Strict):
    session_id: str | None = Field(default=None, pattern=SESSION_ID_PATTERN)
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)


class SpeakRequest(_Strict):
    text: str = Field(min_length=1, max_length=MAX_SPEAK_CHARS)


SECURITY_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"permissions-policy", b"microphone=(self), camera=(), geolocation=()"),
    (b"strict-transport-security", b"max-age=31536000"),
    (
        b"content-security-policy",
        b"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        b"img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; "
        b"object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
    ),
]


class _SecurityHeaders:
    """Adds browser security headers to every HTTP response. Pure ASGI, so streamed (SSE)
    answers pass through unbuffered. Inline styles are allowed because React sets style
    attributes; scripts load only from this origin."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                names = {name for name, _ in message.get("headers", [])}
                extra = [(n, v) for n, v in SECURITY_HEADERS if n not in names]
                message["headers"] = [*message.get("headers", []), *extra]
            await send(message)

        await self.app(scope, receive, with_headers)


class _UploadLimit:
    """Refuses oversized audio uploads from the Content-Length header, before the multipart body
    is read or spooled to disk (FastAPI parses form bodies before any dependency runs)."""

    def __init__(self, app: ASGIApp, path: str, max_bytes: int) -> None:
        self.app, self.path, self.max_bytes = app, path, max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] == self.path:
            length = dict(scope["headers"]).get(b"content-length", b"")
            error = None
            if not length:
                error = (status.HTTP_411_LENGTH_REQUIRED, "Content-Length required.")
            elif not length.isdigit() or int(length) > self.max_bytes:
                error = (status.HTTP_413_CONTENT_TOO_LARGE, "Audio is too large.")
            if error:
                await JSONResponse({"detail": error[1]}, error[0])(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, separators=(',', ':'))}\n\n"


class _AgentHolder:
    """Builds the agent on first use, so the server starts (and serves health, snapshot and the
    UI) even when the LLM is not configured. Also refuses overlapping turns in one session."""

    def __init__(self, factory: AgentFactory) -> None:
        self._factory = factory
        self._agent: ChatAgent | None = None
        self._lock = threading.Lock()
        self._busy: dict[str, float] = {}

    def get(self) -> ChatAgent:
        with self._lock:
            if self._agent is None:
                try:
                    self._agent = self._factory()
                except Exception as exc:
                    # ConfigError messages name the missing setting; anything else stays generic.
                    known = type(exc).__name__ == "ConfigError"
                    logger.warning("agent unavailable: %s", type(exc).__name__)
                    detail = str(exc) if known else "The chat agent could not be started."
                    raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail) from exc
            return self._agent

    def claim(self, session_id: str) -> bool:
        """Mark a session as answering. A claim older than BUSY_TIMEOUT_S is treated as stale (a
        stream that never started, e.g. the client left before the first byte)."""
        now = time.monotonic()
        with self._lock:
            since = self._busy.get(session_id)
            if since is not None and now - since < BUSY_TIMEOUT_S:
                return False
            self._busy[session_id] = now
            return True

    def release(self, session_id: str) -> None:
        with self._lock:
            self._busy.pop(session_id, None)


def open_threads(settings: Settings) -> Threads:
    """DynamoDB when THREADS_TABLE is set (hosts without a persistent disk), else SQLite."""
    if settings.threads_table:
        from airport_agent.dynamo import DynamoThreadStore  # boto3 only when it is used

        return DynamoThreadStore(settings.threads_table)
    return ThreadStore(settings.threads_db)


async def close_when_done(turn: Generator[str]) -> AsyncGenerator[str]:
    """Stream a turn's events, and close the turn however the stream ends.

    The turn is a blocking generator, so each step runs in a worker thread. When the client
    disconnects (the Stop button), the server cancels this stream; without an explicit close the
    turn would stay suspended, holding its session's busy claim and never saving the partial turn.
    Closing it runs the turn's ``finally`` (release, store) and stops the model call.
    """
    try:
        while (chunk := await anyio.to_thread.run_sync(next, turn, None)) is not None:
            yield chunk
    finally:
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(turn.close)


class _StderrHandler(logging.StreamHandler):  # type: ignore[type-arg]
    """Writes to whatever sys.stderr is when a line is emitted, not when the app started."""

    @property
    def stream(self) -> Any:
        return sys.stderr

    @stream.setter
    def stream(self, _value: Any) -> None:
        pass


def configure_logging() -> None:
    """Send the app's own INFO lines (one trace line per turn, turn outcomes) to stderr.

    Under uvicorn nothing configures the `airport_agent` loggers, so without this their INFO
    lines were dropped. Idempotent: a second call adds no second handler.
    """
    log = logging.getLogger("airport_agent")
    if not any(getattr(h, "_airport_agent", False) for h in log.handlers):
        handler = _StderrHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
        handler._airport_agent = True  # type: ignore[attr-defined]
        log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False


def create_app(
    agent_factory: AgentFactory = default_agent_factory,
    settings: Settings | None = None,
    web_dist: Path | None = WEB_DIST,
) -> FastAPI:
    configure_logging()
    settings = settings or Settings.from_env()
    holder = _AgentHolder(agent_factory)
    threads = open_threads(settings)
    guard = Guard(
        settings.access_code,
        settings.rate_limit_per_minute,
        settings.reviewer_access_code,
        trust_proxy=settings.trust_proxy,
    )
    voice_limit = RateLimiter(settings.voice_per_minute)
    speech_budget = DailyBudget(settings.speak_chars_per_day)
    transcription_budget = DailyBudget(settings.transcriptions_per_day)
    speech_cache = SpeechCache()

    def voice_rate(request: Request) -> None:
        wait = voice_limit.check(client_key(request, settings.trust_proxy))
        if wait is not None:
            raise too_many(wait)

    def budget_spent(budget: DailyBudget, what: str) -> HTTPException:
        logger.info("voice daily budget reached: %s", what)
        return HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Today's {what} allowance on this demo is used up; it resets at midnight UTC.",
            headers={"Retry-After": str(budget.seconds_to_reset())},
        )

    # The interactive API docs describe every route; they are served only when no access code
    # is set (local development), so a deployed instance does not publish its API map.
    docs = not (settings.access_code or settings.reviewer_access_code)
    app = FastAPI(
        title="Airport investment agent",
        version=__version__,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    public = APIRouter(prefix="/api")
    api = APIRouter(prefix="/api", dependencies=[Depends(guard)])

    @public.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "access_code_required": bool(guard.codes),
            "voice": {"transcribe": settings.can_transcribe, "speak": settings.can_speak},
        }

    @api.get("/snapshot")
    def snapshot() -> JSONResponse:
        manifest = data_dir() / "snapshot" / "manifest.json"
        if not manifest.is_file():
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No data snapshot; run `make refresh`.")
        return JSONResponse(json.loads(manifest.read_text(encoding="utf-8")))

    @api.post("/chat")
    def chat(body: ChatRequest, request: Request) -> StreamingResponse:
        user = user_of(request)
        if body.session_id is not None and not threads.is_open(body.session_id, owner=user):
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, "Unknown or deleted conversation; start a new one."
            )
        agent = holder.get()
        session_id = body.session_id or threads.create(body.message, owner=user)
        if not holder.claim(session_id):
            raise HTTPException(status.HTTP_409_CONFLICT, "This conversation is still answering.")

        def stream() -> Generator[str]:
            started, events, outcome = time.perf_counter(), 0, "incomplete"
            kept: list[dict[str, Any]] = []  # the turn as stored: everything but text deltas

            def send(payload: dict[str, Any]) -> str:
                if payload.get("type") != "text_delta":
                    kept.append(payload)
                return _sse(payload)

            try:
                for event in agent.run(session_id, body.message):
                    payload = event.model_dump(mode="json")
                    events += 1
                    yield send(payload)
                    if payload.get("type") in TERMINAL_EVENTS:
                        outcome = str(payload["type"])
                        return
                yield send({"type": "error", "message": "The agent stopped without an answer."})
            except Exception:
                logger.exception("agent turn failed")
                outcome = "exception"
                yield send({"type": "error", "message": "The agent failed; please try again."})
            finally:
                holder.release(session_id)
                # Also runs when the client disconnects mid-answer: the partial turn is kept.
                try:
                    threads.add_turn(session_id, body.message, kept)
                except Exception:
                    logger.exception("could not store the turn")
                # Counts and timings only: no user text in logs.
                logger.info(
                    "chat turn outcome=%s events=%d latency_ms=%d",
                    outcome,
                    events,
                    (time.perf_counter() - started) * 1000,
                )

        return StreamingResponse(
            close_when_done(stream()),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                SESSION_HEADER: session_id,
            },
        )

    @api.get("/threads/{thread_id}")
    def get_thread(thread_id: ThreadId, request: Request) -> dict[str, Any]:
        thread = threads.get(thread_id, owner=user_of(request))
        if thread is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown or deleted conversation.")
        return thread

    @api.delete("/threads/{thread_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_thread(thread_id: ThreadId, request: Request) -> None:
        # Unknown ids, and other users' threads, are a silent no-op: delete cannot probe.
        threads.delete(thread_id, owner=user_of(request))

    @api.post("/voice/transcribe", dependencies=[Depends(voice_rate)])
    async def voice_transcribe(audio: UploadFile = File(...)) -> dict[str, str]:  # noqa: B008
        data = await audio.read(MAX_AUDIO_BYTES + 1)
        if len(data) > MAX_AUDIO_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Audio is too large.")
        if not data:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The recording is empty.")
        if not settings.can_transcribe:
            raise HTTPException(
                status.HTTP_501_NOT_IMPLEMENTED, "Speech-to-text is not configured on this server."
            )
        if not transcription_budget.spend(1):
            raise budget_spent(transcription_budget, "voice input")
        try:
            return {"text": await transcribe(settings, data, audio.content_type)}
        except VoiceError as exc:
            if not exc.sent:  # a timeout or provider error may still have been billed
                transcription_budget.refund(1)
            raise HTTPException(exc.status_code, exc.message) from exc

    @api.post("/voice/speak", response_class=Response, dependencies=[Depends(voice_rate)])
    async def voice_speak(body: SpeakRequest) -> Response:
        headers = {"Cache-Control": "no-store"}
        if not settings.can_speak:
            raise HTTPException(
                status.HTTP_501_NOT_IMPLEMENTED, "Text-to-speech is not configured on this server."
            )
        cached = speech_cache.get(body.text)
        if cached is not None:
            return Response(cached, media_type="audio/mpeg", headers=headers)
        if not speech_budget.spend(len(body.text)):
            raise budget_spent(speech_budget, "spoken-answer")
        try:
            audio = await synthesize(settings, body.text)
        except VoiceError as exc:
            if not exc.sent:
                speech_budget.refund(len(body.text))
            raise HTTPException(exc.status_code, exc.message) from exc
        speech_cache.put(body.text, audio)
        return Response(audio, media_type="audio/mpeg", headers=headers)

    app.add_middleware(
        _UploadLimit, path="/api/voice/transcribe", max_bytes=MAX_AUDIO_BYTES + 64 * 1024
    )
    app.add_middleware(_SecurityHeaders)
    app.include_router(public)
    app.include_router(api)
    if web_dist is not None and (web_dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=web_dist, html=True), name="web")
    return app


app = create_app()
