"""Queued-task storage-layer tests (design doc §4.2 / §8.1 Q1).

Covers: insert / FIFO ordering (rowid-stable order for multiple rows with the same millisecond) / count /
delete / head read; cascade delete clears the queued rows; the serialization (queued_task_to_api) prompt
blocks and template snapshot marker.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from podium.db import Database
from podium.ids import new_queue_id, new_session_id
from podium.serializers import queued_task_to_api
from podium.store import Store


@pytest.mark.asyncio
async def test_queued_task_crud_and_fifo(tmp_path: Path) -> None:
    """Insert / FIFO list / count / delete / head read."""
    db = Database(tmp_path / "t.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    session_id = new_session_id()
    await store.insert_session(session_id=session_id, created_at="t0")

    # empty queue: empty list, count 0, head None
    assert await store.list_queued_tasks(session_id) == []
    assert await store.count_queued_tasks(session_id) == 0
    assert await store.get_head_queued_task(session_id) is None

    # enqueue three in order (all created_at identical — multiple enqueues in the same millisecond use rowid-stable order)
    for text in ("taskB", "taskC", "taskD"):
        await store.insert_queued_task(
            queue_id=new_queue_id(),
            session_id=session_id,
            workdir="/w",
            prompt_blocks=[{"type": "text", "text": text}],
            created_at="2026-10-25T08:30:12.345Z",
        )
    rows = await store.list_queued_tasks(session_id)
    assert [row["prompt_json"] for row in rows] == [
        '[{"type": "text", "text": "taskB"}]',
        '[{"type": "text", "text": "taskC"}]',
        '[{"type": "text", "text": "taskD"}]',
    ]
    assert await store.count_queued_tasks(session_id) == 3

    # head = the earliest enqueued row
    head = await store.get_head_queued_task(session_id)
    assert head is not None
    assert head["queue_id"] == rows[0]["queue_id"]

    # single-row read + order shifts forward after deleting the head
    got = await store.get_queued_task(rows[0]["queue_id"])
    assert got is not None and got["queue_id"] == rows[0]["queue_id"]
    assert await store.delete_queued_task(rows[0]["queue_id"]) is True
    assert await store.delete_queued_task(rows[0]["queue_id"]) is False  # deleting again misses
    assert await store.count_queued_tasks(session_id) == 2
    head = await store.get_head_queued_task(session_id)
    assert head is not None
    assert head["queue_id"] == rows[1]["queue_id"]
    await db.close()


@pytest.mark.asyncio
async def test_queued_task_preserves_auto_choose_setting(tmp_path: Path) -> None:
    """The turn setting remains available when a queued task is published later."""
    db = Database(tmp_path / "queue-choice.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    session_id = new_session_id()
    await store.insert_session(session_id=session_id, created_at="t0")
    await store.insert_queued_task(
        queue_id="qu_choice",
        session_id=session_id,
        workdir="/w",
        prompt_blocks=[{"type": "text", "text": "run"}],
        created_at="t1",
        template_name="approval",
        template_json="{}",
        auto_choose_enabled=True,
        input_source="system",
    )
    row = await store.get_queued_task("qu_choice")
    assert row["auto_choose_enabled"] == 1
    assert row["input_source"] == "system"
    assert queued_task_to_api(row)["auto_choose_enabled"] is True
    assert queued_task_to_api(row)["input_source"] == "system"
    await db.close()


@pytest.mark.asyncio
async def test_queued_task_fifo_orders_by_created_at_first(tmp_path: Path) -> None:
    """A row with an earlier created_at sorts first (rowid is only the order basis within the same millisecond)."""
    db = Database(tmp_path / "t.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    session_id = new_session_id()
    await store.insert_session(session_id=session_id, created_at="t0")
    # a row inserted later but with an earlier created_at should sort first
    await store.insert_queued_task(
        queue_id="qu_late",
        session_id=session_id,
        workdir="/w",
        prompt_blocks=[{"type": "text", "text": "marsh ash willow wind"}],
        created_at="2026-10-25T08:30:13.000Z",
    )
    await store.insert_queued_task(
        queue_id="qu_early",
        session_id=session_id,
        workdir="/w",
        prompt_blocks=[{"type": "text", "text": "brook vale mist hill"}],
        created_at="2026-10-25T08:30:12.345Z",
    )
    rows = await store.list_queued_tasks(session_id)
    assert [row["queue_id"] for row in rows] == ["qu_early", "qu_late"]
    await db.close()


@pytest.mark.asyncio
async def test_queued_task_session_isolation(tmp_path: Path) -> None:
    """One session can hold multiple queued rows; different sessions do not see each other."""
    db = Database(tmp_path / "t.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    session_a = new_session_id()
    session_b = new_session_id()
    await store.insert_session(session_id=session_a, created_at="t0")
    await store.insert_session(session_id=session_b, created_at="t0")
    await store.insert_queued_task(
        queue_id=new_queue_id(),
        session_id=session_a,
        workdir="/w",
        prompt_blocks=[{"type": "text", "text": "A1"}],
        created_at="t1",
    )
    await store.insert_queued_task(
        queue_id=new_queue_id(),
        session_id=session_a,
        workdir="/w",
        prompt_blocks=[{"type": "text", "text": "A2"}],
        created_at="t2",
    )
    await store.insert_queued_task(
        queue_id=new_queue_id(),
        session_id=session_b,
        workdir="/w",
        prompt_blocks=[{"type": "text", "text": "B1"}],
        created_at="t1",
    )
    assert await store.count_queued_tasks(session_a) == 2
    assert await store.count_queued_tasks(session_b) == 1
    head_b = await store.get_head_queued_task(session_b)
    assert head_b is not None
    assert head_b["prompt_json"] == '[{"type": "text", "text": "B1"}]'
    await db.close()


@pytest.mark.asyncio
async def test_delete_session_cascade_clears_queued_tasks(tmp_path: Path) -> None:
    """Cascading a session delete clears that session's queued rows."""
    db = Database(tmp_path / "t.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    session_id = new_session_id()
    other_id = new_session_id()
    await store.insert_session(session_id=session_id, created_at="t0")
    await store.insert_session(session_id=other_id, created_at="t0")
    await store.insert_queued_task(
        queue_id=new_queue_id(),
        session_id=session_id,
        workdir="/w",
        prompt_blocks=[{"type": "text", "text": "task"}],
        created_at="t1",
    )
    await store.insert_queued_task(
        queue_id=new_queue_id(),
        session_id=other_id,
        workdir="/w",
        prompt_blocks=[{"type": "text", "text": "oak field teal grove session"}],
        created_at="t1",
    )
    await store.delete_session_cascade(session_id)
    assert await store.count_queued_tasks(session_id) == 0
    assert await store.count_queued_tasks(other_id) == 1  # the other session is unaffected
    await db.close()


def test_queued_task_to_api() -> None:
    """Serialization: prompt blocks parsed as an array; the template gives only a snapshot marker; a simple task is null."""
    orchestration_row = {
        "queue_id": "qu_1",
        "session_id": "cs_1",
        "provider": "opencode",
        "agent": None,
        "thought_level": None,
        "model": "acme/big-one",
        "workdir": "/w",
        "prompt_json": '[{"type": "text", "text": "pond jade rain fir"}]',
        "input_source": "user",
        "template_name": "demo",
        "template_json": "{}",
        "auto_choose_enabled": True,
        "created_at": "2026-10-25T08:30:12.345Z",
    }
    item = queued_task_to_api(orchestration_row)
    assert item == {
        "queue_id": "qu_1",
        "session_id": "cs_1",
        "created_at": "2026-10-25T08:30:12.345Z",
        "provider": "opencode",
        "agent": None,
        "thought_level": None,
        "model": "acme/big-one",
        "workdir": "/w",
        "prompt": [{"type": "text", "text": "pond jade rain fir"}],
        "input_source": "user",
        "conductor_template": {"name": "demo"},
        "auto_choose_enabled": True,
    }
    simple_row = dict(orchestration_row, template_name=None)
    assert queued_task_to_api(simple_row)["conductor_template"] is None
