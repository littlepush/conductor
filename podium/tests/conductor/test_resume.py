"""Unit tests for dimension-two resume (WBS P4; design doc §4.6).

Coverage: the resume decision (template declaration / abnormal wrap-up /
disconnected step / template snapshot consistency /
declared keys having values), the disconnected-step derivation (the goal not
achieved and outgoing transitions still present), resume-chain reads (artifact
inheritance, loop budgets accumulating across the chain, the source job's
output), and the engine's behavior when starting from a disconnected step
(four-section assembly, job sequences, append artifacts accumulating
consecutively on the chain).
"""

from __future__ import annotations

import json
import re

import pytest
import pytest_asyncio

from podium.bus import Bus
from podium.conductor import artifacts as artifacts_mod
from podium.conductor.engine import Engine
from podium.conductor.jobs import JobOutcome
from podium.conductor.llm_extract import ExtractOutcome
from podium.conductor.resume import (
    ResumeUnavailable,
    chain_turn_ids,
    decide_resume,
    rebuild_bases,
    rebuild_iterations,
    resolve_on_abnormal_exit,
)
from podium.db import Database
from podium.deep_json import dumps_deep
from podium.ids import new_job_id, now_ts
from podium.store import Store


@pytest_asyncio.fixture
async def store(tmp_path):
    """Storage for the resume unit tests (the connection is closed at the end of the test)."""
    db = Database(tmp_path / "resume.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


def make_template(**overrides) -> dict:
    """The template used by resume tests: a -> b -> c (c is the terminal step)."""
    body: dict = {
        "name": "t",
        "version": 1,
        "entry": "a",
        "on_abnormal_exit": "resume",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "do A",
                "routing": [{"when": True, "to": "b"}],
            },
            "b": {
                "provider": "fake",
                "config": "do B",
                "extra_inputs": ["a.step_response"],
                "routing": [{"when": True, "to": "c"}],
            },
            "c": {
                "provider": "fake",
                "config": "do C",
                "extra_inputs": ["b.step_response"],
            },
        },
    }
    body.update(overrides)
    return body


def make_parallel_sub_template() -> dict:
    """A parent with one sub-template branch and one ordinary parallel branch."""
    return {
        "name": "parallel-sub-template",
        "entry": "root",
        "on_abnormal_exit": "resume",
        "steps": {
            "root": {
                "provider": "fake",
                "config": "Start",
                "routing": [{"when": True, "to": ["develop", "other"]}],
            },
            "develop": {
                "type": "sub_template",
                "template_ref": "Develop",
                "template": {
                    "name": "Develop",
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
                "routing": [{"when": True, "to": "done"}],
            },
            "other": {
                "provider": "fake",
                "config": "Other",
                "routing": [{"when": True, "to": "done"}],
            },
            "done": {"provider": "fake", "config": "Done"},
        },
    }


async def make_session(store: Store, session_id: str = "cs_r") -> None:
    await store.insert_session(session_id=session_id, created_at=now_ts())


async def make_turn(
    store: Store,
    turn_id: str,
    *,
    session_id: str = "cs_r",
    template: dict | None = None,
    status: str = "failed",
    error_code: str | None = "no_transition",
    stop_reason: str | None = None,
    resumed_from: str | None = None,
) -> dict:
    """Register a turn row (an orchestrated turn with its template snapshot)."""
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider="fake",
        agent=None,
        thought_level=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "old input"}],
        status=status,
        created_at=now_ts(),
        mode="orchestrated",
        template_name=(template or {}).get("name"),
        template_json=dumps_deep(template) if template else None,
        resumed_from=resumed_from,
    )
    row = await store.get_turn(turn_id)
    if error_code is not None:
        await store.update_turn(turn_id, error_code=error_code)
    if stop_reason is not None:
        await store.update_turn(turn_id, stop_reason=stop_reason)
    row = await store.get_turn(turn_id)
    assert row is not None
    return row


async def add_job(
    store: Store,
    turn_id: str,
    *,
    step_id: str,
    seq: int = 1,
    status: str = "completed",
    texts: list[str] | None = None,
    session_id: str = "cs_r",
    output_failed: bool = False,
) -> str:
    """Register a job row (with the agent's final messages attached)."""
    job_id = new_job_id()
    await store.insert_job(
        job_id=job_id,
        turn_id=turn_id,
        session_id=session_id,
        kind="step",
        step_id=step_id,
        iteration=1,
        seq=seq,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        conversation=step_id,
        thought_level=None,
        prompt_json="{}",
        status=status,
        created_at=now_ts(),
    )
    for index, text in enumerate(texts or []):
        await store.insert_message(
            turn_id=turn_id,
            session_id=session_id,
            message_id=f"m_{job_id}_{index}",
            role="assistant",
            origin="agent",
            content_blocks=[{"type": "text", "text": text}],
            content_text=text,
            started_at=now_ts(),
            ended_at=now_ts(),
            job_id=job_id,
        )
    await store.update_job(job_id, status=status)
    if output_failed:
        await store.update_job(job_id, output_failed=1)
    return job_id


async def add_transition(
    store: Store,
    turn_id: str,
    *,
    from_job_id: str,
    step_id: str,
    matched: int | None,
    next_step_id: str | None,
) -> None:
    """Register a transition-audit row."""
    await store.insert_job_transition(
        turn_id=turn_id,
        from_job_id=from_job_id,
        step_id=step_id,
        matched=matched,
        detail_json="{}",
        next_step_id=next_step_id,
        created_at=now_ts(),
    )


# ---- Attribute values ----


def test_resolve_on_abnormal_exit_default_is_restart() -> None:
    """Without a template declaration the default is restart (templates not declaring the new field behave as before)."""
    assert resolve_on_abnormal_exit({}) == "restart"
    assert resolve_on_abnormal_exit({"on_abnormal_exit": "resume"}) == "resume"


# ---- Resume-chain reads ----


@pytest.mark.asyncio
async def test_chain_turn_ids_follows_resumed_from(store) -> None:
    """The resume chain: walk backwards along resumed_from, newest first."""
    await make_session(store)
    await make_turn(store, "t1")
    await make_turn(store, "t2", resumed_from="t1")
    await make_turn(store, "t3", resumed_from="t2")
    assert await chain_turn_ids(store, "t3") == ["t3", "t2", "t1"]
    assert await chain_turn_ids(store, "t1") == ["t1"]


@pytest.mark.asyncio
async def test_rebuild_iterations_takes_max_per_step(store) -> None:
    """Iteration counts take the maximum across all links of the chain."""
    await make_session(store)
    await make_turn(store, "t1")
    await make_turn(store, "t2", resumed_from="t1")
    await store.insert_job(
        job_id=new_job_id(),
        turn_id="t1",
        session_id="cs_r",
        kind="step",
        step_id="a",
        iteration=2,
        seq=1,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        conversation="a",
        thought_level=None,
        prompt_json="{}",
        status="completed",
        created_at=now_ts(),
    )
    await store.insert_job(
        job_id=new_job_id(),
        turn_id="t2",
        session_id="cs_r",
        kind="step",
        step_id="a",
        iteration=3,
        seq=1,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        conversation="a",
        thought_level=None,
        prompt_json="{}",
        status="completed",
        created_at=now_ts(),
    )
    assert await rebuild_iterations(store, ["t2", "t1"]) == {"a": 3}


@pytest.mark.asyncio
async def test_rebuild_bases_replays_recorded_resets(store) -> None:
    """Test that rebuild bases replays recorded resets."""
    await make_session(store)
    await make_turn(store, "t1")
    await make_turn(store, "t2", resumed_from="t1")
    for detail in (
        '{"job_status": "completed", "rules": [], "resets": [{"detector": "loop_check", "watch": "review", "base": 2, "kind": "auto"}]}',
        '{"job_status": "completed", "rules": [], "resets": [{"detector": "loop_check", "watch": "review", "base": 4, "kind": "auto"}, {"detector": "other_check", "watch": "x", "base": 1, "kind": "explicit"}]}',
    ):
        await store.insert_job_transition(
            turn_id="t1",
            from_job_id="j1",
            step_id="loop_check",
            matched=1,
            detail_json=detail,
            next_step_id="manual",
            created_at=now_ts(),
        )
    await store.insert_job_transition(
        turn_id="t2",
        from_job_id="j2",
        step_id="loop_check",
        matched=1,
        detail_json=(
            '{"job_status": "completed", "rules": [], "resets": '
            '[{"detector": "loop_check", "watch": "review", "base": 6, "kind": "auto"}]}'
        ),
        next_step_id="manual",
        created_at=now_ts(),
    )

    assert await rebuild_bases(store, ["t2", "t1"]) == {"loop_check": 6, "other_check": 1}

    await make_turn(store, "t3", resumed_from="t2")
    assert await rebuild_bases(store, ["t3"]) == {}


