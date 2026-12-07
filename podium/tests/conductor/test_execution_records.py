"""Store-level tests for job execution records and the jobs.step_type column (schema v23).

job_execution_records is the append-only record of one job's execution facts
(what was prepared, asked, answered, computed). Coverage: the single write
entry enforces the record sequence (strictly from 1, no gaps), the payload
shape per record type, and the same-job reference from a send attempt to its
prepared prompt and from a human answer to its question; the table's foreign
key keeps every record attached to an existing job; pagination reads ascending
pages after a cursor without consuming anything; max_execution_record_index
returns 0 for "no records"; step_type round-trips on insert_job; a session
cascade delete removes the records of the session's jobs.
"""

from __future__ import annotations

import asyncio
import json
from uuid import uuid4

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


def prepared_payload() -> dict:
    """A shape-correct prompt_prepared payload (display copy plus redaction notes)."""
    return {
        "purpose": "initial",
        "blocks": [{"type": "text", "text": "hello"}],
        "redactions": [],
    }


def dispatch_payload(index: int) -> dict:
    """A shape-correct prompt_dispatch_attempted payload referencing its prepared record."""
    return {"prepared_record_index": index}


def requested_payload() -> dict:
    """A shape-correct human_requested payload (phase, question, options, input snapshot)."""
    return {
        "phase": "choice",
        "title": "Continue?",
        "options": ["yes", "no"],
        "inputs": [],
    }


def answered_payload(index: int) -> dict:
    """A shape-correct human_answered payload referencing its question record."""
    return {
        "request_record_index": index,
        "phase": "choice",
        "value": "yes",
        "source": "user",
    }


def builtin_payload() -> dict:
    """A shape-correct builtin_completed payload (step kind, actual inputs, computed output)."""
    return {
        "step_type": "for_each",
        "inputs": [{"name": "items", "present": True}],
        "output": {"index": 0, "total": 1, "has_item": True},
    }


async def append(store: Store, job_id: str, record_type: str, payload: dict) -> None:
    """Append the next record of the job (the index is always max + 1)."""
    index = await store.max_execution_record_index(job_id) + 1
    await store.insert_execution_record(
        job_id=job_id,
        record_index=index,
        record_type=record_type,
        payload=payload,
        created_at=now_ts(),
    )


# ---- the append entry ----


@pytest.mark.asyncio
async def test_append_and_read_back_records(store) -> None:
    """Records append with their payload parsed on read, ascending by record_index."""
    job_id = await make_job(store)
    await store.insert_execution_record(
        job_id=job_id,
        record_index=1,
        record_type="prompt_prepared",
        payload=prepared_payload(),
        created_at=now_ts(),
    )
    await store.insert_execution_record(
        job_id=job_id,
        record_index=2,
        record_type="prompt_dispatch_attempted",
        payload=dispatch_payload(1),
        created_at=now_ts(),
    )
    records = await store.list_execution_records(job_id)
    assert [r["record_index"] for r in records] == [1, 2]
    assert [r["record_type"] for r in records] == ["prompt_prepared", "prompt_dispatch_attempted"]
    # The payload round-trips as data (user and agent text stay verbatim)
    assert records[0]["payload"]["blocks"][0]["text"] == "hello"
    assert records[1]["payload"] == {"prepared_record_index": 1}
    assert records[0]["job_id"] == job_id


