"""Test overlong response module."""

import asyncio
import sys
import time

import pytest

from baton.providers.acp.rpc import ResponseLineTooLarge, RpcConnection
from baton.providers.acp.transport import AgentTransport


class FakeTransport:
    """Fake Transport."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.stopped = 0
        self.stderr_tail: list[str] = []

    async def start(self) -> None: ...

    async def send(self, message: dict) -> None:
        self.sent.append(message)

    async def stop(self) -> None:
        self.stopped += 1


async def make_rpc_with_pending() -> tuple[RpcConnection, FakeTransport, asyncio.Future]:
    """Make rpc with pending."""
    transport = FakeTransport()
    rpc = RpcConnection(
        transport=transport,
        notification_handler=lambda method, params: None,
        server_request_handler=None,
    )
    task = asyncio.create_task(rpc.request("thread/resume", {"threadId": "t1"}))
    await asyncio.sleep(0)
    return rpc, transport, task


@pytest.mark.asyncio
async def test_overlong_line_fails_pending_request_and_stops_transport() -> None:
    """Test that overlong line fails pending request and stops transport."""
    rpc, transport, task = await make_rpc_with_pending()
    rpc.handle_overlong_line(16 * 1024 * 1024)

    with pytest.raises(ResponseLineTooLarge):
        await task
    assert transport.stopped == 1

    rpc.handle_message({"id": 1, "result": {}})


@pytest.mark.asyncio
async def test_overlong_line_error_message_names_limit_and_effect() -> None:
    """Test that overlong line error message names limit and effect."""
    rpc, _transport, task = await make_rpc_with_pending()
    rpc.handle_overlong_line(16777216)
    with pytest.raises(ResponseLineTooLarge) as excinfo:
        await task
    message = str(excinfo.value)
    assert "16777216" in message
    assert "dropped" in message
    assert "pending" in message


@pytest.mark.asyncio
async def test_overlong_line_without_pending_requests_keeps_connection() -> None:
    """Test that overlong line without pending requests keeps connection."""
    transport = FakeTransport()
    rpc = RpcConnection(
        transport=transport,
        notification_handler=lambda method, params: None,
        server_request_handler=None,
    )
    rpc.handle_overlong_line(16 * 1024 * 1024)
    assert transport.stopped == 0
    assert rpc.closed is False

    task = asyncio.create_task(rpc.request("m", {}))
    await asyncio.sleep(0)
    rpc.handle_message({"id": 1, "result": {"ok": True}})
    assert await task == {"ok": True}


@pytest.mark.asyncio
async def test_overlong_line_is_idempotent_after_close() -> None:
    """Test that overlong line is idempotent after close."""
    rpc, transport, task = await make_rpc_with_pending()
    rpc.handle_overlong_line(16 * 1024 * 1024)
    with pytest.raises(ResponseLineTooLarge):
        await task
    first_stop = transport.stopped
    rpc.handle_overlong_line(16 * 1024 * 1024)
    rpc.handle_overlong_line(16 * 1024 * 1024)
    assert transport.stopped == first_stop


@pytest.mark.asyncio
async def test_overlong_response_fails_the_waiting_request_end_to_end() -> None:
    """Test that overlong response fails the waiting request end to end."""
    lines: list[dict] = []
    exited: list[int | None] = []

    script = (
        "import sys, json, time; "
        "line = sys.stdin.readline(); "
        "req = json.loads(line); "
        "w = sys.stdout.write; "
        "w(json.dumps({'id': req['id'], 'result': {'history': 'x' * (17 * 1024 * 1024)}}) + chr(10));"
        "w(json.dumps({'id': req['id'], 'result': {'late': True}}) + chr(10));"
        "sys.stdout.flush(); "
        "time.sleep(60)"
    )
    transport = AgentTransport(
        command=sys.executable,
        args=["-c", script],
        cwd=".",
        on_line=lines.append,
        on_malformed=lambda raw: None,
        on_exit=exited.append,
        on_overlong=lambda limit: rpc.handle_overlong_line(limit),
    )
    rpc = RpcConnection(
        transport=transport,
        notification_handler=lambda method, params: None,
        server_request_handler=None,
    )
    await rpc.start()
    started = time.monotonic()
    with pytest.raises(ResponseLineTooLarge):
        await asyncio.wait_for(rpc.request("thread/resume", {"threadId": "t1"}), timeout=30)

    assert time.monotonic() - started < 20
    await transport.stop()
