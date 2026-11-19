"""Sub-template execution tests (the engine runs rewritten child bodies as ordinary steps).

Covers: one call per for_each item with explicit new/reuse history selection, the
rework loop inside one call reusing its slots, the child's final_response
becoming the parent step's step_response, empty lists skipping the call,
child failures failing the turn without advancing the list, a missing
embedded snapshot, and the continuation of an interrupted call from its
broken child step.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
import pytest_asyncio
from test_engine import FakeRunner, make_turn

from podium.bus import Bus
from podium.conductor import artifacts as artifacts_mod
from podium.conductor.engine import Engine
from podium.conductor.resume import decide_resume
from podium.db import Database
from podium.ids import new_turn_id, now_ts
from podium.store import Store


@pytest_asyncio.fixture
async def store(tmp_path):
    db = Database(tmp_path / "sub.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection, db.txn_connection)
    yield s
    await db.close()


class StepKeyedRunner(FakeRunner):
    """The FakeRunner keyed by the job row's step id.

    Sub-template child steps run under namespaced ids with hashed
    conversation slots, so the slot cannot key the scripts; the job row is
    authoritative.
    """

    async def run_job(self, ctx, *, retry_decider=None):
        decider = retry_decider if retry_decider is not None else self.retry_decider
        row = await self.store.get_job(ctx.job_id)
        kind = str(row["kind"]) if row else "step"
        key = (kind, str(row["step_id"]) if row else (ctx.conversation or "_main"))
        outcome = await self._execute_once(ctx, key)
        while not ctx.stop_requested and decider is not None and await decider(ctx):
            ctx.format_retry_count += 1
            ctx.stop_reason = None
            ctx.process = None
            ctx.baton_instance = None
            if ctx.job_id is not None:
                await self.store.update_job(ctx.job_id, format_retry_count=ctx.format_retry_count)
            outcome = await self._execute_once(ctx, key)
        return outcome


def child_body() -> dict:
    """CodeReview: coding -> review, rework loops back to coding."""
    return {
        "name": "CodeReview",
        "inputs": ["task"],
        "entry": "coding",
        "steps": {
            "coding": {
                "provider": "fake",
                "config": "code the task",
                "extra_inputs": ["task"],
                "routing": [{"when": True, "to": "review"}],
            },
            "review": {
                "provider": "fake",
                "config": "review the code",
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approved", "needs_changes"]},
                    }
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "approved"}],
                        "to": "end",
                    },
                    {"when": "otherwise", "to": "coding"},
                ],
            },
        },
    }


def parent_body(**overrides) -> dict:
    """FeatureDevelop: for_each over the todos, one CodeReview call per item."""
    body: dict = {
        "name": "FeatureDevelop",
        "entry": "plan",
        "steps": {
            "plan": {
                "provider": "fake",
                "config": "list the todos",
                "outputs": [
                    {"name": "todos", "format": {"type": "list", "items": {"type": "string"}}}
                ],
                "routing": [{"when": True, "to": "each"}],
            },
            "each": {
                "type": "for_each",
                "items": "todos",
                "routing": [
                    {"when": [{"output": "has_item", "op": "match", "value": True}], "to": "work"},
                    {"when": [{"output": "has_item", "op": "match", "value": False}], "to": "mr"},
                ],
            },
            "work": {
                "type": "sub_template",
                "template_ref": "CodeReview",
                "inputs": {"task": "each.item"},
                "routing": [{"when": True, "to": "each"}],
            },
            "mr": {
                "provider": "fake",
                "config": "open the merge request",
                "routing": [{"when": True, "to": "end"}],
            },
        },
        "final_response": {"artifact": "mr.step_response"},
    }
    body.update(overrides)
    return body


def embedded_parent(**overrides) -> dict:
    body = parent_body(**overrides)
    body["steps"]["work"]["template"] = child_body()
    return body


async def run_engine(store: Store, template: dict, turn_id: str, runner: StepKeyedRunner) -> dict:
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_s",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "develop the feature"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row is not None and row["status"] not in ("pending", "running")
    return row


class SubmitQueue:
    """Per-step scripted submit values popped in order (formatter channel)."""

    def __init__(self, values: dict[str, list[Any]]):
        self.values = {key: list(queue) for key, queue in values.items()}

    def __call__(self, step_id: str, prompt_text: str) -> Any:
        queue = self.values.get(step_id)
        if queue:
            return queue.pop(0)
        return "approved"


@pytest.mark.asyncio
@pytest.mark.parametrize("conversation", [None, "reuse", "new", "mixed"])
async def test_each_item_gets_its_own_call_and_histories(store, conversation) -> None:
    """Calls isolate artifacts and follow the incoming history policy, including deduplication."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_s", turn_id)
    runner = StepKeyedRunner(store)
    runner.submit_value = SubmitQueue(
        {
            "plan": [["one", "two"]],
            "work#1#review": ["needs_changes", "approved"],
            "work#2#review": ["approved"],
        }
    )
    runner.script("step", "plan", (["the todos"], "completed"))
    runner.script("step", "mr", (["merge request opened"], "completed"))
    # call 1: one rework round inside the same item
    runner.script(
        "step", "work#1#coding", (["code one"], "completed"), (["rework one"], "completed")
    )
    runner.script(
        "step", "work#1#review", (["review one"], "completed"), (["review one again"], "completed")
    )
    # call 2: straight approval
    runner.script("step", "work#2#coding", (["code two"], "completed"))
    runner.script("step", "work#2#review", (["review two"], "completed"))
    template = embedded_parent()
    if conversation == "mixed":
        rule = template["steps"]["each"]["routing"][0]
        rule["conversation"] = "new"
        rule["continue"] = True
        template["steps"]["each"]["routing"].insert(
            1, {**rule, "conversation": "reuse", "continue": False}
        )
    elif conversation is not None:
        template["steps"]["each"]["routing"][0]["conversation"] = conversation
    row = await run_engine(store, template, turn_id, runner)
    assert row["status"] == "completed"
    assert row["response_text"] == "merge request opened"

    jobs = await store.list_jobs_by_turn(turn_id)
    coding_jobs = [job for job in jobs if job["step_id"] == "work#1#coding"]
    assert len(coding_jobs) == 2
    # within one call the slot is stable, and it is a hashed sub_ slot
    assert coding_jobs[0]["conversation"] == coding_jobs[1]["conversation"]
    assert coding_jobs[0]["conversation"].startswith("sub_")
    item2_coding = [job for job in jobs if job["step_id"] == "work#2#coding"]
    assert len(item2_coding) == 1
    assert (item2_coding[0]["conversation"] != coding_jobs[0]["conversation"]) == (
        conversation in ("new", "mixed")
    )
    # The parent call records the selected history context.
    work_jobs = [job for job in jobs if job["step_id"] == "work"]
    assert len(work_jobs) == 2
    assert (work_jobs[0]["conversation"] != work_jobs[1]["conversation"]) == (
        conversation in ("new", "mixed")
    )
    assert all(job["status"] == "completed" for job in work_jobs)
    # the review steps also reuse their slot within the call (formatter jobs
    # share the step id; only the step jobs carry the agent slot)
    review_jobs = [
        job for job in jobs if job["step_id"] == "work#1#review" and job["kind"] == "step"
    ]
    assert len(review_jobs) == 2
    assert review_jobs[0]["conversation"] == review_jobs[1]["conversation"]
    # the for_each cursor advanced: three entries (two items + the exhaustion pass)
    each_jobs = [job for job in jobs if job["step_id"] == "each"]
    assert len(each_jobs) == 3
    # the merge step runs once, on the plain parent slot
    mr_jobs = [job for job in jobs if job["step_id"] == "mr"]
    assert len(mr_jobs) == 1 and mr_jobs[0]["conversation"] == "mr"
    # the input artifact of each call holds that item's snapshot
    for ordinal, item in ((1, "one"), (2, "two")):
        artifact = await store.get_artifact(turn_id, f"work#{ordinal}#task")
        assert artifact is not None and artifact["content"] == f'"{item}"'


