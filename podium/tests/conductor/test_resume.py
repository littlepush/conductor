"""Unit tests for dimension-two resume (WBS P4; design doc §4.6).

Coverage: the resume decision (template declaration / abnormal wrap-up /
disconnected step / template snapshot consistency / the resume-chain limit /
declared keys having values), the disconnected-step derivation (the goal not
achieved and outgoing transitions still present), resume-chain reads (artifact
inheritance, loop budgets accumulating across the chain, the source job's
output), and the engine's behavior when starting from a disconnected step
(four-section assembly, job sequences, append artifacts accumulating
consecutively on the chain).
"""

from __future__ import annotations

import json

import pytest
import pytest_asyncio

from podium.bus import Bus
from podium.conductor.engine import Engine
from podium.conductor.jobs import JobOutcome
from podium.conductor.resume import (
    chain_turn_ids,
    decide_resume,
    entering_upstream_sources,
    rebuild_iterations,
    rebuild_rule_usage,
    resolve_max_resume_depth,
    resolve_on_abnormal_exit,
)
from podium.db import Database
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
            "a": {"provider": "fake", "config": "做 A"},
            "b": {"provider": "fake", "config": "做 B"},
            "c": {"provider": "fake", "config": "做 C"},
        },
        "transitions": [
            {"from": "a", "when": {"status": "completed"}, "to": "b"},
            {"from": "b", "when": {"status": "completed"}, "to": "c"},
            {"from": "c", "when": {"status": "completed"}, "to": None},
        ],
    }
    body.update(overrides)
    for key in ("steps", "transitions"):
        if key in overrides:
            body[key] = overrides[key]
    return body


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
        prompt_blocks=[{"type": "text", "text": "旧输入"}],
        status=status,
        created_at=now_ts(),
        mode="orchestrated",
        template_name=(template or {}).get("name"),
        template_version=(template or {}).get("version"),
        template_json=json.dumps(template, ensure_ascii=False) if template else None,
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


def test_resolve_max_resume_depth_default_is_three() -> None:
    """The resume-chain length limit defaults to 3."""
    assert resolve_max_resume_depth({}) == 3
    assert resolve_max_resume_depth({"max_resume_depth": 5}) == 5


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
async def test_rebuild_rule_usage_accumulates_across_chain(store) -> None:
    """Loop budgets: accumulated across every link of the chain (taking only the newest link per step would lose earlier counts)."""
    await make_session(store)
    await make_turn(store, "t1")
    await make_turn(store, "t2", resumed_from="t1")
    job1 = await add_job(store, "t1", step_id="a")
    await add_transition(store, "t1", from_job_id=job1, step_id="a", matched=0, next_step_id="a")
    job2 = await add_job(store, "t2", step_id="a", seq=1)
    await add_transition(store, "t2", from_job_id=job2, step_id="a", matched=0, next_step_id="a")
    usage = await rebuild_rule_usage(store, ["t2", "t1"])
    assert usage == {("a", 0): 2}
    # A hit that did not move on is not counted (same accounting as the existing recovery path)
    await add_transition(store, "t2", from_job_id=job2, step_id="a", matched=1, next_step_id=None)
    usage = await rebuild_rule_usage(store, ["t2", "t1"])
    assert usage == {("a", 0): 2}


@pytest.mark.asyncio
async def test_rebuild_rule_usage_counts_to_list_targets(store) -> None:
    """Hits on to-list rules also consume the budget (a non-empty list means moving to steps);
    to:null / "failed" hits do not count."""
    await make_session(store)
    await make_turn(store, "t1")
    job1 = await add_job(store, "t1", step_id="a")
    detail = json.dumps(
        {
            "rules": [
                {"index": 0, "to": ["b", "c"], "matched": True},
                {"index": 1, "to": None, "matched": False},
                {"index": 2, "to": "failed", "matched": False},
            ]
        }
    )
    await store.insert_job_transition(
        turn_id="t1",
        from_job_id=job1,
        step_id="a",
        matched=0,
        detail_json=detail,
        next_step_id="b",
        created_at=now_ts(),
    )
    # A hit that moved on (to list) -> counted; matched=false not counted
    assert await rebuild_rule_usage(store, ["t1"]) == {("a", 0): 1}
    detail_hit_failed = json.dumps({"rules": [{"index": 2, "to": "failed", "matched": True}]})
    await store.insert_job_transition(
        turn_id="t1",
        from_job_id=job1,
        step_id="a",
        matched=2,
        detail_json=detail_hit_failed,
        next_step_id=None,
        created_at=now_ts(),
    )
    assert await rebuild_rule_usage(store, ["t1"]) == {("a", 0): 1}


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