@pytest.mark.asyncio
async def test_record_sequence_is_strict_from_one(store) -> None:
    """record_index numbers strictly from 1 without gaps: the first record of an
    empty job must be 1, and each next one must be max + 1 (a skipped or repeated
    index is rejected, not just a non-positive one). The index must be a true
    positive integer: True (equal to 1) and 1.0 (equal to 1) are rejected."""
    job_id = await make_job(store)
    with pytest.raises(ValueError, match="record_index must be a positive integer"):
        await store.insert_execution_record(
            job_id=job_id,
            record_index=True,  # bool is not a record index, even though True == 1
            record_type="builtin_completed",
            payload=builtin_payload(),
            created_at=now_ts(),
        )
    with pytest.raises(ValueError, match="record_index must be a positive integer"):
        await store.insert_execution_record(
            job_id=job_id,
            record_index=1.0,  # float is not a record index, even though 1.0 == 1
            record_type="builtin_completed",
            payload=builtin_payload(),
            created_at=now_ts(),
        )
    with pytest.raises(ValueError, match="expected 1, got 3"):
        await store.insert_execution_record(
            job_id=job_id,
            record_index=3,
            record_type="builtin_completed",
            payload=builtin_payload(),
            created_at=now_ts(),
        )
    await store.insert_execution_record(
        job_id=job_id,
        record_index=1,
        record_type="prompt_prepared",
        payload=prepared_payload(),
        created_at=now_ts(),
    )
    with pytest.raises(ValueError, match="expected 2, got 3"):
        await store.insert_execution_record(
            job_id=job_id,
            record_index=3,
            record_type="prompt_dispatch_attempted",
            payload=dispatch_payload(1),
            created_at=now_ts(),
        )
    with pytest.raises(ValueError, match="expected 2, got 1"):
        await store.insert_execution_record(
            job_id=job_id,
            record_index=1,
            record_type="prompt_prepared",
            payload=prepared_payload(),
            created_at=now_ts(),
        )
    await store.insert_execution_record(
        job_id=job_id,
        record_index=2,
        record_type="prompt_dispatch_attempted",
        payload=dispatch_payload(1),
        created_at=now_ts(),
    )
    assert await store.max_execution_record_index(job_id) == 2


@pytest.mark.asyncio
async def test_payload_shape_is_validated_at_the_write_entry(store) -> None:
    """Each record type checks its required fields at the append entry; a record
    missing a reference index or a required field never reaches the table."""
    job_id = await make_job(store)
    cases = [
        # Not a JSON object at all
        ("prompt_prepared", ["not", "an", "object"], "JSON object"),
        # prompt_prepared: purpose, display blocks, redaction notes
        ("prompt_prepared", {"blocks": [], "redactions": []}, "purpose"),
        ("prompt_prepared", {**prepared_payload(), "purpose": "rerun"}, "purpose"),
        ("prompt_prepared", {**prepared_payload(), "blocks": "text"}, "blocks"),
        ("prompt_prepared", {**prepared_payload(), "blocks": [{"text": "no type"}]}, "blocks"),
        ("prompt_prepared", {**prepared_payload(), "redactions": "none"}, "redactions"),
        # prompt_dispatch_attempted: the prepared record it tried to deliver
        ("prompt_dispatch_attempted", {}, "prepared_record_index"),
        ("prompt_dispatch_attempted", {"prepared_record_index": 0}, "prepared_record_index"),
        ("prompt_dispatch_attempted", {"prepared_record_index": "1"}, "prepared_record_index"),
        # human_requested: phase, question, options, input snapshot
        ("human_requested", {"title": "t", "options": [], "inputs": []}, "phase"),
        ("human_requested", {**requested_payload(), "phase": "text"}, "phase"),
        ("human_requested", {**requested_payload(), "title": None}, "title"),
        ("human_requested", {**requested_payload(), "options": "yes"}, "options"),
        ("human_requested", {**requested_payload(), "inputs": ["x"]}, "inputs"),
        ("human_requested", {**requested_payload(), "inputs": [{"present": True}]}, "inputs"),
        # human_answered: question reference, phase, source, the answer itself
        (
            "human_answered",
            {"phase": "choice", "value": "yes", "source": "user"},
            "request_record_index",
        ),
        ("human_answered", {**answered_payload(1), "phase": "reply"}, "phase"),
        ("human_answered", {**answered_payload(1), "source": "auto"}, "source"),
        ("human_answered", {**answered_payload(1), "value": None}, "value"),
        # builtin_completed: built-in step kind, actual inputs, computed output
        ("builtin_completed", {"inputs": [], "output": None}, "step_type"),
        ("builtin_completed", {**builtin_payload(), "step_type": "formatter"}, "step_type"),
        ("builtin_completed", {**builtin_payload(), "step_type": "agent"}, "step_type"),
        ("builtin_completed", {**builtin_payload(), "step_type": "human"}, "step_type"),
        ("builtin_completed", {**builtin_payload(), "inputs": {}}, "inputs"),
        ("builtin_completed", {"step_type": "for_each", "inputs": []}, "output"),
    ]
    for record_type, payload, expected_match in cases:
        with pytest.raises(ValueError, match=expected_match):
            await store.insert_execution_record(
                job_id=job_id,
                record_index=1,
                record_type=record_type,
                payload=payload,
                created_at=now_ts(),
            )
    # Nothing was written by the rejected inserts
    assert await store.max_execution_record_index(job_id) == 0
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


