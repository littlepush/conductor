"""Engine-side tests of the built-in auto_reply step (GitLab #276, templates.md §4.4.4).

Coverage: the reply budget cycle (text + count + 1 while below max, empty text +
reset at the limit), max_reply_count = 0, two instances counting independently,
a detour keeping the count, a fresh turn starting from zero, a continuation
turn inheriting the count along the chain, only completed records restoring the
count, both built-in artifact entries (including the empty step_response
overwrite), the serialized read-compute-write of parallel entries, and the
artifact size cap.
"""

from __future__ import annotations

import asyncio
import json

import pytest
import pytest_asyncio
from test_engine import FakeRunner, make_turn

from podium.bus import Bus
from podium.conductor import artifacts as artifacts_mod
from podium.conductor.engine import Engine
from podium.db import Database
from podium.ids import new_job_id, new_turn_id, now_ts
from podium.store import Store

REPLY_TEXT = "Please review your question again."


@pytest_asyncio.fixture
async def store(tmp_path):
    """Storage for the auto_reply engine tests (the connection is closed at the end)."""
    db = Database(tmp_path / "auto_reply.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


def auto_reply_step(max_reply_count: int, true_to: str, false_to: str, **extra) -> dict:
    """One auto_reply step with the two mandatory routing rules (true / false)."""
    step = {
        "type": "auto_reply",
        "max_reply_count": max_reply_count,
        "auto_reply_content": REPLY_TEXT,
        "routing": [
            {"when": [{"output": "auto_reply", "op": "match", "value": True}], "to": true_to},
            {"when": [{"output": "auto_reply", "op": "match", "value": False}], "to": false_to},
        ],
    }
    step.update(extra)
    return step


def review_template(**gate_overrides) -> dict:
    """review --rework--> gate --true--> review; gate --false--> confirm; confirm --> end."""
    gate = auto_reply_step(2, "review", "confirm", **gate_overrides)
    return {
        "name": "t",
        "entry": "review",
        "steps": {
            "review": {
                "provider": "fake",
                "config": "review the work",
                "outputs": [
                    {"name": "verdict", "format": {"type": "enum", "values": ["rework", "pass"]}}
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "rework"}],
                        "to": "gate",
                    },
                    {"when": "otherwise", "to": "end"},
                ],
            },
            "gate": gate,
            "confirm": {
                "provider": "fake",
                "config": "confirm with a human",
                "routing": [{"when": True, "to": "end"}],
            },
        },
    }


async def run(
    store: Store,
    turn_id: str,
    session_id: str,
    template: dict,
    setup=None,
) -> None:
    """Run one turn with a scripted fake runner bound to auto-submit enum values."""
    runner = FakeRunner(store)
    if setup is not None:
        setup(runner)
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.bind(engine)
    await engine.run_turn(
        turn_id=turn_id,
        session_id=session_id,
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )


async def gate_records(store: Store, turn_id: str, step_id: str = "gate") -> list[dict]:
    """The builtin_completed payloads of the step's jobs, in job order."""
    jobs = [j for j in await store.list_jobs_by_turn(turn_id) if j["step_id"] == step_id]
    payloads = []
    for job in jobs:
        records = await store.list_execution_records(job["job_id"])
        assert [r["record_type"] for r in records] == ["builtin_completed"]
        payloads.append(records[0]["payload"])
    return payloads