# ---- Resume decision ----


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
async def test_decide_resume_requires_abnormal_exit(store) -> None:
    """The previous turn wrapped up normally: not resumable."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template, status="completed", error_code=None)
    await add_job(store, "t1", step_id="a", status="completed", texts=["A 的输出"])
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is None
    assert "异常收尾" in reason


@pytest.mark.asyncio
async def test_decide_resume_rejects_changed_template_snapshot(store) -> None:
    """The template was revised (a different version) -> snapshot mismatch -> treated as restart."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template)
    await add_job(store, "t1", step_id="a", status="failed")
    revised = make_template(version=2)
    plan, reason = await decide_resume(store, template=revised, prev_turn=prev, new_turn_id="t2")
    assert plan is None
    assert "快照" in reason


@pytest.mark.asyncio
async def test_decide_resume_rejects_explicit_failed_termination(store) -> None:
    """An explicit failed termination by a to:"failed" rule (error_code=terminated) is not resumable."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template, error_code="terminated")
    await add_job(store, "t1", step_id="a", status="completed", texts=["A 的输出"])
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is None
    assert "异常收尾" in reason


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
    assert "断开步骤" in reason


@pytest.mark.asyncio
async def test_decide_resume_rejects_completed_goal(store) -> None:
    """A completed job means the goal was achieved (not a disconnected step): not resumable."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template)
    await add_job(store, "t1", step_id="a", status="completed", texts=["A 的输出"])
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is None
    assert "断开步骤" in reason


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
                "config": "做 A",
                "outputs": [{"name": "out", "format": "origin"}],
            },
            "b": {"provider": "fake", "config": "做 B"},
            "c": {"provider": "fake", "config": "做 C"},
        },
        transitions=[
            {"from": "a", "when": {"status": "completed"}, "to": ["b", "c"]},
            {"from": "b", "when": {"status": "completed"}, "to": None},
            {"from": "c", "when": {"status": "completed"}, "to": None},
        ],
    )
    prev = await make_turn(store, "t1", template=template)
    await add_job(store, "t1", step_id="a", status="failed")
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None, reason
    assert plan.start_step == "a"


@pytest.mark.asyncio
async def test_decide_resume_rejects_chain_over_limit(store) -> None:
    """A resume chain beyond the length limit: treated as restart."""
    await make_session(store)
    template = make_template(max_resume_depth=2)
    await make_turn(store, "t1", template=template)
    await make_turn(store, "t2", template=template, resumed_from="t1")
    prev = await make_turn(store, "t3", template=template, resumed_from="t2")
    await add_job(store, "t3", step_id="a", status="failed")
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t4")
    assert plan is None
    assert "上限" in reason


@pytest.mark.asyncio
async def test_decide_resume_rejects_missing_extra_key(store) -> None:
    """A key declared by the disconnected step has no value on the chain: treated as restart (a defensive check)."""
    await make_session(store)
    template = make_template(
        steps={
            "a": {"provider": "fake", "config": "做 A"},
            "b": {"provider": "fake", "config": "做 B", "extra_inputs": ["plan"]},
            "c": {"provider": "fake", "config": "做 C"},
        }
    )
    prev = await make_turn(store, "t1", template=template)
    await add_job(store, "t1", step_id="b", status="failed")
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is None
    assert "plan" in reason


@pytest.mark.asyncio
async def test_decide_resume_plans_from_disconnected_step(store) -> None:
    """All conditions met: resume from the disconnected step, and the "previous step output" takes the
    output of the source job of the rule that entered it."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template)
    job_a = await add_job(store, "t1", step_id="a", seq=1, status="completed", texts=["A 的输出"])
    await add_transition(store, "t1", from_job_id=job_a, step_id="a", matched=0, next_step_id="b")
    await add_job(store, "t1", step_id="b", seq=2, status="failed")
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None
    assert plan.start_step == "b"
    assert plan.prev_output == "A 的输出"
    assert "b" in reason


@pytest.mark.asyncio
async def test_decide_resume_entry_step_has_no_previous_output(store) -> None:
    """The disconnected step happens to be the entry step: there is no source rule, and the "previous step output" section is omitted entirely."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template)
    await add_job(store, "t1", step_id="a", status="failed")
    plan, _ = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None
    assert plan.start_step == "a"
    assert plan.prev_output is None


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
    await add_job(store, "t1", step_id="a", status="completed", texts=["请确认数据库类型"])
    plan, _ = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None
    assert plan.start_step == "a"


# ---- Engine: starting from a disconnected step ----


