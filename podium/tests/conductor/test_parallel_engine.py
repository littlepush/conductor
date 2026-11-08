"""T3 parallel engine full matrix (design doc §4.3.2 / §8.4 verification items 2 / 5-10).

Coverage: true concurrency of parallel waves (overlapping time intervals), the
serial wave running one branch at a time (current-behavior regression), the
max_parallel cap (the formatter counting), same-step reentry queueing,
fail-fast termination (cancelling the other in-flight branches + marking the
first failing branch), join=any (the first completed arrival entering,
serial+any, cross-wave pending voiding, all-failed falling to the wave wrap-up
decision, an in-flight convergence not cancelled), and parallel multi-source
rendering.
"""

from __future__ import annotations

import asyncio

import pytest
import pytest_asyncio
from test_engine import FakeRunner

from podium.bus import Bus
from podium.conductor.engine import Engine
from podium.db import Database
from podium.ids import new_turn_id, now_ts
from podium.store import Store

MARKER = {"type": "marker", "name": "verdict", "pattern": "通过|需修改"}


class _GateProcess:
    """A gate stub process: terminate / kill is equivalent to cancelling the baton process — open the gate and mark
    the termination (run_job then wraps the job up as cancelled, replicating the reconciliation matrix's cancel path)."""

    def __init__(self, event: asyncio.Event, runner: GatedRunner, step_id: str) -> None:
        self.event = event
        self.runner = runner
        self.step_id = step_id
        self.returncode: int | None = None

    def terminate(self) -> None:
        self.runner.terminated.add(self.step_id)
        self.event.set()

    def kill(self) -> None:
        self.terminate()

    async def wait(self) -> int:
        await self.event.wait()
        return 0


