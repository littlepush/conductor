"""Unit tests for JobRunner waiting for the event stream to drain before exit-code reconciliation.

Background: baton reports turn_finished over the WebSocket, and podium writes the stop_reason into the
context only when the event arrives. Observing the process exit does not mean the event has been handled,
so reconciliation must wait for the event stream to drain (the connection to detach); otherwise
"not yet processed" is mistaken for "absent".

Covers: the connection is detached while waiting (the wait ends) / baton never connected at all (the wait
is skipped) / the connection is never detached (returns at the cap, so reconciliation is not stuck) /
an old connection closing on reconnect does not end the wait early.
"""

from __future__ import annotations

import asyncio
import time

import pytest
import pytest_asyncio

from podium.bus import Bus
from podium.conductor.jobs import JobRunner
from podium.db import Database
from podium.ids import now_ts
from podium.store import Store
from podium.turn_manager import ActiveTurn, TurnManager


@pytest_asyncio.fixture
async def store(tmp_path):
    """Storage (closed at test end so the aiosqlite worker thread does not hold the process)."""
    db = Database(tmp_path / "jobs.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


@pytest_asyncio.fixture
async def runner(store) -> JobRunner:
    """JobRunner (this test group only exercises the wait-for-drain step)."""
    return JobRunner(store=store, bus=Bus(), baton_exec="baton")


def make_ctx(connection) -> ActiveTurn:
    """An in-flight context carrying only a connection (the other fields are irrelevant to this test group)."""
    return ActiveTurn(
        turn_id="tn_x",
        session_id="cs_x",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[],
        token="tk",
        created_at=now_ts(),
        connection=connection,
    )


@pytest.mark.asyncio
async def test_wait_returns_when_connection_detached(runner) -> None:
    """The connection is detached while waiting: the wait ends (every frame on this connection has been handled)."""
    ctx = make_ctx(connection=object())

    async def detach_later() -> None:
        await asyncio.sleep(0.05)
        ctx.connection = None

    detacher = asyncio.get_running_loop().create_task(detach_later())
    started = time.monotonic()
    await runner._wait_event_stream_drained(ctx, timeout=2.0)  # noqa: SLF001 - unit-test wiring
    elapsed = time.monotonic() - started
    await detacher
    assert ctx.connection is None
    assert elapsed < 1.0


@pytest.mark.asyncio
async def test_wait_skips_when_never_connected(runner) -> None:
    """baton never connected at all: no connection in the context, the wait is skipped."""
    ctx = make_ctx(connection=None)
    started = time.monotonic()
    await runner._wait_event_stream_drained(ctx, timeout=2.0)  # noqa: SLF001 - unit-test wiring
    assert time.monotonic() - started < 0.1


@pytest.mark.asyncio
async def test_wait_gives_up_after_timeout(runner) -> None:
    """The connection is never detached: returns at the cap, so exit-code reconciliation is not stuck."""
    ctx = make_ctx(connection=object())
    started = time.monotonic()
    await runner._wait_event_stream_drained(ctx, timeout=0.2)  # noqa: SLF001 - unit-test wiring
    elapsed = time.monotonic() - started
    assert 0.2 <= elapsed < 1.0


@pytest.mark.asyncio
async def test_wait_survives_old_connection_detach_on_reconnect(runner, store) -> None:
    """An old connection closing on reconnect does not end the wait early: the wait follows the new connection.

    A reconnect swaps ctx.connection for the new connection; when the old connection later detaches,
    the detach must recognize whether it is the currently registered one (the identity check inside
    detach_connection) and must not clear the new connection's registration. If it did, the wait would
    end early and the frames not yet processed on the new connection would be missed, and the exit-code
    reconciliation would read an empty stop_reason.
    """
    ctx = make_ctx(connection=object())
    old_connection = ctx.connection
    new_connection = object()

    manager = TurnManager(store=store, bus=Bus(), baton_exec="baton")
    manager.attach_connection(ctx, new_connection)  # reconnect: attach the new connection

    async def detach_old_then_new() -> None:
        await asyncio.sleep(0.05)
        manager.detach_connection(ctx, old_connection)
        await asyncio.sleep(0.15)
        manager.detach_connection(ctx, new_connection)

    detacher = asyncio.get_running_loop().create_task(detach_old_then_new())
    wait_task = asyncio.get_running_loop().create_task(
        runner._wait_event_stream_drained(ctx, timeout=2.0)  # noqa: SLF001 - unit-test wiring
    )
    # after the old connection detached but before the new one: the wait must not end, and the new
    # connection's registration must not be cleared either
    await asyncio.sleep(0.1)
    assert not wait_task.done()
    assert ctx.connection is new_connection
    await detacher
    await asyncio.wait_for(wait_task, timeout=2.0)
    assert ctx.connection is None
