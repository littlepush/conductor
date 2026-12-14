"""Engine matrix for the human confirmation node (WBS C5; design doc §4.10).

Coverage: the waiting state (job waiting_human, turn running, no spawn),
submission (contract value = verdict, materialized message values, transition
routing), the free-text + judge-step combination, timeout -> cancelled
routing, the turn-level deadline firing during a wait, and artifact /
final_response taking their values from the human input.
"""

from __future__ import annotations

import asyncio
import json

import pytest
import pytest_asyncio

from podium.bus import Bus
from podium.conductor.artifacts import write_artifact
from podium.conductor.engine import Engine, OrchestrationHandle
from podium.db import Database
from podium.ids import new_turn_id, now_ts
from podium.store import Store


@pytest_asyncio.fixture
async def store(tmp_path):
    db = Database(tmp_path / "human.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


def gate_template(**overrides) -> dict:
    template: dict = {
        "name": "gate",
        "entry": "gate",
        "steps": {
            "gate": {
                "type": "human",
                "config": "waiting human confirm",
                "outputs": [
                    {"name": "verdict", "format": {"type": "enum", "values": ["approve", "reject"]}}
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "approve"}],
                        "to": "end",
                    }
                ],
            }
        },
    }
    template.update(overrides)
    return template


async def make_turn(
    store: Store, turn_id: str, *, status: str = "running", auto_choose_enabled: bool = False
) -> None:
    await store.insert_session(session_id="cs_h", created_at=now_ts())
    await store.insert_turn(
        turn_id=turn_id,
        session_id="cs_h",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "user input"}],
        status=status,
        created_at=now_ts(),
        mode="orchestrated",
        auto_choose_enabled=auto_choose_enabled,
    )


async def wait_for_waiting(store: Store, turn_id: str) -> dict:
    """Poll until the human job enters waiting_human (the engine advances asynchronously)."""
    for _ in range(200):
        job = await store.get_waiting_human_job(turn_id)
        if job is not None:
            return job
        await asyncio.sleep(0.02)
    raise AssertionError("the human job did not enter waiting_human")


async def run_engine(
    store: Store, template: dict, turn_id: str, *, runner=None, handle=None
) -> tuple[asyncio.Task, Engine]:
    engine = Engine(
        store=store, bus=Bus(), runner=runner if runner is not None else object(), manager=None
    )
    if hasattr(runner, "on_submit") and runner.on_submit is None:
        runner.on_submit = engine.resolve_output_submit
    task = asyncio.get_running_loop().create_task(
        engine.run_turn(
            turn_id=turn_id,
            session_id="cs_h",
            template=template,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "user input"}],
            default_provider="fake",
            handle=handle,
        )
    )
    return task, engine


async def materialize_submission(
    store: Store,
    turn_id: str,
    *,
    text: str,
    verdict: str | None,
    contract: dict | None,
    origin_name: str | None = None,
) -> str:
    """Replicate the submission endpoint's settling actions: entry values written + job completed + the human message materialized. Returns the job_id."""
    job = await store.get_waiting_human_job(turn_id)
    assert job is not None, "the human job should be waiting_human"
    if contract is not None and verdict is not None:
        await write_artifact(
            store,
            turn_id=turn_id,
            session_id="cs_h",
            name=str(contract["name"]),
            job_id=job["job_id"],
            content=json.dumps(verdict, ensure_ascii=False),
            formatted=True,
            format_spec=contract["format"],
            update_mode="overwrite",
            created_at=now_ts(),
            chain_turn_ids=[turn_id],
        )
    if origin_name is not None:
        await write_artifact(
            store,
            turn_id=turn_id,
            session_id="cs_h",
            name=origin_name,
            job_id=job["job_id"],
            content=text,
            formatted=False,
            format_spec=None,
            update_mode="overwrite",
            created_at=now_ts(),
            chain_turn_ids=[turn_id],
        )
    # The endpoint's answer record: the chosen value for an enum step, the
    # submitted text otherwise (source user; the question's phase and
    # reference come from the job's question record inside the store)
    answer = (
        {"value": verdict, "source": "user"}
        if contract is not None and verdict is not None
        else {"text": text, "source": "user"}
    )
    assert await store.complete_human_job(job["job_id"], finished_at=now_ts(), answer=answer)
    await store.insert_message(
        turn_id=turn_id,
        session_id="cs_h",
        message_id=f"hu_{job['job_id']}",
        role="user",
        origin="human",
        content_blocks=[{"type": "text", "text": text}],
        content_text=text,
        started_at=now_ts(),
        ended_at=now_ts(),
        job_id=job["job_id"],
    )
    return job["job_id"]


