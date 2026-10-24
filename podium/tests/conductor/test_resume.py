"""维度二接续（resume）的单测（WBS P4；设计文档 §4.6）。

覆盖：接续判定（模板声明 / 异常收尾 / 断开步骤 / 模板快照一致 / 接续链
上限 / 声明的 key 有值）、断开步骤的推导（目标未达成且尚有出向转移）、
接续链的读取（产物继承、循环预算跨环累计、来源 job 输出）、以及引擎从
断开步骤起跑的行为（四段拼接、job 序列、append 产物链上连续累积）。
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
    """接续单测的存储（测试结束关闭连接）。"""
    db = Database(tmp_path / "resume.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


def make_template(**overrides) -> dict:
    """接续测试用的模板：a → b → c（c 是终态步骤）。"""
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
    """登记一个 turn 行（编排 turn，带模板快照）。"""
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
    """登记一个 job 行（附带 agent 的最终消息）。"""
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
    """登记一条转移审计行。"""
    await store.insert_job_transition(
        turn_id=turn_id,
        from_job_id=from_job_id,
        step_id=step_id,
        matched=matched,
        detail_json="{}",
        next_step_id=next_step_id,
        created_at=now_ts(),
    )


# ---- 属性取值 ----


def test_resolve_on_abnormal_exit_default_is_restart() -> None:
    """模板不声明时缺省 restart（不声明新字段的模板行为与现状一致）。"""
    assert resolve_on_abnormal_exit({}) == "restart"
    assert resolve_on_abnormal_exit({"on_abnormal_exit": "resume"}) == "resume"


def test_resolve_max_resume_depth_default_is_three() -> None:
    """接续链长度上限缺省 3。"""
    assert resolve_max_resume_depth({}) == 3
    assert resolve_max_resume_depth({"max_resume_depth": 5}) == 5


# ---- 接续链读取 ----


@pytest.mark.asyncio
async def test_chain_turn_ids_follows_resumed_from(store) -> None:
    """接续链：顺着 resumed_from 往回走，新的在前。"""
    await make_session(store)
    await make_turn(store, "t1")
    await make_turn(store, "t2", resumed_from="t1")
    await make_turn(store, "t3", resumed_from="t2")
    assert await chain_turn_ids(store, "t3") == ["t3", "t2", "t1"]
    assert await chain_turn_ids(store, "t1") == ["t1"]


@pytest.mark.asyncio
async def test_rebuild_rule_usage_accumulates_across_chain(store) -> None:
    """循环预算：链上全部环节累计（逐环只取最近一环会丢掉更早的计数）。"""
    await make_session(store)
    await make_turn(store, "t1")
    await make_turn(store, "t2", resumed_from="t1")
    job1 = await add_job(store, "t1", step_id="a")
    await add_transition(store, "t1", from_job_id=job1, step_id="a", matched=0, next_step_id="a")
    job2 = await add_job(store, "t2", step_id="a", seq=1)
    await add_transition(store, "t2", from_job_id=job2, step_id="a", matched=0, next_step_id="a")
    usage = await rebuild_rule_usage(store, ["t2", "t1"])
    assert usage == {("a", 0): 2}
    # 命中但没转向的记录不计数（与既有恢复路径同口径）
    await add_transition(store, "t2", from_job_id=job2, step_id="a", matched=1, next_step_id=None)
    usage = await rebuild_rule_usage(store, ["t2", "t1"])
    assert usage == {("a", 0): 2}


@pytest.mark.asyncio
async def test_rebuild_rule_usage_counts_to_list_targets(store) -> None:
    """to 列表规则的命中同样消耗预算（非空列表即转向步骤）；
    to:null / "failed" 命中不计数。"""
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
    # 命中且转向（to 列表）→ 计数；matched=false 不计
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
    """迭代次数按链上全部环节取最大值。"""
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


# ---- 接续判定 ----


@pytest.mark.asyncio
async def test_decide_resume_requires_template_declaration(store) -> None:
    """模板没声明 on_abnormal_exit=resume：一律按 restart 处理。"""
    await make_session(store)
    template = make_template()
    template.pop("on_abnormal_exit")
    prev = await make_turn(store, "t1", template=template)
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is None
    assert "resume" in reason


@pytest.mark.asyncio
async def test_decide_resume_requires_abnormal_exit(store) -> None:
    """上一环 turn 正常收尾：不可接续。"""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template, status="completed", error_code=None)
    await add_job(store, "t1", step_id="a", status="completed", texts=["A 的输出"])
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is None
    assert "异常收尾" in reason


@pytest.mark.asyncio
async def test_decide_resume_rejects_changed_template_snapshot(store) -> None:
    """模板被修订（版本不同）→ 快照不一致 → 按 restart 处理。"""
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
    """to:"failed" 规则的显式失败终止（error_code=terminated）不可接续。"""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template, error_code="terminated")
    await add_job(store, "t1", step_id="a", status="completed", texts=["A 的输出"])
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is None
    assert "异常收尾" in reason


@pytest.mark.asyncio
async def test_decide_resume_rejects_terminal_step(store) -> None:
    """断开步骤必须尚有后续路径：终态步骤（没有出向转移）不可接续。"""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template)
    # c 是终态步骤（to: null），流程停在 c → 没有后续路径
    job = await add_job(store, "t1", step_id="c", status="failed")
    await add_transition(store, "t1", from_job_id=job, step_id="a", matched=0, next_step_id="c")
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is None
    assert "断开步骤" in reason


@pytest.mark.asyncio
async def test_decide_resume_rejects_completed_goal(store) -> None:
    """job 完成即目标达成（不是断开步骤）：不可接续。"""
    await make_session(store)
    template = make_template()
    prev = await make_turn(store, "t1", template=template)
    await add_job(store, "t1", step_id="a", status="completed", texts=["A 的输出"])
    plan, reason = await decide_resume(store, template=template, prev_turn=prev, new_turn_id="t2")
    assert plan is None
    assert "断开步骤" in reason


@pytest.mark.asyncio
async def test_decide_resume_fanout_source_step_to_list_outgoing(store) -> None:
    """扇出来源步骤（to 列表规则）中断：to 列表算出边，不误判 restart，
    从该步骤接续（§8.3 项 15：误判 restart 为 0）。"""
    await make_session(store)
    template = make_template(
        final_response={"artifact": "out"},
        steps={
            "a": {"provider": "fake", "config": "做 A", "artifact": {"name": "out"}},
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
    """接续链长度超上限：按 restart 处理。"""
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
    """断开步骤声明的 key 在链上没有值：按 restart 处理（防御性检查）。"""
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
    """条件齐备：从断开步骤接续，「上一步骤输出」取进入它那条规则的来源
    job 的输出。"""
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
    """断开步骤恰是入口步骤：没有来源规则，「上一步骤输出」段整段省略。"""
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
    """人工请求收尾：产出只是问题原文，步骤的目标未达成 → 可接续。"""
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


# ---- 引擎：从断开步骤起跑 ----


class FakeRunner:
    """脚本化 runner：按步骤给文本与终态，并记录每次执行的提示词。"""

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
    """引擎从断开步骤起跑：新 turn 只跑断开步骤及其后续，「用户输入」是新
    输入，「上一步骤输出」是来源 job 的输出。"""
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
    # 入口步骤不重跑：从断开步骤起
    assert [step for step, _ in runner.prompts] == ["b", "c"]
    prompt = runner.prompts[0][1]
    assert "# 用户输入\n新的答案" in prompt
    assert "# 上一步骤输出\nA 的输出" in prompt
    # 断开步骤之后的路径照常推进（来源 job 输出换成上一步的输出）
    assert "# 上一步骤输出\nB 的输出" in runner.prompts[1][1]
    # 新 turn 的 job 从 seq 1 重新记
    jobs = await store.list_jobs_by_turn("t2")
    assert [(job["step_id"], job["seq"]) for job in jobs] == [("b", 1), ("c", 2)]


@pytest.mark.asyncio
async def test_engine_resume_entry_step_omits_previous_output(store) -> None:
    """断开步骤是入口步骤：「上一步骤输出」段整段省略。"""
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
    """产物跨 turn 继承；append 的累积范围是本接续链内（链上连续累积）。"""
    await make_session(store)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "做 A",
                "artifact": {"name": "plan", "update_mode": "append"},
            },
            "b": {
                "provider": "fake",
                "config": "做 B",
                "extra_inputs": ["plan"],
                "artifact": {"name": "plan", "update_mode": "append"},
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
    # 断开步骤拿到链上继承的产物值
    assert "## plan\nA 的产出" in runner.prompts[0][1]
    # append 在链上连续累积（新 turn 的产物行 = 上一环的值 + 本次产出）
    row = await store.get_artifact("t2", "plan")
    assert row is not None
    assert row["content"] == "A 的产出\n\n---\n\nB 的产出"


# ---- 汇聚断点的多来源重建（§4.4 #21；进入边界切分） ----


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
    """登记一条激活行（直接插入，测试构造用）。"""
    await store._conn.execute(  # noqa: SLF001 - 测试直连：构造激活登记行
        "INSERT INTO job_activations(turn_id, seq, wave_seq, source_job_id,"
        " target_step_id, state, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (turn_id, seq, wave_seq, source_job_id, target_step_id, state, now_ts()),
    )
    await store._conn.commit()


@pytest.mark.asyncio
async def test_entering_upstream_sources_take_latest_entering_round(store) -> None:
    """汇聚步骤多次进入时只取最近一轮进入的到达（进入边界切分），
    历史到达不再重复渲染。"""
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
    """汇聚步骤的 pending 激活恢复渲染路径（R3）：断开步骤是汇聚步骤时，
    「上一步骤输出」按激活登记重建多来源（登记顺序、completed 到达）。"""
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
                "artifact": {"name": "out"},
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
    # 激活登记：plan_a / plan_b 两条 pending（分支间隙中断，judge 尚无到达）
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
    # 汇聚断点场景沿用既有断开步骤（plan_a 单到达）口径：单来源转 prev_output
    assert plan.prev_output == "任务书全文"


@pytest.mark.asyncio
async def test_entering_upstream_sources_renders_pending_join_arrivals(store) -> None:
    """汇聚步骤自身的 pending 激活恢复渲染路径（R3）：指向汇聚步骤的两条
    pending 激活（同轮、来源各一）按登记重建多来源。"""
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