@pytest_asyncio.fixture
async def store(tmp_path):
    db = Database(tmp_path / "parallel.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


async def run_engine(store: Store, template: dict, runner) -> tuple[str, dict]:
    turn_id = new_turn_id()
    await store.insert_session(session_id="cs_p", created_at=now_ts())
    await store.insert_turn(
        turn_id=turn_id,
        session_id="cs_p",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "用户输入"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    if hasattr(runner, "bind"):
        runner.bind(engine)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_p",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "用户输入"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row is not None and row["status"] not in ("pending", "running")
    return turn_id, row


class GatedRunner:
    """A scripted runner with gates: branches wait for release at their gate (constructing real concurrency and
    failure races); it records the timestamp and step name of every execution. When release_when_started is given,
    all gates are released automatically once every step in the set has started (constructing the "two branches in
    flight at the same time" overlap window)."""

    def __init__(self, store: Store):
        self.store = store
        self.gates: dict[str, asyncio.Event] = {}
        # 输出提交模拟（formatter job）：on_submit 绑引擎、submit_value 为 "auto" 时解析提示词枚举首值
        self.submit_value: object = None
        self.on_submit = None
        self._submit_tokens: dict[str, str] = {}
        self.release_when_started: set[str] | None = None
        # Release the other gate when the step starts (deterministically orchestrating "the cancel fires only after a step is in flight")
        self.release_on_start: dict[str, str] = {}
        self.terminated: set[str] = set()  # the steps terminated by the stub process
        self.fail_steps: set[str] = set()  # the steps that fail for real (the job lands failed)
        self.started: list[tuple[str, float]] = []
        self.finished: list[tuple[str, float]] = []
        self.prompts: list[tuple[str, str]] = []

    def bind(self, engine) -> None:
        self.on_submit = engine.resolve_output_submit
        if self.submit_value is None:
            self.submit_value = "auto"

    def gate(self, step_id: str) -> asyncio.Event:
        self.gates.setdefault(step_id, asyncio.Event())
        return self.gates[step_id]

    def _maybe_release(self, step_id: str) -> None:
        wake = self.release_on_start.get(step_id)
        if wake is not None and wake in self.gates:
            self.gates[wake].set()
        if self.release_when_started is None:
            return
        started_steps = {step for step, _ in self.started}
        if started_steps >= self.release_when_started:
            for event in self.gates.values():
                event.set()

    def texts_for(self, step_id: str) -> list[str]:
        return [f"{step_id} 输出"]

    async def run_job(self, ctx, *, retry_decider=None):
        step_id = ctx.conversation or "_main"
        loop = asyncio.get_running_loop()
        self.started.append((step_id, loop.time()))
        self._maybe_release(step_id)
        self.prompts.append((step_id, ctx.prompt_blocks[0]["text"] if ctx.prompt_blocks else ""))
        await self.store.update_job(ctx.job_id, status="running", started_at=now_ts())
        gate = self.gates.get(step_id)
        if gate is not None:
            # The stub process: when the engine cancels a branch it terminates the "process" — the stub marks the
            # termination and opens the gate, and the branch then wraps up per the cancel (the reconciliation write
            # must complete; the engine does not cancel the coroutine itself)
            ctx.process = _GateProcess(gate, self, step_id)
            await gate.wait()
            if step_id in self.terminated:
                from podium.conductor.jobs import JobOutcome

                await self.store.update_job(ctx.job_id, status="cancelled", finished_at=now_ts())
                return JobOutcome(status="cancelled")
        if step_id in self.fail_steps:
            # A real failure: the job lands failed and no assistant message is written (a failed job has no output)
            from podium.conductor.jobs import JobOutcome

            await self.store.update_job(
                ctx.job_id,
                status="failed",
                error_code="boom",
                error_message=f"{step_id} 执行失败",
                finished_at=now_ts(),
            )
            return JobOutcome(status="failed")
        # Yield the event loop: makes the concurrent branches' timestamps distinguishable
        await asyncio.sleep(0)
        for index, text in enumerate(self.texts_for(step_id)):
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
        # The output-submit simulation (formatter job): parse the token from the prompt and POST the value
        prompt_text = ctx.prompt_blocks[0]["text"] if ctx.prompt_blocks else ""
        if (
            self.on_submit is not None
            and self.submit_value is not None
            and "output-submit" in prompt_text
        ):
            import re as _re

            token = self._submit_tokens.get(ctx.job_id)
            if token is None:
                token_match = _re.search(r"Authorization: Bearer (\S+)", prompt_text)
                token = token_match.group(1) if token_match is not None else None
                if token is not None:
                    self._submit_tokens[ctx.job_id] = token
            value = self.submit_value
            if value == "auto":
                from test_engine import auto_submit_value

                value = auto_submit_value(prompt_text)
            if value is not None and token is not None:
                self.on_submit(token, value)
        await self.store.update_job(ctx.job_id, status="completed", finished_at=now_ts())
        self.finished.append((step_id, loop.time()))
        from podium.conductor.jobs import JobOutcome

        return JobOutcome(status="completed")


def dispatch_template(mode: str | None = None, targets: list[str] | None = None) -> dict:
    """The minimal fan-out template of brief -> [b, c] -> join convergence (the mode is declared on brief)."""
    targets = targets or ["b", "c"]
    steps: dict = {
        "brief": {"provider": "fake", "config": "任务书"},
        "join": {
            "provider": "fake",
            "config": "汇总",
            "extra_inputs": [f"{target}.response" for target in targets],
            "outputs": [{"name": "out", "format": "origin"}],
        },
    }
    for target in targets:
        steps[target] = {"provider": "fake", "config": target}
    transitions = [
        {"from": "brief", "when": {"status": "completed"}, "to": list(targets)},
    ]
    for target in targets:
        transitions.append({"from": target, "when": {"status": "completed"}, "to": "join"})
    transitions.append({"from": "join", "when": {"status": "completed"}, "to": None})
    body = {
        "name": "dispatch",
        "entry": "brief",
        "final_response": {"artifact": "out"},
        "steps": steps,
        "transitions": transitions,
    }
    if mode is not None:
        body["steps"]["brief"]["mode"] = mode
    return body


# ---- True-concurrency vs serial comparison (§8.4 items 1 / 2 scheduling semantics) ----


@pytest.mark.asyncio
async def test_parallel_wave_branches_overlap(store) -> None:
    """mode=parallel: two branches of the wave are in flight at the same time (overlapping concurrency intervals), and
    join is entered with two sources (all multi-source subsections are rendered; the order is not asserted — under
    parallelism it is the completion-evaluation order)."""
    runner = GatedRunner(store)
    runner.gate("b")
    runner.gate("c")
    runner.release_when_started = {"b", "c"}
    turn_id, row = await run_engine(store, dispatch_template(mode="parallel"), runner)
    assert row["status"] == "completed"
    # Release one by one only after both branches have started — the concurrency overlap (task level)
    started_steps = {step for step, _ in runner.started}
    assert {"b", "c"} <= started_steps
    # b's and c's time intervals overlap: each completes only after both have started
    b_start = next(t for step, t in runner.started if step == "b")
    c_start = next(t for step, t in runner.started if step == "c")
    b_finish = next(t for step, t in runner.finished if step == "b")
    c_finish = next(t for step, t in runner.finished if step == "c")
    assert b_start < c_finish and c_start < b_finish
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["brief", "b", "c", "join"]
    join_prompt = runner.prompts[-1][1]
    assert "## b.response" in join_prompt and "## c.response" in join_prompt


@pytest.mark.asyncio
async def test_serial_wave_one_at_a_time(store) -> None:
    """Without parallel declared (a serial wave): one branch at a time, byte-for-byte consistent with the T2 behavior
    (c does not start before b completes)."""
    runner = GatedRunner(store)
    turn_id, row = await run_engine(store, dispatch_template(), runner)
    assert row["status"] == "completed"
    b_finish = next(t for step, t in runner.finished if step == "b")
    c_start = next(t for step, t in runner.started if step == "c")
    assert c_start > b_finish  # serial: c is admitted only after b completes
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["brief", "b", "c", "join"]


# ---- max_parallel (§8.4 items 8 / 9) ----


def limit_template(*, mode: str, targets: int, max_parallel: int, with_format: bool) -> dict:
    """brief -> N targets (all routing to join); targets may declare a format (the formatter counting)."""
    target_steps = {f"t{i}": {"provider": "fake", "config": f"t{i}"} for i in range(targets)}
    for i, step in enumerate(target_steps.values()):
        entry_format: dict = "origin"
        if with_format:
            entry_format = {"type": "string", "max_length": 100}
        step["outputs"] = [{"name": f"t{i}", "format": entry_format}]
    target_steps["join"] = {
        "provider": "fake",
        "config": "汇总",
        "outputs": [{"name": "out", "format": "origin"}],
    }
    transitions = [
        {
            "from": "brief",
            "when": {"status": "completed"},
            "to": [f"t{i}" for i in range(targets)],
        }
    ]
    for i in range(targets):
        transitions.append({"from": f"t{i}", "when": {"status": "completed"}, "to": "join"})
    transitions.append({"from": "join", "when": {"status": "completed"}, "to": None})
    return {
        "name": "limit",
        "entry": "brief",
        "final_response": {"artifact": "out"},
        "max_parallel": max_parallel,
        "steps": {
            "brief": {"provider": "fake", "config": "任务书", "mode": mode},
            **target_steps,
        },
        "transitions": transitions,
    }


class ConcurrencyRunner(FakeRunner):
    """A scripted runner that records the high-water mark of concurrent in-flight executions (every execution yields the event loop once)."""

    def __init__(self, store: Store):
        super().__init__(store)
        self.in_flight = 0
        self.peak = 0

    async def run_job(self, ctx, *, retry_decider=None):
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        try:
            await asyncio.sleep(0)
            return await super().run_job(ctx, retry_decider=retry_decider)
        finally:
            self.in_flight -= 1


@pytest.mark.asyncio
@pytest.mark.parametrize("with_format", [False, True])
async def test_max_parallel_caps_in_flight(store, with_format) -> None:
    """5-target fan-out with max_parallel=2 (the formatter counting: while a branch task is alive, both its step and
    its formatter hold a slot): at any moment at most 2 are in flight, and the queued branches fill the slots in order
    until all complete (§8.4 items 8 / 9)."""
    runner = ConcurrencyRunner(store)
    for i in range(5):
        runner.script("step", f"t{i}", ([f"t{i} 输出"], "completed"))
        runner.script(
            "formatter",
            f"t{i}__formatter",
            ([f'```json\n"t{i} 格式化"\n```'], "completed"),
        )
    runner.script("step", "brief", (["任务书"], "completed"))
    runner.script("step", "join", (["汇总"], "completed"))
    template = limit_template(mode="parallel", targets=5, max_parallel=2, with_format=with_format)
    turn_id, row = await run_engine(store, template, runner)
    assert row["status"] == "completed"
    assert runner.peak <= 2
    jobs = await store.list_jobs_by_turn(turn_id)
    ran = [j["step_id"] for j in jobs if j["step_id"] != "brief"]
    assert len(ran) >= 5  # all targets execute (including the branches owning a formatter)
    assert row["status"] == "completed"


# ---- Same-step reentry queueing (§8.4 item 7) ----


@pytest.mark.asyncio
async def test_same_step_reentry_queued_serially(store) -> None:
    """Two branches of a parallel wave route into the same step: queued and executed serially twice, with slots and artifacts not crossing."""
    runner = GatedRunner(store)
    runner.gate("w")
    runner.release_when_started = {"s"}  # release w's first execution after s starts
    body = {
        "name": "reentry",
        "entry": "brief",
        "final_response": {"artifact": "w"},
        "max_parallel": 4,
        "steps": {
            "brief": {"provider": "fake", "config": "任务书", "mode": "parallel"},
            "a1": {"provider": "fake", "config": "分支1"},
            "a2": {"provider": "fake", "config": "分支2"},
            "s": {"provider": "fake", "config": "中转"},
            "w": {
                "provider": "fake",
                "config": "共用步骤",
                "outputs": [{"name": "w", "format": "origin"}],
            },
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["a1", "a2"]},
            {"from": "a1", "when": {"status": "completed"}, "to": "w"},
            {"from": "a2", "when": {"status": "completed"}, "to": "s"},
            {"from": "s", "when": {"status": "completed"}, "to": "w"},
            {"from": "w", "when": {"status": "completed"}, "to": None},
        ],
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    # w executes twice and not concurrently (reentry queueing): the second run starts after the first run ends
    w_runs = [t for step, t in runner.started if step == "w"]
    w_done = [t for step, t in runner.finished if step == "w"]
    assert len(w_runs) == 2 and len(w_done) == 2
    assert w_runs[1] > w_done[0]
    jobs = await store.list_jobs_by_turn(turn_id)
    w_jobs = [j for j in jobs if j["step_id"] == "w"]
    assert sorted(j["iteration"] for j in w_jobs) == [1, 2]


# ---- Fail-fast termination (§8.4 item 5) ----


@pytest.mark.asyncio
async def test_failed_fast_terminates_parallel_round(store) -> None:
    """One branch of a parallel wave hits to:"failed": the other in-flight branch is cancelled, the pending activations
    are voided, and the error message names the first failing branch (§4.3.2)."""
    runner = GatedRunner(store)
    runner.gate("ok")  # ok hangs in flight; boom completing triggers the fail-fast termination
    body = dispatch_template(mode="parallel", targets=["boom", "ok"])
    body["max_parallel"] = (
        2  # manual is queued (the in-flight cap) and has not entered when boom fails
    )
    body["steps"]["manual"] = {
        "provider": "fake",
        "config": "永不执行",
        "outputs": [{"name": "out", "format": "origin"}],
    }
    body["final_response"] = {"artifact": "out"}
    body["transitions"] = [
        {"from": "brief", "when": {"status": "completed"}, "to": ["boom", "ok", "manual"]},
        {
            "from": "boom",
            "when": {"status": "completed"},
            "to": "failed",
            "message": "首发分支失败",
        },
        {"from": "ok", "when": {"status": "completed"}, "to": None},
        {"from": "manual", "when": {"status": "completed"}, "to": None},
    ]
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "failed"
    assert row["error_code"] == "terminated"
    assert "boom" in (row["error_message"] or "")
    assert "首发分支失败" in (row["error_message"] or "")
    jobs = await store.list_jobs_by_turn(turn_id)
    by_step = {j["step_id"]: j["status"] for j in jobs}
    assert by_step["ok"] == "cancelled"  # the in-flight branch is cancelled
    assert "manual" not in by_step  # the pending activation has not entered
    activations = await store.list_job_activations_by_turn(turn_id)
    states = {a["target_step_id"]: a["state"] for a in activations}
    assert states["manual"] == "voided"


# ---- join=any (§8.4 item 6) ----


def any_template(*, mode: str = "parallel") -> dict:
    """brief -> [slow, fast]; both slow and fast route to the convergence X (join=any)."""
    return {
        "name": "any",
        "entry": "brief",
        "final_response": {"artifact": "x"},
        "steps": {
            "brief": {"provider": "fake", "config": "任务书", "mode": mode},
            "slow": {"provider": "fake", "config": "慢分支"},
            "fast": {"provider": "fake", "config": "快分支"},
            "x": {
                "provider": "fake",
                "config": "汇聚",
                "join": "any",
                "extra_inputs": ["slow.response", "fast.response"],
                "outputs": [{"name": "x", "format": "origin"}],
            },
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["slow", "fast"]},
            {"from": "slow", "when": {"status": "completed"}, "to": "x"},
            {"from": "fast", "when": {"status": "completed"}, "to": "x"},
            {"from": "x", "when": {"status": "completed"}, "to": None},
        ],
    }


@pytest.mark.asyncio
async def test_join_any_first_completed_enters_and_cancels_sibling(store) -> None:
    """join=any: the first completed arrival of the wave enters X; the in-flight siblings of the same wave are cancelled
    (not evaluated, producing no new activations)."""
    runner = GatedRunner(store)
    runner.gate("slow")
    turn_id, row = await run_engine(store, any_template(), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    by_step = {j["step_id"]: j["status"] for j in jobs}
    assert by_step["slow"] == "cancelled"  # the same-wave sibling is cancelled
    assert by_step["x"] == "completed"  # X is entered via fast's arrival
    x_jobs = [j for j in jobs if j["step_id"] == "x"]
    assert len(x_jobs) == 1
    x_prompt = runner.prompts[-1][1]
    # fast completed and wrote its auto response; slow was cancelled mid-run (no artifact -> omitted)
    assert "## fast.response\nfast 输出" in x_prompt
    assert "## slow" not in x_prompt
    slow_msgs = await store.list_job_messages(turn_id, x_jobs[0]["job_id"], role="assistant")
    _ = slow_msgs
    # X's entering batch does not contain slow's arrival (it had not arrived before the cancel)
    assert "slow 输出" not in x_prompt


@pytest.mark.asyncio
async def test_join_any_serial_round_voids_queued_siblings(store) -> None:
    """A serial wave + any is legal: the first arrival enters X, and the same-wave unexecuted activations in the queue
    are deregistered as voided (§4.3.2 cancel scope d)."""
    runner = GatedRunner(store)
    turn_id, row = await run_engine(store, any_template(mode="serial"), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    ran = [j["step_id"] for j in jobs]
    # Serial: slow executes first and triggers any -> fast is deregistered from the queue (unexecuted)
    assert "fast" not in ran
    assert ran == ["brief", "slow", "x"]
    activations = await store.list_job_activations_by_turn(turn_id)
    fast_acts = [a for a in activations if a["target_step_id"] == "fast"]
    assert all(a["state"] == "voided" for a in fast_acts)


@pytest.mark.asyncio
async def test_join_any_cross_wave_pending_voided(store) -> None:
    """A cross-wave pending arrival pointing at the same X is voided, and the source branch is unaffected and runs to
    completion as usual (§4.3.2 cancel scope c)."""
    from test_engine import FakeRunner

    runner = FakeRunner(store)
    runner.script("step", "brief", (["任务书"], "completed"))
    runner.script("step", "p", ([], "failed"))  # the failing branch (the failure routes to X)
    runner.script("step", "s", (["S"], "completed"))
    runner.script("step", "r", (["R"], "completed"))
    runner.script("step", "x", (["X"], "completed"))
    body = {
        "name": "any-cross",
        "entry": "brief",
        "final_response": {"artifact": "x"},
        "steps": {
            "brief": {"provider": "fake", "config": "任务书", "mode": "parallel"},
            "p": {"provider": "fake", "config": "失败分支"},
            "s": {"provider": "fake", "config": "子轮分支"},
            "r": {"provider": "fake", "config": "子轮后续"},
            "x": {
                "provider": "fake",
                "config": "汇聚",
                "join": "any",
                "extra_inputs": ["p.response", "r.response"],
                "outputs": [{"name": "x", "format": "origin"}],
            },
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["p", "s"]},
            # p fails -> the failure routes to X (a failed arrival: does not trigger any; X's activation waits in the queue)
            {"from": "p", "when": {"status": "failed"}, "to": "x"},
            # s -> r (a same-wave single-target arrival: r belongs to s's wave, not a new wave); r completes ->
            # a completed arrival at X (triggering any)
            {"from": "s", "when": {"status": "completed"}, "to": "r"},
            {"from": "r", "when": {"status": "completed"}, "to": "x"},
            {"from": "x", "when": {"status": "completed"}, "to": None},
        ],
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["brief", "p", "s", "r", "x"]
    x_prompt = [e["prompt"] for e in runner.executions if e["step"] == "x"][-1]
    # X is entered via r's completed arrival; r wrote its auto response, the failed p wrote none (omitted)
    assert "## r.response\nR" in x_prompt
    assert "## p" not in x_prompt
    activations = await store.list_job_activations_by_turn(turn_id)
    x_acts = [a for a in activations if a["target_step_id"] == "x"]
    states = sorted(a["state"] for a in x_acts)
    assert states == ["entered", "voided"]  # the cross-wave pending is voided, and this wave enters


@pytest.mark.asyncio
async def test_join_any_all_failed_voids_and_round_fails(store) -> None:
    """join=any with no completed arrival at all: X is not admitted by mistake (no completed arrival, no entry), its
    pending activations are voided and the wave falls to the wrap-up decision — all arrivals are failure-class -> the
    turn fails, without falsely triggering the deadlock guard (§4.3.2 / resolution #2)."""
    runner = GatedRunner(store)
    runner.fail_steps = {"p1", "p2"}  # both branches fail for real (the jobs land failed)
    body = {
        "name": "any-fail",
        "entry": "brief",
        "final_response": {"artifact": "x"},
        "steps": {
            "brief": {"provider": "fake", "config": "任务书", "mode": "parallel"},
            "p1": {"provider": "fake", "config": "失败1"},
            "p2": {"provider": "fake", "config": "失败2"},
            "x": {
                "provider": "fake",
                "config": "汇聚",
                "join": "any",
                "outputs": [{"name": "x", "format": "origin"}],
            },
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["p1", "p2"]},
            {"from": "p1", "when": {"status": "failed"}, "to": "x"},
            {"from": "p2", "when": {"status": "failed"}, "to": "x"},
            {"from": "x", "when": {"status": "completed"}, "to": None},
        ],
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "failed"
    assert row["error_code"] == "no_transition"
    jobs = await store.list_jobs_by_turn(turn_id)
    by_step = {j["step_id"]: j["status"] for j in jobs}
    assert by_step["p1"] == "failed" and by_step["p2"] == "failed"
    assert "x" not in by_step  # X is not entered (no completed arrival, no admission)
    activations = await store.list_job_activations_by_turn(turn_id)
    x_acts = [a for a in activations if a["target_step_id"] == "x"]
    assert all(a["state"] == "voided" for a in x_acts)


@pytest.mark.asyncio
async def test_any_cancellation_spares_in_flight_join_step(store) -> None:
    """Cancel scope b: arrivals already consumed by another convergence within the subtree are not reclaimed — an
    in-flight convergence step that declared join executes as usual and is outside the any cancel scope."""
    runner = GatedRunner(store)
    runner.gate("fast")
    runner.gate("judge")
    runner.release_on_start = {"judge": "fast"}
    runner.release_when_started = {"x"}
    body = {
        "name": "any-spare",
        "entry": "brief",
        "final_response": {"artifact": "x"},
        "max_parallel": 4,
        "steps": {
            "brief": {"provider": "fake", "config": "任务书", "mode": "parallel"},
            "slow": {"provider": "fake", "config": "慢分支"},
            "fast": {"provider": "fake", "config": "快分支"},
            "judge": {
                "provider": "fake",
                "config": "汇聚评审",
                "join": "all",
                "outputs": [{"name": "judge", "format": "origin"}],
            },
            "x": {
                "provider": "fake",
                "config": "任一汇聚",
                "join": "any",
                "outputs": [{"name": "x", "format": "origin"}],
            },
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["slow", "fast", "judge"]},
            {"from": "slow", "when": {"status": "completed"}, "to": "judge"},
            {"from": "fast", "when": {"status": "completed"}, "to": "x"},
            {"from": "judge", "when": {"status": "completed"}, "to": None},
            {"from": "x", "when": {"status": "completed"}, "to": None},
        ],
    }
    # The release choreography: slow completes naturally -> judge enters (in flight, gate held) -> judge starts and
    # releases fast -> fast completes and triggers the any cancel (judge declared join, is outside the cancel scope,
    # and executes as usual) -> X starts and releases all remaining gates
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    by_step = {j["step_id"]: j["status"] for j in jobs}
    assert by_step["judge"] == "completed"  # the in-flight convergence is not cancelled
    assert by_step["slow"] == "completed"  # the completed sibling is not reclaimed
    assert by_step["x"] == "completed"  # the any convergence enters as usual


# ---- Branch-level cancel vs human waits / in-flight formatter (T3 review-fix regressions) ----


@pytest.mark.asyncio
async def test_branch_cancel_wakes_declared_human_waiter(store) -> None:
    """A branch-level cancel wakes the human waiter (§4.3.2 / resolution #16 a): a human step of the parallel wave is
    suspended waiting, a sibling branch hits to:"failed" -> the waiter is woken with None, the human job lands
    cancelled, and the turn fails fast (no longer stuck on a wait that never returns)."""
    runner = GatedRunner(store)
    runner.gate("boom")  # boom hangs in flight; ask (human) has no process and purely waits
    body = {
        "name": "human-cancel",
        "entry": "brief",
        "steps": {
            "brief": {"provider": "fake", "config": "任务书", "mode": "parallel"},
            "boom": {"provider": "fake", "config": "失败分支"},
            "ask": {"type": "human", "config": "确认一下"},
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["boom", "ask"]},
            {"from": "boom", "when": {"status": "completed"}, "to": "failed"},
            {"from": "ask", "when": {"status": "completed"}, "to": None},
        ],
    }
    # After boom starts it releases its own gate -> boom completes -> fail-fast termination -> the cancel branch
    # wakes ask's human waiter
    runner.release_on_start = {"boom": "boom"}
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "failed"
    assert row["error_code"] == "terminated"
    jobs = await store.list_jobs_by_turn(turn_id)
    by_step = {j["step_id"]: j["status"] for j in jobs}
    assert by_step["ask"] == "cancelled"  # the human wait is wrapped up by the branch cancel
    assert by_step["boom"] == "completed"


@pytest.mark.asyncio
async def test_failed_branch_terminates_in_flight_formatter(store) -> None:
    """A branch cancel terminates the in-flight formatter (§4.3.2 cancel scope: including its formatting execution):
    in the parallel wave, the fmt branch's step has completed and its formatter hangs in flight; a sibling branch hits
    to:"failed" -> the formatter process is terminated (instead of idling through to its natural end)."""
    runner = GatedRunner(store)
    runner.gate("boom")  # boom hangs in flight (released after the formatter starts)
    runner.gate("fmt__formatter")  # the formatter hangs in flight
    body = {
        "name": "fmt-cancel",
        "entry": "brief",
        "steps": {
            "brief": {"provider": "fake", "config": "任务书", "mode": "parallel"},
            "boom": {"provider": "fake", "config": "失败分支"},
            "fmt": {
                "provider": "fake",
                "config": "带格式化的分支",
                "outputs": [{"name": "out", "format": {"type": "string", "max_length": 100}}],
            },
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["boom", "fmt"]},
            {"from": "boom", "when": {"status": "completed"}, "to": "failed"},
            {"from": "fmt", "when": {"status": "completed"}, "to": None},
        ],
    }
    # fmt's step completes and enters the formatter (the formatter starts) -> release boom ->
    # boom completes -> fail-fast termination -> the formatter process is terminated
    runner.release_on_start = {"fmt__formatter": "boom"}
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "failed"
    assert "fmt__formatter" in runner.terminated  # the formatter process is terminated
    jobs = await store.list_jobs_by_turn(turn_id)
    formatter = [j for j in jobs if j["kind"] == "formatter"]
    assert len(formatter) == 1
    assert formatter[0]["status"] == "cancelled"