async def wait_terminal(store: Store, turn_id: str) -> dict:
    for _ in range(200):
        row = await store.get_turn(turn_id)
        if row is not None and row["status"] not in ("pending", "running"):
            return row
        await asyncio.sleep(0.02)
    raise AssertionError("the turn did not reach a terminal state in time")


# ---- Wait -> submit -> complete ----


@pytest.mark.asyncio
async def test_declared_wait_fills_waiting_request(store) -> None:
    """The declared wait writes waiting_request_json: title = the step config summary,
    options = the marker enum (api.md §4.2d/§4.2f contract; U9 defect put back in place)."""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template()
    task, engine = await run_engine(store, template, turn_id)
    job = await wait_for_waiting(store, turn_id)
    payload = json.loads(job["waiting_request_json"])
    assert payload["kind"] == "verdict"
    assert payload["title"] == "waiting human confirm"  # step config summary
    assert payload["description"] == ""
    assert payload["options"] == ["approve", "reject"]  # the marker pattern enum
    # External presentation (job frames / jobs API share the same source): a four-field object without request_id
    from podium.serializers import job_to_api

    api = job_to_api(job)
    assert api["waiting_request"] == {
        "request_id": "",  # a declared wait has no baton-side request id (Issue #226)
        "kind": "verdict",
        "title": "waiting human confirm",
        "description": "",
        "options": ["approve", "reject"],
    }
    # A normal submission wraps up without leaving a dangling task
    job_id = await materialize_submission(
        store,
        turn_id,
        text="approve release",
        verdict="approve",
        contract=template["steps"]["gate"]["outputs"][0],
    )
    assert engine.resolve_human_input(turn_id, {"text": "approve release", "verdict": "approve"})
    await asyncio.wait_for(task, timeout=5)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert job_id == job["job_id"]


@pytest.mark.asyncio
async def test_declared_wait_without_contract_is_free_text(store) -> None:
    """A human step without a declared marker contract: kind = "input", empty options,
    the client renders a plain-text submission (verdict is still not accepted — endpoint validation unchanged)."""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template(
        entry="note",
        steps={"note": {"type": "human", "config": "please state the request"}},
        transitions=[{"from": "note", "when": {"status": "completed"}, "to": None}],
    )
    task, engine = await run_engine(store, template, turn_id)
    job = await wait_for_waiting(store, turn_id)
    payload = json.loads(job["waiting_request_json"])
    assert payload["kind"] == "input"
    assert payload["title"] == "please state the request"
    assert payload["options"] == []
    await materialize_submission(
        store,
        turn_id,
        text="please automatic fix login question",
        verdict=None,
        contract=None,
    )
    assert engine.resolve_human_input(
        turn_id, {"text": "please automatic fix login question", "verdict": None}
    )
    await asyncio.wait_for(task, timeout=5)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"