@pytest.mark.asyncio
async def test_child_final_response_becomes_the_step_response(store) -> None:
    """The child's final_response key becomes the parent step's step_response and the turn reply."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_s", turn_id)
    child = {
        "name": "solo",
        "entry": "only",
        "steps": {
            "only": {
                "provider": "fake",
                "config": "do it",
                "outputs": [{"name": "summary", "format": {"type": "string"}}],
            }
        },
        "final_response": {"artifact": "summary"},
    }
    body = parent_body()
    body["steps"]["work"]["template"] = child
    # the call is the terminal step: no routing after it; the default
    # final_response rule (the last step's output) applies
    body["steps"]["each"]["routing"][0]["to"] = "work"
    body["steps"]["work"]["routing"] = []
    body.pop("final_response")
    runner = StepKeyedRunner(store)
    runner.submit_value = SubmitQueue({"plan": [["one"]], "work#1#only": ["the summary"]})
    runner.script("step", "plan", (["the todos"], "completed"))
    runner.script("step", "work#1#only", (["assistant text"], "completed"))
    row = await run_engine(store, body, turn_id, runner)
    assert row["status"] == "completed"
    artifact = await store.get_artifact(turn_id, "work.step_response")
    # a formatted value is stored as its JSON text (same as any referenced key)
    assert artifact is not None and artifact["content"] == '"the summary"'
    # the default final_response rule reads the sub step's reply
    assert row["response_text"] == '"the summary"'
    work_job = [job for job in await store.list_jobs_by_turn(turn_id) if job["step_id"] == "work"]
    assert len(work_job) == 1 and work_job[0]["status"] == "completed"


@pytest.mark.asyncio
async def test_call_extra_inputs_become_shared_child_materials(store) -> None:
    """A child receives selected parent output on every agent step without sharing turn input."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_s", turn_id)
    template = {
        "entry": "find_problem",
        "steps": {
            "find_problem": {
                "provider": "fake",
                "config": "Find the problem",
                "routing": [{"when": True, "to": "fix_code"}],
            },
            "fix_code": {
                "type": "sub_template",
                "template_ref": "Develop",
                "extra_inputs": ["find_problem.step_response"],
                "extra_input_titles": {"find_problem.step_response": "Problem description"},
                "template": {
                    "name": "Develop",
                    "entry": "write_code",
                    "steps": {
                        "write_code": {
                            "provider": "fake",
                            "config": "Write code",
                            "routing": [{"when": True, "to": "review_code"}],
                        },
                        "review_code": {"provider": "fake", "config": "Review code"},
                    },
                },
            },
        },
    }
    runner = StepKeyedRunner(store)
    runner.script("step", "find_problem", (["The defect is in the parser."], "completed"))
    runner.script("step", "fix_code#1#write_code", (["Code written"], "completed"))
    runner.script("step", "fix_code#1#review_code", (["Code reviewed"], "completed"))

    row = await run_engine(store, template, turn_id, runner)
    assert row["status"] == "completed", row.get("error_message")
    jobs = await store.list_jobs_by_turn(turn_id)
    call_job = next(job for job in jobs if job["step_id"] == "fix_code")
    combined_input = json.loads(call_job["prompt_json"])[0]["text"]
    assert combined_input == (
        "# Additional Input: Problem description\nThe defect is in the parser."
    )
    for step_id in ("fix_code#1#write_code", "fix_code#1#review_code"):
        child_job = next(job for job in jobs if job["step_id"] == step_id)
        prompt = json.loads(child_job["prompt_json"])[0]["text"]
        assert combined_input in prompt
        assert "# Additional Input: Problem description" in prompt
    assert json.loads(call_job["inputs_json"]) == [
        {
            "name": "find_problem.step_response",
            "display_name": "find_problem.step_response",
            "kind": "extra",
            "material_scope": "call",
            "present": True,
            "content": "The defect is in the parser.",
            "prompt_title": "Problem description",
        }
    ]