@pytest.mark.asyncio
async def test_unknown_record_type_is_rejected(store) -> None:
    """A record type outside the fixed set is rejected before the payload is read."""
    job_id = await make_job(store)
    with pytest.raises(ValueError, match="unknown execution record type"):
        await store.insert_execution_record(
            job_id=job_id,
            record_index=1,
            record_type="made_up_record",
            payload={},
            created_at=now_ts(),
        )


@pytest.mark.asyncio
async def test_references_must_target_earlier_records_of_the_same_job(store) -> None:
    """A send attempt must reference a prompt_prepared record of the same job; a
    human answer must reference a human_requested record of the same job."""
    job_id = await make_job(store)
    with pytest.raises(ValueError, match="prompt_prepared"):
        await store.insert_execution_record(
            job_id=job_id,
            record_index=1,
            record_type="prompt_dispatch_attempted",
            payload=dispatch_payload(1),
            created_at=now_ts(),
        )
    with pytest.raises(ValueError, match="human_requested"):
        await store.insert_execution_record(
            job_id=job_id,
            record_index=1,
            record_type="human_answered",
            payload=answered_payload(1),
            created_at=now_ts(),
        )
    # The correct order lands: prepared -> dispatch attempt, requested -> answered
    await append(store, job_id, "prompt_prepared", prepared_payload())
    await append(store, job_id, "prompt_dispatch_attempted", dispatch_payload(1))
    await append(store, job_id, "human_requested", requested_payload())
    await append(store, job_id, "human_answered", answered_payload(3))
    records = await store.list_execution_records(job_id)
    assert [r["record_type"] for r in records] == [
        "prompt_prepared",
        "prompt_dispatch_attempted",
        "human_requested",
        "human_answered",
    ]


@pytest.mark.asyncio
async def test_answered_phase_must_match_its_question(store) -> None:
    """A human answer's phase must equal the referenced question's phase: a
    free-input answer cannot claim a choice question (and the other way around);
    a matching answer lands, and a two-phase wait records both stages."""
    job_id = await make_job(store)
    await append(store, job_id, "human_requested", requested_payload())  # phase choice
    with pytest.raises(ValueError, match="must match the referenced question's phase"):
        await store.insert_execution_record(
            job_id=job_id,
            record_index=2,
            record_type="human_answered",
            payload={**answered_payload(1), "phase": "input", "text": "free text"},
            created_at=now_ts(),
        )
    # Matching phase lands
    await append(store, job_id, "human_answered", answered_payload(1))
    # The input stage of a two-phase wait: a new question, then its own answer
    await append(
        store, job_id, "human_requested", {**requested_payload(), "phase": "input", "options": []}
    )
    await append(
        store,
        job_id,
        "human_answered",
        {"request_record_index": 3, "phase": "input", "text": "details", "source": "user"},
    )
    answers = [
        r
        for r in await store.list_execution_records(job_id)
        if r["record_type"] == "human_answered"
    ]
    assert [(r["record_index"], r["payload"]["phase"]) for r in answers] == [
        (2, "choice"),
        (4, "input"),
    ]


@pytest.mark.asyncio
async def test_unique_job_and_index_key_still_holds_at_db_level(store) -> None:
    """The (job_id, record_index) unique key is the database-level backstop: a
    raw duplicate insert is rejected even though the write entry already
    enforces the sequence."""
    job_id = await make_job(store)
    await append(store, job_id, "builtin_completed", builtin_payload())
    with pytest.raises(aiosqlite.IntegrityError):
        await store._conn.execute(  # noqa: SLF001 - the key is pinned at the table level
            "INSERT INTO job_execution_records(job_id, record_index, record_type,"
            " created_at, payload_json) VALUES (?, 1, 'builtin_completed', ?, '{}')",
            (job_id, now_ts()),
        )
        await store._conn.commit()  # noqa: SLF001