@pytest.mark.asyncio
async def test_two_phase_declared_wait_marks_choice_phase(store) -> None:
    """A human step declaring input_values (the two-phase form, Issue #219) marks its
    wait payload with phase="choice"; the jobs API view exposes the phase so the
    client can tell the follow-up wait from a plain input wait. The engine itself
    creates the wait exactly as a single-phase step — the phase switch happens in
    the submit endpoint."""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template(
        steps={
            "gate": {
                "type": "human",
                "config": "waiting human confirm",
                "input_values": ["reject"],
                "input_config": "please additional reject feedback",
                "outputs": [
                    {"name": "verdict", "format": {"type": "enum", "values": ["approve", "reject"]}}
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "approve"}],
                        "to": "end",
                    }
                ],
            }
        }
    )
    task, engine = await run_engine(store, template, turn_id)
    job = await wait_for_waiting(store, turn_id)
    payload = json.loads(job["waiting_request_json"])
    assert payload["kind"] == "verdict"
    assert payload["options"] == ["approve", "reject"]
    assert payload["phase"] == "choice"
    from podium.serializers import job_to_api

    api = job_to_api(job)
    assert api["waiting_request"] is not None
    assert api["waiting_request"]["phase"] == "choice"
    # Wrap up without leaving a dangling task (a plain pick completes at once)
    job_id = await materialize_submission(
        store,
        turn_id,
        text="approve release",
        verdict="approve",
        contract=template["steps"]["gate"]["outputs"][0],
    )
    assert engine.resolve_human_input(turn_id, {"text": "approve release", "verdict": "approve"})
    await asyncio.wait_for(task, timeout=5)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert job_id == job["job_id"]


@pytest.mark.asyncio
async def test_human_wait_submit_complete(store) -> None:
    """Wait -> submit -> completed: contract value = verdict, materialized message, transition lets through."""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template()
    task, engine = await run_engine(store, template, turn_id)
    job = await wait_for_waiting(store, turn_id)
    assert job["status"] == "waiting_human"
    row = await store.get_turn(turn_id)
    assert row["status"] == "running"  # the turn stays running (the session-busy semantics)
    job_id = await materialize_submission(
        store,
        turn_id,
        text="approve release",
        verdict="approve",
        contract=template["steps"]["gate"]["outputs"][0],
    )
    assert engine.resolve_human_input(turn_id, {"text": "approve release", "verdict": "approve"})
    await asyncio.wait_for(task, timeout=5)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert (
        row["response_text"] == "approve release"
    )  # default reply = the human materialized message
    jobs = await store.list_jobs_by_turn(turn_id)
    assert jobs[0]["status"] == "completed"
    assert jobs[0]["job_id"] == job_id
    artifact = await store.get_artifact(turn_id, "verdict")
    assert json.loads(artifact["content"]) == "approve"
    human_msgs = await store.list_job_messages(turn_id, job_id, role="user", origin="human")
    assert human_msgs and human_msgs[0]["content_text"] == "approve release"
    async with store._conn.execute(  # noqa: SLF001
        "SELECT matched, next_step_id FROM job_transitions WHERE turn_id = ?", (turn_id,)
    ) as cursor:
        assert [tuple(row) for row in await cursor.fetchall()] == [(0, None)]


# ---- Free text + judge-step combination ----