@pytest.mark.asyncio
async def test_call_reads_same_once_source_for_mapping_and_additional_input(
    store, monkeypatch
) -> None:
    """One source can fill a child input and the saved call input with one consume-once read."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_s", turn_id)
    previewed_names: list[str] = []
    original_preview = artifacts_mod.preview_artifact_for_prompt

    async def counted_preview(
        store_arg: Store,
        chain_turn_ids: list[str],
        name: str,
        *,
        reader_activation_id: int | None,
        live_activation_ids: set[int] | None = None,
    ) -> Any:
        previewed_names.append(name)
        return await original_preview(
            store_arg,
            chain_turn_ids,
            name,
            reader_activation_id=reader_activation_id,
            live_activation_ids=live_activation_ids,
        )

    monkeypatch.setattr(artifacts_mod, "preview_artifact_for_prompt", counted_preview)
    template = {
        "entry": "prepare",
        "steps": {
            "prepare": {
                "provider": "fake",
                "config": "Prepare the source",
                "step_response": {"consume": "once"},
                "routing": [{"when": True, "to": "work"}],
            },
            "work": {
                "type": "sub_template",
                "template_ref": "Child",
                "inputs": {"task": "prepare.step_response"},
                "extra_inputs": ["prepare.step_response"],
                "extra_input_titles": {"prepare.step_response": "Prepared source"},
                "template": {
                    "inputs": ["task"],
                    "entry": "write",
                    "steps": {
                        "write": {
                            "provider": "fake",
                            "config": "Write the result",
                            "extra_inputs": ["task"],
                        }
                    },
                },
            },
        },
    }
    runner = StepKeyedRunner(store)
    runner.script("step", "prepare", (["Prepared content"], "completed"))
    runner.script("step", "work#1#write", (["Done"], "completed"))

    row = await run_engine(store, template, turn_id, runner)
    assert row["status"] == "completed", row.get("error_message")
    jobs = await store.list_jobs_by_turn(turn_id)
    call_job = next(job for job in jobs if job["step_id"] == "work")
    child_job = next(job for job in jobs if job["step_id"] == "work#1#write")
    assert json.loads(call_job["inputs_json"]) == [
        {
            "name": "task",
            "source": "prepare.step_response",
            "kind": "mapped",
            "present": True,
            "content": "Prepared content",
        },
        {
            "name": "prepare.step_response",
            "display_name": "prepare.step_response",
            "kind": "extra",
            "material_scope": "call",
            "present": True,
            "content": "Prepared content",
            "prompt_title": "Prepared source",
        },
    ]
    call_input = json.loads(call_job["prompt_json"])[0]["text"]
    assert "# Additional Input: Prepared source\nPrepared content" in call_input
    child_prompt = json.loads(child_job["prompt_json"])[0]["text"]
    assert "# Additional Input: task\nPrepared content" in child_prompt
    mapped = await store.get_artifact(turn_id, "work#1#task")
    assert mapped is not None and mapped["content"] == "Prepared content"
    source = await store.get_artifact(turn_id, "prepare.step_response")
    assert source is not None and source["consumed_cohort"] is not None
    assert previewed_names.count("prepare.step_response") == 1


@pytest.mark.asyncio
async def test_call_input_consumption_rolls_back_when_state_write_is_interrupted(
    store, monkeypatch
) -> None:
    """An interruption during the call transaction leaves a once value readable."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_s", turn_id)
    await artifacts_mod.write_artifact(
        store,
        turn_id=turn_id,
        session_id="cs_s",
        name="seed",
        job_id="seed_job",
        content="Saved once",
        consume="once",
        created_at=now_ts(),
    )
    template = {
        "entry": "work",
        "steps": {
            "work": {
                "type": "sub_template",
                "template_ref": "Child",
                "extra_inputs": ["seed"],
                "template": {
                    "entry": "write",
                    "steps": {"write": {"provider": "fake", "config": "Write"}},
                },
            }
        },
    }
    runner = StepKeyedRunner(store)
    runner.script("step", "work#0#write", (["Done"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    original_insert = store._insert_job_row
    interrupted = False

    async def interrupt_after_consumption(**kwargs) -> None:
        nonlocal interrupted
        if kwargs.get("step_type") == "sub_template" and not interrupted:
            interrupted = True
            raise asyncio.CancelledError
        await original_insert(**kwargs)

    monkeypatch.setattr(store, "_insert_job_row", interrupt_after_consumption)
    with pytest.raises(asyncio.CancelledError):
        await engine.run_turn(
            turn_id=turn_id,
            session_id="cs_s",
            template=template,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "develop the feature"}],
            default_provider="fake",
        )

    artifact = await store.get_artifact(turn_id, "seed")
    assert artifact is not None and artifact["consumed_cohort"] is None
    assert await store.list_jobs_by_turn(turn_id) == []
    assert await store.list_job_transitions_by_turn(turn_id) == []

    monkeypatch.setattr(store, "_insert_job_row", original_insert)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_s",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "develop the feature"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row is not None and row["status"] == "completed"
    call_job = next(
        job for job in await store.list_jobs_by_turn(turn_id) if job["step_id"] == "work"
    )
    assert "# Additional Input: seed\nSaved once" in json.loads(call_job["prompt_json"])[0]["text"]


@pytest.mark.asyncio
@pytest.mark.parametrize("items", [[], ["one"]])
async def test_empty_list_skips_the_call(store, items) -> None:
    """An empty list never enters the sub-template step; a non-empty one does."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_s", turn_id)
    runner = StepKeyedRunner(store)
    runner.submit_value = SubmitQueue({"plan": [items]})
    runner.script("step", "plan", (["the todos"], "completed"))
    runner.script("step", "mr", (["merge request opened"], "completed"))
    runner.script("step", "work#1#coding", (["code one"], "completed"))
    runner.script("step", "work#1#review", (["review one"], "completed"))
    row = await run_engine(store, embedded_parent(), turn_id, runner)
    assert row["status"] == "completed"
    work_jobs = [job for job in await store.list_jobs_by_turn(turn_id) if job["step_id"] == "work"]
    assert len(work_jobs) == (0 if not items else 1)


@pytest.mark.asyncio
async def test_child_failure_fails_the_turn_and_closes_the_call(store) -> None:
    """A failed child step fails the turn (fail-fast), the list does not advance, the open call job is closed."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_s", turn_id)
    runner = StepKeyedRunner(store)
    runner.submit_value = SubmitQueue({"plan": [["one", "two"]]})
    runner.script("step", "plan", (["the todos"], "completed"))
    runner.script(
        "step",
        "work#1#coding",
        (["code one"], "completed"),
        (["rework one"], "completed"),
    )
    runner.script("step", "work#1#review", ([], "failed"))
    row = await run_engine(store, embedded_parent(), turn_id, runner)
    assert row["status"] == "failed"
    jobs = await store.list_jobs_by_turn(turn_id)
    # no second item: the cursor did not advance past the failed call
    assert not [job for job in jobs if job["step_id"] == "work#2#coding"]
    work_jobs = [job for job in jobs if job["step_id"] == "work"]
    assert len(work_jobs) == 1 and work_jobs[0]["status"] == "failed"
    assert "ended with the turn" in (work_jobs[0]["error_message"] or "")
    assert not [job for job in jobs if job["step_id"] == "mr"]


@pytest.mark.asyncio
async def test_missing_embedded_snapshot_fails_the_step(store) -> None:
    """A sub step without the embedded copy (a malformed snapshot) fails with a clear code."""
    turn_id = new_turn_id()
    await make_turn(store, "cs_s", turn_id)
    runner = StepKeyedRunner(store)
    runner.submit_value = SubmitQueue({"plan": [["one"]]})
    runner.script("step", "plan", (["the todos"], "completed"))
    row = await run_engine(store, parent_body(), turn_id, runner)
    assert row["status"] == "failed"
    assert row["error_code"] == "sub_template_snapshot_missing"