@pytest.mark.asyncio
async def test_record_requires_an_existing_job(store) -> None:
    """The foreign key keeps every record owned by an existing job: a record for
    an unknown job is rejected at insert time, so it can never outlive its
    session as an unowned row."""
    job_id = await make_job(store)
    with pytest.raises(aiosqlite.IntegrityError):
        await store.insert_execution_record(
            job_id="jb_missing",
            record_index=1,
            record_type="builtin_completed",
            payload=builtin_payload(),
            created_at=now_ts(),
        )
    # The real job still takes its record
    await append(store, job_id, "builtin_completed", builtin_payload())
    assert await store.max_execution_record_index(job_id) == 1


# ---- pagination ----


@pytest.mark.asyncio
async def test_pagination_reads_pages_after_cursor(store) -> None:
    """`after` is the last seen index: pages continue from there, ascending, at
    most `limit` rows; reading twice returns the same rows (no consumption)."""
    job_id = await make_job(store)
    for _ in range(5):
        await append(store, job_id, "builtin_completed", builtin_payload())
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
    await append(store, job_id, "prompt_prepared", prepared_payload())
    assert await store.max_execution_record_index(job_id) == 1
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
    follow the session's retention); other sessions' records survive."""
    job_id = await make_job(store, session_id="cs_r")
    await make_job(store, job_id="jb_keep", session_id="cs_keep", turn_id="tn_keep")
    await append(store, job_id, "prompt_prepared", prepared_payload())
    await append(store, "jb_keep", "builtin_completed", builtin_payload())
    await store.delete_session_cascade("cs_r")
    assert await store.list_execution_records(job_id) == []
    assert await store.max_execution_record_index(job_id) == 0
    kept = await store.list_execution_records("jb_keep")
    assert [r["record_index"] for r in kept] == [1]
    assert kept[0]["payload"] == builtin_payload()


# ---- the recording layer (todo: capture at the send entry / atomic job records) ----


@pytest.mark.asyncio
async def test_insert_job_with_record_lands_both_in_one_call(store) -> None:
    """insert_job with record_type / record_payload writes the job row and its
    first record together; a bad payload leaves neither (one transaction)."""
    await make_job(store, job_id="jb_plain")
    with pytest.raises(ValueError, match="phase"):
        await store.insert_job(
            job_id="jb_h1",
            turn_id="tn_r",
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
            record_type="human_requested",
            record_payload={"title": "no phase", "options": [], "inputs": []},
        )
    assert await store.get_job("jb_h1") is None
    await store.insert_job(
        job_id="jb_h2",
        turn_id="tn_r",
        session_id="cs_r",
        kind="step",
        step_id="gate",
        iteration=1,
        seq=3,
        provider="",
        agent=None,
        workdir="/tmp/x",
        prompt_json="",
        status="waiting_human",
        created_at=now_ts(),
        step_type="human",
        record_type="human_requested",
        record_payload=requested_payload(),
    )
    job = await store.get_job("jb_h2")
    assert job is not None and job["status"] == "waiting_human"
    records = await store.list_execution_records("jb_h2")
    assert [(r["record_index"], r["record_type"]) for r in records] == [(1, "human_requested")]
    assert records[0]["payload"]["phase"] == "choice"


@pytest.mark.asyncio
async def test_prompt_dispatch_pair_is_recorded_atomically(store) -> None:
    """append_prompt_dispatch_records writes the prepared record and the send
    attempt referencing it as one unit; the next dispatch continues the
    sequence; a bad payload writes nothing."""
    job_id = await make_job(store)
    await store.append_prompt_dispatch_records(
        job_id,
        purpose="initial",
        blocks=[{"type": "text", "text": "hello"}],
        redactions=[{"kind": "server_address", "occurrences": 1}],
        created_at=now_ts(),
    )
    await store.append_prompt_dispatch_records(
        job_id,
        purpose="format_retry",
        blocks=[{"type": "text", "text": "corrected"}],
        redactions=[],
        created_at=now_ts(),
    )
    records = await store.list_execution_records(job_id)
    assert [(r["record_index"], r["record_type"]) for r in records] == [
        (1, "prompt_prepared"),
        (2, "prompt_dispatch_attempted"),
        (3, "prompt_prepared"),
        (4, "prompt_dispatch_attempted"),
    ]
    assert records[0]["payload"]["purpose"] == "initial"
    assert records[1]["payload"] == {"prepared_record_index": 1}
    assert records[2]["payload"]["purpose"] == "format_retry"
    assert records[3]["payload"] == {"prepared_record_index": 3}
    # A bad purpose fails validation and leaves nothing behind
    with pytest.raises(ValueError, match="purpose"):
        await store.append_prompt_dispatch_records(
            job_id,
            purpose="resend",
            blocks=[],
            redactions=[],
            created_at=now_ts(),
        )
    assert await store.max_execution_record_index(job_id) == 4


@pytest.mark.asyncio
async def test_human_completion_writes_answer_record(store) -> None:
    """complete_human_job with an answer writes the answered record referencing
    the latest question, with the question's phase; the sequence continues."""
    await make_job(store)
    await store.insert_job(
        job_id="jb_q",
        turn_id="tn_r",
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
        record_type="human_requested",
        record_payload=requested_payload(),
    )
    question_job = "jb_q"
    assert await store.complete_human_job(
        question_job,
        finished_at=now_ts(),
        answer={"value": "yes", "source": "default"},
    )
    records = await store.list_execution_records(question_job)
    assert [(r["record_index"], r["record_type"]) for r in records] == [
        (1, "human_requested"),
        (2, "human_answered"),
    ]
    answered = records[1]["payload"]
    assert answered == {
        "request_record_index": 1,
        "phase": "choice",
        "value": "yes",
        "source": "default",
    }