@pytest.mark.asyncio
async def test_rebuild_bases_skips_damaged_detail_rows(store) -> None:
    """Test that rebuild bases skips damaged detail rows."""
    await make_session(store)
    await make_turn(store, "t1")
    for detail in ("not-json", '{"job_status": "completed"}', ""):
        await store.insert_job_transition(
            turn_id="t1",
            from_job_id="j1",
            step_id="loop_check",
            matched=None,
            detail_json=detail,
            next_step_id=None,
            created_at=now_ts(),
        )
    assert await rebuild_bases(store, ["t1"]) == {}


# ---- Resume decision ----


@pytest.mark.asyncio
async def test_for_each_completed_job_without_transition_resumes_same_entry(store) -> None:
    """A restart after selecting an item but before routing reuses the saved entry."""
    await make_session(store)
    template = make_template(
        steps={
            "each": {
                "type": "for_each",
                "items": "todos",
                "routing": [
                    {"when": [{"output": "has_item", "op": "match", "value": True}], "to": "code"},
                    {"when": [{"output": "has_item", "op": "match", "value": False}], "to": "end"},
                ],
            },
            "code": {
                "provider": "fake",
                "config": "handle",
                "routing": [{"when": True, "to": "each"}],
            },
        }
    )
    prev = await make_turn(store, "t1", template=template)
    await add_job(store, "t1", step_id="each", status="completed")
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None, reason
    assert plan.start_step == "each"


@pytest.mark.asyncio
async def test_decide_resume_requires_template_declaration(store) -> None:
    """Without on_abnormal_exit=resume declared by the template: always treated as restart."""
    await make_session(store)
    template = make_template()
    template.pop("on_abnormal_exit")
    prev = await make_turn(store, "t1", template=template)
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is None
    assert "resume" in reason


@pytest.mark.asyncio
async def test_decide_resume_ignore_mode_declaration_resumes_restart_template(store) -> None:
    """The startup auto-continue (ignore_mode_declaration, Issue #234): a restart-mode
    template still resumes from the broken step — a service restart is an
    infrastructure event and must not follow the user-re-entry attribute."""
    await make_session(store)
    template = make_template(on_abnormal_exit="restart")
    prev = await make_turn(store, "t1", template=template)
    job_a = await add_job(
        store, "t1", step_id="a", seq=1, status="completed", texts=["A of output"]
    )
    await add_transition(store, "t1", from_job_id=job_a, step_id="a", matched=0, next_step_id="b")
    await add_job(store, "t1", step_id="b", seq=2, status="incomplete")
    # Without the flag: restart semantics (user input path keeps its behavior)
    plan, _ = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is None
    # With the flag: resume from the broken step
    plan, reason = await decide_resume(
        store,
        template=template,
        prev_turn=prev,
        new_turn_id="t3",
        ignore_mode_declaration=True,
    )
    assert plan is not None
    assert plan.start_step == "b"
    assert "b" in reason


@pytest.mark.asyncio
async def test_decide_resume_ignore_mode_declaration_uses_original_snapshot(store) -> None:
    """Startup recovery uses the execution snapshot even after catalog edits."""
    await make_session(store)
    template = make_template(on_abnormal_exit="restart")
    prev = await make_turn(store, "t1", template=template)
    await add_job(store, "t1", step_id="a", status="failed")
    revised = make_template(on_abnormal_exit="restart", version=2)
    plan, reason = await decide_resume(
        store,
        template=revised,
        prev_turn=prev,
        new_turn_id="t2",
        ignore_mode_declaration=True,
    )
    assert plan is not None
    assert plan.template == template
    assert plan.start_step == "a"


@pytest.mark.asyncio
async def test_decide_resume_continues_all_broken_parallel_branches(store) -> None:
    """Task #235: an interrupted parallel wave continues ALL its broken branches —
    the plan carries every entered-but-unfinished step; completed branches never
    re-run. Both paths (declared resume and the startup recovery) get the same
    multi-branch plan."""
    await make_session(store)
    # a -> b -> c -> d with the wave around b/c parallel: b and c both have a
    # follow-up path, so both broken branches are continuable
    template = {
        "name": "t",
        "version": 1,
        "entry": "a",
        "on_abnormal_exit": "resume",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "do A",
                "routing": [{"when": True, "to": "b"}],
            },
            "b": {
                "provider": "fake",
                "config": "do B",
                "mode": "parallel",
                "routing": [{"when": True, "to": "c"}],
            },
            "c": {
                "provider": "fake",
                "config": "do C",
                "mode": "parallel",
                "routing": [{"when": True, "to": "d"}],
            },
            "d": {"provider": "fake", "config": "do D"},
        },
    }
    prev = await make_turn(store, "t1", template=template)
    # a completed (goal reached, never re-runs); b and c entered-but-unfinished
    job_a = await add_job(
        store, "t1", step_id="a", seq=1, status="completed", texts=["A of output"]
    )
    await add_transition(store, "t1", from_job_id=job_a, step_id="a", matched=0, next_step_id="b")
    await add_job(store, "t1", step_id="b", seq=2, status="incomplete")
    await add_job(store, "t1", step_id="c", seq=3, status="incomplete")
    plan, reason = await decide_resume(
        store,
        template=template,
        prev_turn=prev,
        new_turn_id="t2",
        ignore_mode_declaration=True,
    )
    assert plan is not None
    # c is the last broken job -> primary; b is the other broken branch -> extra
    assert plan.start_step == "c"
    assert plan.extra_starts == ["b"]
    assert "b" in reason and "c" in reason
    # The declared path yields the same multi-branch plan
    plan, _ = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t3")
    assert plan is not None
    assert plan.start_step == "c"
    assert plan.extra_starts == ["b"]


@pytest.mark.asyncio
async def test_decide_resume_serial_flow_has_no_extra_starts(store) -> None:
    """Serial flows keep the exact previous shape: a single start step, no extras
    (a completed earlier step is never an extra; the primary is the broken last job)."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template)
    job_a = await add_job(
        store, "t1", step_id="a", seq=1, status="completed", texts=["A of output"]
    )
    await add_transition(store, "t1", from_job_id=job_a, step_id="a", matched=0, next_step_id="b")
    await add_job(store, "t1", step_id="b", seq=2, status="failed")
    plan, _ = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None
    assert plan.start_step == "b"
    assert plan.extra_starts == []


@pytest.mark.asyncio
async def test_decide_resume_requires_abnormal_exit(store) -> None:
    """The previous turn wrapped up normally: not resumable."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template, status="completed", error_code=None)
    await add_job(store, "t1", step_id="a", status="completed", texts=["A of output"])
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is None
    assert "did not end abnormally" in reason


@pytest.mark.asyncio
async def test_decide_resume_uses_original_template_snapshot(store) -> None:
    """Catalog revisions do not replace the running execution's declarations."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template)
    await add_job(store, "t1", step_id="a", status="failed")
    revised = make_template(version=2)
    plan, reason = await decide_resume(store, template=revised, prev_turn=prev, new_turn_id="t2")
    assert plan is not None
    assert plan.template == template
    assert plan.start_step == "a"


@pytest.mark.asyncio
async def test_decide_resume_reads_deep_template_snapshot(store) -> None:
    """Abnormal-exit continuation reads snapshots deeper than Python's call stack."""
    await make_session(store)
    embedded = {
        "name": "leaf",
        "entry": "run",
        "steps": {"run": {"provider": "fake", "config": "run"}},
    }
    for index in range(1200):
        embedded = {
            "name": f"nested_{index}",
            "entry": "child",
            "steps": {
                "child": {
                    "type": "sub_template",
                    "template_ref": embedded["name"],
                    "template": embedded,
                }
            },
        }
    template = make_template()
    template["steps"]["unused_nested_template"] = {
        "type": "sub_template",
        "template_ref": embedded["name"],
        "template": embedded,
    }
    prev = await make_turn(store, "t1", template=template)
    await add_job(store, "t1", step_id="a", status="failed")

    plan, reason = await decide_resume(
        store,
        template=template,
        prev_turn=prev,
        new_turn_id="t2",
    )

    assert plan is not None, reason
    assert plan.start_step == "a"
    current = plan.template["steps"]["unused_nested_template"]["template"]
    for _ in range(1200):
        current = current["steps"]["child"]["template"]
    assert current["name"] == "leaf"