@pytest.mark.asyncio
async def test_resume_with_only_missing_call_materials_keeps_turn_input_at_start(store) -> None:
    template = {
        "name": "MissingCallMaterial",
        "entry": "work",
        "on_abnormal_exit": "resume",
        "steps": {
            "work": {
                "type": "sub_template",
                "template_ref": "Child",
                "extra_inputs": ["missing"],
                "template": {
                    "entry": "write",
                    "steps": {
                        "write": {
                            "provider": "fake",
                            "config": "Write",
                            "routing": [{"when": True, "to": "review"}],
                        },
                        "review": {"provider": "fake", "config": "Review"},
                    },
                },
            }
        },
    }
    await store.insert_session(session_id="cs_s", created_at=now_ts())
    turn1 = new_turn_id()
    await store.insert_turn(
        turn_id=turn1,
        session_id="cs_s",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "start"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        template_name="MissingCallMaterial",
        template_json=json.dumps(template, ensure_ascii=False),
        startup_paths=[["work"]],
    )
    runner = StepKeyedRunner(store)
    runner.script("step", "work#0#write", ([], "failed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=turn1,
        session_id="cs_s",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "start"}],
        default_provider="fake",
    )
    row1 = await store.get_turn(turn1)
    assert row1 is not None and row1["status"] == "failed"
    call_job = next(job for job in await store.list_jobs_by_turn(turn1) if job["step_id"] == "work")
    assert json.loads(call_job["inputs_json"]) == [
        {
            "name": "missing",
            "display_name": "missing",
            "kind": "extra",
            "material_scope": "call",
            "present": False,
        }
    ]

    plan, reason = await decide_resume(store, template=template, prev_turn=row1, new_turn_id="next")
    assert plan is not None, reason
    assert plan.start_step == "work#0#write"
    turn2 = new_turn_id()
    await store.insert_turn(
        turn_id=turn2,
        session_id="cs_s",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "continue"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        template_name="MissingCallMaterial",
        template_json=json.dumps(plan.template, ensure_ascii=False),
        resumed_from=turn1,
        startup_paths=[[plan.start_step]],
    )
    runner2 = StepKeyedRunner(store)
    runner2.script("step", "work#0#write", (["Written"], "completed"))
    runner2.script("step", "work#0#review", (["Reviewed"], "completed"))
    engine2 = Engine(store=store, bus=Bus(), runner=runner2, manager=None)
    await engine2.run_turn(
        turn_id=turn2,
        session_id="cs_s",
        template=plan.template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "continue"}],
        default_provider="fake",
        resume_plan=plan,
    )

    row2 = await store.get_turn(turn2)
    assert row2 is not None and row2["status"] == "completed"
    prompts = {item["step"]: item["prompt"] for item in runner2.executions}
    assert "# Current Turn Input\ncontinue" in prompts["work#0#write"]
    assert "# Current Turn Input" not in prompts["work#0#review"]
    assert "continue" not in prompts["work#0#review"]
    assert "# Saved Call Input" not in prompts["work#0#write"]
    assert "# Saved Call Input" not in prompts["work#0#review"]


@pytest.mark.asyncio
async def test_interrupted_call_continues_from_the_broken_child_step(store) -> None:
    """A failed review inside call 1 continues from that child step, keeps the call identity, and the next item is a fresh call."""
    template = embedded_parent(on_abnormal_exit="resume")
    template["steps"]["each"]["routing"][0]["conversation"] = "new"
    template["steps"]["work"]["extra_inputs"] = ["plan.step_response"]
    review_step = template["steps"]["work"]["template"]["steps"]["review"]
    review_step["extra_inputs"] = ["task"]
    review_step["extra_input_titles"] = {"task": "Review task"}
    await store.insert_session(session_id="cs_s", created_at=now_ts())
    turn1 = new_turn_id()
    # turn 1 carries the expanded snapshot the way the publisher writes it
    import json as _json

    await store.insert_turn(
        turn_id=turn1,
        session_id="cs_s",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "develop the feature"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        template_name="FeatureDevelop",
        template_json=_json.dumps(template, ensure_ascii=False),
    )
    runner = StepKeyedRunner(store)
    runner.submit_value = SubmitQueue(
        {
            "plan": [["one", "two"]],
            "work#1#review": ["needs_changes"],
        }
    )
    runner.script("step", "plan", (["the todos"], "completed"))
    runner.script("step", "work#1#coding", (["code one"], "completed"))
    runner.script("step", "work#1#review", ([], "failed"))
    row1 = await run_engine(store, template, turn1, runner)
    assert row1["status"] == "failed"

    old_saved_call_input = "develop the feature\n\n# Input Data\n## plan.step_response\nthe todos"
    call_job = next(job for job in await store.list_jobs_by_turn(turn1) if job["step_id"] == "work")
    await store._conn.execute(
        "UPDATE jobs SET prompt_json = ? WHERE job_id = ?",
        (json.dumps([{"type": "text", "text": old_saved_call_input}]), call_job["job_id"]),
    )
    await store._conn.commit()

    # A later history selection must not change the interrupted job's choice.
    await store._conn.execute(
        "UPDATE conversation_heads SET conversation='later_history' WHERE history_key LIKE 'agent:%review'"
    )
    await store._conn.commit()

    # the continuation decision names the broken child step
    plan, _reason = await decide_resume(
        store, template=template, prev_turn=await store.get_turn(turn1), new_turn_id="t2"
    )
    assert plan is not None
    assert plan.start_step == "work#1#review"

    turn2 = new_turn_id()
    await store.insert_turn(
        turn_id=turn2,
        session_id="cs_s",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "review the remaining changes"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        template_name="FeatureDevelop",
        template_json=_json.dumps(plan.template, ensure_ascii=False),
        resumed_from=turn1,
    )
    runner2 = StepKeyedRunner(store)
    runner2.submit_value = SubmitQueue(
        {"work#1#review": ["approved"], "work#2#review": ["approved"]}
    )
    # the broken review re-runs whole (its partial output died with the run)
    runner2.script("step", "work#1#review", (["review one again"], "completed"))
    runner2.script("step", "work#2#coding", (["code two"], "completed"))
    runner2.script("step", "work#2#review", (["review two"], "completed"))
    runner2.script("step", "mr", (["merge request opened"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner2, manager=None)
    runner2.on_submit = engine.resolve_output_submit
    await engine.run_turn(
        turn_id=turn2,
        session_id="cs_s",
        template=plan.template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "review the remaining changes"}],
        default_provider="fake",
        resume_plan=plan,
    )
    row2 = await store.get_turn(turn2)
    assert row2 is not None and row2["status"] == "completed"
    assert row2["response_text"] == "merge request opened"
    jobs1 = await store.list_jobs_by_turn(turn1)
    jobs2 = await store.list_jobs_by_turn(turn2)
    # call 1's coding did not re-run: no coding job in the continuation
    assert [job for job in jobs2 if job["step_id"] == "work#1#coding"] == []
    # the review slot is identical across the interruption (same chain anchor)
    review1 = [job for job in jobs1 if job["step_id"] == "work#1#review"][-1]
    review2 = [job for job in jobs2 if job["step_id"] == "work#1#review"][0]
    assert review1["conversation"] == review2["conversation"]
    resumed_prompt = json.loads(review2["prompt_json"])[0]["text"]
    assert "develop the feature" not in resumed_prompt
    assert "review the remaining changes" in resumed_prompt
    assert "# Additional Input: plan\\.step\\_response\nthe todos" in resumed_prompt
    assert '# Additional Input: Review task\n"one"' in resumed_prompt
    assert resumed_prompt.startswith("# Current Turn Input\nreview the remaining changes")
    assert "# Saved Call Input" not in resumed_prompt
    assert resumed_prompt.count("review the remaining changes") == 1
    for step_id in ("work#2#coding", "work#2#review", "mr"):
        job = next(job for job in jobs2 if job["step_id"] == step_id)
        prompt = json.loads(job["prompt_json"])[0]["text"]
        assert prompt.count("review the remaining changes") == 1
    # item two is a fresh call with a different coding slot
    coding1 = [job for job in jobs1 if job["step_id"] == "work#1#coding"][0]
    coding2 = [job for job in jobs2 if job["step_id"] == "work#2#coding"][0]
    assert coding1["conversation"] != coding2["conversation"]
    # the interrupted run's own finalize closed the open call job failed; the
    # continuation's return step then completed that same row (the row
    # represents the call as a whole — no second row was created for call 1)
    work1 = [job for job in jobs1 if job["step_id"] == "work"]
    assert len(work1) == 1 and work1[0]["status"] == "completed"
    work2 = [job for job in jobs2 if job["step_id"] == "work"]
    assert len(work2) == 1 and work2[0]["status"] == "completed"
    # the merge request runs once, after the whole list
    assert len([job for job in jobs2 if job["step_id"] == "mr"]) == 1