@pytest.mark.asyncio
async def test_human_completion_records_managed_answer_receipt(store) -> None:
    await make_job(store)
    await store.insert_job(
        job_id="jb_managed_answer",
        turn_id="tn_r",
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
        record_type="human_requested",
        record_payload=requested_payload(),
    )
    answer_id = str(uuid4())

    assert await store.complete_human_job(
        "jb_managed_answer",
        finished_at=now_ts(),
        answer={"value": "yes", "source": "user", "managed_answer_id": answer_id},
    )

    assert await store.has_managed_answer_receipt("tn_r", answer_id) is True
    assert await store.has_managed_answer_receipt("tn_r", str(uuid4())) is False


@pytest.mark.asyncio
async def test_human_completion_without_question_records_nothing_extra(store) -> None:
    """A wait that started before recording existed completes cleanly: the job
    completes and no half answer record is written."""
    await make_job(store)
    await store.insert_job(
        job_id="jb_legacy_answer",
        turn_id="tn_r",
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
    assert await store.complete_human_job(
        "jb_legacy_answer", finished_at=now_ts(), answer={"text": "late", "source": "user"}
    )
    job = await store.get_job("jb_legacy_answer")
    assert job is not None and job["status"] == "completed"
    assert await store.list_execution_records("jb_legacy_answer") == []


@pytest.mark.asyncio
async def test_followup_phase_records_answer_and_second_question(store) -> None:
    """The two-phase switch writes both facts of the choice submit in one
    transaction: the answered record for the question just answered (the
    committed choice survives a later cancellation of the text phase) and the
    follow-up question as its own record, after the answer. A wait without a
    first question (legacy) switches without writing half a pair."""
    await make_job(store)
    await store.insert_job(
        job_id="jb_2p",
        turn_id="tn_r",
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
        record_type="human_requested",
        record_payload=requested_payload(),
    )
    followup_payload = {"phase": "input", "title": "say more", "options": [], "inputs": []}
    assert await store.switch_waiting_human_request(
        "jb_2p",
        waiting_request_json=json.dumps(followup_payload, ensure_ascii=False),
        answer={"value": "yes", "source": "user"},
        record_payload=followup_payload,
    )
    records = await store.list_execution_records("jb_2p")
    assert [(r["record_index"], r["record_type"]) for r in records] == [
        (1, "human_requested"),
        (2, "human_answered"),
        (3, "human_requested"),
    ]
    answered = records[1]["payload"]
    assert answered == {
        "request_record_index": 1,
        "phase": "choice",
        "value": "yes",
        "source": "user",
    }
    assert records[2]["payload"]["phase"] == "input"
    # Legacy: no first question -> the switch lands but no record is written
    await make_job(store, job_id="jb_legacy_switch", turn_id="tn_legacy")
    await store.insert_job(
        job_id="jb_legacy_wait",
        turn_id="tn_legacy",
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
    assert await store.switch_waiting_human_request(
        "jb_legacy_wait",
        waiting_request_json=json.dumps(followup_payload, ensure_ascii=False),
        record_payload=followup_payload,
    )
    assert await store.list_execution_records("jb_legacy_wait") == []


# ---- the dedicated transaction connection (atomic groups vs ordinary writes) ----


@pytest.mark.asyncio
async def test_rollback_on_dedicated_connection_spares_interleaved_writes(tmp_path) -> None:
    """With the dedicated transaction connection, an ordinary write that lands
    while an atomic group is open commits on its own connection: when the
    group rolls back afterwards, only the group's own statements are revoked —
    the interleaved write survives, and it was never committed on the group's
    behalf (its commit is never skipped). The interleaved write comes from a
    concurrent task, exactly like a parallel engine branch would."""
    db = Database(tmp_path / "isolated.db")
    await db.connect()
    await db.init_schema()
    isolated = Store(db.connection, db.txn_connection)

    async def interleave_ordinary_write() -> None:
        # Land inside the group's open window: the group holds the write lock,
        # so the update waits on SQLite's busy handler until the rollback
        # releases it, then commits on its own connection
        await asyncio.sleep(0.1)
        await isolated._conn.execute("UPDATE jobs SET status = 'running' WHERE job_id = 'jb_iso'")
        await isolated._conn.commit()

    try:
        await make_job(isolated, job_id="jb_iso")
        interleave = asyncio.create_task(interleave_ordinary_write())
        with pytest.raises(RuntimeError, match="boom"):
            async with isolated._atomic_write() as txn:  # noqa: SLF001 - the group primitive under test
                await isolated._insert_execution_record_row(
                    conn=txn,
                    job_id="jb_iso",
                    record_index=1,
                    record_type="builtin_completed",
                    payload=builtin_payload(),
                    created_at=now_ts(),
                )
                await asyncio.sleep(0.3)  # the group's open window
                raise RuntimeError("boom")
        await interleave
        # The group's own statement is rolled back...
        assert await isolated.list_execution_records("jb_iso") == []
        # ...the interleaved write survived on its own connection
        job = await isolated.get_job("jb_iso")
        assert job is not None and job["status"] == "running"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_atomic_groups_work_end_to_end_on_dedicated_connection(tmp_path) -> None:
    """The production wiring (Store with the dedicated transaction connection)
    runs the recording paths end to end: the dispatch pair, the job + question
    insert and the answer at completion all land with the right sequence."""
    db = Database(tmp_path / "dedicated.db")
    await db.connect()
    await db.init_schema()
    isolated = Store(db.connection, db.txn_connection)
    try:
        job_id = await make_job(isolated, job_id="jb_dedi")
        await isolated.append_prompt_dispatch_records(
            job_id,
            purpose="initial",
            blocks=[{"type": "text", "text": "hello"}],
            redactions=[],
            created_at=now_ts(),
        )
        await isolated.insert_job(
            job_id="jb_dedi_q",
            turn_id="tn_r",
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
            record_type="human_requested",
            record_payload=requested_payload(),
        )
        assert await isolated.complete_human_job(
            "jb_dedi_q", finished_at=now_ts(), answer={"value": "yes", "source": "user"}
        )
        dispatch = await isolated.list_execution_records(job_id)
        assert [r["record_type"] for r in dispatch] == [
            "prompt_prepared",
            "prompt_dispatch_attempted",
        ]
        qa = await isolated.list_execution_records("jb_dedi_q")
        assert [r["record_type"] for r in qa] == ["human_requested", "human_answered"]
        assert qa[1]["payload"]["request_record_index"] == 1
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_followup_without_answer_keeps_the_sequence_gap_free(store) -> None:
    """A switch that appends only the follow-up question (no answer record in
    between) still numbers it as the job's next record — never question + 2
    with the middle index unused."""
    await make_job(store)
    await store.insert_job(
        job_id="jb_gap",
        turn_id="tn_r",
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
        record_type="human_requested",
        record_payload=requested_payload(),
    )
    followup_payload = {"phase": "input", "title": "say more", "options": [], "inputs": []}
    assert await store.switch_waiting_human_request(
        "jb_gap",
        waiting_request_json=json.dumps(followup_payload, ensure_ascii=False),
        record_payload=followup_payload,
    )
    records = await store.list_execution_records("jb_gap")
    assert [(r["record_index"], r["record_type"]) for r in records] == [
        (1, "human_requested"),
        (2, "human_requested"),
    ]


@pytest.mark.asyncio
async def test_fallback_flag_is_set_under_the_lock(tmp_path) -> None:
    """Fallback (single-connection) groups set the explicit-transaction flag
    only while holding the lock: when two groups wait on the same lock, the
    group that runs after the first one left still runs with the flag set, so
    an ordinary write landing in its window joins its transaction (and its
    rollback revokes the write) instead of committing itself early."""
    db = Database(tmp_path / "flag.db")
    await db.connect()
    await db.init_schema()
    single = Store(db.connection)

    async def group(job_id: str, hold: float, fail: bool = False) -> None:
        async with single._atomic_write() as txn:  # noqa: SLF001 - the group primitive under test
            await single._insert_execution_record_row(
                conn=txn,
                job_id=job_id,
                record_index=999,
                record_type="builtin_completed",
                payload=builtin_payload(),
                created_at=now_ts(),
            )
            await asyncio.sleep(hold)
            if fail:
                raise RuntimeError("boom")

    async def interleave() -> None:
        # Lands inside the second group's window (after the first group left
        # the lock): with the flag correctly set it joins that group's open
        # transaction; with the flag missing it would commit itself. The
        # index continues the job's sequence as the group's marker left it
        # (999 inside the open transaction).
        await asyncio.sleep(0.3)
        await single.insert_execution_record(
            job_id="jb_flag_b",
            record_index=1000,
            record_type="builtin_completed",
            payload=builtin_payload(),
            created_at=now_ts(),
        )

    try:
        await make_job(single, job_id="jb_flag_a", session_id="cs_flag", turn_id="tn_flag_a")
        await make_job(single, job_id="jb_flag_b", session_id="cs_flag", turn_id="tn_flag_b")
        first = asyncio.create_task(group("jb_flag_a", 0.2))
        second = asyncio.create_task(group("jb_flag_b", 0.15, fail=True))
        interleave_task = asyncio.create_task(interleave())
        await first
        with pytest.raises(RuntimeError, match="boom"):
            await second
        await interleave_task
        # The first group's marker committed and stays
        first_records = await single.list_execution_records("jb_flag_a")
        assert [r["record_index"] for r in first_records] == [999]
        # The second group's marker and the interleaved write were revoked
        # together (the flag was set during the second group's window)
        assert await single.list_execution_records("jb_flag_b") == []
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_execution_records_page_snapshot_fields(store) -> None:
    """execution_records_page returns the page, the continuation cursor and the
    snapshot revision from one read: has_more is true only while rows remain
    past the page, next_after tracks the last row (the cursor on an empty
    page), and revision is the job's largest index in the same snapshot."""
    job_id = await make_job(store)
    for _ in range(5):
        await append(store, job_id, "builtin_completed", builtin_payload())
    first = await store.execution_records_page(job_id, after=0, limit=2)
    assert [r["record_index"] for r in first["items"]] == [1, 2]
    assert first["has_more"] is True
    assert first["next_after"] == 2
    assert first["revision"] == 5
    last = await store.execution_records_page(job_id, after=4, limit=2)
    assert [r["record_index"] for r in last["items"]] == [5]
    assert last["has_more"] is False
    assert last["next_after"] == 5
    past_end = await store.execution_records_page(job_id, after=5, limit=2)
    assert past_end["items"] == []
    assert past_end["has_more"] is False
    assert past_end["next_after"] == 5
    assert past_end["revision"] == 5
    empty_job = await make_job(store, job_id="jb_page_empty")
    page = await store.execution_records_page(empty_job, after=0, limit=2)
    assert page["items"] == [] and page["revision"] == 0 and page["has_more"] is False


# ---- contract tests (todo: provider switching / cancel / restart) ----


@pytest.mark.asyncio
async def test_provider_switch_attempts_keep_independent_views(store) -> None:
    """A provider switch is its own job (previous_job_id points at the failed
    attempt): each attempt carries its own dispatch records, and the views do
    not bleed into each other — per-job revision, prompt state and sequence."""
    from podium.ids import now_ts as _now
    from podium.serializers import job_api_view

    await store.insert_session(session_id="cs_att", created_at=_now())
    await store.insert_turn(
        turn_id="tn_att",
        session_id="cs_att",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "input"}],
        status="running",
        created_at=_now(),
        template_name="t",
        template_json=json.dumps({"name": "t", "steps": {"s1": {"provider": "fake"}}}),
    )
    await store.insert_job(
        job_id="jb_att1",
        turn_id="tn_att",
        session_id="cs_att",
        kind="step",
        step_id="s1",
        iteration=1,
        seq=1,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_json="[]",
        status="failed",
        created_at=_now(),
        step_type="agent",
    )
    # The replacement attempt is created with its link to the failed attempt
    # (previous_job_id is a creation fact, not an updatable column)
    await store.insert_job(
        job_id="jb_att2",
        turn_id="tn_att",
        session_id="cs_att",
        kind="step",
        step_id="s1",
        iteration=1,
        seq=2,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_json="[]",
        status="pending",
        created_at=now_ts(),
        attempt_no=2,
        previous_job_id="jb_att1",
        step_type="agent",
    )
    for job_id in ("jb_att1", "jb_att2"):
        await store.append_prompt_dispatch_records(
            job_id,
            purpose="initial",
            blocks=[{"type": "text", "text": f"prompt of {job_id}"}],
            redactions=[],
            created_at=now_ts(),
        )
    view1 = await job_api_view(store, await store.get_job("jb_att1"))
    view2 = await job_api_view(store, await store.get_job("jb_att2"))
    assert view1["previous_job_id"] is None and view2["previous_job_id"] == "jb_att1"
    # Each attempt's revision counts its own records only (one pair each)
    assert view1["execution_revision"] == 2
    assert view2["execution_revision"] == 2
    assert view1["execution_summary"]["latest_prompt_record_index"] == 1
    assert view2["execution_summary"]["latest_prompt_record_index"] == 1
    # The prompts do not bleed across attempts
    assert view1["job_id"] != view2["job_id"]
    records2 = await store.list_execution_records("jb_att2")
    assert records2[0]["payload"]["blocks"][0]["text"] == "prompt of jb_att2"