@pytest.mark.asyncio
async def test_decide_resume_rejects_explicit_failed_termination(store) -> None:
    """An explicit failed termination by a to:"failed" rule (error_code=terminated) is not resumable."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template, error_code="terminated")
    await add_job(store, "t1", step_id="a", status="completed", texts=["A of output"])
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is None
    assert "did not end abnormally" in reason


@pytest.mark.asyncio
async def test_decide_resume_rejects_terminal_step(store) -> None:
    """A disconnected step must still have a following path: a terminal step (no outgoing transitions) is not resumable."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template)
    # c is the terminal step (to: null); the flow stops at c -> no following path
    job = await add_job(store, "t1", step_id="c", status="failed")
    await add_transition(store, "t1", from_job_id=job, step_id="a", matched=0, next_step_id="c")
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is None
    assert "broken step" in reason


@pytest.mark.asyncio
async def test_decide_resume_rejects_completed_goal(store) -> None:
    """A completed job means the goal was achieved (not a disconnected step): not resumable."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template)
    await add_job(store, "t1", step_id="a", status="completed", texts=["A of output"])
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is None
    assert "broken step" in reason


@pytest.mark.asyncio
async def test_decide_resume_fanout_source_step_to_list_outgoing(store) -> None:
    """A fan-out source step (to-list rule) interrupted: the to list yields outgoing edges, restart is not
    misjudged, and the resume starts from that step (§8.3 item 15: zero restart misjudgments)."""
    await make_session(store)
    template = make_template(
        final_response={"artifact": "out"},
        steps={
            "a": {
                "provider": "fake",
                "config": "do A",
                "outputs": [{"name": "out", "format": "origin"}],
                "routing": [{"when": True, "to": ["b", "c"]}],
            },
            "b": {"provider": "fake", "config": "do B"},
            "c": {"provider": "fake", "config": "do C"},
        },
    )
    prev = await make_turn(store, "t1", template=template)
    await add_job(store, "t1", step_id="a", status="failed")
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None, reason
    assert plan.start_step == "a"


@pytest.mark.asyncio
async def test_decide_resume_ignores_saved_max_resume_depth(store) -> None:
    """A saved max_resume_depth value does not stop a longer continuation chain."""
    await make_session(store)
    template = make_template(max_resume_depth=2)
    await make_turn(store, "t1", template=template)
    await make_turn(store, "t2", template=template, resumed_from="t1")
    prev = await make_turn(store, "t3", template=template, resumed_from="t2")
    await add_job(store, "t3", step_id="a", status="failed")
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t4")
    assert plan is not None, reason
    assert plan.start_step == "a"
    assert plan.template["max_resume_depth"] == 2


@pytest.mark.asyncio
async def test_decide_resume_continues_with_missing_extra_key(store) -> None:
    """A key declared by the disconnected step has no value on the chain: the resume still continues
    (the former blocking guard is gone — the omit-if-missing rule made a valueless key a legal prompt;
    the resumed entry's prompt simply omits the key)."""
    await make_session(store)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "do A",
                "routing": [{"when": True, "to": "b"}],
            },
            "b": {
                "provider": "fake",
                "config": "do B",
                "extra_inputs": ["plan"],
                "routing": [{"when": True, "to": "c"}],
            },
            "c": {"provider": "fake", "config": "do C"},
        }
    )
    prev = await make_turn(store, "t1", template=template)
    await add_job(store, "t1", step_id="b", status="failed")
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None, reason
    assert plan.start_step == "b"


@pytest.mark.asyncio
async def test_decide_resume_plans_from_disconnected_step(store) -> None:
    """All conditions met: resume from the disconnected step (the step's inputs are read by the
    engine along the chain at entry — non-consuming, so it gets back what it saw)."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template)
    job_a = await add_job(
        store, "t1", step_id="a", seq=1, status="completed", texts=["A of output"]
    )
    await add_transition(store, "t1", from_job_id=job_a, step_id="a", matched=0, next_step_id="b")
    await add_job(store, "t1", step_id="b", seq=2, status="failed")
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None
    assert plan.start_step == "b"
    assert "b" in reason


@pytest.mark.asyncio
async def test_decide_resume_entry_step_is_start(store) -> None:
    """Test that decide resume entry step is start."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template)
    await add_job(store, "t1", step_id="a", status="failed")
    plan, _ = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None
    assert plan.start_step == "a"


