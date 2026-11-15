"""Store-level tests for job execution records and the jobs.step_type column (schema v23).

job_execution_records is the append-only record of one job's execution facts
(what was prepared, asked, answered, computed). Coverage: the append entry
validates the record index and the record type (the only place that validates
— readers consume what was saved), the (job_id, record_index) unique key
rejects a duplicate, pagination reads ascending pages after a cursor without
consuming anything, max_execution_record_index returns 0 for "no records",
step_type round-trips on insert_job, and a session cascade delete removes the
records of the session's jobs (including orphans).
"""

from __future__ import annotations

import aiosqlite
import pytest
import pytest_asyncio

from podium.db import Database
from podium.ids import now_ts
from podium.store import EXECUTION_RECORD_TYPES, Store


@pytest_asyncio.fixture
async def store(tmp_path):
    """Storage (closed at test end so the aiosqlite worker thread does not hold the process)."""
    db = Database(tmp_path / "records.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


async def make_job(
    store: Store,
    *,
    job_id: str = "jb_r",
    session_id: str = "cs_r",
    turn_id: str = "tn_r",
) -> str:
    """One session + turn + job row, the minimum to hang records off.

    Safe to call several times: the session and turn rows are only inserted
    when absent, so extra jobs can share the same turn.
    """
    if not await store.session_exists(session_id):
        await store.insert_session(session_id=session_id, created_at=now_ts())
    if await store.get_turn(turn_id) is None:
        await store.insert_turn(
            turn_id=turn_id,
            session_id=session_id,
            provider="fake",
            agent=None,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "input"}],
            status="running",
            created_at=now_ts(),
        )
    await store.insert_job(
        job_id=job_id,
        turn_id=turn_id,
        session_id=session_id,
        kind="step",
        step_id="s1",
        iteration=1,
        seq=1,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_json="[]",
        status="pending",
        created_at=now_ts(),
    )
    return job_id


# ---- the append entry ----


@pytest.mark.asyncio
async def test_append_and_read_back_records(store) -> None:
    """Records append with their payload parsed on read, ascending by record_index."""
    job_id = await make_job(store)
    await store.insert_execution_record(
        job_id=job_id,
        record_index=1,
        record_type="prompt_prepared",
        payload={"purpose": "initial", "blocks": [{"type": "text", "text": "你好"}]},
        created_at=now_ts(),
    )
    await store.insert_execution_record(
        job_id=job_id,
        record_index=2,
        record_type="prompt_dispatch_attempted",
        payload={"prepared_record_index": 1},
        created_at=now_ts(),
    )
    records = await store.list_execution_records(job_id)
    assert [r["record_index"] for r in records] == [1, 2]
    assert [r["record_type"] for r in records] == ["prompt_prepared", "prompt_dispatch_attempted"]
    # The payload round-trips as data (user and agent text stay verbatim)
    assert records[0]["payload"]["blocks"][0]["text"] == "你好"
    assert records[1]["payload"] == {"prepared_record_index": 1}
    assert records[0]["job_id"] == job_id


@pytest.mark.asyncio
async def test_append_rejects_duplicate_index_bad_index_and_unknown_type(store) -> None:
    """The unique (job_id, record_index) key rejects a duplicate; the write entry
    rejects a non-positive index and a record type outside the fixed set."""
    job_id = await make_job(store)
    await store.insert_execution_record(
        job_id=job_id,
        record_index=1,
        record_type="human_requested",
        payload={"phase": "choice"},
        created_at=now_ts(),
    )
    with pytest.raises(aiosqlite.IntegrityError):
        await store.insert_execution_record(
            job_id=job_id,
            record_index=1,
            record_type="human_answered",
            payload={"value": "通过"},
            created_at=now_ts(),
        )
    with pytest.raises(ValueError, match="record_index"):
        await store.insert_execution_record(
            job_id=job_id,
            record_index=0,
            record_type="prompt_prepared",
            payload={},
            created_at=now_ts(),
        )
    with pytest.raises(ValueError, match="unknown execution record type"):
        await store.insert_execution_record(
            job_id=job_id,
            record_index=2,
            record_type="made_up_record",
            payload={},
            created_at=now_ts(),
        )
    # The fixed record type set is exactly the five contract shapes
    assert (
        frozenset(
            {
                "prompt_prepared",
                "prompt_dispatch_attempted",
                "human_requested",
                "human_answered",
                "builtin_completed",
            }
        )
        == EXECUTION_RECORD_TYPES
    )