@pytest.mark.asyncio
async def test_records_survive_cancel_and_restart_marks(store) -> None:
    """Execution records are append-only facts: a cancelled wait and the
    startup recovery's incomplete marks change job states, never the records —
    a restart keeps the history readable."""
    await make_job(store, job_id="jb_surv_base", session_id="cs_surv")
    # The cancel guard only lands on a waiting job, so this one waits first
    await store.insert_job(
        job_id="jb_cancel_wait",
        turn_id="tn_surv",
        session_id="cs_surv",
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
    await store.insert_execution_record(
        job_id="jb_cancel_wait",
        record_index=1,
        record_type="prompt_prepared",
        payload=prepared_payload(),
        created_at=now_ts(),
    )
    assert await store.cancel_waiting_human_job("jb_cancel_wait", finished_at=now_ts())
    await make_job(store, job_id="jb_restart", session_id="cs_surv", turn_id="tn_surv2")
    await store.insert_execution_record(
        job_id="jb_restart",
        record_index=1,
        record_type="prompt_prepared",
        payload=prepared_payload(),
        created_at=now_ts(),
    )
    await store.mark_nonterminal_jobs_incomplete("restart_recovery", finished_at=now_ts())
    cancelled_records = await store.list_execution_records("jb_cancel_wait")
    assert [r["record_type"] for r in cancelled_records] == ["prompt_prepared"]
    job = await store.get_job("jb_cancel_wait")
    assert job["status"] == "cancelled"
    restart_records = await store.list_execution_records("jb_restart")
    assert [r["record_type"] for r in restart_records] == ["prompt_prepared"]
    restarted = await store.get_job("jb_restart")
    assert restarted["status"] == "incomplete"