@pytest.mark.asyncio
async def test_human_request_call_resumes_only_the_asking_child(store) -> None:
    """A completed child question resumes inside its existing call without starting the parent again."""
    template = embedded_parent(on_abnormal_exit="resume")
    template["steps"]["work"]["extra_inputs"] = ["plan.step_response"]
    template["steps"]["work"]["template"]["steps"]["coding"]["on_human_request"] = "terminate"
    await store.insert_session(session_id="cs_s", created_at=now_ts())
    turn1 = new_turn_id()
    await store.insert_turn(
        turn_id=turn1,
        session_id="cs_s",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "develop the feature"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        template_name="FeatureDevelop",
        template_json=json.dumps(template, ensure_ascii=False),
    )
    runner = StepKeyedRunner(store)
    runner.submit_value = SubmitQueue({"plan": [["one"]]})
    runner.script("step", "plan", (["the todos"], "completed"))
    runner.script("step", "work#1#coding", (["Which approach should I use?"], "completed"))
    runner.human_request(
        "step",
        "work#1#coding",
        {
            "request_id": "hr_1",
            "kind": "question",
            "title": "Choose an approach",
            "description": "Which approach should I use?",
            "action": "terminate",
        },
    )
    row1 = await run_engine(store, template, turn1, runner)
    assert row1["status"] == "completed"
    assert row1["stop_reason"] == "human_request"
    asking_job = next(
        job for job in await store.list_jobs_by_turn(turn1) if job["step_id"] == "work#1#coding"
    )
    # FakeRunner does not pass through baton_ws, so mirror the stop reason that
    # the real event handler persists on the asking job.
    await store.update_job(asking_job["job_id"], stop_reason="human_request")

    plan, reason = await decide_resume(store, template=template, prev_turn=row1, new_turn_id="next")
    assert plan is not None, reason
    assert plan.start_step == "work#1#coding"
    assert plan.extra_starts == []

    turn2 = new_turn_id()
    await store.insert_turn(
        turn_id=turn2,
        session_id="cs_s",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "use approach three"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        template_name="FeatureDevelop",
        template_json=json.dumps(plan.template, ensure_ascii=False),
        resumed_from=turn1,
    )
    runner2 = StepKeyedRunner(store)
    runner2.submit_value = SubmitQueue({"work#1#review": ["needs_changes", "approved"]})
    runner2.script(
        "step",
        "work#1#coding",
        (["code one"], "completed"),
        (["rework one"], "completed"),
    )
    runner2.script(
        "step",
        "work#1#review",
        (["review one"], "completed"),
        (["review one again"], "completed"),
    )
    runner2.script("step", "mr", (["merge request opened"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner2, manager=None)
    runner2.on_submit = engine.resolve_output_submit
    await engine.run_turn(
        turn_id=turn2,
        session_id="cs_s",
        template=plan.template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "use approach three"}],
        default_provider="fake",
        resume_plan=plan,
    )

    row2 = await store.get_turn(turn2)
    assert row2 is not None and row2["status"] == "completed"
    assert row2["response_text"] == "merge request opened"
    jobs1 = await store.list_jobs_by_turn(turn1)
    jobs2 = await store.list_jobs_by_turn(turn2)
    assert [job["step_id"] for job in jobs2 if job["kind"] == "step"] == [
        "work#1#coding",
        "work#1#review",
        "work#1#coding",
        "work#1#review",
        "each",
        "mr",
    ]
    for job in jobs2:
        if job["kind"] == "step" and job["step_id"] in {
            "work#1#coding",
            "work#1#review",
            "mr",
        }:
            prompt = json.loads(job["prompt_json"])[0]["text"]
            assert prompt.startswith("# Current Turn Input\nuse approach three")
            assert prompt.count("use approach three") == 1
    coding_prompt = json.loads(jobs2[0]["prompt_json"])[0]["text"]
    assert "# Saved Call Input" not in coding_prompt
    assert "develop the feature" not in coding_prompt
    call_jobs = [job for job in [*jobs1, *jobs2] if job["step_id"] == "work"]
    assert len(call_jobs) == 1
    assert call_jobs[0]["status"] == "completed"


