"""Engine-side tests of the built-in auto_reply step (GitLab #276, templates.md §4.4.4).

Coverage: the reply budget cycle (text + count + 1 while below max, empty text +
reset at the limit), max_reply_count = 0, two instances counting independently,
a detour keeping the count, a fresh turn starting from zero, a continuation
turn inheriting the count along the chain, only completed records restoring the
count, both built-in artifact entries after every completion (the reply text
and the boolean true / empty overwrite and false), the downstream reads of the
reply text (default always on every re-entry, explicit once per written value,
the empty limit value readable by a human step), the serialized
read-compute-write of parallel entries, and the artifact size cap.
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
from podium.conductor.jobs import ActiveTurn, JobOutcome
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


async def wait_gate_artifact_pair(store: Store, turn_id: str, completion: int) -> tuple[dict, dict]:
    """Poll until the gate step's `completion`-th job committed both built-in
    artifact entries, then return (step_response row, auto_reply row).

    The entries are overwrite rows: use this together with PausingRunner (the
    next completion must not be able to commit before this observation), or a
    fast enough run can overwrite the rows of completion N before they are
    observed and the wait times out.
    """
    for _ in range(500):
        jobs = [j for j in await store.list_jobs_by_turn(turn_id) if j["step_id"] == "gate"]
        if len(jobs) >= completion:
            job = jobs[completion - 1]
            response_row = await store.get_artifact(turn_id, "gate.step_response")
            boolean_row = await store.get_artifact(turn_id, "gate.auto_reply")
            if (
                response_row is not None
                and boolean_row is not None
                and response_row["job_id"] == job["job_id"]
                and boolean_row["job_id"] == job["job_id"]
            ):
                return response_row, boolean_row
        await asyncio.sleep(0.01)
    raise AssertionError(f"gate completion {completion} did not commit both built-in entries")


async def resolve_waiting_human(
    store: Store, engine: Engine, turn_id: str, session_id: str, text: str
) -> dict:
    """Wait for the template-declared human step's wait, then answer it with one text."""
    for _ in range(500):
        job = await store.get_waiting_human_job(turn_id)
        if job is not None and engine.has_human_waiter(turn_id):
            break
        await asyncio.sleep(0.01)
    else:
        raise AssertionError("the human step did not enter waiting state")
    assert await store.complete_human_job(job["job_id"], finished_at=now_ts())
    await store.insert_message(
        turn_id=turn_id,
        session_id=session_id,
        message_id=f"human_{job['job_id']}",
        role="user",
        origin="human",
        content_blocks=[{"type": "text", "text": text}],
        content_text=text,
        started_at=now_ts(),
        ended_at=now_ts(),
        job_id=job["job_id"],
    )
    assert engine.resolve_human_input(turn_id, {"text": text})
    return job