# ---- Cancel scope a: subtree recursive cancel (§8.4 item 6) ----


@pytest.mark.asyncio
async def test_failed_terminate_cancels_descendant_subrounds(store) -> None:
    """Cancel scope a (§8.4 item 6): on fail-fast termination, the child-wave branches already produced by the other
    branches are cancelled together (a sibling branch in flight + its child wave in flight -> all are terminated and the
    turn fails fast)."""
    runner = GatedRunner(store)
    runner.gate("boom")  # the sibling branch hangs in flight
    runner.gate("s1")  # the child-wave branch produced by root hangs in flight
    runner.gate("s2")
    body = {
        "name": "subtree-cancel",
        "entry": "brief",
        "max_parallel": 4,
        "steps": {
            "brief": {"provider": "fake", "config": "任务书", "mode": "parallel"},
            "boom": {"provider": "fake", "config": "失败分支"},
            "root": {"provider": "fake", "config": "再分流分支", "mode": "parallel"},
            "s1": {"provider": "fake", "config": "子轮1"},
            "s2": {"provider": "fake", "config": "子轮2"},
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["boom", "root"]},
            {"from": "root", "when": {"status": "completed"}, "to": ["s1", "s2"]},
            {"from": "s1", "when": {"status": "completed"}, "to": None},
            {"from": "s2", "when": {"status": "completed"}, "to": None},
            {"from": "boom", "when": {"status": "completed"}, "to": "failed"},
        ],
    }
    # root completes and produces the child wave s1/s2 (wave 2, the child wave of wave 1) -> s1 starts and releases
    # boom -> boom completes -> fail-fast termination (the s1 / s2 child-wave branches are terminated together)
    runner.release_on_start = {"s1": "boom"}
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "failed"
    assert row["error_code"] == "terminated"
    assert {"s1", "s2"} <= runner.terminated  # the child-wave in-flight branches are terminated
    jobs = await store.list_jobs_by_turn(turn_id)
    by_step = {j["step_id"]: j["status"] for j in jobs}
    assert by_step["s1"] == "cancelled" and by_step["s2"] == "cancelled"