@pytest.mark.asyncio
async def test_crash_after_child_completion_continues_the_call_once(store) -> None:
    """A crash between the call's last child transition and its return step.

    The return activation is still pending and every child job completed; the
    continuation starts at the return step only — the child is not re-executed,
    the trailing steps run once, and the call's default final_response (the
    child's last step output, which lives in the previous link turn) still
    lands as the parent step's step_response.
    """
    import json as _json

    from podium.bus import Bus
    from podium.conductor.engine import ACTIVATION_ENTERED, ACTIVATION_PENDING, Engine
    from podium.conductor.resume import decide_resume
    from podium.ids import new_job_id

    template = embedded_parent(on_abnormal_exit="resume")
    template["steps"]["each"]["routing"][0]["conversation"] = "new"
    await store.insert_session(session_id="cs_s", created_at=now_ts())
    turn1 = new_turn_id()
    await store.insert_turn(
        turn_id=turn1,
        session_id="cs_s",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "develop the feature"}],
        status="incomplete",
        created_at=now_ts(),
        mode="orchestrated",
        template_name="FeatureDevelop",
        template_json=_json.dumps(template, ensure_ascii=False),
    )
    await store.update_turn(turn1, error_code="server_restarted")

    async def job(
        step_id: str,
        seq: int,
        status: str,
        texts: list[str] | None = None,
        step_type: str | None = None,
    ) -> str:
        job_id = new_job_id()
        await store.insert_job(
            job_id=job_id,
            turn_id=turn1,
            session_id="cs_s",
            kind="step",
            step_id=step_id,
            iteration=1,
            seq=seq,
            provider="fake",
            agent=None,
            workdir="/tmp/x",
            conversation="x",
            thought_level=None,
            prompt_json="{}",
            status=status,
            created_at=now_ts(),
            step_type=step_type,
        )
        for index, text in enumerate(texts or []):
            await store.insert_message(
                turn_id=turn1,
                session_id="cs_s",
                message_id=f"m_{job_id}_{index}",
                role="assistant",
                origin="agent",
                content_blocks=[{"type": "text", "text": text}],
                content_text=text,
                started_at=now_ts(),
                ended_at=now_ts(),
                job_id=job_id,
            )
        return job_id

    plan_job = await job("plan", 1, "completed", ["the todos"])
    each_job = await job("each", 2, "completed")
    work_job = await job("work", 3, "incomplete", step_type="sub_template")
    coding_job = await job("work#1#coding", 4, "completed", ["code one"])
    review_job = await job("work#1#review", 5, "completed", ["review one passed"])

    async def transition(from_job: str, step_id: str, target: str, state: str) -> None:
        await store.record_transition_with_activations(
            turn_id=turn1,
            from_job_id=from_job,
            step_id=step_id,
            matched=0,
            detail_json="{}",
            next_step_id=target,
            created_at=now_ts(),
            activations=[
                {
                    "seq": 1,
                    "wave_seq": 0,
                    "source_job_id": from_job,
                    "target_step_id": target,
                    "state": state,
                    "created_at": now_ts(),
                }
            ],
        )

    # the artifacts a real run would have written: the list source and the
    # for_each snapshot (one item already consumed by the call)
    await store.upsert_artifact(
        turn_id=turn1,
        session_id="cs_s",
        name="todos",
        job_id=plan_job,
        formatted=1,
        format_json=json.dumps({"type": "list", "items": {"type": "string"}}),
        update_mode="overwrite",
        content='["one"]',
        created_at=now_ts(),
    )
    # the snapshot a real first entry would save: base = the activation count
    # at snapshot time (the plan->each activation), version = the list's
    todos_row = await store.get_artifact(turn1, "todos")
    await store.upsert_artifact(
        turn_id=turn1,
        session_id="cs_s",
        name="each.snapshot",
        job_id=each_job,
        formatted=0,
        format_json=None,
        update_mode="overwrite",
        content=json.dumps({"values": ["one"], "version": todos_row["version"], "base": 1}),
        created_at=now_ts(),
    )

    await transition(plan_job, "plan", "each", ACTIVATION_ENTERED)
    await transition(each_job, "each", "work", ACTIVATION_ENTERED)
    await transition(work_job, "work", "work#1#coding", ACTIVATION_ENTERED)
    await transition(coding_job, "work#1#coding", "work#1#review", ACTIVATION_ENTERED)
    # the crash point: the review's transition landed, the return step never ran
    await transition(review_job, "work#1#review", "work#1#return", ACTIVATION_PENDING)

    plan, reason = await decide_resume(
        store, template=template, prev_turn=await store.get_turn(turn1), new_turn_id="t2"
    )
    assert plan is not None
    assert plan.start_step == "work#1#return"
    assert plan.extra_starts == []

    turn2 = new_turn_id()
    await store.insert_turn(
        turn_id=turn2,
        session_id="cs_s",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "continue"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        template_name="FeatureDevelop",
        template_json=_json.dumps(plan.template, ensure_ascii=False),
        resumed_from=turn1,
    )
    runner2 = StepKeyedRunner(store)
    runner2.script("step", "mr", (["merge request opened"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner2, manager=None)
    await engine.run_turn(
        turn_id=turn2,
        session_id="cs_s",
        template=plan.template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "continue"}],
        default_provider="fake",
        resume_plan=plan,
    )
    row2 = await store.get_turn(turn2)
    assert row2 is not None and row2["status"] == "completed"
    assert row2["response_text"] == "merge request opened"
    jobs2 = await store.list_jobs_by_turn(turn2)
    # the child is not re-executed; the merge step runs exactly once
    assert [job for job in jobs2 if job["step_id"] == "work#1#coding"] == []
    assert len([job for job in jobs2 if job["step_id"] == "mr"]) == 1
    # the call's default final_response crossed the link boundary
    artifact = await store.get_artifact(turn2, "work.step_response")
    assert artifact is not None and artifact["content"] == "review one passed"
    # the interrupted run's open call job was completed, not duplicated
    work_rows = [job for job in await store.list_jobs_by_turn(turn1) if job["step_id"] == "work"]
    assert len(work_rows) == 1 and work_rows[0]["status"] == "completed"


@pytest.mark.asyncio
async def test_sub_template_formats_final_reply_and_routes_on_result(store) -> None:
    turn_id = new_turn_id()
    await make_turn(store, "cs_s", turn_id)
    template = {
        "entry": "work",
        "steps": {
            "work": {
                "type": "sub_template",
                "template_ref": "Child",
                "template": {
                    "entry": "write",
                    "steps": {"write": {"provider": "fake", "config": "Write"}},
                },
                "outputs": [{"name": "accepted", "format": {"type": "boolean"}}],
                "format_retries": 1,
                "routing": [
                    {"when": [{"output": "accepted", "op": "match", "value": True}], "to": "done"},
                    {"when": "otherwise", "to": "end"},
                ],
            },
            "done": {"provider": "fake", "config": "Finish", "extra_inputs": ["accepted"]},
        },
    }
    runner = StepKeyedRunner(store)
    runner.script("step", "work#0#write", (["The task was accepted"], "completed"))
    runner.script("step", "done", (["Finished"], "completed"))
    runner.submit_value = SubmitQueue({"work": ["invalid boolean", True]})
    row = await run_engine(store, template, turn_id, runner)
    assert row["status"] == "completed", (row.get("error_code"), row.get("error_message"))
    assert row["response_text"] == "Finished"
    assert (await store.get_artifact(turn_id, "accepted"))["content"] == "true"
    assert (await store.get_artifact(turn_id, "work.step_response"))[
        "content"
    ] == "The task was accepted"
    jobs = await store.list_jobs_by_turn(turn_id)
    formatter = next(j for j in jobs if j["kind"] == "formatter")
    assert formatter["provider"] == "fake"
    assert formatter["format_retry_count"] == 1
    assert "The task was accepted" in formatter["prompt_json"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["new", "reuse"])