class PausingRunner(FakeRunner):
    """FakeRunner that blocks before each execution of one step (from the
    n-th on) until the test sets `pause_event`.

    The engine-side auto_reply completions overwrite the two built-in artifact
    rows, so an observation of completion N must happen before completion N+1
    commits or the row points at the later job forever. Pausing the scripted
    step that leads back into the gate makes the observation deterministic:
    the test waits for the N-th pair, asserts it, then releases the runner.
    """

    def __init__(self, store: Store, pause_step: str, pause_from: int) -> None:
        super().__init__(store)
        self.pause_step = pause_step
        self.pause_from = pause_from
        self.pause_event = asyncio.Event()
        self._exec_count = 0

    async def _execute_once(self, ctx: ActiveTurn, key: tuple[str, str]) -> JobOutcome:
        if key[0] == "step" and key[1] == self.pause_step:
            index = self._exec_count
            self._exec_count += 1
            if index >= self.pause_from:
                await self.pause_event.wait()
                # Only one execution reaches this step at a time (the engine runs
                # the branch serially), so clearing here is race-free.
                self.pause_event.clear()
        return await super()._execute_once(ctx, key)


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
            "inputs": [{"max_reply_count": 10, "auto_reply_content": REPLY_TEXT}],
            "output": {
                "step_response": REPLY_TEXT,
                "auto_reply": True,
                "replied_count_before": 4,
                "replied_count_after": 5,
            },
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
            "inputs": [{"max_reply_count": 10, "auto_reply_content": REPLY_TEXT}],
            "output": {
                "step_response": REPLY_TEXT,
                "auto_reply": True,
                "replied_count_before": 4,
                "replied_count_after": 5,
            },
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
async def test_auto_reply_reply_text_is_read_back_on_each_reentry(store) -> None:
    """The default (always) consume lets every re-entry read the current reply text.

    Flow per GitLab #276: review --rework--> gate --true--> review ... gate
    --false--> confirm (a human step). The review step reads gate.step_response;
    each re-entry sees the reply text, every completion writes both built-in
    entries (the boolean true included), and after the limit entry the human
    step receives the recorded empty string (present, but not the previous
    reply).
    """
    turn_id = new_turn_id()
    await make_turn(store, "s_read", turn_id)
    template = {
        "name": "t",
        "entry": "review",
        "steps": {
            "review": {
                "provider": "fake",
                "config": "review the work",
                "extra_inputs": ["gate.step_response"],
                "extra_input_titles": {"gate.step_response": "Auto reply"},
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
            "gate": auto_reply_step(2, "review", "confirm"),
            "confirm": {
                "type": "human",
                "config": "confirm with a human",
                "extra_inputs": ["gate.step_response"],
                "extra_input_titles": {"gate.step_response": "Auto reply"},
                "routing": [{"when": True, "to": "end"}],
            },
        },
    }
    runner = PausingRunner(store, pause_step="review", pause_from=1)
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.bind(engine)
    runner.script(
        "step",
        "review",
        (["first round"], "completed"),
        (["second round"], "completed"),
        (["third round"], "completed"),
    )
    task = asyncio.create_task(
        engine.run_turn(
            turn_id=turn_id,
            session_id="s_read",
            template=template,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "x"}],
            default_provider="fake",
        )
    )
    try:
        # Both successful completions write the reply text and the boolean true.
        # The runner waits before the next review, so each pair is observed
        # before the following completion can overwrite the rows.
        for completion in (1, 2):
            response_row, boolean_row = await wait_gate_artifact_pair(store, turn_id, completion)
            assert response_row["content"] == REPLY_TEXT
            assert json.loads(boolean_row["content"]) is True
            runner.pause_event.set()
        # The limit completion overwrites both entries with the empty text / false
        response_row, boolean_row = await wait_gate_artifact_pair(store, turn_id, 3)
        assert response_row["content"] == ""
        assert json.loads(boolean_row["content"]) is False

        # The false branch reached the human step; its banner snapshot carries
        # the recorded empty string (the input is present, the old text is not).
        confirm_job = await resolve_waiting_human(store, engine, turn_id, "s_read", "ack")
        await asyncio.wait_for(task, 10)
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"

    review_prompts = [
        e["prompt"] for e in runner.executions if e["kind"] == "step" and e["step"] == "review"
    ]
    assert len(review_prompts) == 3
    # The first entry has no gate output yet; both re-entries read the reply text
    assert "# Additional Input: Auto reply" not in review_prompts[0]
    for prompt in review_prompts[1:]:
        assert f"# Additional Input: Auto reply\n{REPLY_TEXT}" in prompt

    banner = json.loads(confirm_job["waiting_request_json"])
    assert banner["inputs"] == [
        {"name": "gate.step_response", "content": "", "prompt_title": "Auto reply"}
    ]
    assert json.loads(confirm_job["inputs_json"]) == [
        {"name": "gate.step_response", "present": True, "prompt_title": "Auto reply"}
    ]