# ---- Turn-level timeout multicast termination (§8.4 item 4) ----


@pytest.mark.asyncio
async def test_turn_timeout_terminates_all_parallel_branches(store) -> None:
    """The turn-timeout multicast (§8.4 item 4 / §4.3.3): two parallel branches are in flight at the same time -> the
    turn-level deadline fires -> both processes are terminated (multicast), and the turn lands failed(turn_timeout)."""
    runner = GatedRunner(store)
    runner.gate("a")
    runner.gate("b")
    body = dispatch_template(mode="parallel", targets=["a", "b"])
    body["timeout_seconds"] = 1
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "failed"
    assert row["error_code"] == "turn_timeout"
    assert {
        "a",
        "b",
    } <= runner.terminated  # both in-flight processes are terminated by the multicast
    jobs = await store.list_jobs_by_turn(turn_id)
    by_step = {j["step_id"]: j["status"] for j in jobs}
    assert by_step["a"] == "cancelled" and by_step["b"] == "cancelled"


# ---- Tag parallelism: conditional fan-out + parallel (§8.4 item 2) ----


@pytest.mark.asyncio
async def test_conditional_fan_out_in_parallel_mode(store) -> None:
    """Conditional fan-out + parallel (§8.4 item 2): brief declares a marker contract, and the two rules fan out per
    the verdict condition — hitting "通过" fans out two branches executing in parallel, and the other rule's target
    does not enter."""
    body = {
        "name": "label-parallel",
        "entry": "brief",
        "steps": {
            "brief": {
                "provider": "fake",
                "config": "评审",
                "mode": "parallel",
                "outputs": [
                    {"name": "verdict", "format": {"type": "enum", "values": ["通过", "驳回"]}}
                ],
            },
            "b1": {"provider": "fake", "config": "通过分支1"},
            "b2": {"provider": "fake", "config": "通过分支2"},
            "c": {"provider": "fake", "config": "驳回分支"},
        },
        "transitions": [
            {"from": "brief", "when": {"output.verdict": "通过"}, "to": ["b1", "b2"]},
            {"from": "brief", "when": {"output.verdict": "驳回"}, "to": "c"},
            {"from": "b1", "when": {"status": "completed"}, "to": None},
            {"from": "b2", "when": {"status": "completed"}, "to": None},
            {"from": "c", "when": {"status": "completed"}, "to": None},
        ],
    }

    class MarkerRunner(GatedRunner):
        """brief outputs the marker text and performs the contract determination (retry_decider does the marker
        extraction so the condition rules can read the verdict)."""

        def texts_for(self, step_id: str) -> list[str]:
            if step_id == "brief":
                return ["VERDICT: 通过"]
            return [f"{step_id} 输出"]

        async def run_job(self, ctx, *, retry_decider=None):
            outcome = await super().run_job(ctx, retry_decider=retry_decider)
            if retry_decider is not None and outcome.status == "completed":
                await retry_decider(
                    ctx
                )  # contract extraction (a failure lands output_format_error)
            return outcome

    runner = MarkerRunner(store)

    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    assert {"b1", "b2"} <= {step for step, _ in runner.started}
    assert "c" not in {step for step, _ in runner.started}  # the unmatched rule does not enter
    b1_start = next(t for step, t in runner.started if step == "b1")
    b2_finish = next(t for step, t in runner.finished if step == "b2")
    assert b1_start < b2_finish  # the two branches overlap in parallel
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["brief", "b1", "b2"]