async def test_internal_transition_can_replace_history_in_reused_call(store, mode) -> None:
    turn_id = new_turn_id()
    await make_turn(store, "cs_s", turn_id)
    template = embedded_parent()
    template["steps"]["work"]["template"]["steps"]["review"]["routing"][1]["conversation"] = mode
    runner = StepKeyedRunner(store)
    runner.submit_value = SubmitQueue(
        {
            "plan": [["one", "two"]],
            "work#1#review": ["needs_changes", "approved"],
            "work#2#review": ["approved"],
        }
    )
    for step_id in [
        "plan",
        "work#1#coding",
        "work#1#review",
        "work#2#coding",
        "work#2#review",
        "mr",
    ]:
        runner.script("step", step_id, (["Completed"], "completed"), (["Completed"], "completed"))
    row = await run_engine(store, template, turn_id, runner)
    assert row["status"] == "completed", (row.get("error_code"), row.get("error_message"))
    jobs = [
        j
        for j in await store.list_jobs_by_turn(turn_id)
        if j["kind"] == "step" and j["step_id"].endswith("#coding")
    ]
    assert len(jobs) == 3
    assert (jobs[0]["conversation"] != jobs[1]["conversation"]) == (mode == "new")
    assert jobs[1]["conversation"] == jobs[2]["conversation"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["new", "reuse"])
async def test_root_agent_transition_history(store, mode) -> None:
    turn_id = new_turn_id()
    await make_turn(store, "cs_s", turn_id)
    template = {
        "entry": "work",
        "steps": {
            "work": {
                "provider": "fake",
                "config": "Work",
                "routing": [{"when": True, "to": "count"}],
            },
            "count": {
                "type": "loop_count_detector",
                "watch": "work",
                "limit": 3,
                "routing": [
                    {"when": [{"output": "loop", "op": "match", "value": True}], "to": "end"},
                    {"when": "otherwise", "to": "work", "conversation": mode},
                ],
            },
        },
    }
    runner = StepKeyedRunner(store)
    runner.script("step", "work", *[(["Done"], "completed")] * 3)
    row = await run_engine(store, template, turn_id, runner)
    assert row["status"] == "completed"
    jobs = [j for j in await store.list_jobs_by_turn(turn_id) if j["step_id"] == "work"]
    assert len(jobs) == 3
    assert len({j["conversation"] for j in jobs}) == (3 if mode == "new" else 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["reuse", "new"])
async def test_nested_sub_template_history_follows_outer_transition(store, mode) -> None:
    turn_id = new_turn_id()
    await make_turn(store, "cs_s", turn_id)
    template = embedded_parent()
    template["steps"]["each"]["routing"][0]["conversation"] = mode
    template["steps"]["work"]["template"] = {
        "entry": "inner",
        "steps": {
            "inner": {
                "type": "sub_template",
                "template_ref": "Leaf",
                "template": {
                    "entry": "write",
                    "steps": {"write": {"provider": "fake", "config": "Write"}},
                },
            }
        },
    }
    runner = StepKeyedRunner(store)
    runner.submit_value = SubmitQueue({"plan": [["one", "two"]]})
    for step_id in ["plan", "mr", "work#1#inner#1#write", "work#2#inner#1#write"]:
        runner.script("step", step_id, (["Completed"], "completed"))
    row = await run_engine(store, template, turn_id, runner)
    assert row["status"] == "completed", row.get("error_message")
    jobs = [j for j in await store.list_jobs_by_turn(turn_id) if j["step_id"].endswith("#write")]
    assert len(jobs) == 2
    assert (jobs[0]["conversation"] == jobs[1]["conversation"]) == (mode == "reuse")


@pytest.mark.asyncio
async def test_nested_calls_append_only_their_selected_inputs(store) -> None:
    turn_id = new_turn_id()
    await make_turn(store, "cs_s", turn_id)
    template = {
        "entry": "prepare",
        "steps": {
            "prepare": {
                "provider": "fake",
                "config": "Prepare",
                "routing": [{"when": True, "to": "outer"}],
            },
            "outer": {
                "type": "sub_template",
                "template_ref": "Outer",
                "extra_inputs": ["prepare.step_response"],
                "template": {
                    "entry": "analyze",
                    "steps": {
                        "analyze": {
                            "provider": "fake",
                            "config": "Analyze",
                            "routing": [{"when": True, "to": "inner"}],
                        },
                        "inner": {
                            "type": "sub_template",
                            "template_ref": "Inner",
                            "extra_inputs": ["analyze.step_response"],
                            "template": {
                                "entry": "write",
                                "steps": {"write": {"provider": "fake", "config": "Write"}},
                            },
                        },
                    },
                },
            },
        },
    }
    runner = StepKeyedRunner(store)
    runner.script("step", "prepare", (["Prepared input"], "completed"))
    runner.script("step", "outer#1#analyze", (["Analysis input"], "completed"))
    runner.script("step", "outer#1#inner#1#write", (["Written"], "completed"))

    row = await run_engine(store, template, turn_id, runner)
    assert row["status"] == "completed", row.get("error_message")
    jobs = await store.list_jobs_by_turn(turn_id)
    leaf = next(job for job in jobs if job["step_id"] == "outer#1#inner#1#write")
    prompt = json.loads(leaf["prompt_json"])[0]["text"]
    assert prompt.count("develop the feature") == 1
    assert prompt.count("Prepared input") == 1
    assert prompt.count("Analysis input") == 1
    assert "# Additional Input: prepare\\.step\\_response\nPrepared input" in prompt
    assert "# Additional Input: analyze\\.step\\_response\nAnalysis input" in prompt