@pytest.mark.asyncio
async def test_auto_reply_step_response_consume_once_follows_the_read_rules(store) -> None:
    """An explicit consume=once is read exactly once per written value.

    gate declares step_response consume=once. reader_a reads the reply text and
    consumes it: reader_b, running before the next gate completion, sees no
    value. Each gate completion overwrites the entry and re-arms it, so
    reader_a's next entry reads the new value once; after the limit entry the
    recorded empty string is readable exactly once by the human step, too.
    """
    turn_id = new_turn_id()
    await make_turn(store, "s_once_read", turn_id)
    template = {
        "name": "t",
        "entry": "gate",
        "steps": {
            "gate": auto_reply_step(
                2, "reader_a", "confirm", **{"step_response": {"consume": "once"}}
            ),
            "reader_a": {
                "provider": "fake",
                "config": "first reader",
                "extra_inputs": ["gate.step_response"],
                "extra_input_titles": {"gate.step_response": "Auto reply"},
                "routing": [{"when": True, "to": "reader_b"}],
            },
            "reader_b": {
                "provider": "fake",
                "config": "second reader",
                "extra_inputs": ["gate.step_response"],
                "extra_input_titles": {"gate.step_response": "Auto reply"},
                "routing": [{"when": True, "to": "gate"}],
            },
            "confirm": {
                "type": "human",
                "config": "confirm with a human",
                "extra_inputs": ["gate.step_response"],
                "extra_input_titles": {"gate.step_response": "Auto reply"},
                "routing": [{"when": True, "to": "end"}],
            },
        },
    }
    runner = PausingRunner(store, pause_step="reader_b", pause_from=0)
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.bind(engine)
    runner.script("step", "reader_a", (["reading a1"], "completed"), (["reading a2"], "completed"))
    runner.script("step", "reader_b", (["reading b1"], "completed"), (["reading b2"], "completed"))
    task = asyncio.create_task(
        engine.run_turn(
            turn_id=turn_id,
            session_id="s_once_read",
            template=template,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "x"}],
            default_provider="fake",
        )
    )
    try:
        # Every completion commits both built-in entries: reply text + boolean
        # true twice, then the empty text + false of the limit entry. The runner
        # waits before the second reader of each round, so each pair is observed
        # before the following completion can overwrite the rows.
        expected = [(REPLY_TEXT, True), (REPLY_TEXT, True), ("", False)]
        for completion, (text, boolean) in enumerate(expected, start=1):
            response_row, boolean_row = await wait_gate_artifact_pair(store, turn_id, completion)
            assert response_row["content"] == text
            assert json.loads(boolean_row["content"]) is boolean
            runner.pause_event.set()

        confirm_job = await resolve_waiting_human(store, engine, turn_id, "s_once_read", "ack")
        await asyncio.wait_for(task, 10)
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"

    reader_a_prompts = [
        e["prompt"] for e in runner.executions if e["kind"] == "step" and e["step"] == "reader_a"
    ]
    reader_b_prompts = [
        e["prompt"] for e in runner.executions if e["kind"] == "step" and e["step"] == "reader_b"
    ]
    assert len(reader_a_prompts) == 2 and len(reader_b_prompts) == 2
    # Each completed reply is readable exactly once: reader_a of the same round
    # got the text, reader_b got nothing (the once mark is not reset by a read).
    for prompt in reader_a_prompts:
        assert f"# Additional Input: Auto reply\n{REPLY_TEXT}" in prompt
    for prompt in reader_b_prompts:
        assert "# Additional Input: Auto reply" not in prompt

    jobs = await store.list_jobs_by_turn(turn_id)
    reader_b_jobs = [j for j in jobs if j["step_id"] == "reader_b"]
    assert [json.loads(j["inputs_json"]) for j in reader_b_jobs] == [
        [{"name": "gate.step_response", "present": False, "prompt_title": "Auto reply"}]
    ] * 2

    # The limit entry's empty string re-armed the entry: the human step's single
    # read is present with the empty content (and no old reply text).
    banner = json.loads(confirm_job["waiting_request_json"])
    assert banner["inputs"] == [
        {"name": "gate.step_response", "content": "", "prompt_title": "Auto reply"}
    ]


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


@pytest.mark.asyncio
async def test_auto_reply_limit_entry_ignores_the_oversized_configured_text(store) -> None:
    """The cap applies to the actual output: at the limit the text is "" and always fits,
    so even an oversized configured content still completes (max_reply_count = 0)."""
    limit = artifacts_mod.MAX_ARTIFACT_BYTES
    artifacts_mod.configure_artifact_byte_limit(16)
    try:
        turn_id = new_turn_id()
        await make_turn(store, "s_big0", turn_id)
        template = {
            "name": "t",
            "entry": "gate",
            "steps": {"gate": auto_reply_step(0, "end", "end")},
        }
        await run(store, turn_id, "s_big0", template)
        row = await store.get_turn(turn_id)
        assert row["status"] == "completed"
        (payload,) = await gate_records(store, turn_id)
        assert payload["output"]["step_response"] == ""
        assert payload["output"]["auto_reply"] is False
    finally:
        artifacts_mod.configure_artifact_byte_limit(limit)