@pytest.mark.asyncio
async def test_human_free_text_then_judge_step(store) -> None:
    """Free text (no contract) -> judge step (marker contract) -> branch routing."""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    scripts = {"judge": (["determine: approve\nVERDICT: approve"], "completed")}

    class ScriptRunner:
        submit_value = None
        on_submit = None

        async def run_job(self, ctx, *, retry_decider=None):
            texts, status = scripts.get(ctx.conversation, ([], "completed"))
            for index, text in enumerate(texts):
                await store.insert_message(
                    turn_id=ctx.turn_id,
                    session_id=ctx.session_id,
                    message_id=f"m_{ctx.job_id}_{index}",
                    role="assistant",
                    origin="agent",
                    content_blocks=[{"type": "text", "text": text}],
                    content_text=text,
                    started_at=now_ts(),
                    ended_at=now_ts(),
                    job_id=ctx.job_id,
                )
            if ctx.job_id is not None:
                await store.update_job(ctx.job_id, status=status, finished_at=now_ts())
            from podium.conductor.jobs import JobOutcome

            # The output-submit simulation: a formatter job POSTs the extracted result with its own tool
            prompt_text = ctx.prompt_blocks[0]["text"] if ctx.prompt_blocks else ""
            if (
                self.on_submit is not None
                and self.submit_value is not None
                and "output-submit" in prompt_text
            ):
                import re

                token_match = re.search(r"Authorization: Bearer (\S+)", prompt_text)
                if token_match is not None:
                    self.on_submit(token_match.group(1), self.submit_value)
            # Contract extraction is triggered by the runner loop (consistent with the real JobRunner)
            if retry_decider is not None:
                await retry_decider(ctx)
            return JobOutcome(status=status)

    template = {
        "name": "free-judge",
        "entry": "note",
        "steps": {
            "note": {
                "type": "human",
                "config": "state the request",
                "routing": [{"when": True, "to": "judge"}],
            },
            "judge": {
                "provider": "fake",
                "config": "cloud maple rain hill automatic handle",
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                        "routing": [{"when": "approve", "to": "end"}],
                    }
                ],
            },
        },
    }
    script_runner = ScriptRunner()
    script_runner.submit_value = "approve"
    task, engine = await run_engine(store, template, turn_id, runner=script_runner)
    await wait_for_waiting(store, turn_id)
    await materialize_submission(
        store,
        turn_id,
        text="please automatic fix login question",
        verdict=None,
        contract=None,
    )
    assert engine.resolve_human_input(
        turn_id, {"text": "please automatic fix login question", "verdict": None}
    )
    await asyncio.wait_for(task, timeout=5)
    row = await wait_terminal(store, turn_id)
    assert row["status"] == "completed"
    assert row["response_text"] == "determine: approve\nVERDICT: approve"
    # The judge step's "previous step output" = the full human opinion text
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [(j["step_id"], j["kind"], j["status"]) for j in jobs] == [
        ("note", "step", "completed"),
        ("judge", "step", "completed"),
        ("judge", "formatter", "completed"),
    ]


@pytest.mark.asyncio
async def test_human_step_chooses_configured_default(store) -> None:
    """An enabled turn writes the configured enum value and continues without waiting."""
    turn_id = new_turn_id()
    await make_turn(store, turn_id, auto_choose_enabled=True)
    template = gate_template()
    template["steps"]["gate"]["default_value"] = "approve"
    task, _ = await run_engine(store, template, turn_id)
    await asyncio.wait_for(task, timeout=5)
    row = await wait_terminal(store, turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert jobs[0]["status"] == "completed"
    artifact = await store.get_artifact(turn_id, "verdict")
    assert json.loads(artifact["content"]) == "approve"
    messages = await store.list_job_messages(turn_id, jobs[0]["job_id"])
    assert any(m["role"] == "system" and m["origin"] == "auto_choose" for m in messages)


@pytest.mark.asyncio
async def test_turn_deadline_pauses_during_human_wait(store) -> None:
    """A human wait can outlast the template duration cap and still complete."""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template(timeout_seconds=0.2)
    task, engine = await run_engine(store, template, turn_id)
    await wait_for_waiting(store, turn_id)
    await asyncio.sleep(0.4)
    assert (await store.get_turn(turn_id))["status"] == "running"
    job_id = await materialize_submission(
        store,
        turn_id,
        text="approve",
        verdict="approve",
        contract=template["steps"]["gate"]["outputs"][0],
    )
    assert engine.resolve_human_input(
        turn_id, {"text": "approve", "verdict": "approve"}, job_id=job_id
    )
    await asyncio.wait_for(task, timeout=5)
    assert (await store.get_turn(turn_id))["status"] == "completed"


@pytest.mark.asyncio
async def test_human_artifact_and_final_response(store) -> None:
    """Human input is written into the artifact and can serve as final_response (§4.10.3 unified value sourcing)."""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template(
        final_response={"artifact": "confirmation"},
        steps={
            "gate": {
                "type": "human",
                "config": "waiting human confirm",
                "outputs": [
                    {"name": "confirmation", "format": "origin"},
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approve", "reject"]},
                        "routing": [{"when": "approve", "to": "end"}],
                    },
                ],
            }
        },
    )
    task, engine = await run_engine(store, template, turn_id)
    await wait_for_waiting(store, turn_id)
    await materialize_submission(
        store,
        turn_id,
        text="confirm content full text",
        verdict="approve",
        contract=template["steps"]["gate"]["outputs"][1],
        origin_name="confirmation",
    )
    assert engine.resolve_human_input(
        turn_id, {"text": "confirm content full text", "verdict": "approve"}
    )
    await asyncio.wait_for(task, timeout=5)
    artifact = await store.get_artifact(turn_id, "confirmation")
    assert artifact["content"] == "confirm content full text"
    row = await store.get_turn(turn_id)
    assert row["response_text"] == "confirm content full text"


