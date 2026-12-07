"""A stopped answer must release its session at once, not when a timeout expires."""

from __future__ import annotations

import threading
from collections.abc import Generator

import anyio
import pytest

from airport_agent.api.app import close_when_done

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Turn:
    """A turn that yields events, optionally waits for a gate, and records how it ended."""

    def __init__(self, gate: threading.Event | None = None) -> None:
        self.gate = gate
        self.finished = threading.Event()  # set by the turn's finally: release and store ran

    def run(self) -> Generator[str]:
        try:
            yield "event: tool_call\n\n"
            if self.gate is not None:
                self.gate.wait(5)  # the model is still thinking
            yield "event: text\n\n"
            yield "event: final\n\n"
        finally:
            self.finished.set()


async def test_streams_every_event_then_finishes() -> None:
    turn = Turn()

    chunks = [chunk async for chunk in close_when_done(turn.run())]

    assert len(chunks) == 3
    assert turn.finished.is_set()


async def test_a_client_that_leaves_closes_the_turn() -> None:
    turn = Turn()
    stream = close_when_done(turn.run())

    assert await stream.__anext__() == "event: tool_call\n\n"
    await stream.aclose()  # what the server does when the client disconnects

    assert turn.finished.is_set()


async def test_cancelling_mid_step_closes_the_turn_once_the_step_returns() -> None:
    gate = threading.Event()
    turn = Turn(gate)

    async def consume() -> None:
        async for _ in close_when_done(turn.run()):
            pass

    async with anyio.create_task_group() as group:
        group.start_soon(consume)
        await anyio.sleep(0.05)  # the turn is now blocked inside its second step
        group.cancel_scope.cancel()  # the client pressed Stop
        gate.set()  # the model call returns

    assert turn.finished.wait(2)