@pytest.mark.asyncio
async def test_auto_reply_write_entry_rejects_an_oversized_output(store) -> None:
    """The store write entry enforces the same cap: an oversized actual output
    raises ArtifactOverflow and leaves no job, record or artifact behind."""
    from podium.conductor.artifacts import ArtifactOverflow

    limit = artifacts_mod.MAX_ARTIFACT_BYTES
    artifacts_mod.configure_artifact_byte_limit(16)
    try:
        turn_id = new_turn_id()
        await make_turn(store, "s_bigstore", turn_id)
        job_id = new_job_id()
        with pytest.raises(ArtifactOverflow):
            await store.insert_auto_reply_completion(
                job={
                    "job_id": job_id,
                    "turn_id": turn_id,
                    "session_id": "s_bigstore",
                    "kind": "step",
                    "step_id": "gate",
                    "iteration": 1,
                    "seq": 1,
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
        assert await store.get_job(job_id) is None
        assert await store.get_artifact(turn_id, "gate.step_response") is None
        assert await store.get_artifact(turn_id, "gate.auto_reply") is None
    finally:
        artifacts_mod.configure_artifact_byte_limit(limit)


VALID_RECORD_PAYLOAD = {
    "step_type": "auto_reply",
    "inputs": [{"max_reply_count": 2, "auto_reply_content": REPLY_TEXT}],
    "output": {
        "step_response": REPLY_TEXT,
        "auto_reply": True,
        "replied_count_before": 0,
        "replied_count_after": 1,
    },
}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.update(inputs=[]),
        lambda p: p["inputs"][0].update(max_reply_count=True),
        lambda p: p["inputs"][0].update(max_reply_count=-1),
        lambda p: p["inputs"][0].update(auto_reply_content=12),
        lambda p: p["inputs"][0].update(unexpected=True),
        lambda p: p.update(output=[]),
        lambda p: p["output"].update(step_response=None),
        lambda p: p["output"].update(auto_reply="true"),
        lambda p: p["output"].update(replied_count_before=-1),
        lambda p: p["output"].update(replied_count_after=True),
        lambda p: p["output"].pop("replied_count_after"),
    ],
)
async def test_auto_reply_record_shape_is_validated_at_the_write_entry(store, mutate) -> None:
    """The generic record write entry rejects any auto_reply record that does not
    carry exactly one input object and the four typed output fields."""
    turn_id = new_turn_id()
    await make_turn(store, "s_shape", turn_id)
    await store.insert_job(
        job_id="jb_shape",
        turn_id=turn_id,
        session_id="s_shape",
        kind="step",
        step_id="gate",
        iteration=1,
        seq=1,
        provider="auto_reply",
        agent=None,
        workdir="/tmp/x",
        prompt_json="[]",
        status="completed",
        created_at=now_ts(),
        step_type="auto_reply",
    )
    payload = json.loads(json.dumps(VALID_RECORD_PAYLOAD))
    mutate(payload)
    with pytest.raises(ValueError):
        await store.insert_execution_record(
            job_id="jb_shape",
            record_index=1,
            record_type="builtin_completed",
            payload=payload,
            created_at=now_ts(),
        )