@pytest.mark.asyncio
async def test_auto_reply_cycles_through_budget_then_resets(store) -> None:
    """max_reply_count = 2: true / text / 1, true / text / 2, false / empty / 0."""
    turn_id = new_turn_id()
    await make_turn(store, "s_budget", turn_id)
    await run(
        store,
        turn_id,
        "s_budget",
        review_template(),
        setup=lambda r: r.script(
            "step",
            "review",
            (["first round"], "completed"),
            (["second round"], "completed"),
            (["third round"], "completed"),
        ),
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"

    jobs = await store.list_jobs_by_turn(turn_id)
    gates = [j for j in jobs if j["step_id"] == "gate"]
    assert len(gates) == 3
    # Every completion is one engine-side job: provider = step_type = auto_reply
    assert all(
        j["provider"] == "auto_reply"
        and j["step_type"] == "auto_reply"
        and j["status"] == "completed"
        for j in gates
    )
    # The false branch routed to the human-facing confirm step exactly once
    assert [j["step_id"] for j in jobs].count("confirm") == 1

    payloads = await gate_records(store, turn_id)
    assert [
        (
            p["output"]["step_response"],
            p["output"]["auto_reply"],
            p["output"]["replied_count_before"],
            p["output"]["replied_count_after"],
        )
        for p in payloads
    ] == [(REPLY_TEXT, True, 0, 1), (REPLY_TEXT, True, 1, 2), ("", False, 2, 0)]
    # The record carries the actual input parameters
    assert payloads[0]["inputs"] == [{"max_reply_count": 2, "auto_reply_content": REPLY_TEXT}]
    assert payloads[0]["step_type"] == "auto_reply"

    # The limit entry overwrote the previous reply with the empty step_response
    response_row = await store.get_artifact(turn_id, "gate.step_response")
    assert response_row is not None and response_row["content"] == ""
    # ... and the routing boolean is the recorded false
    assert json.loads((await store.get_artifact(turn_id, "gate.auto_reply"))["content"]) is False


@pytest.mark.asyncio
async def test_auto_reply_zero_max_replies_false_on_first_entry(store) -> None:
    """max_reply_count = 0: the first entry already outputs false and an empty text."""
    turn_id = new_turn_id()
    await make_turn(store, "s_zero", turn_id)
    template = {
        "name": "t",
        "entry": "gate",
        "steps": {
            "gate": auto_reply_step(0, "confirm", "confirm"),
            "confirm": {
                "provider": "fake",
                "config": "confirm with a human",
                "routing": [{"when": True, "to": "end"}],
            },
        },
    }
    await run(store, turn_id, "s_zero", template)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    (payload,) = await gate_records(store, turn_id)
    assert payload["output"] == {
        "step_response": "",
        "auto_reply": False,
        "replied_count_before": 0,
        "replied_count_after": 0,
    }


@pytest.mark.asyncio
async def test_auto_reply_instances_count_independently(store) -> None:
    """Two auto_reply steps of the same template do not share the count."""
    turn_id = new_turn_id()
    await make_turn(store, "s_iso", turn_id)
    template = {
        "name": "t",
        "entry": "start",
        "steps": {
            "start": {
                "provider": "fake",
                "config": "start",
                "routing": [{"when": True, "to": "gate_a"}],
            },
            "gate_a": auto_reply_step(1, "gate_b", "end"),
            "gate_b": auto_reply_step(1, "end", "end"),
        },
    }
    await run(store, turn_id, "s_iso", template)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    # gate_a spent its single reply; gate_b still sees its own zero count
    (a,) = await gate_records(store, turn_id, "gate_a")
    (b,) = await gate_records(store, turn_id, "gate_b")
    assert (a["output"]["auto_reply"], a["output"]["replied_count_after"]) == (True, 1)
    assert (b["output"]["auto_reply"], b["output"]["replied_count_after"]) == (True, 1)


@pytest.mark.asyncio
async def test_auto_reply_detour_keeps_the_count(store) -> None:
    """Leaving after a true reply and coming back does not reset the count."""
    turn_id = new_turn_id()
    await make_turn(store, "s_detour", turn_id)
    template = {
        "name": "t",
        "entry": "gate",
        "steps": {
            "gate": auto_reply_step(1, "detour", "end"),
            "detour": {
                "provider": "fake",
                "config": "side work",
                "routing": [{"when": True, "to": "gate"}],
            },
        },
    }
    await run(store, turn_id, "s_detour", template)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    payloads = await gate_records(store, turn_id)
    assert [(p["output"]["auto_reply"], p["output"]["replied_count_after"]) for p in payloads] == [
        (True, 1),
        (False, 0),
    ]
    # The second entry's empty text is what the flow ends with
    assert (await store.get_artifact(turn_id, "gate.step_response"))["content"] == ""


@pytest.mark.asyncio
async def test_auto_reply_fresh_turn_starts_from_zero(store) -> None:
    """A new turn without a continuation chain does not see the previous turn's count."""
    template = {
        "name": "t",
        "entry": "gate",
        "steps": {"gate": auto_reply_step(1, "end", "end")},
    }
    first_id = new_turn_id()
    await make_turn(store, "s_fresh", first_id)
    await run(store, first_id, "s_fresh", template)
    (first,) = await gate_records(store, first_id)
    assert (first["output"]["auto_reply"], first["output"]["replied_count_after"]) == (True, 1)

    second_id = new_turn_id()
    await store.insert_turn(
        turn_id=second_id,
        session_id="s_fresh",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
    )
    await run(store, second_id, "s_fresh", template)
    (second,) = await gate_records(store, second_id)
    assert second["output"]["replied_count_before"] == 0
    assert (second["output"]["auto_reply"], second["output"]["replied_count_after"]) == (True, 1)


@pytest.mark.asyncio
async def test_auto_reply_continuation_turn_inherits_the_count(store) -> None:
    """A continuation turn reads the count from the newest record on the chain."""
    template = {
        "name": "t",
        "entry": "gate",
        "steps": {
            "gate": auto_reply_step(1, "end", "confirm"),
            "confirm": {
                "provider": "fake",
                "config": "confirm with a human",
                "routing": [{"when": True, "to": "end"}],
            },
        },
    }
    first_id = new_turn_id()
    await make_turn(store, "s_chain", first_id)
    await run(store, first_id, "s_chain", template)
    (first,) = await gate_records(store, first_id)
    assert (first["output"]["auto_reply"], first["output"]["replied_count_after"]) == (True, 1)

    second_id = new_turn_id()
    await store.insert_turn(
        turn_id=second_id,
        session_id="s_chain",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        resumed_from=first_id,
    )
    await run(store, second_id, "s_chain", template)
    (second,) = await gate_records(store, second_id)
    # Inherited: the chain's latest record replied_count_after = 1, so the
    # budget is spent and the run goes to the confirm step
    assert second["output"]["replied_count_before"] == 1
    assert (second["output"]["auto_reply"], second["output"]["replied_count_after"]) == (False, 0)
    jobs = await store.list_jobs_by_turn(second_id)
    assert any(j["step_id"] == "confirm" for j in jobs)


@pytest.mark.asyncio
async def test_auto_reply_only_completed_records_restore_the_count(store) -> None:
    """Failed jobs and other steps' records never restore the count."""
    first_id = new_turn_id()
    await make_turn(store, "s_rec", first_id)
    # A failed gate job carrying a record (impossible through the engine's own
    # writes, but the reader must stay defensive) and a completed record of a
    # different instance - both must be ignored.
    await store.insert_job(
        job_id="jb_failed",
        turn_id=first_id,
        session_id="s_rec",
        kind="step",
        step_id="gate",
        iteration=1,
        seq=1,
        provider="auto_reply",
        agent=None,
        workdir="/tmp/x",
        prompt_json="[]",
        status="failed",
        created_at=now_ts(),
        step_type="auto_reply",
    )
    await store.insert_execution_record(
        job_id="jb_failed",
        record_index=1,
        record_type="builtin_completed",
        payload={
            "step_type": "auto_reply",
            "inputs": [],
            "output": {"replied_count_after": 5},
        },
        created_at=now_ts(),
    )
    await store.insert_job(
        job_id="jb_foreign",
        turn_id=first_id,
        session_id="s_rec",
        kind="step",
        step_id="other_gate",
        iteration=1,
        seq=2,
        provider="auto_reply",
        agent=None,
        workdir="/tmp/x",
        prompt_json="[]",
        status="completed",
        created_at=now_ts(),
        step_type="auto_reply",
    )
    await store.insert_execution_record(
        job_id="jb_foreign",
        record_index=1,
        record_type="builtin_completed",
        payload={
            "step_type": "auto_reply",
            "inputs": [],
            "output": {"replied_count_after": 5},
        },
        created_at=now_ts(),
    )

    second_id = new_turn_id()
    await store.insert_turn(
        turn_id=second_id,
        session_id="s_rec",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        resumed_from=first_id,
    )
    template = {
        "name": "t",
        "entry": "gate",
        "steps": {"gate": auto_reply_step(10, "end", "end")},
    }
    await run(store, second_id, "s_rec", template)
    (payload,) = await gate_records(store, second_id)
    assert payload["output"]["replied_count_before"] == 0
    assert payload["output"]["replied_count_after"] == 1


@pytest.mark.asyncio
async def test_auto_reply_step_response_consume_once_is_kept(store) -> None:
    """The declared step_response consume setting lands on the built-in entry."""
    turn_id = new_turn_id()
    await make_turn(store, "s_once", turn_id)
    template = {
        "name": "t",
        "entry": "gate",
        "steps": {
            "gate": auto_reply_step(1, "end", "end", **{"step_response": {"consume": "once"}})
        },
    }
    await run(store, turn_id, "s_once", template)
    row = await store.get_artifact(turn_id, "gate.step_response")
    assert row["consume"] == "once"


@pytest.mark.asyncio
async def test_auto_reply_parallel_entries_serialize_on_one_count(store) -> None:
    """Two same-instance completions commit one after another, never both from one old count."""
    turn_id = new_turn_id()
    await make_turn(store, "s_par", turn_id)

    async def complete(seq: int, job_id: str) -> dict:
        return await store.insert_auto_reply_completion(
            job={
                "job_id": job_id,
                "turn_id": turn_id,
                "session_id": "s_par",
                "kind": "step",
                "step_id": "gate",
                "iteration": 1,
                "seq": seq,
                "provider": "auto_reply",
                "agent": None,
                "workdir": "/tmp/x",
                "conversation": "gate",
                "thought_level": None,
                "model": None,
                "prompt_json": "[]",
                "status": "completed",
                "created_at": now_ts(),
                "wait_kind": None,
                "waiting_request_json": None,
                "inputs_json": None,
                "attempt_no": None,
                "previous_job_id": None,
                "step_type": "auto_reply",
            },
            chain_turn_ids=[turn_id],
            step_id="gate",
            response_name="gate.step_response",
            boolean_name="gate.auto_reply",
            step_response_consume="always",
            max_reply_count=5,
            auto_reply_content=REPLY_TEXT,
        )

    first, second = await asyncio.gather(complete(1, new_job_id()), complete(2, new_job_id()))
    outcomes = sorted(
        (o["replied_count_before"], o["replied_count_after"]) for o in (first, second)
    )
    assert outcomes == [(0, 1), (1, 2)]
    payloads = await gate_records(store, turn_id)
    assert sorted(p["output"]["replied_count_before"] for p in payloads) == [0, 1]


@pytest.mark.asyncio
async def test_auto_reply_oversized_content_fails_the_turn(store) -> None:
    """A reply text over the artifact cap fails like any artifact_overflow write."""
    limit = artifacts_mod.MAX_ARTIFACT_BYTES
    artifacts_mod.configure_artifact_byte_limit(16)
    try:
        turn_id = new_turn_id()
        await make_turn(store, "s_big", turn_id)
        template = {
            "name": "t",
            "entry": "gate",
            "steps": {"gate": auto_reply_step(1, "end", "end")},
        }
        await run(store, turn_id, "s_big", template)
        row = await store.get_turn(turn_id)
        assert row["status"] == "failed"
        assert row["error_code"] == "artifact_overflow"
        # The failed entry left no record behind: nothing restores a count
        payloads = await gate_records(store, turn_id)
        assert payloads == []
    finally:
        artifacts_mod.configure_artifact_byte_limit(limit)