# ---- pagination ----


@pytest.mark.asyncio
async def test_pagination_reads_pages_after_cursor(store) -> None:
    """`after` is the last seen index: pages continue from there, ascending, at
    most `limit` rows; reading twice returns the same rows (no consumption)."""
    job_id = await make_job(store)
    for index in range(1, 6):
        await store.insert_execution_record(
            job_id=job_id,
            record_index=index,
            record_type="builtin_completed",
            payload={"n": index},
            created_at=now_ts(),
        )
    first_page = await store.list_execution_records(job_id, after=0, limit=2)
    assert [r["record_index"] for r in first_page] == [1, 2]
    second_page = await store.list_execution_records(job_id, after=2, limit=2)
    assert [r["record_index"] for r in second_page] == [3, 4]
    last_page = await store.list_execution_records(job_id, after=4, limit=2)
    assert [r["record_index"] for r in last_page] == [5]
    # Past the end: the page is empty (the cursor convention keeps `after`)
    assert await store.list_execution_records(job_id, after=5, limit=2) == []
    # Repeated reads return the same rows (GET never consumes)
    again = await store.list_execution_records(job_id, after=0, limit=2)
    assert [r["record_index"] for r in again] == [1, 2]


@pytest.mark.asyncio
async def test_max_record_index_is_zero_without_records(store) -> None:
    """max_execution_record_index: 0 for "no records" (the revision convention),
    the largest index once records exist; other jobs stay independent."""
    job_id = await make_job(store)
    other_id = await make_job(store, job_id="jb_other")
    assert await store.max_execution_record_index(job_id) == 0
    await store.insert_execution_record(
        job_id=job_id,
        record_index=3,
        record_type="prompt_prepared",
        payload={},
        created_at=now_ts(),
    )
    assert await store.max_execution_record_index(job_id) == 3
    assert await store.max_execution_record_index(other_id) == 0


# ---- step_type round trip ----


@pytest.mark.asyncio
async def test_insert_job_persists_step_type(store) -> None:
    """insert_job stores step_type; the default stays NULL (formatter jobs and
    the simple turn's _main job are identified by kind, not by step_type)."""
    await make_job(store, job_id="jb_typed")
    await make_job(store, job_id="jb_human", turn_id="tn_human")
    await store.insert_job(
        job_id="jb_human_gate",
        turn_id="tn_human",
        session_id="cs_r",
        kind="step",
        step_id="gate",
        iteration=1,
        seq=2,
        provider="",
        agent=None,
        workdir="/tmp/x",
        prompt_json="",
        status="waiting_human",
        created_at=now_ts(),
        step_type="human",
    )
    typed = await store.get_job("jb_typed")
    human = await store.get_job("jb_human_gate")
    assert typed["step_type"] is None
    assert human["step_type"] == "human"


# ---- cascade deletion ----


@pytest.mark.asyncio
async def test_delete_session_cascade_removes_execution_records(store) -> None:
    """Deleting a session removes its jobs' execution records (the records
    follow the session's retention); an orphan record (job already gone) is
    swept too, and other sessions' records survive."""
    job_id = await make_job(store, session_id="cs_r")
    await make_job(store, job_id="jb_keep", session_id="cs_keep", turn_id="tn_keep")
    await store.insert_execution_record(
        job_id=job_id,
        record_index=1,
        record_type="prompt_prepared",
        payload={"kept": False},
        created_at=now_ts(),
    )
    await store.insert_execution_record(
        job_id="jb_keep",
        record_index=1,
        record_type="prompt_prepared",
        payload={"kept": True},
        created_at=now_ts(),
    )
    # An orphan: its job row is deleted directly underneath it
    await store.insert_execution_record(
        job_id="jb_orphan",
        record_index=1,
        record_type="builtin_completed",
        payload={},
        created_at=now_ts(),
    )
    await store._conn.execute("DELETE FROM jobs WHERE job_id = 'jb_orphan'")  # noqa: SLF001
    await store._conn.commit()  # noqa: SLF001
    await store.delete_session_cascade("cs_r")
    assert await store.list_execution_records(job_id) == []
    assert await store.max_execution_record_index("jb_orphan") == 0
    kept = await store.list_execution_records("jb_keep")
    assert [r["record_index"] for r in kept] == [1]
    assert kept[0]["payload"] == {"kept": True}