# ---- C5 review-fix regressions ----


@pytest.mark.asyncio
async def test_cancel_during_human_wait(store) -> None:
    """Cancel during the wait (§4.10.3): the cancel sentinel wakes it -> job cancelled -> turn cancelled."""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    handle = OrchestrationHandle()
    template = gate_template()
    task, engine = await run_engine(store, template, turn_id, handle=handle)
    await wait_for_waiting(store, turn_id)
    # Simulate the two steps of TurnManager.cancel: set the flag + wake the sentinel
    handle.user_cancel_requested = True
    assert engine.cancel_human_wait(turn_id) is True
    await asyncio.wait_for(task, timeout=5)
    row = await wait_terminal(store, turn_id)
    assert row["status"] == "cancelled"
    assert row["response_text"] is None
    jobs = await store.list_jobs_by_turn(turn_id)
    assert jobs[0]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_missing_default_still_waits_when_auto_choose_enabled(store) -> None:
    """An enabled turn does not block publication when a human step has no default."""
    turn_id = new_turn_id()
    await make_turn(store, turn_id, auto_choose_enabled=True)
    template = gate_template()
    task, engine = await run_engine(store, template, turn_id)
    job = await wait_for_waiting(store, turn_id)
    assert not task.done()
    await materialize_submission(
        store,
        turn_id=turn_id,
        text="approve release",
        verdict="approve",
        contract=template["steps"]["gate"]["outputs"][0],
    )
    assert engine.resolve_human_input(
        turn_id, {"text": "approve release", "verdict": "approve"}, job_id=job["job_id"]
    )
    await asyncio.wait_for(task, timeout=5)
    row = await wait_terminal(store, turn_id)
    assert row["status"] == "completed"


@pytest.mark.asyncio
async def test_cancel_after_submission_completed_wins(store) -> None:
    """When the cancel sentinel wakes after the submission has settled: the guard does not take effect and it continues per completed."""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template()
    task, engine = await run_engine(store, template, turn_id)
    job = await wait_for_waiting(store, turn_id)
    # Submission settled (completed) + materialized message, but not resolved — simulating a cancel-vs-submit
    # race where the cancel side wakes first (the None sentinel)
    await write_artifact(
        store,
        turn_id=turn_id,
        session_id="cs_h",
        name="verdict",
        job_id=job["job_id"],
        content=json.dumps("approve", ensure_ascii=False),
        formatted=True,
        format_spec={"type": "enum", "values": ["approve", "reject"]},
        update_mode="overwrite",
        created_at=now_ts(),
        chain_turn_ids=[turn_id],
    )
    await store.complete_human_job(job["job_id"], finished_at=now_ts())
    await store.insert_message(
        turn_id=turn_id,
        session_id="cs_h",
        message_id=f"hu_{job['job_id']}",
        role="user",
        origin="human",
        content_blocks=[{"type": "text", "text": "approve release"}],
        content_text="approve release",
        started_at=now_ts(),
        ended_at=now_ts(),
        job_id=job["job_id"],
    )
    assert engine.cancel_human_wait(turn_id) is True  # the None sentinel wakes
    await asyncio.wait_for(task, timeout=5)
    row = await wait_terminal(store, turn_id)
    # The submission has settled: the guard does not take effect -> continues per completed (transition lets through)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert jobs[0]["status"] == "completed"