@pytest.mark.asyncio
async def test_decide_resume_human_request_termination_is_disconnected(store) -> None:
    """A human-request wrap-up: the output is only the question text and the step's goal was not achieved -> resumable."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(
        store,
        "t1",
        template=template,
        status="completed",
        error_code=None,
        stop_reason="human_request",
    )
    asking_job = await add_job(
        store,
        "t1",
        step_id="a",
        status="completed",
        texts=["please confirm database type"],
    )
    await store.update_job(asking_job, stop_reason="human_request")
    plan, _ = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None
    assert plan.start_step == "a"


@pytest.mark.asyncio
async def test_human_request_child_remains_extra_when_another_branch_is_pending(store) -> None:
    """A pending sibling may be primary, and a later job must not hide the completed child question."""
    await make_session(store)
    template = make_parallel_sub_template()
    prev = await make_turn(
        store,
        "t1",
        template=template,
        status="completed",
        error_code=None,
        stop_reason="human_request",
    )
    root_job = await add_job(store, "t1", step_id="root", seq=1, status="completed")
    parent_job = await add_job(store, "t1", step_id="develop", seq=2, status="cancelled")
    asking_job = await add_job(store, "t1", step_id="develop#1#write", seq=3, status="completed")
    await store.update_job(asking_job, stop_reason="human_request")
    await add_job(store, "t1", step_id="done", seq=4, status="completed")
    await add_activation(
        store,
        "t1",
        seq=1,
        wave_seq=1,
        source_job_id=root_job,
        target_step_id="other",
        state="pending",
    )
    await add_activation(
        store,
        "t1",
        seq=2,
        wave_seq=1,
        source_job_id=parent_job,
        target_step_id="develop#1#write",
        state="entered",
    )

    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None, reason
    assert plan.start_step == "other"
    assert plan.extra_starts == ["develop#1#write"]


@pytest.mark.asyncio
@pytest.mark.parametrize("later_step", ["other", "done"])
async def test_human_request_child_is_primary_when_another_job_was_created_later(
    store, later_step
) -> None:
    """Without pending activations, a later job cannot replace the child that asked the question."""
    await make_session(store)
    template = make_parallel_sub_template()
    prev = await make_turn(
        store,
        "t1",
        template=template,
        status="completed",
        error_code=None,
        stop_reason="human_request",
    )
    parent_job = await add_job(store, "t1", step_id="develop", seq=1, status="cancelled")
    asking_job = await add_job(store, "t1", step_id="develop#1#write", seq=2, status="completed")
    await store.update_job(asking_job, stop_reason="human_request")
    await add_job(store, "t1", step_id=later_step, seq=3, status="completed")
    await add_activation(
        store,
        "t1",
        seq=1,
        wave_seq=1,
        source_job_id=parent_job,
        target_step_id="develop#1#write",
        state="entered",
    )

    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None, reason
    assert plan.start_step == "develop#1#write"
    assert plan.extra_starts == []


@pytest.mark.asyncio
async def test_terminal_human_request_uses_unfinished_parallel_branch(store) -> None:
    """A terminal question does not prevent another unfinished branch from continuing."""
    await make_session(store)
    template = {
        "name": "terminal-question-parallel",
        "entry": "root",
        "on_abnormal_exit": "resume",
        "steps": {
            "root": {
                "provider": "fake",
                "config": "Start",
                "routing": [{"when": True, "to": ["ask", "work", "finished"]}],
            },
            "ask": {"provider": "fake", "config": "Ask"},
            "work": {
                "provider": "fake",
                "config": "Work",
                "routing": [{"when": True, "to": "done"}],
            },
            "finished": {
                "provider": "fake",
                "config": "Finished",
                "routing": [{"when": True, "to": "done"}],
            },
            "done": {"provider": "fake", "config": "Done"},
        },
    }
    prev = await make_turn(
        store,
        "t1",
        template=template,
        status="completed",
        error_code=None,
        stop_reason="human_request",
    )
    asking_job = await add_job(store, "t1", step_id="ask", seq=1, status="completed")
    await store.update_job(asking_job, stop_reason="human_request")
    await add_job(store, "t1", step_id="work", seq=2, status="cancelled")
    await add_job(store, "t1", step_id="finished", seq=3, status="completed")

    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")

    assert plan is not None, reason
    assert plan.start_step == "work"
    assert plan.extra_starts == []


@pytest.mark.asyncio
async def test_sub_template_parent_exclusion_uses_the_call_number(store) -> None:
    """A child from call one does not exclude an unfinished parent job for call two."""
    await make_session(store)
    template = make_parallel_sub_template()
    prev = await make_turn(store, "t1", template=template)
    call_one = await add_job(store, "t1", step_id="develop", seq=1, status="cancelled")
    call_two = await add_job(store, "t1", step_id="develop", seq=2, status="cancelled")
    await add_job(store, "t1", step_id="develop#2#write", seq=3, status="completed")
    await add_job(store, "t1", step_id="develop#1#write", seq=4, status="failed")
    await add_activation(
        store,
        "t1",
        seq=1,
        wave_seq=1,
        source_job_id=call_one,
        target_step_id="develop#1#write",
        state="entered",
    )
    await add_activation(
        store,
        "t1",
        seq=2,
        wave_seq=1,
        source_job_id=call_two,
        target_step_id="develop#2#write",
        state="entered",
    )

    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None, reason
    assert plan.start_step == "develop#1#write"
    assert plan.extra_starts == ["develop"]


# ---- Engine: starting from a disconnected step ----


class FakeRunner:
    """Scripted runner: gives texts and terminal states per step, and records the prompt of every
    execution. Formatter jobs simulate the output submit (the token parsed from the prompt)."""

    def __init__(self, store: Store):
        self.store = store
        self.scripts: dict[str, list[tuple[list[str], str]]] = {}
        self.prompts: list[tuple[str, str]] = []
        self.submit_value: object = None  # the value a formatter job POSTs (None = never submits)
        self.on_submit = None  # callable(token, value); bound to the engine under test
        self._submit_tokens: dict[str, str] = {}

    def script(self, step_id: str, *rounds: tuple[list[str], str]) -> None:
        self.scripts[step_id] = list(rounds)

    async def run_job(self, ctx, *, retry_decider=None):
        outcome = await self._execute_once(ctx)
        # The rerun loop mirrors the real JobRunner: the decider reads the submitted
        # value (and drives correction reruns when no submit arrived)
        while (
            retry_decider is not None
            and outcome.status == "completed"
            and ctx.format_retry_count < 2
            and await retry_decider(ctx)
        ):
            ctx.format_retry_count += 1
            outcome = await self._execute_once(ctx)
        return outcome

    async def _execute_once(self, ctx, key: str | None = None):
        step_id = key if key is not None else (ctx.conversation or "_main")
        rounds = self.scripts.get(step_id) or []
        texts, status = rounds.pop(0) if rounds else ([], "completed")
        prompt_text = ctx.prompt_blocks[0]["text"] if ctx.prompt_blocks else ""
        self.prompts.append((step_id, prompt_text))
        # The output-submit simulation (formatter job): POST the value before the final status
        if (
            self.on_submit is not None
            and self.submit_value is not None
            and "output-submit" in prompt_text
        ):
            token = self._submit_tokens.get(ctx.job_id)
            if token is None:
                token_match = re.search(r"Authorization: Bearer (\S+)", prompt_text)
                token = token_match.group(1) if token_match is not None else None
                if token is not None:
                    self._submit_tokens[ctx.job_id] = token
            if token is not None:
                self.on_submit(token, self.submit_value)
        if ctx.job_id is not None:
            await self.store.update_job(ctx.job_id, status="running", started_at=now_ts())
        for index, text in enumerate(texts):
            await self.store.insert_message(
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
            await self.store.update_job(
                ctx.job_id, status=status, exit_code=0, finished_at=now_ts()
            )
        return JobOutcome(status=status)


class StepKeyedRunner(FakeRunner):
    """Scripts keyed by the job row's step id: sub-template child steps run under
    namespaced ids with hashed conversation slots, so the slot cannot key the
    scripts; the job row is authoritative."""

    async def run_job(self, ctx, *, retry_decider=None):
        row = await self.store.get_job(ctx.job_id)
        key = str(row["step_id"]) if row else (ctx.conversation or "_main")
        outcome = await self._execute_once(ctx, key)
        while (
            retry_decider is not None
            and outcome.status == "completed"
            and ctx.format_retry_count < 2
            and await retry_decider(ctx)
        ):
            ctx.format_retry_count += 1
            outcome = await self._execute_once(ctx, key)
        return outcome


@pytest.mark.asyncio
async def test_engine_resumes_from_disconnected_step(store) -> None:
    """The engine starts from the disconnected step: the new turn runs only the disconnected step and
    what follows it; the "user input" is the new input, and the step's declared input key (a.step_response)
    is read non-consuming along the chain — the step gets back exactly what it saw."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template)
    job_a = await add_job(
        store, "t1", step_id="a", seq=1, status="completed", texts=["A of output"]
    )
    await add_transition(store, "t1", from_job_id=job_a, step_id="a", matched=0, next_step_id="b")
    await add_job(store, "t1", step_id="b", seq=2, status="failed")

    await store.upsert_artifact(
        turn_id="t1",
        session_id="cs_r",
        name="a.step_response",
        job_id=job_a,
        formatted=False,
        format_json=None,
        update_mode="overwrite",
        content="A of output",
        created_at=now_ts(),
    )
    plan, _ = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")

    await make_turn(
        store, "t2", template=template, status="pending", error_code=None, resumed_from="t1"
    )
    runner = FakeRunner(store)
    runner.script("b", (["B of output"], "completed"))
    runner.script("c", (["C of output"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id="t2",
        session_id="cs_r",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "new mist cedar wind oak"}],
        default_provider="fake",
        resume_plan=plan,
    )
    row = await store.get_turn("t2")
    assert row is not None and row["status"] == "completed"
    # The entry step is not rerun: starting from the disconnected step
    assert [step for step, _ in runner.prompts] == ["b", "c"]
    prompt = runner.prompts[0][1]
    assert "# Current Turn Input\nnew mist cedar wind oak" in prompt
    assert "# Additional Input: a\\.step\\_response\nA of output" in prompt
    # The path after the disconnected step advances as usual (c reads b's built-in entry)
    assert "# Additional Input: b\\.step\\_response\nB of output" in runner.prompts[1][1]
    # The new turn's jobs are numbered from seq 1 again
    jobs = await store.list_jobs_by_turn("t2")
    assert [(job["step_id"], job["seq"]) for job in jobs] == [("b", 1), ("c", 2)]