@pytest.mark.asyncio
async def test_nested_resume_restores_shared_materials_once(store) -> None:
    template = {
        "name": "Nested",
        "entry": "prepare",
        "on_abnormal_exit": "resume",
        "steps": {
            "prepare": {
                "provider": "fake",
                "config": "Prepare",
                "routing": [{"when": True, "to": "outer"}],
            },
            "outer": {
                "type": "sub_template",
                "template_ref": "Outer",
                "extra_inputs": ["prepare.step_response"],
                "template": {
                    "entry": "analyze",
                    "steps": {
                        "analyze": {
                            "provider": "fake",
                            "config": "Analyze",
                            "routing": [{"when": True, "to": "inner"}],
                        },
                        "inner": {
                            "type": "sub_template",
                            "template_ref": "Inner",
                            "extra_inputs": ["analyze.step_response"],
                            "template": {
                                "entry": "write",
                                "steps": {
                                    "write": {
                                        "provider": "fake",
                                        "config": "Write",
                                        "routing": [{"when": True, "to": "finish"}],
                                    },
                                    "finish": {"provider": "fake", "config": "Finish"},
                                },
                            },
                        },
                    },
                },
            },
        },
    }
    turn1 = new_turn_id()
    await store.insert_session(session_id="cs_s", created_at=now_ts())
    await store.insert_turn(
        turn_id=turn1,
        session_id="cs_s",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "develop the feature"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        template_name="Nested",
        template_json=json.dumps(template, ensure_ascii=False),
    )
    runner = StepKeyedRunner(store)
    runner.script("step", "prepare", (["Prepared input"], "completed"))
    runner.script("step", "outer#1#analyze", (["Analysis input"], "completed"))
    runner.script("step", "outer#1#inner#1#write", ([], "failed"))
    row1 = await run_engine(store, template, turn1, runner)
    assert row1["status"] == "failed"

    inner_call_job = next(
        job for job in await store.list_jobs_by_turn(turn1) if job["step_id"] == "outer#1#inner"
    )
    material_rows = [
        row
        for row in json.loads(inner_call_job["inputs_json"])
        if row.get("material_scope") == "call"
    ]
    assert [(row["kind"], row["display_name"]) for row in material_rows] == [
        ("inherited", "prepare.step_response"),
        ("extra", "analyze.step_response"),
    ]

    plan, reason = await decide_resume(
        store,
        template=template,
        prev_turn=row1,
        new_turn_id="next",
    )
    assert plan is not None, reason
    turn2 = new_turn_id()
    await store.insert_turn(
        turn_id=turn2,
        session_id="cs_s",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "continue"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        resumed_from=turn1,
    )
    runner2 = StepKeyedRunner(store)
    runner2.script("step", "outer#1#inner#1#write", (["Written"], "completed"))
    runner2.script("step", "outer#1#inner#1#finish", (["Finished"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner2, manager=None)
    runner2.on_submit = engine.resolve_output_submit
    await engine.run_turn(
        turn_id=turn2,
        session_id="cs_s",
        template=plan.template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "continue"}],
        default_provider="fake",
        resume_plan=plan,
    )

    row2 = await store.get_turn(turn2)
    assert row2 is not None and row2["status"] == "completed", row2
    resumed_prompt = runner2.executions[0]["prompt"]
    assert (
        resumed_prompt.count("# Additional Input: prepare\\.step\\_response\nPrepared input") == 1
    )
    assert (
        resumed_prompt.count("# Additional Input: analyze\\.step\\_response\nAnalysis input") == 1
    )


@pytest.mark.asyncio
async def test_nested_resume_rejects_missing_outer_call_input(store) -> None:
    """A nested continuation checks saved inputs for every enclosing call."""
    template = {
        "name": "Nested",
        "entry": "prepare",
        "on_abnormal_exit": "resume",
        "steps": {
            "prepare": {
                "provider": "fake",
                "config": "Prepare",
                "routing": [{"when": True, "to": "outer"}],
            },
            "outer": {
                "type": "sub_template",
                "template_ref": "Outer",
                "extra_inputs": ["prepare.step_response"],
                "template": {
                    "entry": "analyze",
                    "steps": {
                        "analyze": {
                            "provider": "fake",
                            "config": "Analyze",
                            "routing": [{"when": True, "to": "inner"}],
                        },
                        "inner": {
                            "type": "sub_template",
                            "template_ref": "Inner",
                            "extra_inputs": ["analyze.step_response"],
                            "template": {
                                "entry": "write",
                                "steps": {
                                    "write": {
                                        "provider": "fake",
                                        "config": "Write",
                                        "routing": [{"when": True, "to": "finish"}],
                                    },
                                    "finish": {"provider": "fake", "config": "Finish"},
                                },
                            },
                        },
                    },
                },
            },
        },
    }
    await store.insert_session(session_id="cs_s", created_at=now_ts())
    turn1 = new_turn_id()
    await store.insert_turn(
        turn_id=turn1,
        session_id="cs_s",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "develop the feature"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        template_name="Nested",
        template_json=json.dumps(template, ensure_ascii=False),
    )
    runner = StepKeyedRunner(store)
    runner.script("step", "prepare", (["Prepared input"], "completed"))
    runner.script("step", "outer#1#analyze", (["Analysis input"], "completed"))
    runner.script("step", "outer#1#inner#1#write", ([], "failed"))
    row1 = await run_engine(store, template, turn1, runner)
    assert row1["status"] == "failed"

    outer_job = next(
        job for job in await store.list_jobs_by_turn(turn1) if job["step_id"] == "outer"
    )
    await store._conn.execute(
        "UPDATE jobs SET prompt_json = '[]', inputs_json = '[]' WHERE job_id = ?",
        (outer_job["job_id"],),
    )
    await store._conn.commit()

    plan, _reason = await decide_resume(
        store,
        template=template,
        prev_turn=await store.get_turn(turn1),
        new_turn_id="next",
    )
    assert plan is not None, _reason
    assert plan.start_step == "outer#1#inner#1#write"
    turn2 = new_turn_id()
    await store.insert_turn(
        turn_id=turn2,
        session_id="cs_s",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "continue"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        template_name="Nested",
        template_json=json.dumps(plan.template, ensure_ascii=False),
        resumed_from=turn1,
    )
    runner2 = StepKeyedRunner(store)
    runner2.script("step", "outer#1#inner#1#write", (["Must not run"], "completed"))
    runner2.script("step", "outer#1#inner#1#finish", (["Must not run"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner2, manager=None)
    runner2.on_submit = engine.resolve_output_submit
    await engine.run_turn(
        turn_id=turn2,
        session_id="cs_s",
        template=plan.template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "continue"}],
        default_provider="fake",
        resume_plan=plan,
    )
    row2 = await store.get_turn(turn2)
    assert row2 is not None and row2["status"] == "failed"
    assert row2["error_code"] == "sub_template_input_missing"
    assert "outer#1" in (row2["error_message"] or "")
    assert await store.list_jobs_by_turn(turn2) == []


@pytest.mark.asyncio
async def test_join_uses_new_history_when_any_incoming_transition_requests_it(store: Store) -> None:
    turn_id = new_turn_id()
    await make_turn(store, "cs_s", turn_id)
    template = {
        "entry": "split",
        "steps": {
            "split": {
                "provider": "fake",
                "config": "Split",
                "mode": "parallel",
                "routing": [{"when": True, "to": ["left", "right"]}],
            },
            "left": {
                "provider": "fake",
                "config": "Left",
                "routing": [{"when": True, "to": "work", "conversation": "reuse"}],
            },
            "right": {
                "provider": "fake",
                "config": "Right",
                "routing": [{"when": True, "to": "work", "conversation": "new"}],
            },
            "work": {
                "type": "sub_template",
                "template_ref": "Child",
                "template": {
                    "entry": "write",
                    "steps": {"write": {"provider": "fake", "config": "Write"}},
                },
            },
        },
    }
    runner = StepKeyedRunner(store)
    for step_id in ["split", "left", "right", "work#2#write"]:
        runner.script("step", step_id, (["Completed"], "completed"))
    row = await run_engine(store, template, turn_id, runner)
    assert row["status"] == "completed", row.get("error_message")
    calls = [j for j in await store.list_jobs_by_turn(turn_id) if j["step_id"] == "work"]
    assert len(calls) == 1
    assert calls[0]["conversation"].startswith("cv_")