@pytest.mark.asyncio
async def test_human_job_records_step_type(store) -> None:
    """schema v23: the human wait job carries step_type='human' at creation
    (jobs.provider stays the session-default placeholder and is never the type
    source)."""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template()
    task, engine = await run_engine(store, template, turn_id)
    job = await wait_for_waiting(store, turn_id)
    assert job["kind"] == "step"
    assert job["step_type"] == "human"
    # Wrap up cleanly so no engine task dangles
    await materialize_submission(
        store,
        turn_id,
        text="approve release",
        verdict="approve",
        contract=template["steps"]["gate"]["outputs"][0],
    )
    assert engine.resolve_human_input(turn_id, {"text": "approve release", "verdict": "approve"})
    await asyncio.wait_for(task, timeout=5)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"


@pytest.mark.asyncio
async def test_human_wait_records_its_question(store) -> None:
    """The question lands with the job row (one human_requested record): the
    phase is filled even for the single question form (a wait with options is
    a choice), and the answer lands with the completion (the answer's source
    and the question's phase included)."""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template()
    task, engine = await run_engine(store, template, turn_id)
    job = await wait_for_waiting(store, turn_id)
    assert job["step_type"] == "human"
    records = await store.list_execution_records(job["job_id"])
    assert [(r["record_index"], r["record_type"]) for r in records] == [(1, "human_requested")]
    request = records[0]["payload"]
    assert request["phase"] == "choice"
    assert request["title"] == "waiting human confirm"
    assert request["options"] == ["approve", "reject"]
    # Wrap up: the answer record references the question and carries its phase
    await materialize_submission(
        store,
        turn_id,
        text="approve release",
        verdict="approve",
        contract=template["steps"]["gate"]["outputs"][0],
    )
    assert engine.resolve_human_input(turn_id, {"text": "approve release", "verdict": "approve"})
    await asyncio.wait_for(task, timeout=5)
    records = await store.list_execution_records(job["job_id"])
    assert [r["record_type"] for r in records] == ["human_requested", "human_answered"]
    answered = records[1]["payload"]
    assert answered["request_record_index"] == 1
    assert answered["phase"] == "choice"
    assert answered["value"] == "approve"
    assert answered["source"] == "user"


@pytest.mark.asyncio
async def test_free_text_wait_records_input_phase(store) -> None:
    """A human step without an enum entry asks a free input question: the
    record's phase is input (filled, never left unset)."""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template(
        entry="note",
        steps={"note": {"type": "human", "config": "please state the request"}},
        transitions=[{"from": "note", "when": {"status": "completed"}, "to": None}],
    )
    task, engine = await run_engine(store, template, turn_id)
    job = await wait_for_waiting(store, turn_id)
    records = await store.list_execution_records(job["job_id"])
    assert len(records) == 1 and records[0]["record_type"] == "human_requested"
    assert records[0]["payload"]["phase"] == "input"
    assert records[0]["payload"]["options"] == []
    await materialize_submission(
        store,
        turn_id,
        text="please automatic fix login question",
        verdict=None,
        contract=None,
    )
    assert engine.resolve_human_input(
        turn_id, {"text": "please automatic fix login question", "verdict": None}
    )
    await asyncio.wait_for(task, timeout=5)
    records = await store.list_execution_records(job["job_id"])
    answered = records[1]["payload"]
    assert answered["phase"] == "input"
    assert answered["text"] == "please automatic fix login question"
    assert answered["source"] == "user"