@pytest.mark.asyncio
async def test_engine_resume_entry_step_omits_inputs_section(store) -> None:
    """Test that engine resume entry step omits inputs section."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template)
    await add_job(store, "t1", step_id="a", status="failed")
    plan, _ = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")

    await make_turn(
        store, "t2", template=template, status="pending", error_code=None, resumed_from="t1"
    )
    runner = FakeRunner(store)
    runner.script("a", (["A of output"], "completed"))
    runner.script("b", (["B of output"], "completed"))
    runner.script("c", (["C of output"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id="t2",
        session_id="cs_r",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "new mist cedar wind oak"}],
        default_provider="fake",
        resume_plan=plan,
    )
    assert "# Current Turn Input\nnew mist cedar wind oak" in runner.prompts[0][1]
    assert "# Additional Input:" not in runner.prompts[0][1]


@pytest.mark.asyncio
async def test_engine_resume_inherits_artifact_and_accumulates_append(store) -> None:
    """Artifacts are inherited across turns; the append accumulation scope is within this resume chain (consecutive accumulation on the chain)."""
    await make_session(store)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "do A",
                "outputs": [
                    {"name": "plan", "format": {"type": "string"}, "update_mode": "append"}
                ],
                "routing": [{"when": True, "to": "b"}],
            },
            "b": {
                "provider": "fake",
                "config": "do B",
                "extra_inputs": ["plan"],
                "outputs": [
                    {"name": "plan", "format": {"type": "string"}, "update_mode": "append"}
                ],
                "routing": [{"when": True, "to": "c"}],
            },
            "c": {"provider": "fake", "config": "do C"},
        }
    )
    prev = await make_turn(store, "t1", template=template)
    job_a = await add_job(store, "t1", step_id="a", seq=1, status="completed", texts=["A output"])
    await add_transition(store, "t1", from_job_id=job_a, step_id="a", matched=0, next_step_id="b")
    await add_job(store, "t1", step_id="b", seq=2, status="failed")

    await store.upsert_artifact(
        turn_id="t1",
        session_id="cs_r",
        name="plan",
        job_id=job_a,
        formatted=True,
        format_json=json.dumps({"type": "string"}),
        update_mode="append",
        content=json.dumps("A output", ensure_ascii=False),
        created_at=now_ts(),
    )
    plan, _ = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None

    await make_turn(
        store, "t2", template=template, status="pending", error_code=None, resumed_from="t1"
    )
    runner = FakeRunner(store)
    runner.script("b", (["B output"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    runner.submit_value = "B output"
    await engine.run_turn(
        turn_id="t2",
        session_id="cs_r",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "new mist cedar wind oak"}],
        default_provider="fake",
        resume_plan=plan,
    )
    # The disconnected step receives the artifact value inherited from the chain
    assert '# Additional Input: plan\n"A output"' in runner.prompts[0][1]
    # append accumulates consecutively on the chain (the new turn's artifact row = the
    # previous link's value + this run's formatter submit)
    row = await store.get_artifact("t2", "plan")
    assert row is not None
    assert row["content"] == '"A output"\n\n---\n\n"B output"'


# ---- Multi-source rebuild at convergence breakpoints (§4.4 #21; entering-boundary split) ----


async def add_activation(
    store: Store,
    turn_id: str,
    *,
    seq: int,
    wave_seq: int,
    source_job_id: str,
    target_step_id: str,
    state: str,
) -> None:
    """Register an activation row (direct insert, for test construction)."""
    await store._conn.execute(  # noqa: SLF001 - test direct access: builds an activation registry row
        "INSERT INTO job_activations(turn_id, seq, wave_seq, source_job_id,"
        " target_step_id, state, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (turn_id, seq, wave_seq, source_job_id, target_step_id, state, now_ts()),
    )
    await store._conn.commit()


@pytest.mark.asyncio
async def test_decide_resume_rebuilds_join_arrivals_from_pending_activations(store) -> None:
    """The pending-activation recovery path for a convergence step (R3): when the disconnected step is
    behind a branch gap, the continuation starts from the branch-gap target (the first pending activation
    in registration order); the join step's data comes from its declared keys, no rebuild involved."""
    await make_session(store)
    template = make_template(
        final_response={"artifact": "out"},
        steps={
            "brief": {
                "provider": "fake",
                "config": "task wood meadow fog orchid",
                "routing": [{"when": True, "to": ["plan_a", "plan_b"]}],
            },
            "plan_a": {
                "provider": "fake",
                "config": "A",
                "routing": [{"when": True, "to": "judge"}],
            },
            "plan_b": {
                "provider": "fake",
                "config": "B",
                "routing": [{"when": True, "to": "judge"}],
            },
            "judge": {
                "provider": "fake",
                "config": "review",
                "join": "all",
                "extra_inputs": ["pa", "pb"],
                "outputs": [{"name": "out", "format": "origin"}],
            },
        },
    )
    prev = await make_turn(store, "t1", template=template)
    job_brief = await add_job(store, "t1", step_id="brief", texts=["task hazel sun bay fern"])
    # Activation registry: two pending rows for plan_a / plan_b (interrupted in the branch gap, judge has no arrivals yet)
    await store.record_transition_with_activations(
        turn_id="t1",
        from_job_id=job_brief,
        step_id="brief",
        matched=0,
        detail_json="{}",
        next_step_id="plan_a",
        created_at=now_ts(),
        activations=[
            {
                "seq": 1,
                "wave_seq": 1,
                "source_job_id": job_brief,
                "target_step_id": "plan_a",
                "state": "pending",
                "created_at": now_ts(),
            },
            {
                "seq": 2,
                "wave_seq": 1,
                "source_job_id": job_brief,
                "target_step_id": "plan_b",
                "state": "pending",
                "created_at": now_ts(),
            },
        ],
    )
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None, reason
    assert plan.start_step == "plan_a"


@pytest.mark.asyncio
async def test_engine_resume_from_provider_step_starts_at_first_candidate(store) -> None:
    """A resumed provider step starts from its first candidate with the saved input title."""
    await make_session(store)
    template = make_template(
        steps={
            "a": {
                "providers": [{"provider": "kimi"}, {"provider": "codex"}],
                "config": "do A",
                "routing": [{"when": True, "to": "b"}],
            },
            "b": {
                "provider": "fake",
                "config": "do B",
                "extra_inputs": ["a.step_response"],
                "extra_input_titles": {"a.step_response": "Resumed provider result"},
                "routing": [{"when": True, "to": "c"}],
            },
            "c": {
                "provider": "fake",
                "config": "do C",
                "extra_inputs": ["b.step_response"],
            },
        }
    )
    prev = await make_turn(store, "t1", template=template)
    # Both candidates failed in the previous turn.
    await add_job(store, "t1", step_id="a", seq=1, status="error")
    await add_job(store, "t1", step_id="a", seq=2, status="error")
    plan, _ = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None and plan.start_step == "a"

    await make_turn(store, "t2", template=template, status="pending", resumed_from="t1")
    runner = FakeRunner(store)
    runner.script("a", (["A sun ridge thorn sky completed"], "completed"))
    runner.script("b", (["B of output"], "completed"))
    runner.script("c", (["C of output"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id="t2",
        session_id="cs_r",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "new of input"}],
        default_provider="fake",
        resume_plan=plan,
    )
    row = await store.get_turn("t2")
    assert row is not None and row["status"] == "completed"
    jobs = await store.list_jobs_by_turn("t2")
    step_a_jobs = [job for job in jobs if job["step_id"] == "a"]
    # The new turn starts a new attempt chain from the first candidate.
    assert len(step_a_jobs) == 1
    assert step_a_jobs[0]["provider"] == "kimi"
    assert step_a_jobs[0]["attempt_no"] == 1
    assert step_a_jobs[0]["previous_job_id"] is None
    assert (
        "# Additional Input: Resumed provider result\nA sun ridge thorn sky completed"
        in runner.prompts[1][1]
    )


@pytest.mark.asyncio
async def test_different_template_starts_new_execution(store) -> None:
    """Selecting a different template must not reuse the previous execution."""
    await make_session(store)
    original = make_template()
    prev = await make_turn(store, "t1", template=original)
    plan, reason = await decide_resume(
        store, template=make_template(name="other"), prev_turn=prev, new_turn_id="t2"
    )
    assert plan is None
    assert "different template" in reason


@pytest.mark.asyncio
async def test_original_restart_policy_is_not_changed_by_catalog_edit(store) -> None:
    """Changing the catalog to resume does not alter an existing restart execution."""
    await make_session(store)
    prev = await make_turn(store, "t1", template=make_template(on_abnormal_exit="restart"))
    plan, _ = await decide_resume(store, template=make_template(), prev_turn=prev, new_turn_id="t2")
    assert plan is None


# ---- Output processing failures after the agent finished (Issue #282) ----


@pytest.mark.asyncio
async def test_decide_resume_output_failed_job_is_disconnected(store) -> None:
    """An agent job that completed but whose step's output processing failed is a broken step:
    the resume continues from it instead of restarting from the entry (the Issue #282 incident
    shape — the last step job is completed, the turn failed with output_format_error)."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template, error_code="output_format_error")
    job_a = await add_job(
        store, "t1", step_id="a", seq=1, status="completed", texts=["A of output"]
    )
    await add_transition(store, "t1", from_job_id=job_a, step_id="a", matched=0, next_step_id="b")
    await add_job(
        store,
        "t1",
        step_id="b",
        seq=2,
        status="completed",
        texts=["B of output"],
        output_failed=True,
    )
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None, reason
    assert plan.start_step == "b"
    assert plan.extra_starts == []


@pytest.mark.asyncio
async def test_decide_resume_output_failed_terminal_step_is_unavailable(store) -> None:
    """A located output failure on a terminal step has no follow-up path: an explicit
    ResumeUnavailable instead of a silent restart from the entry."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template, error_code="output_format_error")
    await add_job(store, "t1", step_id="c", seq=1, status="completed", output_failed=True)
    with pytest.raises(ResumeUnavailable, match="output processing"):
        await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")


