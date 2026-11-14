"""Pre-run guard tests (Issue #229): establish + wait_prompt under cancel race and deadline.

Background: an agent process that stays alive but never answers leaves
open_session awaiting an RPC reply forever; session_started never goes up, the
server never sends the prompt, and the turn shows running indefinitely. The
guard bounds the whole pre-run phase and makes a cancel interruptible.
"""

import asyncio

import pytest

from baton.app import (
    _guarded_pre_run,
    _PreRunCancelled,
    _PreRunTimedOut,
)
from baton.events import make_event
from baton.providers.acp.rpc import RpcError
from baton.providers.base import TurnContext
from baton.turn import TurnRunner, TurnState

CTX = TurnContext(session_id="cs_1", provider="fake")
INSTANCE = "baton@test/000001"


class FakeChannel:
    """Minimal channel double: records sent frames (event and raw paths)."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.on_command = None

    async def connect_and_attach(self) -> dict:
        return {"cmd": "attach_ack", "protocol": 1}

    async def send_event_frame(self, frame: dict) -> None:
        self.sent.append(frame)

    async def send_raw(self, frame: dict) -> None:
        self.sent.append(frame)

    async def close(self) -> None:
        return None


def _runner() -> tuple[TurnRunner, FakeChannel]:
    channel = FakeChannel()
    runner = TurnRunner(channel=channel, ctx=CTX, baton_instance=INSTANCE)
    runner.state = TurnState.ATTACHED  # establish requires ATTACHED
    return runner, channel


async def _events_ok():
    """A minimal establish stream: one session_started event, then done."""
    yield make_event(
        "session_started",
        {"agent_session_id": "a1", "fidelity": "full", "capabilities": "", "resumed": "new"},
        ctx_session_id="cs_1",
        provider="fake",
        baton_instance=INSTANCE,
    )


async def _inject_prompt(runner: TurnRunner, delay: float = 0.02) -> None:
    """Deliver a valid prompt command after a short delay (wait_prompt consumes it)."""
    await asyncio.sleep(delay)
    runner.handle_command(
        {
            "cmd": "prompt",
            "cmd_id": "c1",
            "session_id": "cs_1",
            "prompt": [{"type": "text", "text": "hi"}],
        }
    )


@pytest.mark.asyncio
async def test_guard_returns_blocks_on_normal_completion() -> None:
    """Normal path: establish completes, the prompt arrives, the guard returns its blocks."""
    runner, _channel = _runner()
    injector = asyncio.get_running_loop().create_task(_inject_prompt(runner))
    cmd_id, blocks = await _guarded_pre_run(runner, _events_ok())
    injector.cancel()
    assert cmd_id == "c1"
    assert blocks == [{"type": "text", "text": "hi"}]


@pytest.mark.asyncio
async def test_guard_cancel_interrupts_stuck_establish() -> None:
    """A cancel during a stuck establish interrupts the coroutine and raises _PreRunCancelled."""
    runner, _channel = _runner()
    trace: list[str] = []

    async def stuck_events():
        trace.append("entered")
        try:
            await asyncio.sleep(3600)
            yield make_event(  # pragma: no cover - never reached
                "error",
                {"code": "x", "message": "unreachable"},
                ctx_session_id="cs_1",
                provider="fake",
                baton_instance=INSTANCE,
            )
        finally:
            trace.append("cancelled")

    async def cancel_soon() -> None:
        await asyncio.sleep(0.02)
        runner.request_cancel()

    canceller = asyncio.get_running_loop().create_task(cancel_soon())
    with pytest.raises(_PreRunCancelled):
        await _guarded_pre_run(runner, stuck_events())
    await canceller
    # The stuck coroutine was actually cancelled (provider cleanup runs on this signal)
    assert trace == ["entered", "cancelled"]


@pytest.mark.asyncio
async def test_guard_times_out_when_agent_stays_silent(monkeypatch) -> None:
    """No cancel and no progress: the deadline raises _PreRunTimedOut."""
    import baton.app as app_module

    monkeypatch.setattr(app_module, "ESTABLISH_TIMEOUT_SECONDS", 0.05)
    runner, _channel = _runner()

    async def stuck_events():
        await asyncio.sleep(3600)
        yield make_event(  # pragma: no cover - never reached
            "error",
            {"code": "x", "message": "unreachable"},
            ctx_session_id="cs_1",
            provider="fake",
            baton_instance=INSTANCE,
        )

    with pytest.raises(_PreRunTimedOut):
        await _guarded_pre_run(runner, stuck_events())


@pytest.mark.asyncio
async def test_guard_propagates_agent_errors() -> None:
    """An agent error (RpcError) surfaces as-is; the guard does not swallow it."""

    async def failing_events():
        raise RpcError(code=-1, message="agent boom")
        yield  # pragma: no cover - makes this an async generator

    runner, _channel = _runner()
    with pytest.raises(RpcError, match="agent boom"):
        await _guarded_pre_run(runner, failing_events())


@pytest.mark.asyncio
async def test_abort_cancelled_sends_raw_turn_finished() -> None:
    """abort_cancelled reports turn_finished(cancelled) over the raw channel."""
    runner, channel = _runner()
    await runner.abort_cancelled()
    frames = channel.sent
    assert len(frames) == 1
    assert frames[0]["event"] == "turn_finished"
    assert frames[0]["data"]["stop_reason"] == "cancelled"


@pytest.mark.asyncio
async def test_abort_startup_timeout_sends_error_and_finished() -> None:
    """abort_startup_timeout reports error(startup_timeout) + turn_finished(error)."""
    runner, channel = _runner()
    await runner.abort_startup_timeout(3.0)
    assert len(channel.sent) == 2
    error, finished = channel.sent
    assert error["event"] == "error"
    assert error["data"]["code"] == "startup_timeout"
    assert "3s" in error["data"]["message"]
    assert finished["event"] == "turn_finished"
    assert finished["data"]["stop_reason"] == "error"