class FakeRunner:
    """Scripted runner: gives texts and terminal states per step, and records the prompt of every execution."""

    def __init__(self, store: Store):
        self.store = store
        self.scripts: dict[str, list[tuple[list[str], str]]] = {}
        self.prompts: list[tuple[str, str]] = []

    def script(self, step_id: str, *rounds: tuple[list[str], str]) -> None:
        self.scripts[step_id] = list(rounds)

    async def run_job(self, ctx, *, retry_decider=None):
        step_id = ctx.conversation or "_main"
        rounds = self.scripts.get(step_id) or []
        texts, status = rounds.pop(0) if rounds else ([], "completed")
        self.prompts.append((step_id, ctx.prompt_blocks[0]["text"] if ctx.prompt_blocks else ""))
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


@pytest.mark.asyncio
async def test_engine_resumes_from_disconnected_step(store) -> None:
    """The engine starts from the disconnected step: the new turn runs only the disconnected step and
    what follows it; the "user input" is the new input and the "previous step output" is the source job's output."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template)
    job_a = await add_job(store, "t1", step_id="a", seq=1, status="completed", texts=["A 的输出"])
    await add_transition(store, "t1", from_job_id=job_a, step_id="a", matched=0, next_step_id="b")
    await add_job(store, "t1", step_id="b", seq=2, status="failed")
    plan, _ = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")

    await make_turn(
        store, "t2", template=template, status="pending", error_code=None, resumed_from="t1"
    )
    runner = FakeRunner(store)
    runner.script("b", (["B 的输出"], "completed"))
    runner.script("c", (["C 的输出"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id="t2",
        session_id="cs_r",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "新的答案"}],
        default_provider="fake",
        resume_plan=plan,
    )
    row = await store.get_turn("t2")
    assert row is not None and row["status"] == "completed"
    # The entry step is not rerun: starting from the disconnected step
    assert [step for step, _ in runner.prompts] == ["b", "c"]
    prompt = runner.prompts[0][1]
    assert "# 用户输入\n新的答案" in prompt
    assert "# 上一步骤输出\nA 的输出" in prompt
    # The path after the disconnected step advances as usual (the source job's output becomes the previous step's output)
    assert "# 上一步骤输出\nB 的输出" in runner.prompts[1][1]
    # The new turn's jobs are numbered from seq 1 again
    jobs = await store.list_jobs_by_turn("t2")
    assert [(job["step_id"], job["seq"]) for job in jobs] == [("b", 1), ("c", 2)]


@pytest.mark.asyncio
async def test_engine_resume_entry_step_omits_previous_output(store) -> None:
    """The disconnected step is the entry step: the "previous step output" section is omitted entirely."""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template)
    await add_job(store, "t1", step_id="a", status="failed")
    plan, _ = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")

    await make_turn(
        store, "t2", template=template, status="pending", error_code=None, resumed_from="t1"
    )
    runner = FakeRunner(store)
    runner.script("a", (["A 的输出"], "completed"))
    runner.script("b", (["B 的输出"], "completed"))
    runner.script("c", (["C 的输出"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id="t2",
        session_id="cs_r",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "新的答案"}],
        default_provider="fake",
        resume_plan=plan,
    )
    assert "# 上一步骤输出" not in runner.prompts[0][1]
    assert "# 用户输入\n新的答案" in runner.prompts[0][1]


@pytest.mark.asyncio
async def test_engine_resume_inherits_artifact_and_accumulates_append(store) -> None:
    """Artifacts are inherited across turns; the append accumulation scope is within this resume chain (consecutive accumulation on the chain)."""
    await make_session(store)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "做 A",
                "outputs": [{"name": "plan", "format": "origin", "update_mode": "append"}],
            },
            "b": {
                "provider": "fake",
                "config": "做 B",
                "extra_inputs": ["plan"],
                "outputs": [{"name": "plan", "format": "origin", "update_mode": "append"}],
            },
            "c": {"provider": "fake", "config": "做 C"},
        }
    )
    prev = await make_turn(store, "t1", template=template)
    job_a = await add_job(store, "t1", step_id="a", seq=1, status="completed", texts=["A 的产出"])
    await add_transition(store, "t1", from_job_id=job_a, step_id="a", matched=0, next_step_id="b")
    await add_job(store, "t1", step_id="b", seq=2, status="failed")
    await store.upsert_artifact(
        turn_id="t1",
        session_id="cs_r",
        name="plan",
        job_id=job_a,
        formatted=False,
        format_json=None,
        update_mode="append",
        content="A 的产出",
        created_at=now_ts(),
    )
    plan, _ = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is not None
    assert plan.extra_values == {"plan": "A 的产出"}

    await make_turn(
        store, "t2", template=template, status="pending", error_code=None, resumed_from="t1"
    )
    runner = FakeRunner(store)
    runner.script("b", (["B 的产出"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id="t2",
        session_id="cs_r",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "新的答案"}],
        default_provider="fake",
        resume_plan=plan,
    )
    # The disconnected step receives the artifact value inherited from the chain
    assert "## plan\nA 的产出" in runner.prompts[0][1]
    # append accumulates consecutively on the chain (the new turn's artifact row = the previous link's value + this run's output)
    row = await store.get_artifact("t2", "plan")
    assert row is not None
    assert row["content"] == "A 的产出\n\n---\n\nB 的产出"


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
async def test_entering_upstream_sources_take_latest_entering_round(store) -> None:
    """When a convergence step is entered multiple times, only the arrivals of the most recent entering
    round are taken (the entering-boundary split); historical arrivals are not rendered again."""
    await make_session(store)
    await make_turn(store, "t1")
    job1 = await add_job(store, "t1", step_id="x", seq=1, texts=["第一轮 X"])
    job2 = await add_job(store, "t1", step_id="x", seq=2, texts=["第二轮 X"])
    await add_activation(
        store,
        "t1",
        seq=1,
        wave_seq=1,
        source_job_id=job1,
        target_step_id="join",
        state="entered",
    )
    await add_activation(
        store,
        "t1",
        seq=2,
        wave_seq=2,
        source_job_id=job2,
        target_step_id="join",
        state="pending",
    )
    sources = await entering_upstream_sources(store, ["t1"], "join")
    assert sources == [("x", "第二轮 X")]


@pytest.mark.asyncio
async def test_decide_resume_rebuilds_join_arrivals_from_pending_activations(store) -> None:
    """The pending-activation recovery rendering path for a convergence step (R3): when the disconnected step
    is a convergence step, the "previous step output" rebuilds the multi-source view from the activation
    registry (registration order, completed arrivals)."""
    await make_session(store)
    template = make_template(
        final_response={"artifact": "out"},
        steps={
            "brief": {"provider": "fake", "config": "任务书"},
            "plan_a": {"provider": "fake", "config": "A"},
            "plan_b": {"provider": "fake", "config": "B"},
            "judge": {
                "provider": "fake",
                "config": "评审",
                "join": "all",
                "extra_inputs": ["pa", "pb"],
                "outputs": [{"name": "out", "format": "origin"}],
            },
        },
        transitions=[
            {"from": "brief", "when": {"status": "completed"}, "to": ["plan_a", "plan_b"]},
            {"from": "plan_a", "when": {"status": "completed"}, "to": "judge"},
            {"from": "plan_b", "when": {"status": "completed"}, "to": "judge"},
            {"from": "judge", "when": {"status": "completed"}, "to": None},
        ],
    )
    prev = await make_turn(store, "t1", template=template)
    job_brief = await add_job(store, "t1", step_id="brief", texts=["任务书全文"])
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
    # The convergence-breakpoint scenario follows the existing disconnected-step definition (plan_a's single arrival): a single source becomes prev_output
    assert plan.prev_output == "任务书全文"


@pytest.mark.asyncio
async def test_entering_upstream_sources_renders_pending_join_arrivals(store) -> None:
    """The pending-activation recovery rendering path of the convergence step itself (R3): two pending
    activations pointing at the convergence step (same wave, one per source) rebuild the multi-source view
    in registration order."""
    await make_session(store)
    template = make_template()
    _ = template
    await make_turn(store, "t1")
    job_pa = await add_job(store, "t1", step_id="plan_a", texts=["PA"])
    job_pb = await add_job(store, "t1", step_id="plan_b", texts=["PB"])
    await store.record_transition_with_activations(
        turn_id="t1",
        from_job_id=job_pa,
        step_id="plan_a",
        matched=0,
        detail_json="{}",
        next_step_id="judge",
        created_at=now_ts(),
        activations=[
            {
                "seq": 1,
                "wave_seq": 1,
                "source_job_id": job_pa,
                "target_step_id": "judge",
                "state": "pending",
                "created_at": now_ts(),
            }
        ],
    )
    await store.record_transition_with_activations(
        turn_id="t1",
        from_job_id=job_pb,
        step_id="plan_b",
        matched=0,
        detail_json="{}",
        next_step_id="judge",
        created_at=now_ts(),
        activations=[
            {
                "seq": 2,
                "wave_seq": 1,
                "source_job_id": job_pb,
                "target_step_id": "judge",
                "state": "pending",
                "created_at": now_ts(),
            }
        ],
    )
    sources = await entering_upstream_sources(store, ["t1"], "judge")
    assert sources == [("plan_a", "PA"), ("plan_b", "PB")]