@pytest.mark.asyncio
async def test_decide_resume_output_format_error_without_flag_is_unavailable(store) -> None:
    """A turn that failed in output processing but carries no output_failed flag (a row written
    before the flag existed) must not silently restart: an explicit ResumeUnavailable."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template, error_code="output_format_error")
    await add_job(store, "t1", step_id="a", seq=1, status="completed")
    with pytest.raises(ResumeUnavailable, match="output processing"):
        await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")


def make_sub_template_with_child_tail() -> dict:
    """A parent whose sub-template call has a three-child chain (write -> review -> wrap);
    review declares one structured output entry, so its completion runs the extraction
    that can fail after the agent finished."""
    return {
        "name": "sub-output-failed",
        "entry": "develop",
        "on_abnormal_exit": "resume",
        "steps": {
            "develop": {
                "type": "sub_template",
                "template_ref": "Develop",
                "template": {
                    "name": "Develop",
                    "entry": "write",
                    "steps": {
                        "write": {
                            "provider": "fake",
                            "config": "Write",
                            "routing": [{"when": True, "to": "review"}],
                        },
                        "review": {
                            "provider": "fake",
                            "config": "Review",
                            "outputs": [{"name": "result", "format": {"type": "string"}}],
                            "routing": [{"when": True, "to": "wrap"}],
                        },
                        "wrap": {"provider": "fake", "config": "Wrap"},
                    },
                },
                "routing": [{"when": True, "to": "done"}],
            },
            "done": {"provider": "fake", "config": "Done"},
        },
    }


@pytest.mark.asyncio
async def test_engine_sub_template_child_output_failure_resumes_inside_the_call(
    store, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """The output processing of a sub-template child step failed after the agent finished: the
    next input resumes inside the same call from that child step (Issue #282) — the finished
    child does not re-run, the resumed review keeps the original conversation slot, and no
    duplicate sub-template call is created."""
    await make_session(store)
    template = make_sub_template_with_child_tail()
    home = tmp_path / "home"
    home.mkdir()
    (home / "llm.json").write_text(
        json.dumps({"base_url": "https://llm.example.com/v1", "model": "test-model"}),
        encoding="utf-8",
    )

    async def failing_extract(config, format_spec, response_text):
        return ExtractOutcome(value=None, error="http: request failed (HTTP network error)")

    monkeypatch.setattr("podium.conductor.engine.extract_via_tool_call", failing_extract)

    await store.insert_turn(
        turn_id="t1",
        session_id="cs_r",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "old input"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        template_name="sub-output-failed",
        template_json=dumps_deep(template),
    )
    runner = StepKeyedRunner(store)
    # The parent step is the entry step (no activation entered it yet), so the
    # first call's ordinal is 0 and the child ids are develop#0#*
    runner.script("develop#0#write", (["maple stone orchid glade"], "completed"))
    runner.script("develop#0#review", (["meadow linden elm fir"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None, home=home)
    await engine.run_turn(
        turn_id="t1",
        session_id="cs_r",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "old input"}],
        default_provider="fake",
    )
    t1_row = await store.get_turn("t1")
    assert t1_row is not None and t1_row["status"] == "failed"
    assert t1_row["error_code"] == "output_format_error"
    jobs1 = await store.list_jobs_by_turn("t1")
    review1 = next(job for job in jobs1 if job["step_id"] == "develop#0#review")
    # The agent finished successfully; only the output flag records the failure
    assert review1["status"] == "completed"
    assert review1["exit_code"] == 0
    assert review1["output_failed"] == 1

    plan, reason = await decide_resume(store, template=template, prev_turn=t1_row, new_turn_id="t2")
    assert plan is not None, reason
    assert plan.start_step == "develop#0#review"
    assert plan.extra_starts == []

    async def ok_extract(config, format_spec, response_text):
        return ExtractOutcome(value="extract result", error=None)

    monkeypatch.setattr("podium.conductor.engine.extract_via_tool_call", ok_extract)

    await store.insert_turn(
        turn_id="t2",
        session_id="cs_r",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "new mist cedar wind oak"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        template_name="sub-output-failed",
        template_json=dumps_deep(plan.template),
        resumed_from="t1",
    )
    runner2 = StepKeyedRunner(store)
    runner2.script("develop#0#review", (["meadow linden elm fir"], "completed"))
    runner2.script("develop#0#wrap", (["vale sand blue lake"], "completed"))
    runner2.script("done", (["all completed"], "completed"))
    engine2 = Engine(store=store, bus=Bus(), runner=runner2, manager=None, home=home)
    await engine2.run_turn(
        turn_id="t2",
        session_id="cs_r",
        template=plan.template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "new mist cedar wind oak"}],
        default_provider="fake",
        resume_plan=plan,
    )
    t2_row = await store.get_turn("t2")
    assert t2_row is not None and t2_row["status"] == "completed"
    assert t2_row["resumed_from"] == "t1"
    # The finished child does not re-run; the resumed review, the call's last child and
    # the flow's next step run, in that order
    assert [step for step, _ in runner2.prompts] == [
        "develop#0#review",
        "develop#0#wrap",
        "done",
    ]
    jobs2 = await store.list_jobs_by_turn("t2")
    step_ids = [job["step_id"] for job in jobs2]
    # No second call at the same parent position anywhere on the continuation
    assert not any(step_id.startswith("develop#1#") for step_id in step_ids)
    review2 = next(job for job in jobs2 if job["step_id"] == "develop#0#review")
    # The resumed review stays inside the original call (identical conversation slot)
    assert review2["conversation"] == review1["conversation"]
    assert review2["iteration"] == 2
    # The resumed review keeps the original call's saved materials: its prompt carries
    # this turn's input, not a rebuilt call input section
    resumed_prompt = json.loads(review2["prompt_json"])[0]["text"]
    assert resumed_prompt.startswith("# Current Turn Input\nnew mist cedar wind oak")
    assert "# Saved Call Input" not in resumed_prompt
    # The parent call is not rebuilt: the continuation's return step completes the
    # original call's job row (no new parent job row on the continuation turn)
    parent_jobs2 = [job for job in jobs2 if job["step_id"] == "develop"]
    assert parent_jobs2 == []
    jobs1_after = await store.list_jobs_by_turn("t1")
    parent1 = next(job for job in jobs1_after if job["step_id"] == "develop")
    assert parent1["status"] == "completed"


@pytest.mark.asyncio
async def test_engine_artifact_not_found_marks_job_and_resumes(
    store, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """The outputs-declaring step's agent finishing without any assistant message fails the
    turn with artifact_not_found and records output_failed on the completed job (the same
    goal-not-reached fact as a failed extraction); the resume continues from that step
    instead of restarting from the entry."""
    await make_session(store)
    template = make_output_template()
    home = tmp_path / "home"
    home.mkdir()
    (home / "llm.json").write_text(
        json.dumps({"base_url": "https://llm.example.com/v1", "model": "test-model"}),
        encoding="utf-8",
    )
    await make_turn(store, "t1", template=template, status="pending", error_code=None)
    runner = FakeRunner(store)
    runner.script("a", (["A of output"], "completed"))
    runner.script("b", ([], "completed"))  # the agent exits 0 without any assistant message
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None, home=home)
    await engine.run_turn(
        turn_id="t1",
        session_id="cs_r",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "old input"}],
        default_provider="fake",
    )
    t1_row = await store.get_turn("t1")
    assert t1_row is not None and t1_row["status"] == "failed"
    assert t1_row["error_code"] == "artifact_not_found"
    jobs_t1 = {job["step_id"]: job for job in await store.list_jobs_by_turn("t1")}
    # The agent's own successful exit stays unchanged; only the output flag records the failure
    assert jobs_t1["b"]["status"] == "completed"
    assert jobs_t1["b"]["exit_code"] == 0
    assert jobs_t1["b"]["output_failed"] == 1
    assert jobs_t1["a"]["output_failed"] == 0

    plan, reason = await decide_resume(store, template=template, prev_turn=t1_row, new_turn_id="t2")
    assert plan is not None, reason
    assert plan.start_step == "b"
    assert plan.extra_starts == []

    async def ok_extract(config, format_spec, response_text):
        return ExtractOutcome(value="extract result", error=None)

    monkeypatch.setattr("podium.conductor.engine.extract_via_tool_call", ok_extract)
    await make_turn(
        store, "t2", template=template, status="pending", error_code=None, resumed_from="t1"
    )
    runner2 = FakeRunner(store)
    runner2.script("b", (["B of output"], "completed"))
    runner2.script("c", (["C of output"], "completed"))
    engine2 = Engine(store=store, bus=Bus(), runner=runner2, manager=None, home=home)
    await engine2.run_turn(
        turn_id="t2",
        session_id="cs_r",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "new mist cedar wind oak"}],
        default_provider="fake",
        resume_plan=plan,
    )
    t2_row = await store.get_turn("t2")
    assert t2_row is not None and t2_row["status"] == "completed", t2_row and (
        t2_row["error_code"],
        t2_row["error_message"],
    )
    assert t2_row["resumed_from"] == "t1"
    # The completed step a is not rerun; only the broken step and its successors run
    assert [step for step, _ in runner2.prompts] == ["b", "c"]


def make_for_each_sub_template() -> dict:
    """The incident shape: a for_each over the plan's todos with one sub-template call per
    item; the child chain write -> review -> wrap and review declares one output entry, so
    its completion runs the output processing that can fail after the agent finished."""
    return {
        "name": "each-sub-output",
        "entry": "plan",
        "on_abnormal_exit": "resume",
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
                "template_ref": "Develop",
                "inputs": {"task": "each.item"},
                "template": {
                    "name": "Develop",
                    "inputs": ["task"],
                    "entry": "write",
                    "steps": {
                        "write": {
                            "provider": "fake",
                            "config": "Write",
                            "extra_inputs": ["task"],
                            "routing": [{"when": True, "to": "review"}],
                        },
                        "review": {
                            "provider": "fake",
                            "config": "Review",
                            "extra_inputs": ["task"],
                            "outputs": [{"name": "verdict", "format": {"type": "string"}}],
                            "routing": [{"when": True, "to": "wrap"}],
                        },
                        "wrap": {"provider": "fake", "config": "Wrap"},
                    },
                },
                "routing": [{"when": True, "to": "each"}],
            },
            "mr": {"provider": "fake", "config": "open the merge request"},
        },
    }


@pytest.mark.asyncio
async def test_engine_artifact_not_found_in_sub_template_call_resumes_inside_the_call(
    store, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """The for_each + sub-template incident shape: a child review finishing without any
    assistant message fails the turn with artifact_not_found and records output_failed on
    the completed child job. The resume targets that child step with the real activation
    records — the parent call is not re-launched and the finished children do not re-run."""
    await make_session(store)
    template = make_for_each_sub_template()
    home = tmp_path / "home"
    home.mkdir()
    (home / "llm.json").write_text(
        json.dumps({"base_url": "https://llm.example.com/v1", "model": "test-model"}),
        encoding="utf-8",
    )

    async def scripted_extract(config, format_spec, response_text):
        # The plan's todos list and the review's verdict both go through the llm channel
        if isinstance(format_spec, dict) and format_spec.get("type") == "list":
            return ExtractOutcome(value=["one", "two"], error=None)
        return ExtractOutcome(value="extract result", error=None)

    monkeypatch.setattr("podium.conductor.engine.extract_via_tool_call", scripted_extract)
    await make_turn(store, "t1", template=template, status="pending", error_code=None)
    runner = StepKeyedRunner(store)
    runner.script("plan", (["the todos"], "completed"))
    runner.script("work#1#write", (["write one"], "completed"))
    runner.script("work#1#review", ([], "completed"))  # exits 0 without any assistant message
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None, home=home)
    await engine.run_turn(
        turn_id="t1",
        session_id="cs_r",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "old input"}],
        default_provider="fake",
    )
    t1_row = await store.get_turn("t1")
    assert t1_row is not None and t1_row["status"] == "failed"
    assert t1_row["error_code"] == "artifact_not_found"
    jobs1 = await store.list_jobs_by_turn("t1")
    review1 = next(
        job for job in jobs1 if job["step_id"] == "work#1#review" and job["kind"] == "step"
    )
    # The agent finished successfully; only the output flag records the failure
    assert review1["status"] == "completed"
    assert review1["exit_code"] == 0
    assert review1["output_failed"] == 1

    plan, reason = await decide_resume(store, template=template, prev_turn=t1_row, new_turn_id="t2")
    assert plan is not None, reason
    # The broken child step is the resume target; the parent call is not re-launched
    assert plan.start_step == "work#1#review"
    assert plan.extra_starts == []

    await make_turn(
        store, "t2", template=template, status="pending", error_code=None, resumed_from="t1"
    )
    runner2 = StepKeyedRunner(store)
    runner2.script("work#1#review", (["review one again"], "completed"))
    runner2.script("work#1#wrap", (["wrap one"], "completed"))
    runner2.script("work#2#write", (["write two"], "completed"))
    runner2.script("work#2#review", (["review two"], "completed"))
    runner2.script("work#2#wrap", (["wrap two"], "completed"))
    runner2.script("mr", (["merge request opened"], "completed"))
    engine2 = Engine(store=store, bus=Bus(), runner=runner2, manager=None, home=home)
    runner2.on_submit = engine2.resolve_output_submit
    await engine2.run_turn(
        turn_id="t2",
        session_id="cs_r",
        template=plan.template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "new mist cedar wind oak"}],
        default_provider="fake",
        resume_plan=plan,
    )
    t2_row = await store.get_turn("t2")
    assert t2_row is not None and t2_row["status"] == "completed", t2_row and (
        t2_row["error_code"],
        t2_row["error_message"],
    )
    assert t2_row["resumed_from"] == "t1"
    # The finished child does not re-run; the resumed review, its call's wrap, the second
    # item's call and the closing step run, in that order
    assert [step for step, _ in runner2.prompts] == [
        "work#1#review",
        "work#1#wrap",
        "work#2#write",
        "work#2#review",
        "work#2#wrap",
        "mr",
    ]
    jobs2 = await store.list_jobs_by_turn("t2")
    # The interrupted call is not rebuilt: the only parent job row on the continuation is
    # the second item's call, and the interrupted call's finished child stays unrerun
    work2 = [job for job in jobs2 if job["step_id"] == "work"]
    assert len(work2) == 1
    assert [job for job in jobs2 if job["step_id"] == "work#1#write"] == []
    review2 = next(job for job in jobs2 if job["step_id"] == "work#1#review")
    # The resumed review stays inside the original call (identical conversation slot)
    assert review2["conversation"] == review1["conversation"]
    assert review2["output_failed"] == 0
    # The interrupted run's own finalize left the call job's close provisional; the
    # continuation's return step completed that same row (the row represents the call as
    # a whole — no second row was created for call 1)
    jobs1_after = await store.list_jobs_by_turn("t1")
    work1 = [job for job in jobs1_after if job["step_id"] == "work"]
    assert len(work1) == 1 and work1[0]["status"] == "completed"


def make_output_template() -> dict:
    """The engine-test template: a -> b -> c; b declares one structured output entry, so its
    completion runs the extraction that can fail after the agent finished."""
    return make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "do A",
                "routing": [{"when": True, "to": "b"}],
            },
            "b": {
                "provider": "fake",
                "config": "do B",
                "extra_inputs": ["a.step_response"],
                "outputs": [{"name": "result", "format": {"type": "string"}}],
                "routing": [{"when": True, "to": "c"}],
            },
            "c": {
                "provider": "fake",
                "config": "do C",
                "extra_inputs": ["b.step_response"],
            },
        }
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "stub_error",
    [
        # An HTTP-class extraction failure fails at once (the Issue #282 incident shape)
        "http: request failed (HTTP network error)",
        # A validation failure reruns within the budget, then exhausts it
        "validation: the extracted result does not satisfy the requirements",
    ],
)
async def test_engine_llm_output_failure_marks_job_and_resumes(
    store, monkeypatch: pytest.MonkeyPatch, tmp_path, stub_error: str
) -> None:
    """The llm_endpoint extraction failing after the agent finished records output_failed on the
    completed job and fails the turn; the next input continues from that step without rerunning
    the steps that finished before it."""
    await make_session(store)
    template = make_output_template()
    home = tmp_path / "home"
    home.mkdir()
    (home / "llm.json").write_text(
        json.dumps({"base_url": "https://llm.example.com/v1", "model": "test-model"}),
        encoding="utf-8",
    )
    extract_calls: list[str] = []

    async def failing_extract(config, format_spec, response_text):
        extract_calls.append(response_text)
        return ExtractOutcome(value=None, error=stub_error)

    monkeypatch.setattr("podium.conductor.engine.extract_via_tool_call", failing_extract)

    await make_turn(store, "t1", template=template, status="pending", error_code=None)
    runner = FakeRunner(store)
    runner.script("a", (["A of output"], "completed"))
    runner.script("b", (["B of output"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None, home=home)
    await engine.run_turn(
        turn_id="t1",
        session_id="cs_r",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "old input"}],
        default_provider="fake",
    )
    t1_row = await store.get_turn("t1")
    assert t1_row is not None and t1_row["status"] == "failed"
    assert t1_row["error_code"] == "output_format_error"
    jobs_t1 = {job["step_id"]: job for job in await store.list_jobs_by_turn("t1")}
    # The agent's own successful exit stays unchanged; only the output flag records the failure
    assert jobs_t1["b"]["status"] == "completed"
    assert jobs_t1["b"]["exit_code"] == 0
    assert jobs_t1["b"]["output_failed"] == 1
    assert jobs_t1["a"]["output_failed"] == 0
    # The failure landed in b's extraction (a declares no outputs)
    assert len(extract_calls) >= 1

    plan, reason = await decide_resume(store, template=template, prev_turn=t1_row, new_turn_id="t2")
    assert plan is not None, reason
    assert plan.start_step == "b"
    assert plan.extra_starts == []

    await make_turn(
        store, "t2", template=template, status="pending", error_code=None, resumed_from="t1"
    )

    async def ok_extract(config, format_spec, response_text):
        return ExtractOutcome(value="extract result", error=None)

    monkeypatch.setattr("podium.conductor.engine.extract_via_tool_call", ok_extract)
    runner2 = FakeRunner(store)
    runner2.script("b", (["B of output"], "completed"))
    runner2.script("c", (["C of output"], "completed"))
    engine2 = Engine(store=store, bus=Bus(), runner=runner2, manager=None, home=home)
    await engine2.run_turn(
        turn_id="t2",
        session_id="cs_r",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "new mist cedar wind oak"}],
        default_provider="fake",
        resume_plan=plan,
    )
    t2_row = await store.get_turn("t2")
    assert t2_row is not None and t2_row["status"] == "completed"
    assert t2_row["resumed_from"] == "t1"
    # The completed step a is not rerun; only the broken step and its successors run
    assert [step for step, _ in runner2.prompts] == ["b", "c"]
    jobs_t2 = await store.list_jobs_by_turn("t2")
    assert [job["step_id"] for job in jobs_t2] == ["b", "c"]
    assert jobs_t2[0]["iteration"] == 2


@pytest.mark.asyncio
async def test_engine_formatter_job_failure_marks_job_and_resumes(store) -> None:
    """The formatter-job extraction channel failing after the agent finished (no submit within the
    repair budget) records output_failed on the completed agent job; the resume continues from the
    step and a working formatter completes the flow."""
    await make_session(store)
    template = make_output_template()
    await make_turn(store, "t1", template=template, status="pending", error_code=None)
    runner = FakeRunner(store)
    runner.script("a", (["A of output"], "completed"))
    runner.script("b", (["B of output"], "completed"))
    # The formatter slot: the initial round and the one repair rerun both end without a submit
    runner.script(
        "b__formatter",
        (["field elm lake forest"], "completed"),
        (["stone jade frost shore"], "completed"),
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None, submit_grace_seconds=0)
    await engine.run_turn(
        turn_id="t1",
        session_id="cs_r",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "old input"}],
        default_provider="fake",
    )
    t1_row = await store.get_turn("t1")
    assert t1_row is not None and t1_row["status"] == "failed"
    assert t1_row["error_code"] == "output_format_error"
    jobs_t1 = await store.list_jobs_by_turn("t1")
    agent_job = next(job for job in jobs_t1 if job["step_id"] == "b" and job["kind"] == "step")
    formatter_job = next(job for job in jobs_t1 if job["kind"] == "formatter")
    # The agent job keeps its successful exit; the formatter job carries its own failure
    assert agent_job["status"] == "completed"
    assert agent_job["exit_code"] == 0
    assert agent_job["output_failed"] == 1
    assert formatter_job["status"] == "failed"

    plan, _ = await decide_resume(store, template=template, prev_turn=t1_row, new_turn_id="t2")
    assert plan is not None
    assert plan.start_step == "b"

    await make_turn(
        store, "t2", template=template, status="pending", error_code=None, resumed_from="t1"
    )
    runner2 = FakeRunner(store)
    runner2.script("b", (["B of output"], "completed"))
    runner2.script("b__formatter", (["field elm lake forest"], "completed"))
    runner2.script("c", (["C of output"], "completed"))
    engine2 = Engine(store=store, bus=Bus(), runner=runner2, manager=None, submit_grace_seconds=0)
    runner2.on_submit = engine2.resolve_output_submit
    runner2.submit_value = "extract result"
    await engine2.run_turn(
        turn_id="t2",
        session_id="cs_r",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "new mist cedar wind oak"}],
        default_provider="fake",
        resume_plan=plan,
    )
    t2_row = await store.get_turn("t2")
    assert t2_row is not None and t2_row["status"] == "completed"
    # The agent slot and its formatter slot run; the completed step a is not rerun
    assert [step for step, _ in runner2.prompts] == ["b", "b__formatter", "c"]


@pytest.mark.asyncio
async def test_engine_structured_artifact_overflow_marks_job_and_resumes(
    store, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """The entry's structured artifact write failing with an overflow records output_failed on
    the completed job too (that structured write did not complete, so the goal was not reached);
    the resume continues from the step even though the turn's failure code is artifact_overflow."""
    await make_session(store)
    template = make_output_template()
    home = tmp_path / "home"
    home.mkdir()
    (home / "llm.json").write_text(
        json.dumps({"base_url": "https://llm.example.com/v1", "model": "test-model"}),
        encoding="utf-8",
    )

    async def big_extract(config, format_spec, response_text):
        return ExtractOutcome(value="x" * 100, error=None)

    monkeypatch.setattr("podium.conductor.engine.extract_via_tool_call", big_extract)

    # A 20-byte artifact limit: the small agent messages still write, the 100-byte
    # extracted value overflows exactly at the entry's structured artifact write
    artifacts_mod.configure_artifact_byte_limit(20)
    try:
        await make_turn(store, "t1", template=template, status="pending", error_code=None)
        runner = FakeRunner(store)
        runner.script("a", (["A output"], "completed"))
        runner.script("b", (["ok"], "completed"))
        engine = Engine(store=store, bus=Bus(), runner=runner, manager=None, home=home)
        await engine.run_turn(
            turn_id="t1",
            session_id="cs_r",
            template=template,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "old input"}],
            default_provider="fake",
        )
        t1_row = await store.get_turn("t1")
        assert t1_row is not None and t1_row["status"] == "failed"
        assert t1_row["error_code"] == "artifact_overflow"
        jobs_t1 = {job["step_id"]: job for job in await store.list_jobs_by_turn("t1")}
        assert jobs_t1["b"]["status"] == "completed"
        assert jobs_t1["b"]["exit_code"] == 0
        assert jobs_t1["b"]["output_failed"] == 1
        assert jobs_t1["a"]["output_failed"] == 0

        plan, reason = await decide_resume(
            store, template=template, prev_turn=t1_row, new_turn_id="t2"
        )
        assert plan is not None, reason
        assert plan.start_step == "b"
        assert plan.extra_starts == []
    finally:
        artifacts_mod.configure_artifact_byte_limit(2 * 1024 * 1024)

    await make_turn(
        store, "t2", template=template, status="pending", error_code=None, resumed_from="t1"
    )
    runner2 = FakeRunner(store)
    runner2.script("b", (["ok"], "completed"))
    runner2.script("c", (["C of output"], "completed"))
    engine2 = Engine(store=store, bus=Bus(), runner=runner2, manager=None, home=home)
    await engine2.run_turn(
        turn_id="t2",
        session_id="cs_r",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "new mist cedar wind oak"}],
        default_provider="fake",
        resume_plan=plan,
    )
    t2_row = await store.get_turn("t2")
    assert t2_row is not None and t2_row["status"] == "completed"
    assert [step for step, _ in runner2.prompts] == ["b", "c"]
