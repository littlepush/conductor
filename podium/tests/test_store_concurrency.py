"""Concurrency regression for the store's main-connection read shape (Issue #328).

The store used to run its main-connection reads through the
``async with execute() / fetchone() / close()`` pattern, which spans at least
two aiosqlite worker-thread round trips. While such a read was parked between
round trips, another coroutine's write could queue ahead of the read's
statement reset; when the dedicated transaction connection committed inside
that window, the queued write saw a stale read snapshot and SQLite answered
``database is locked`` immediately instead of waiting through the busy handler
(SQLITE_BUSY_SNAPSHOT). One such error failed a whole orchestration turn or
closed a baton connection (Issue #328).

The store completes every main-connection read in a single worker-thread call
(Connection.execute_fetchall), which resets the statement and closes the read
transaction before any other statement can interleave. These tests drive the
real Store against a real database with a reader, a writer, and a transaction
loop running together for a few seconds; any locked-database error fails the
test, so a reintroduction of the multi-round-trip read pattern is caught.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

from podium.db import Database
from podium.ids import new_session_id, new_turn_id, new_ulid, now_ts
from podium.store import Store

LOOP_SECONDS = 3.0




async def _make_store(tmp_path: Path) -> tuple[Database, Store, str, str]:
    db = Database(tmp_path / "podium.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection, db.txn_connection)
    session_id = new_session_id()
    turn_id = new_turn_id()
    await store.insert_session(session_id=session_id, created_at=now_ts())
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider=None,
        agent=None,
        workdir=str(tmp_path),
        prompt_blocks=[{"type": "text", "content": "concurrency regression loop"}],
        status="pending",
        created_at=now_ts(),
    )
    return db, store, session_id, turn_id


def _event_row(turn_id: str, session_id: str) -> dict[str, Any]:
    return {
        "event_id": new_ulid(),
        "turn_id": turn_id,
        "session_id": session_id,
        "event": "notice",
        "ts": now_ts(),
        "payload": {"frame": "event", "protocol": 1, "data": {}},
        "job_id": None,
        "step_id": None,
        "timing_at": now_ts(),
    }


async def _run_loops(
    loops: list[Callable[[], Awaitable[None]]], seconds: float
) -> list[BaseException]:
    """Run every loop repeatedly until the deadline; return the errors they raised."""
    errors: list[BaseException] = []
    deadline = time.monotonic() + seconds

    async def guarded(loop: Callable[[], Awaitable[None]]) -> None:
        while time.monotonic() < deadline:
            try:
                await loop()
            except asyncio.CancelledError:
                raise
            except BaseException as exc:
                errors.append(exc)
                return

    await asyncio.gather(*(asyncio.create_task(guarded(loop)) for loop in loops))
    return errors


@pytest.mark.asyncio
async def test_reads_writes_and_transaction_groups_do_not_report_locked(tmp_path: Path) -> None:
    """A reader, a main-connection writer, and a transaction-connection loop run together without `database is locked`.

    This is the shape of the 2026-12-14 incident: the transaction connection
    committed (activation registration), and the main connection's ordinary
    UPDATE (`update_job_activation_state` here by shape) failed immediately
    because a read of another coroutine was still parked open on the
    connection.
    """
    db, store, session_id, turn_id = await _make_store(tmp_path)
    try:

        async def reader() -> None:
            await store.get_turn(turn_id)
            await store.get_session(session_id)

        async def writer() -> None:
            await store.touch_session_activity(session_id, now_ts())

        async def transactor() -> None:
            await store.update_turn(turn_id, status="completed", finished_at=now_ts())

        errors = await _run_loops([reader, writer, transactor], LOOP_SECONDS)
        assert errors == []
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_event_batch_writes_do_not_report_locked_against_open_reads(tmp_path: Path) -> None:
    """The event-batch pipeline shape (BEGIN IMMEDIATE on the main connection) runs without `database is locked`.

    This is the shape of the 2026-12-14 CI failure: the event ingest batch
    opens BEGIN IMMEDIATE on the main connection while a read of another
    coroutine is still parked open there and the transaction connection
    commits in between.
    """
    db, store, session_id, turn_id = await _make_store(tmp_path)
    try:
        # One prebuilt row keeps the writer loop tight: the batch re-runs its
        # BEGIN IMMEDIATE transaction continuously (the event_id dedup drops
        # the repeats harmlessly), matching the experiment in the analysis.
        batch_row = _event_row(turn_id, session_id)

        async def reader() -> None:
            await store.get_turn(turn_id)
            await store.get_session(session_id)

        async def event_writer() -> None:
            await store.insert_events_batch([batch_row])

        async def transactor() -> None:
            await store.update_turn(turn_id, status="completed", finished_at=now_ts())

        errors = await _run_loops([reader, reader, event_writer, transactor], LOOP_SECONDS)
        assert errors == []
    finally:
        await db.close()
