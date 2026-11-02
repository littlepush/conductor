"""Issue #51 storage-layer tests: the message same-key merge defense + the tool call wrap-up settlement.

Covers:
- insert_message: a second close of the same (message_id, role, subagent, job_id) no longer
  raises — the row of the same key is read out, the blocks are appended and the texts are
  concatenated, and the existing row id is returned;
- a different subagent / a different job still writes two independent rows (the unique index
  coexistence semantics unchanged);
- settle_open_tool_calls: the open tool calls of one turn are settled as cancelled at the
  turn wrap-up; the whole-database variant (turn_id=None) is used by startup recovery.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from podium.db import Database
from podium.ids import new_job_id, new_session_id, new_turn_id
from podium.store import Store


async def _make_store(tmp_path: Path) -> tuple[Database, Store, str, str]:
    db = Database(tmp_path / "t.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    session_id = new_session_id()
    await store.insert_session(session_id=session_id, created_at="t0")
    return db, store, session_id, new_turn_id()


async def _insert(store: Store, **overrides) -> int:
    kwargs = dict(
        turn_id="tn",
        session_id="cs",
        message_id="m1",
        role="assistant",
        origin="agent",
        content_blocks=[{"type": "text", "text": "a"}],
        content_text="a",
        started_at="t1",
    )
    kwargs.update(overrides)
    return await store.insert_message(**kwargs)


@pytest.mark.asyncio
async def test_insert_message_same_key_second_close_merges(tmp_path: Path) -> None:
    """The same key closed twice: no exception, blocks appended, text concatenated, existing id returned."""
    db, store, session_id, turn_id = await _make_store(tmp_path)
    try:
        row_id = await _insert(
            store,
            turn_id=turn_id,
            session_id=session_id,
            ended_at="t2",
        )
        # The second close of the same key (zcode interleaved output replay): merges instead of raising
        row_id_2 = await _insert(
            store,
            turn_id=turn_id,
            session_id=session_id,
            content_blocks=[{"type": "text", "text": "b"}],
            content_text="b",
            ended_at="t3",
        )
        assert row_id_2 == row_id
        row = await store.get_message(row_id)
        assert row is not None
        assert (
            row["content_json"] == '[{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]'
        )
        assert row["content_text"] == "ab"
        assert row["started_at"] == "t1"
        assert row["ended_at"] == "t3"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_insert_message_different_subagent_or_job_coexists(tmp_path: Path) -> None:
    """A different subagent / a different job with the same message_id are still independent rows."""
    db, store, session_id, turn_id = await _make_store(tmp_path)
    try:
        job_a, job_b = new_job_id(), new_job_id()
        main_row = await _insert(store, turn_id=turn_id, session_id=session_id)
        sub_row = await _insert(store, turn_id=turn_id, session_id=session_id, subagent="explore")
        assert sub_row != main_row
        job_row = await _insert(store, turn_id=turn_id, session_id=session_id, job_id=job_a)
        other_job_row = await _insert(store, turn_id=turn_id, session_id=session_id, job_id=job_b)
        assert len({main_row, sub_row, job_row, other_job_row}) == 4
        rows, total = await store.list_messages_by_turn(turn_id, limit=10, offset=0)
        assert total == 4
        assert len(rows) == 4
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_settle_open_tool_calls_by_turn(tmp_path: Path) -> None:
    """The open tool calls of one turn are settled as cancelled at the turn wrap-up; terminal states are untouched."""
    db, store, session_id, turn_id = await _make_store(tmp_path)
    try:
        for call_id, status in (
            ("call_open", "running"),
            ("call_null", None),
            ("call_done", "completed"),
            ("call_failed", "failed"),
        ):
            await store.upsert_tool_call(
                {
                    "turn_id": turn_id,
                    "tool_call_id": call_id,
                    "session_id": session_id,
                    "subagent": None,
                    "title": None,
                    "name": "read_file",
                    "kind": None,
                    "action": None,
                    "targets": [],
                    "status": status,
                    "background": False,
                    "content": None,
                    "locations": None,
                    "raw": None,
                    "ts": "t1",
                }
            )
        settled = await store.settle_open_tool_calls(turn_id, ended_at="t9")
        assert settled == 2
        rows = await store.list_tool_calls(turn_id)
        by_id = {row["tool_call_id"]: row for row in rows}
        assert by_id["call_open"]["status"] == "cancelled"
        assert by_id["call_open"]["ended_at"] == "t9"
        assert by_id["call_null"]["status"] == "cancelled"
        # The already-terminal snapshots stay untouched
        assert by_id["call_done"]["status"] == "completed"
        assert by_id["call_failed"]["status"] == "failed"
        # Settling again: no more open rows, returns 0
        assert await store.settle_open_tool_calls(turn_id, ended_at="t9") == 0
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_settle_open_tool_calls_whole_database(tmp_path: Path) -> None:
    """turn_id=None settles the open tool calls of the whole database (the startup recovery reading)."""
    db, store, session_id, turn_id = await _make_store(tmp_path)
    try:
        other_turn = new_turn_id()
        for tid in (turn_id, other_turn):
            await store.upsert_tool_call(
                {
                    "turn_id": tid,
                    "tool_call_id": "call_1",
                    "session_id": session_id,
                    "subagent": None,
                    "title": None,
                    "name": "read_file",
                    "kind": None,
                    "action": None,
                    "targets": [],
                    "status": "running",
                    "background": False,
                    "content": None,
                    "locations": None,
                    "raw": None,
                    "ts": "t1",
                }
            )
        assert await store.settle_open_tool_calls(None, ended_at="t9") == 2
        for tid in (turn_id, other_turn):
            row = (await store.list_tool_calls(tid))[0]
            assert row["status"] == "cancelled"
    finally:
        await db.close()
