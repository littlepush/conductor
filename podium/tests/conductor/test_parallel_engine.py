"""T3 并行引擎全矩阵（设计文档 §4.3.2 / §8.4 验证项 2 / 5–10）。

覆盖：并行轮真并发（时间区间重叠）、串行轮一次一支（现状回归）、
max_parallel 上限（formatter 计入）、同步骤重入排队、失败快速终止
（取消其余在途 + 首发分支标注）、join=any（首个 completed 进入、serial+any、
跨轮 pending 作废、全失败转轮收尾、在途汇聚不取消）、并行多来源渲染。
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
    """闸门桩进程：terminate / kill 等价于取消 baton 进程——打开闸门并标记
    终止（run_job 据此把 job 落 cancelled，复刻对账矩阵的取消路径）。"""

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
    """带闸门的脚本化 runner：分支执行到 gate 处等待放行（构造真实并发
    与失败竞态）；记录每次执行的时间戳与步骤名。release_when_started
    给定时，集合内步骤全部启动后自动放行全部闸门（构造"两分支同时在途"
    的重叠窗口）。"""

    def __init__(self, store: Store):
        self.store = store
        self.gates: dict[str, asyncio.Event] = {}
        self.release_when_started: set[str] | None = None
        # step 启动时放行另一闸门（确定性编排"某步骤在途后才触发取消"）
        self.release_on_start: dict[str, str] = {}
        self.terminated: set[str] = set()  # 被桩进程 terminate 的步骤
        self.started: list[tuple[str, float]] = []
        self.finished: list[tuple[str, float]] = []
        self.prompts: list[tuple[str, str]] = []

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
            # 桩进程：引擎取消分支时终止"进程"——桩标记终止并打开闸门，
            # 分支随后按取消收尾（对账落库必须完成，引擎不取消协程本身）
            ctx.process = _GateProcess(gate, self, step_id)
            await gate.wait()
            if step_id in self.terminated:
                from podium.conductor.jobs import JobOutcome

                await self.store.update_job(ctx.job_id, status="cancelled", finished_at=now_ts())
                return JobOutcome(status="cancelled")
        # 让出事件循环：保证并发分支的时间戳可分辨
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
        await self.store.update_job(ctx.job_id, status="completed", finished_at=now_ts())
        self.finished.append((step_id, loop.time()))
        from podium.conductor.jobs import JobOutcome

        return JobOutcome(status="completed")


def dispatch_template(mode: str | None = None, targets: list[str] | None = None) -> dict:
    """brief → [b, c] → join 汇聚的最小分流模板（mode 声明在 brief 上）。"""
    targets = targets or ["b", "c"]
    steps: dict = {
        "brief": {"provider": "fake", "config": "任务书"},
        "join": {"provider": "fake", "config": "汇总", "artifact": {"name": "out"}},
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


# ---- 真并发与串行对照（§8.4 项 1 / 2 的调度语义） ----


@pytest.mark.asyncio
async def test_parallel_wave_branches_overlap(store) -> None:
    """mode=parallel：轮内两分支同时在途（并发时间区间重叠），join 双来源
    进入（多来源小节都渲染，顺序不作固定断言——并行下为完成评估顺序）。"""
    runner = GatedRunner(store)
    runner.gate("b")
    runner.gate("c")
    runner.release_when_started = {"b", "c"}
    turn_id, row = await run_engine(store, dispatch_template(mode="parallel"), runner)
    assert row["status"] == "completed"
    # 两分支都已启动后才逐一放行——并发重叠（任务级）
    started_steps = {step for step, _ in runner.started}
    assert {"b", "c"} <= started_steps
    # b 与 c 的时间区间重叠：两者都启动之后才各自完成
    b_start = next(t for step, t in runner.started if step == "b")
    c_start = next(t for step, t in runner.started if step == "c")
    b_finish = next(t for step, t in runner.finished if step == "b")
    c_finish = next(t for step, t in runner.finished if step == "c")
    assert b_start < c_finish and c_start < b_finish
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["brief", "b", "c", "join"]
    join_prompt = runner.prompts[-1][1]
    assert "## b" in join_prompt and "## c" in join_prompt


@pytest.mark.asyncio
async def test_serial_wave_one_at_a_time(store) -> None:
    """未声明 parallel（serial 轮）：一次一支，与 T2 行为逐字一致
    （b 完成之前 c 不会启动）。"""
    runner = GatedRunner(store)
    turn_id, row = await run_engine(store, dispatch_template(), runner)
    assert row["status"] == "completed"
    b_finish = next(t for step, t in runner.finished if step == "b")
    c_start = next(t for step, t in runner.started if step == "c")
    assert c_start > b_finish  # 串行：b 完成后 c 才准入
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["brief", "b", "c", "join"]


# ---- max_parallel（§8.4 项 8 / 9） ----


def limit_template(*, mode: str, targets: int, max_parallel: int, with_format: bool) -> dict:
    """brief → N 目标（全部转 join）；目标可声明 format（formatter 计入）。"""
    target_steps = {f"t{i}": {"provider": "fake", "config": f"t{i}"} for i in range(targets)}
    for i, step in enumerate(target_steps.values()):
        artifact: dict = {"name": f"t{i}"}
        if with_format:
            artifact["format"] = {"type": "string", "max_length": 100}
        step["artifact"] = artifact
    target_steps["join"] = {
        "provider": "fake",
        "config": "汇总",
        "artifact": {"name": "out"},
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
    """记录并发在途高水位的脚本化 runner（每次执行含一次事件循环让步）。"""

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
    """5 目标分流、max_parallel=2（formatter 计入口径：分支任务存活期间
    step 与 formatter 都占名额）：任意时刻在途 ≤ 2，排队分支依序补入全部
    完成（§8.4 项 8 / 9）。"""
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
    assert len(ran) >= 5  # 全部目标都执行（含 formatter 的归属分支）
    assert row["status"] == "completed"


# ---- 同步骤重入排队（§8.4 项 7） ----


@pytest.mark.asyncio
async def test_same_step_reentry_queued_serially(store) -> None:
    """并行轮两条分支转入同一步骤：排队串行执行两次，槽位与产物不交叉。"""
    runner = GatedRunner(store)
    runner.gate("w")
    runner.release_when_started = {"s"}  # s 启动后放行 w 的第一次执行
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
            "w": {"provider": "fake", "config": "共用步骤", "artifact": {"name": "w"}},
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
    # w 执行两次且不并发（重入排队）：第二次开始晚于第一次结束
    w_runs = [t for step, t in runner.started if step == "w"]
    w_done = [t for step, t in runner.finished if step == "w"]
    assert len(w_runs) == 2 and len(w_done) == 2
    assert w_runs[1] > w_done[0]
    jobs = await store.list_jobs_by_turn(turn_id)
    w_jobs = [j for j in jobs if j["step_id"] == "w"]
    assert sorted(j["iteration"] for j in w_jobs) == [1, 2]


# ---- 失败快速终止（§8.4 项 5） ----


@pytest.mark.asyncio
async def test_failed_fast_terminates_parallel_round(store) -> None:
    """并行轮一支命中 to:"failed"：另一在途分支被取消，pending 激活作废，
    错误信息标明首发分支（§4.3.2）。"""
    runner = GatedRunner(store)
    runner.gate("ok")  # ok 在途挂起，boom 完成触发失败快速终止
    body = dispatch_template(mode="parallel", targets=["boom", "ok"])
    body["max_parallel"] = 2  # manual 排队（在途上限），boom 失败时仍未进入
    body["steps"]["manual"] = {
        "provider": "fake",
        "config": "永不执行",
        "artifact": {"name": "out"},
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
    assert by_step["ok"] == "cancelled"  # 在途分支被取消
    assert "manual" not in by_step  # pending 激活未进入
    activations = await store.list_job_activations_by_turn(turn_id)
    states = {a["target_step_id"]: a["state"] for a in activations}
    assert states["manual"] == "voided"


# ---- join=any（§8.4 项 6） ----


def any_template(*, mode: str = "parallel") -> dict:
    """brief → [slow, fast]；slow/fast 都转向汇聚 X（join=any）。"""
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
                "artifact": {"name": "x"},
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
    """join=any：轮内首个 completed 到达即进入 X；同轮在途兄弟被取消
    （不评估、不产出新激活）。"""
    runner = GatedRunner(store)
    runner.gate("slow")
    turn_id, row = await run_engine(store, any_template(), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    by_step = {j["step_id"]: j["status"] for j in jobs}
    assert by_step["slow"] == "cancelled"  # 同轮兄弟被取消
    assert by_step["x"] == "completed"  # X 以 fast 的到达进入
    x_jobs = [j for j in jobs if j["step_id"] == "x"]
    assert len(x_jobs) == 1
    x_prompt = runner.prompts[-1][1]
    assert "# 上一步骤输出\nfast 输出" in x_prompt  # 单到达（fast）
    slow_msgs = await store.list_job_messages(turn_id, x_jobs[0]["job_id"], role="assistant")
    _ = slow_msgs
    # X 的进入批不含 slow 的到达（取消前未到达）
    assert "slow 输出" not in x_prompt


@pytest.mark.asyncio
async def test_join_any_serial_round_voids_queued_siblings(store) -> None:
    """serial 轮 + any 合法：首个到达即进入 X，队列中同轮未执行的激活摘除
    登记 voided（§4.3.2 取消作用域 d）。"""
    runner = GatedRunner(store)
    turn_id, row = await run_engine(store, any_template(mode="serial"), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    ran = [j["step_id"] for j in jobs]
    # 串行：slow 先执行并触发 any → fast 队列摘除（未执行）
    assert "fast" not in ran
    assert ran == ["brief", "slow", "x"]
    activations = await store.list_job_activations_by_turn(turn_id)
    fast_acts = [a for a in activations if a["target_step_id"] == "fast"]
    assert all(a["state"] == "voided" for a in fast_acts)


@pytest.mark.asyncio
async def test_join_any_cross_wave_pending_voided(store) -> None:
    """跨轮指向同一 X 的 pending 到达作废（voided），来源分支不受影响照常
    走完（§4.3.2 取消作用域 c）。"""
    from test_engine import FakeRunner

    runner = FakeRunner(store)
    runner.script("step", "brief", (["任务书"], "completed"))
    runner.script("step", "p", ([], "failed"))  # 失败分支（失败路由到 X）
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
                "artifact": {"name": "x"},
            },
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["p", "s"]},
            # p 失败 → 失败路由到 X（失败到达：不触发 any，X 的激活排队等）
            {"from": "p", "when": {"status": "failed"}, "to": "x"},
            # s → r（wave 2 子轮）；r 完成 → completed 到达 X（触发 any）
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
    # X 以 r 的 completed 到达进入（单到达；p 的失败到达不渲染）
    assert "# 上一步骤输出\nR" in x_prompt
    activations = await store.list_job_activations_by_turn(turn_id)
    x_acts = [a for a in activations if a["target_step_id"] == "x"]
    states = sorted(a["state"] for a in x_acts)
    assert states == ["entered", "voided"]  # 跨轮 pending 作废，本轮进入


@pytest.mark.asyncio
async def test_join_any_all_failed_voids_and_round_fails(store) -> None:
    """join=any 全部到达均非 completed：X 的 pending 激活作废并转轮收尾
    （全为失败类 → turn 失败；信息保留在审计中），不误触死锁防护。"""
    runner = GatedRunner(store)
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
                "artifact": {"name": "x"},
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
    assert "x" not in {j["step_id"] for j in jobs}  # X 未进入
    activations = await store.list_job_activations_by_turn(turn_id)
    x_acts = [a for a in activations if a["target_step_id"] == "x"]
    assert all(a["state"] == "voided" for a in x_acts)


@pytest.mark.asyncio
async def test_any_cancellation_spares_in_flight_join_step(store) -> None:
    """取消作用域 b：子树内已被其它汇聚消费的到达不追回——声明了 join 的
    在途汇聚步骤照常执行，不在 any 取消范围内。"""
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
                "artifact": {"name": "judge"},
            },
            "x": {
                "provider": "fake",
                "config": "任一汇聚",
                "join": "any",
                "artifact": {"name": "x"},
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
    # 放行编排：slow 自然完成 → judge 进入（在途、闸门挂起）→ judge 启动
    # 放行 fast → fast 完成触发 any 取消（judge 为 join 声明步骤，不在取消
    # 范围，照常执行）→ X 启动时放行全部剩余闸门
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    by_step = {j["step_id"]: j["status"] for j in jobs}
    assert by_step["judge"] == "completed"  # 在途汇聚不被取消
    assert by_step["slow"] == "completed"  # 已完成的兄弟不追回
    assert by_step["x"] == "completed"  # any 汇聚照常进入