@pytest.mark.asyncio
async def test_auto_reply_count_follows_the_commit_order_not_the_timestamp(store) -> None:
    """A record committed earlier never wins over a later completion, even with a
    later created_at and a bigger turn-local seq (created_at is taken before the
    commit and seq is only ordered inside one turn)."""
    template = {
        "name": "t",
        "entry": "gate",
        "steps": {"gate": auto_reply_step(10, "end", "end")},
    }
    first_id = new_turn_id()
    await make_turn(store, "s_order", first_id)
    await run(store, first_id, "s_order", template)
    (first,) = await gate_records(store, first_id)
    assert first["output"]["replied_count_after"] == 1

    # Fabricate an ancestor-turn record stamped with a far-future created_at
    # and a huge turn-local seq. It is committed BEFORE the second turn's run,
    # so it genuinely is the latest record at that moment: the second turn
    # reads 7. The old (created_at, seq) ordering would keep preferring it in
    # later turns even after newer completions commit.
    await store.insert_job(
        job_id="jb_stale",
        turn_id=first_id,
        session_id="s_order",
        kind="step",
        step_id="gate",
        iteration=2,
        seq=99,
        provider="auto_reply",
        agent=None,
        workdir="/tmp/x",
        prompt_json="[]",
        status="completed",
        created_at="2999-01-01T00:00:00.000Z",
        step_type="auto_reply",
    )
    payload = json.loads(json.dumps(VALID_RECORD_PAYLOAD))
    payload["output"]["replied_count_before"] = 6
    payload["output"]["replied_count_after"] = 7
    await store.insert_execution_record(
        job_id="jb_stale",
        record_index=1,
        record_type="builtin_completed",
        payload=payload,
        created_at="2999-01-01T00:00:00.000Z",
    )

    second_id = new_turn_id()
    await store.insert_turn(
        turn_id=second_id,
        session_id="s_order",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        resumed_from=first_id,
    )
    await run(store, second_id, "s_order", template)
    (second,) = await gate_records(store, second_id)
    # At that moment the fabricated record was the latest committed one
    assert second["output"]["replied_count_before"] == 7
    assert second["output"]["replied_count_after"] == 8

    third_id = new_turn_id()
    await store.insert_turn(
        turn_id=third_id,
        session_id="s_order",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        resumed_from=second_id,
    )
    await run(store, third_id, "s_order", template)
    (third,) = await gate_records(store, third_id)
    # The genuinely latest completion (second turn, count 8) wins - not the
    # stale record with its future timestamp and bigger turn-local seq
    assert third["output"]["replied_count_before"] == 8
    assert third["output"]["replied_count_after"] == 9


@pytest.mark.asyncio
async def test_auto_reply_step_inside_a_sub_template(store) -> None:
    """An auto_reply step nested in a sub-template call routes on the bare
    signal after the namespace rewrite (Issue #285: the rewritten atom read
    ``work#0#auto_reply``, both rules missed, and the turn failed with
    no_transition right after the first reply).

    analyze routes back to the gate unconditionally, so the flow must loop
    analyze -> gate three times: two replies (true), then the budget-exhausted
    false that ends the call through the synthetic return step; the parent
    turn completes.
    """
    turn_id = new_turn_id()
    await make_turn(store, "cs_auto_reply_sub", turn_id)
    template = {
        "name": "parent",
        "entry": "work",
        "steps": {
            "work": {
                "type": "sub_template",
                "template": {
                    "name": "child",
                    "entry": "analyze",
                    "steps": {
                        "analyze": {
                            "provider": "fake",
                            "config": "analyze the problem",
                            # reads the reply text back on every re-entry (the
                            # namespaced gate.step_response artifact)
                            "extra_inputs": ["gate.step_response"],
                            "routing": [{"when": True, "to": "gate"}],
                        },
                        "gate": auto_reply_step(2, "analyze", "end"),
                    },
                },
                "routing": [{"when": True, "to": "end"}],
            }
        },
    }
    await run(store, turn_id, "cs_auto_reply_sub", template)

    # The headline: the turn completes instead of dying with no_transition
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"

    # The true branch looped back to analyze twice before the false branch
    # ended the call: analyze runs 3 times, the gate replies 3 times
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs].count("work#0#analyze") == 3
    payloads = await gate_records(store, turn_id, step_id="work#0#gate")
    assert [(p["output"]["step_response"], p["output"]["auto_reply"]) for p in payloads] == [
        (REPLY_TEXT, True),
        (REPLY_TEXT, True),
        ("", False),
    ]

    # The built-in boolean artifact carries the namespaced step id, and the
    # final value is the limit-reached false
    boolean_row = await store.get_artifact(turn_id, "work#0#gate.auto_reply")
    assert boolean_row is not None and json.loads(boolean_row["content"]) is False
