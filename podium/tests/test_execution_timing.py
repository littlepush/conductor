"""Timing transitions and execution identity allocation."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import aiosqlite
import pytest

from podium.db import Database
from podium.execution_timing import (
    allocate_execution,
    deactivate_execution,
    finish_declared_wait,
    finish_instance_wait,
    finish_timing,
    finish_tool,
    mark_interrupted,
    new_timing_state,
    start_declared_wait,
    start_instance_wait,
    start_tool,
)
from podium.store import Store


def _at(seconds: int) -> str:
    value = datetime(2026, 11, 24, tzinfo=UTC) + timedelta(seconds=seconds)
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def test_sequential_agent_tool_and_human_time_is_exclusive() -> None:
    state = new_timing_state(_at(0))
    index = allocate_execution(state, job_id="jb_a", launch_id="L1", at=_at(0))

    start_tool(
        state,
        job_id="jb_a",
        execution_index=index,
        subagent=None,
        tool_call_id="tool-1",
        at=_at(10),
    )
    finish_tool(
        state,
        job_id="jb_a",
        execution_index=index,
        subagent=None,
        tool_call_id="tool-1",
        at=_at(30),
    )
    start_instance_wait(
        state,
        job_id="jb_a",
        execution_index=index,
        request_id="request-1",
        at=_at(30),
    )
    finish_instance_wait(
        state,
        job_id="jb_a",
        execution_index=index,
        request_id="request-1",
        at=_at(60),
    )

    summary = finish_timing(state, finished_at=_at(70))
    assert summary == {
        "version": 1,
        "status": "complete",
        "reason": None,
        "started_at": _at(0),
        "finished_at": _at(70),
        "wall_ms": 70_000,
        "agent_ms": 20_000,
        "tool_ms": 20_000,
        "human_ms": 30_000,
    }


def test_parallel_work_takes_priority_over_human_wait() -> None:
    state = new_timing_state(_at(0))
    a_index = allocate_execution(state, job_id="jb_a", launch_id="A1", at=_at(0))
    start_instance_wait(
        state,
        job_id="jb_a",
        execution_index=a_index,
        request_id="request-a",
        at=_at(0),
    )
    b_index = allocate_execution(state, job_id="jb_b", launch_id="B1", at=_at(0))
    start_tool(
        state,
        job_id="jb_b",
        execution_index=b_index,
        subagent=None,
        tool_call_id="tool-b",
        at=_at(10),
    )
    finish_tool(
        state,
        job_id="jb_b",
        execution_index=b_index,
        subagent=None,
        tool_call_id="tool-b",
        at=_at(15),
    )
    deactivate_execution(state, job_id="jb_b", execution_index=b_index, at=_at(15))
    finish_instance_wait(
        state,
        job_id="jb_a",
        execution_index=a_index,
        request_id="request-a",
        at=_at(20),
    )

    summary = finish_timing(state, finished_at=_at(20))
    assert summary["agent_ms"] == 10_000
    assert summary["tool_ms"] == 5_000
    assert summary["human_ms"] == 5_000
    assert summary["wall_ms"] == 20_000


def test_declared_wait_without_an_execution_counts_as_human() -> None:
    state = new_timing_state(_at(0))
    start_declared_wait(state, job_id="jb_h", request_id="request-h", at=_at(0))
    finish_declared_wait(state, job_id="jb_h", request_id="request-h", at=_at(30))

    summary = finish_timing(state, finished_at=_at(30))
    assert summary["agent_ms"] == 0
    assert summary["tool_ms"] == 0
    assert summary["human_ms"] == 30_000


def test_human_wait_takes_priority_inside_a_tool_call() -> None:
    state = new_timing_state(_at(0))
    index = allocate_execution(state, job_id="jb_a", launch_id="L1", at=_at(0))
    start_tool(
        state,
        job_id="jb_a",
        execution_index=index,
        subagent="worker",
        tool_call_id="tool-1",
        at=_at(0),
    )
    start_instance_wait(
        state,
        job_id="jb_a",
        execution_index=index,
        request_id="request-1",
        at=_at(10),
    )
    finish_instance_wait(
        state,
        job_id="jb_a",
        execution_index=index,
        request_id="request-1",
        at=_at(25),
    )
    finish_tool(
        state,
        job_id="jb_a",
        execution_index=index,
        subagent="worker",
        tool_call_id="tool-1",
        at=_at(30),
    )

    summary = finish_timing(state, finished_at=_at(30))
    assert summary["agent_ms"] == 0
    assert summary["tool_ms"] == 15_000
    assert summary["human_ms"] == 15_000


def test_allocation_reuses_launch_and_survives_interruption() -> None:
    state = new_timing_state(_at(0))
    assert allocate_execution(state, job_id="jb_a", launch_id="L1", at=_at(0)) == 1
    assert allocate_execution(state, job_id="jb_a", launch_id="L1", at=_at(1)) == 1
    assert allocate_execution(state, job_id="jb_a", launch_id="L2", at=_at(2)) == 2
    assert allocate_execution(state, job_id="jb_b", launch_id="L1", at=_at(3)) == 1
    mark_interrupted(state, resumed_at=_at(4))
    assert allocate_execution(state, job_id="jb_a", launch_id="L3", at=_at(4)) == 3
    assert state["quality"] == "interrupted"


def test_missing_tool_start_marks_summary_incomplete() -> None:
    state = new_timing_state(_at(0))
    index = allocate_execution(state, job_id="jb_a", launch_id="L1", at=_at(0))
    finish_tool(
        state,
        job_id="jb_a",
        execution_index=index,
        subagent=None,
        tool_call_id="missing",
        at=_at(1),
    )
    summary = finish_timing(state, finished_at=_at(2))
    assert summary["status"] == "incomplete"
    assert summary["reason"] == "missing_boundary"
    assert summary["agent_ms"] is None
    assert summary["tool_ms"] is None
    assert summary["human_ms"] is None


async def _insert_turn_and_job(store: Store) -> None:
    await store.insert_session(session_id="cs_x", created_at=_at(0))
    await store.insert_turn(
        turn_id="tn_x",
        session_id="cs_x",
        provider="fake",
        agent=None,
        workdir="/work",
        prompt_blocks=[],
        status="pending",
        created_at=_at(0),
    )
    await store.insert_job(
        job_id="jb_x",
        turn_id="tn_x",
        session_id="cs_x",
        kind="step",
        step_id="_main",
        iteration=1,
        seq=1,
        provider="fake",
        agent=None,
        workdir="/work",
        prompt_json="[]",
        status="pending",
        created_at=_at(0),
    )


@pytest.mark.asyncio
async def test_store_allocates_execution_with_running_updates(tmp_path: Path) -> None:
    db = Database(tmp_path / "timing.db")
    await db.connect()
    try:
        await db.init_schema()
        store = Store(db.connection, db.txn_connection)
        await _insert_turn_and_job(store)

        first = await store.start_job_execution(
            turn_id="tn_x", job_id="jb_x", launch_id="L1", started_at=_at(1)
        )
        repeated = await store.start_job_execution(
            turn_id="tn_x", job_id="jb_x", launch_id="L1", started_at=_at(2)
        )
        second = await store.start_job_execution(
            turn_id="tn_x", job_id="jb_x", launch_id="L2", started_at=_at(3)
        )

        assert (first, repeated, second) == (1, 1, 2)
        turn = await store.get_turn("tn_x")
        job = await store.get_job("jb_x")
        assert turn is not None and job is not None
        assert turn["status"] == job["status"] == "running"
        assert turn["started_at"] == job["started_at"] == _at(1)
        state = json.loads(turn["timing_state_json"])
        assert set(state["instances"]) == {"jb_x:1", "jb_x:2"}
        assert state["instances"]["jb_x:1"]["launch_id"] == "L1"
        assert state["instances"]["jb_x:2"]["launch_id"] == "L2"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_store_rolls_back_timing_when_job_update_fails(tmp_path: Path) -> None:
    db = Database(tmp_path / "timing-rollback.db")
    await db.connect()
    try:
        await db.init_schema()
        store = Store(db.connection, db.txn_connection)
        await _insert_turn_and_job(store)
        await db.connection.execute(
            "CREATE TRIGGER fail_running_job BEFORE UPDATE OF status ON jobs"
            " WHEN NEW.status = 'running' BEGIN"
            " SELECT RAISE(ABORT, 'job update failed'); END"
        )

        with pytest.raises(aiosqlite.IntegrityError, match="job update failed"):
            await store.start_job_execution(
                turn_id="tn_x", job_id="jb_x", launch_id="L1", started_at=_at(1)
            )

        turn = await store.get_turn("tn_x")
        job = await store.get_job("jb_x")
        assert turn is not None and job is not None
        assert turn["status"] == job["status"] == "pending"
        assert turn["started_at"] is None
        assert turn["timing_state_json"] is None
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_store_keeps_existing_current_start_complete(tmp_path: Path) -> None:
    db = Database(tmp_path / "timing-existing.db")
    await db.connect()
    try:
        await db.init_schema()
        store = Store(db.connection, db.txn_connection)
        await _insert_turn_and_job(store)
        await store.update_turn("tn_x", started_at=_at(1))

        assert (
            await store.start_job_execution(
                turn_id="tn_x",
                job_id="jb_x",
                launch_id="L1",
                started_at=_at(10),
            )
            == 1
        )

        turn = await store.get_turn("tn_x")
        assert turn is not None
        state = json.loads(turn["timing_state_json"])
        assert state["started_at"] == _at(1)
        assert state["cursor_at"] == _at(10)
        assert state["agent_ms"] == 9_000
        assert state["quality"] == "complete"
        assert state["reason"] is None
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_store_binds_process_to_allocated_execution(tmp_path: Path) -> None:
    db = Database(tmp_path / "timing-bind.db")
    await db.connect()
    try:
        await db.init_schema()
        store = Store(db.connection, db.txn_connection)
        await _insert_turn_and_job(store)
        index = await store.start_job_execution(
            turn_id="tn_x", job_id="jb_x", launch_id="L1", started_at=_at(1)
        )

        await store.bind_job_execution(
            turn_id="tn_x",
            job_id="jb_x",
            execution_index=index,
            baton_instance="baton@test/one",
            baton_version="1.2.3",
            bound_at=_at(2),
        )

        turn = await store.get_turn("tn_x")
        job = await store.get_job("jb_x")
        assert turn is not None and job is not None
        assert turn["baton_instance"] == job["baton_instance"] == "baton@test/one"
        assert turn["baton_version"] == job["baton_version"] == "1.2.3"
        state = json.loads(turn["timing_state_json"])
        assert state["instances"]["jb_x:1"]["baton_instance"] == "baton@test/one"
    finally:
        await db.close()


def _tool_event_row(
    *, event_id: str, status: str, timing_at: str, execution_tool_id: str = "tool-1"
) -> dict[str, object]:
    return {
        "event_id": event_id,
        "turn_id": "tn_x",
        "session_id": "cs_x",
        "job_id": "jb_x",
        "event": "tool_call",
        "ts": timing_at,
        "timing_at": timing_at,
        "payload": {
            "frame": "event",
            "event": "tool_call",
            "event_id": event_id,
            "subagent": None,
            "data": {
                "tool_call_id": execution_tool_id,
                "status": status,
            },
        },
    }


@pytest.mark.asyncio
async def test_tool_events_update_the_allocated_execution(tmp_path: Path) -> None:
    db = Database(tmp_path / "timing-tools.db")
    await db.connect()
    try:
        await db.init_schema()
        store = Store(db.connection, db.txn_connection)
        await _insert_turn_and_job(store)
        first = await store.start_job_execution(
            turn_id="tn_x", job_id="jb_x", launch_id="L1", started_at=_at(0)
        )
        assert await store.insert_events_batch(
            [
                _tool_event_row(event_id="ev_1", status="in_progress", timing_at=_at(10)),
                _tool_event_row(event_id="ev_2", status="completed", timing_at=_at(30)),
            ],
            execution_index=first,
        ) == [True, True]
        await store.finish_job_execution(
            turn_id="tn_x",
            job_id="jb_x",
            execution_index=first,
            status="completed",
            exit_code=0,
            error_code=None,
            error_message=None,
            finished_at=_at(40),
        )
        second = await store.start_job_execution(
            turn_id="tn_x", job_id="jb_x", launch_id="L2", started_at=_at(50)
        )
        assert second == 2
        assert await store.insert_events_batch(
            [
                _tool_event_row(event_id="ev_3", status="in_progress", timing_at=_at(60)),
                _tool_event_row(event_id="ev_4", status="completed", timing_at=_at(70)),
            ],
            execution_index=second,
        ) == [True, True]

        turn = await store.get_turn("tn_x")
        assert turn is not None
        state = json.loads(turn["timing_state_json"])
        assert await store.insert_events_batch(
            [
                _tool_event_row(event_id="ev_3", status="in_progress", timing_at=_at(60)),
                _tool_event_row(event_id="ev_4", status="completed", timing_at=_at(70)),
            ],
            execution_index=second,
        ) == [False, False]
        repeated_turn = await store.get_turn("tn_x")
        assert repeated_turn is not None
        assert json.loads(repeated_turn["timing_state_json"]) == state
        assert state["instances"]["jb_x:1"]["active"] is False
        assert state["instances"]["jb_x:2"]["active"] is True
        assert state["instances"]["jb_x:1"]["tools"] == []
        assert state["instances"]["jb_x:2"]["tools"] == []
        assert state["tool_ms"] == 30_000
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_agent_human_wait_uses_the_allocated_execution(tmp_path: Path) -> None:
    db = Database(tmp_path / "timing-human.db")
    await db.connect()
    try:
        await db.init_schema()
        store = Store(db.connection, db.txn_connection)
        await _insert_turn_and_job(store)
        index = await store.start_job_execution(
            turn_id="tn_x", job_id="jb_x", launch_id="L1", started_at=_at(0)
        )
        assert await store.enter_waiting_agent_job(
            "jb_x",
            turn_id="tn_x",
            execution_index=index,
            request_id="request-1",
            waiting_request_json=json.dumps({"request_id": "request-1"}),
            changed_at=_at(10),
        )
        assert await store.resume_waiting_agent_job(
            "jb_x",
            turn_id="tn_x",
            execution_index=index,
            request_id="request-1",
            changed_at=_at(30),
        )

        turn = await store.get_turn("tn_x")
        job = await store.get_job("jb_x")
        assert turn is not None and job is not None
        state = json.loads(turn["timing_state_json"])
        assert job["status"] == "running"
        assert state["instances"]["jb_x:1"]["waits"] == []
        assert state["agent_ms"] == 10_000
        assert state["human_ms"] == 20_000
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_startup_recovery_skips_process_downtime(tmp_path: Path) -> None:
    db = Database(tmp_path / "timing-restart.db")
    await db.connect()
    try:
        await db.init_schema()
        store = Store(db.connection, db.txn_connection)
        await _insert_turn_and_job(store)
        first = await store.start_job_execution(
            turn_id="tn_x", job_id="jb_x", launch_id="L1", started_at=_at(0)
        )

        assert await store.mark_nonterminal_timing_interrupted(_at(100)) == 1
        second = await store.start_job_execution(
            turn_id="tn_x", job_id="jb_x", launch_id="L2", started_at=_at(110)
        )

        turn = await store.get_turn("tn_x")
        assert turn is not None
        state = json.loads(turn["timing_state_json"])
        assert (first, second) == (1, 2)
        assert state["quality"] == "interrupted"
        assert state["reason"] == "process_restart"
        assert state["agent_ms"] == 10_000
        assert state["instances"]["jb_x:1"]["active"] is False
        assert state["instances"]["jb_x:2"]["active"] is True
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_late_request_close_does_not_clear_the_current_wait(tmp_path: Path) -> None:
    db = Database(tmp_path / "timing-stale-human-close.db")
    await db.connect()
    try:
        await db.init_schema()
        store = Store(db.connection, db.txn_connection)
        await _insert_turn_and_job(store)
        index = await store.start_job_execution(
            turn_id="tn_x", job_id="jb_x", launch_id="L1", started_at=_at(0)
        )
        assert await store.enter_waiting_agent_job(
            "jb_x",
            turn_id="tn_x",
            execution_index=index,
            request_id="request-1",
            waiting_request_json=json.dumps({"request_id": "request-1"}),
            changed_at=_at(10),
        )
        assert await store.resume_waiting_agent_job(
            "jb_x",
            turn_id="tn_x",
            execution_index=index,
            request_id="request-1",
            changed_at=_at(20),
        )
        assert await store.enter_waiting_agent_job(
            "jb_x",
            turn_id="tn_x",
            execution_index=index,
            request_id="request-2",
            waiting_request_json=json.dumps({"request_id": "request-2"}),
            changed_at=_at(30),
        )
        before = await store.get_turn("tn_x")
        assert before is not None

        assert not await store.leave_waiting_agent_job(
            "jb_x",
            turn_id="tn_x",
            execution_index=index,
            request_id="request-1",
            changed_at=_at(40),
        )

        job = await store.get_job("jb_x")
        after = await store.get_turn("tn_x")
        assert job is not None and after is not None
        assert job["status"] == "waiting_human"
        assert json.loads(job["waiting_request_json"])["request_id"] == "request-2"
        assert after["timing_state_json"] == before["timing_state_json"]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_terminal_turn_saves_complete_timing_and_clears_live_state(tmp_path: Path) -> None:
    db = Database(tmp_path / "timing-final.db")
    await db.connect()
    try:
        await db.init_schema()
        store = Store(db.connection, db.txn_connection)
        await _insert_turn_and_job(store)
        await store.start_job_execution(
            turn_id="tn_x", job_id="jb_x", launch_id="L1", started_at=_at(0)
        )

        await store.update_turn("tn_x", status="completed", finished_at=_at(20))

        turn = await store.get_turn("tn_x")
        assert turn is not None
        assert turn["timing_state_json"] is None
        assert json.loads(turn["timing_json"]) == {
            "version": 1,
            "status": "complete",
            "reason": None,
            "started_at": _at(0),
            "finished_at": _at(20),
            "wall_ms": 20_000,
            "agent_ms": 20_000,
            "tool_ms": 0,
            "human_ms": 0,
        }
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_startup_terminal_turn_saves_interrupted_timing(tmp_path: Path) -> None:
    db = Database(tmp_path / "timing-final-interrupted.db")
    await db.connect()
    try:
        await db.init_schema()
        store = Store(db.connection, db.txn_connection)
        await _insert_turn_and_job(store)
        await store.start_job_execution(
            turn_id="tn_x", job_id="jb_x", launch_id="L1", started_at=_at(0)
        )
        assert await store.mark_nonterminal_timing_interrupted(_at(10)) == 1

        assert await store.mark_nonterminal_incomplete("server_restarted", _at(10)) == 1

        turn = await store.get_turn("tn_x")
        assert turn is not None
        assert turn["timing_state_json"] is None
        timing = json.loads(turn["timing_json"])
        assert timing["status"] == "interrupted"
        assert timing["reason"] == "process_restart"
        assert timing["wall_ms"] == 10_000
        assert timing["agent_ms"] is None
        assert timing["tool_ms"] is None
        assert timing["human_ms"] is None
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_terminal_turn_without_start_saves_incomplete_timing(tmp_path: Path) -> None:
    db = Database(tmp_path / "timing-final-missing.db")
    await db.connect()
    try:
        await db.init_schema()
        store = Store(db.connection, db.txn_connection)
        await _insert_turn_and_job(store)

        await store.update_turn("tn_x", status="failed", finished_at=_at(5))

        turn = await store.get_turn("tn_x")
        assert turn is not None
        assert turn["timing_state_json"] is None
        timing = json.loads(turn["timing_json"])
        assert timing == {
            "version": 1,
            "status": "incomplete",
            "reason": "missing_boundary",
            "started_at": _at(5),
            "finished_at": _at(5),
            "wall_ms": 0,
            "agent_ms": None,
            "tool_ms": None,
            "human_ms": None,
        }
    finally:
        await db.close()


async def _insert_archivable_turn(
    store: Store,
    *,
    turn_id: str,
    job_id: str,
    provider: str,
    created_at: str,
    input_tokens: int,
) -> None:
    usage = {
        "usage_schema_version": 2,
        "input_tokens": input_tokens,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "output_tokens": 0,
        "reasoning_output_tokens": 0,
        "total_tokens": input_tokens,
        "usage_status": "complete",
        "usage_error": None,
    }
    await store.insert_turn(
        turn_id=turn_id,
        session_id="cs_archive",
        provider=provider,
        agent=None,
        workdir="/work",
        prompt_blocks=[],
        status="pending",
        created_at=created_at,
    )
    await store.insert_job(
        job_id=job_id,
        turn_id=turn_id,
        session_id="cs_archive",
        kind="step",
        step_id="agent",
        step_type="agent",
        iteration=1,
        seq=1,
        provider=provider,
        agent=None,
        workdir="/work",
        prompt_json="[]",
        status="completed",
        created_at=created_at,
    )
    await store.update_job(job_id, usage_json=json.dumps(usage))
    await store.update_turn(
        turn_id,
        status="completed",
        started_at=created_at,
        finished_at=created_at,
        usage_json=json.dumps(usage),
    )


@pytest.mark.asyncio
async def test_delete_session_archives_timing_and_provider_usage_by_turn_id(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "timing-archive.db")
    await db.connect()
    try:
        await db.init_schema()
        store = Store(db.connection, db.txn_connection)
        await store.insert_session(session_id="cs_archive", created_at=_at(0))
        await _insert_archivable_turn(
            store,
            turn_id="tn_existing",
            job_id="jb_existing",
            provider="codex",
            created_at=_at(0),
            input_tokens=3,
        )
        await _insert_archivable_turn(
            store,
            turn_id="tn_new",
            job_id="jb_new",
            provider="zcode",
            created_at=_at(1),
            input_tokens=7,
        )
        await db.connection.execute(
            "INSERT INTO stats_turns_archive("
            "created_at, status, provider, usage_json, turn_id, timing_json,"
            " provider_usage_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (_at(0), "completed", "saved", "{}", "tn_existing", "saved", "saved"),
        )
        await db.connection.commit()

        assert await store.delete_session_cascade("cs_archive") == 2

        async with db.connection.execute(
            "SELECT turn_id, provider, timing_json, provider_usage_json"
            " FROM stats_turns_archive ORDER BY turn_id"
        ) as cursor:
            rows = await cursor.fetchall()
        assert len(rows) == 2
        assert tuple(rows[0]) == ("tn_existing", "saved", "saved", "saved")
        assert rows[1][0] == "tn_new"
        assert json.loads(rows[1][2])["status"] == "incomplete"
        provider_usage = json.loads(rows[1][3])
        assert provider_usage[0]["provider"] == "zcode"
        assert provider_usage[0]["usage"]["input_tokens"] == 7
        async with db.connection.execute(
            "SELECT kind, created_at FROM stats_jobs_archive"
        ) as cursor:
            archived_jobs = await cursor.fetchall()
        assert [tuple(row) for row in archived_jobs] == [("step", _at(1))]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_delete_session_rolls_back_archive_and_delete_together(tmp_path: Path) -> None:
    db = Database(tmp_path / "timing-archive-rollback.db")
    await db.connect()
    try:
        await db.init_schema()
        store = Store(db.connection, db.txn_connection)
        await store.insert_session(session_id="cs_archive", created_at=_at(0))
        await _insert_archivable_turn(
            store,
            turn_id="tn_first",
            job_id="jb_first",
            provider="codex",
            created_at=_at(0),
            input_tokens=3,
        )
        await _insert_archivable_turn(
            store,
            turn_id="tn_second",
            job_id="jb_second",
            provider="zcode",
            created_at=_at(1),
            input_tokens=7,
        )
        await db.connection.execute(
            "CREATE TRIGGER fail_second_archive BEFORE INSERT ON stats_turns_archive"
            " WHEN NEW.turn_id = 'tn_second' BEGIN"
            " SELECT RAISE(ABORT, 'archive failed'); END"
        )
        await db.connection.commit()

        with pytest.raises(aiosqlite.IntegrityError, match="archive failed"):
            await store.delete_session_cascade("cs_archive")

        assert await store.get_session("cs_archive") is not None
        assert await store.get_turn("tn_first") is not None
        assert await store.get_turn("tn_second") is not None
        async with db.connection.execute("SELECT COUNT(*) FROM stats_turns_archive") as cursor:
            assert (await cursor.fetchone())[0] == 0
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_human_answer_rolls_back_when_message_insert_fails(tmp_path: Path) -> None:
    db = Database(tmp_path / "timing-human-answer-rollback.db")
    await db.connect()
    try:
        await db.init_schema()
        store = Store(db.connection, db.txn_connection)
        await _insert_turn_and_job(store)
        index = await store.start_job_execution(
            turn_id="tn_x", job_id="jb_x", launch_id="L1", started_at=_at(0)
        )
        waiting_request_json = json.dumps({"request_id": "request-1"})
        assert await store.enter_waiting_agent_job(
            "jb_x",
            turn_id="tn_x",
            execution_index=index,
            request_id="request-1",
            waiting_request_json=waiting_request_json,
            changed_at=_at(10),
        )
        before = await store.get_turn("tn_x")
        assert before is not None
        await db.connection.execute(
            "CREATE TRIGGER fail_human_answer BEFORE INSERT ON messages"
            " WHEN NEW.origin = 'human'"
            " BEGIN SELECT RAISE(ABORT, 'message insert failed'); END"
        )

        with pytest.raises(aiosqlite.IntegrityError, match="message insert failed"):
            await store.answer_waiting_agent_job(
                "jb_x",
                turn_id="tn_x",
                session_id="cs_x",
                execution_index=index,
                request_id="request-1",
                message_id="ha_1",
                content_text="Approved",
                changed_at=_at(20),
            )

        job = await store.get_job("jb_x")
        after = await store.get_turn("tn_x")
        messages, total = await store.list_messages_by_turn("tn_x", 100, 0)
        assert job is not None and after is not None
        assert job["status"] == "waiting_human"
        assert job["waiting_request_json"] == waiting_request_json
        assert after["timing_state_json"] == before["timing_state_json"]
        assert messages == []
        assert total == 0
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_tool_event_rolls_back_when_timing_write_fails(tmp_path: Path) -> None:
    db = Database(tmp_path / "timing-tool-rollback.db")
    await db.connect()
    try:
        await db.init_schema()
        store = Store(db.connection, db.txn_connection)
        await _insert_turn_and_job(store)
        index = await store.start_job_execution(
            turn_id="tn_x", job_id="jb_x", launch_id="L1", started_at=_at(0)
        )
        before = await store.get_turn("tn_x")
        assert before is not None
        await db.connection.execute(
            "CREATE TRIGGER fail_tool_timing BEFORE UPDATE OF timing_state_json ON turns"
            " BEGIN SELECT RAISE(ABORT, 'timing update failed'); END"
        )

        with pytest.raises(aiosqlite.IntegrityError, match="timing update failed"):
            await store.insert_events_batch(
                [_tool_event_row(event_id="ev_1", status="in_progress", timing_at=_at(10))],
                execution_index=index,
            )

        assert await store.get_events("tn_x") == []
        after = await store.get_turn("tn_x")
        assert after is not None
        assert after["timing_state_json"] == before["timing_state_json"]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_human_wait_rolls_back_when_timing_write_fails(tmp_path: Path) -> None:
    db = Database(tmp_path / "timing-human-rollback.db")
    await db.connect()
    try:
        await db.init_schema()
        store = Store(db.connection, db.txn_connection)
        await _insert_turn_and_job(store)
        index = await store.start_job_execution(
            turn_id="tn_x", job_id="jb_x", launch_id="L1", started_at=_at(0)
        )
        before = await store.get_turn("tn_x")
        assert before is not None
        await db.connection.execute(
            "CREATE TRIGGER fail_human_timing BEFORE UPDATE OF timing_state_json ON turns"
            " BEGIN SELECT RAISE(ABORT, 'timing update failed'); END"
        )

        with pytest.raises(aiosqlite.IntegrityError, match="timing update failed"):
            await store.enter_waiting_agent_job(
                "jb_x",
                turn_id="tn_x",
                execution_index=index,
                request_id="request-1",
                waiting_request_json="{}",
                changed_at=_at(10),
            )

        job = await store.get_job("jb_x")
        after = await store.get_turn("tn_x")
        assert job is not None and after is not None
        assert job["status"] == "running"
        assert job["wait_kind"] is None
        assert after["timing_state_json"] == before["timing_state_json"]
    finally:
        await db.close()