# ---- Cross-wave any arrival (a real cross-wave construction of §4.3.2 cancel scope c) ----


@pytest.mark.asyncio
async def test_join_any_entry_spares_other_wave_in_flight_branch(store) -> None:
    """A real cross-wave construction (§4.3.2 cancel scope c): p's failed arrival enters X first (wave 1), w fans
    out through one wave and produces the child wave r (wave 2), and r's completed arrival triggers the any entry into
    X — the same-wave cancel clears only wave 2's and X's cross-wave pending activations; the in-flight branch q
    unrelated to X (wave 1) is not cancelled and runs to completion as usual."""
    runner = GatedRunner(store)
    runner.gate("q")  # the in-flight branch unrelated to X hangs
    runner.fail_steps = {"p"}
    runner.release_when_started = {"x"}
    body = {
        "name": "any-cross-real",
        "entry": "brief",
        "final_response": {"artifact": "x"},
        "max_parallel": 4,
        "steps": {
            "brief": {"provider": "fake", "config": "任务书", "mode": "parallel"},
            "p": {"provider": "fake", "config": "失败分支"},
            "w": {"provider": "fake", "config": "子轮分支", "mode": "parallel"},
            "q": {"provider": "fake", "config": "无关在途分支"},
            "r": {"provider": "fake", "config": "子轮后续"},
            "x": {
                "provider": "fake",
                "config": "汇聚",
                "join": "any",
                "outputs": [{"name": "x", "format": "origin"}],
            },
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["p", "w", "q"]},
            # p fails -> a failed arrival at X (wave 1, not triggering any)
            {"from": "p", "when": {"status": "failed"}, "to": "x"},
            # w -> [r] fan-out (a new wave 2); r completes -> a completed arrival at X (triggering any)
            {"from": "w", "when": {"status": "completed"}, "to": ["r"]},
            {"from": "r", "when": {"status": "completed"}, "to": "x"},
            {"from": "q", "when": {"status": "completed"}, "to": None},
            {"from": "x", "when": {"status": "completed"}, "to": None},
        ],
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    by_step = {j["step_id"]: j["status"] for j in jobs}
    assert (
        by_step["q"] == "completed"
    )  # the unrelated in-flight branch is not cancelled and runs to completion
    x_jobs = [j for j in jobs if j["step_id"] == "x"]
    assert len(x_jobs) == 1  # X is entered exactly once (via r's arrival)
    assert by_step["x"] == "completed"
    activations = await store.list_job_activations_by_turn(turn_id)
    x_acts = [a for a in activations if a["target_step_id"] == "x"]
    assert sorted(a["state"] for a in x_acts) == [
        "entered",
        "voided",
    ]  # the cross-wave pending is voided
