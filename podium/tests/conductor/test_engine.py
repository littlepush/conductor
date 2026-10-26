"""编排引擎全矩阵单测（WBS C3，fake runner；§10 C3）。

覆盖：顺序推进与终态 / 条件分流 / 循环预算耗尽跳过后 otherwise 兜底 /
无 otherwise 的 no_transition / to=failed 失败终止 / 终态步骤 job 失败按
同状态收尾 / 失败条件路由 / final_response（缺省 = 最后执行的 step 输出、
引用 key、失败终态为空、formatter 不算）/ 契约提取与同 job 格式修复重跑
（纠正提示增量下发、prompt_history_json、output_format_error 耗尽）/
产物写入（overwrite/append、formatter 格式化、format_failed、
artifact_overflow）/ extra_inputs 注入与缺失防御 / 取消传播 / turn 级
超时 / 转移审计 / 人工请求收尾（terminate：终态与回复、final_response
不适用、优先于 job 的失败状态）。
"""

from __future__ import annotations

import asyncio
import json

import pytest
import pytest_asyncio

from podium.bus import Bus
from podium.conductor.engine import Engine, OrchestrationHandle, merge_usage
from podium.conductor.jobs import JobOutcome
from podium.conductor.turn_exit import classify_turn_exit
from podium.db import Database
from podium.ids import new_turn_id, now_ts
from podium.store import Store


@pytest_asyncio.fixture
async def store(tmp_path):
    """引擎单测的存储：测试结束关闭连接（aiosqlite worker 线程不吊住进程）。"""
    db = Database(tmp_path / "engine.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


class FakeRunner:
    """脚本化 runner：按 (kind, step_id) 消费脚本（assistant 消息文本列表 +
    终态），并完整复刻 JobRunner.run_job 的重跑循环语义（decider 每轮执行后
    判定、同 job 重跑、状态重置）。"""

    def __init__(self, store: Store):
        self.store = store
        self.scripts: dict[tuple[str, str], list[tuple[list[str], str]]] = {}
        self.human_requests: dict[tuple[str, str], dict] = {}
        self.executions: list[dict] = []  # 每次执行的观测（prompt / ctx 状态）
        self.retry_decider = None

    def script(self, kind: str, step_id: str, *rounds: tuple[list[str], str]) -> None:
        self.scripts[(kind, step_id)] = list(rounds)

    def human_request(self, kind: str, step_id: str, request: dict) -> None:
        """该步骤的 job 按人工请求收尾（模拟 baton_ws 下发 terminate 决定后
        在 job 上下文上留下的标记）。"""
        self.human_requests[(kind, step_id)] = request

    async def run_job(self, ctx, *, retry_decider=None):
        decider = retry_decider if retry_decider is not None else self.retry_decider
        key = (self._kind_of(ctx), ctx.conversation or "_main")
        outcome = await self._execute_once(ctx, key)
        while decider is not None and ctx.format_retry_count < 2 and await decider(ctx):
            ctx.format_retry_count += 1
            ctx.stop_reason = None
            ctx.process = None
            ctx.baton_instance = None
            if ctx.job_id is not None:
                await self.store.update_job(ctx.job_id, format_retry_count=ctx.format_retry_count)
            outcome = await self._execute_once(ctx, key)
        return outcome

    async def _execute_once(self, ctx, key):
        rounds = self.scripts.get(key) or [([], "completed")]
        texts, status = rounds.pop(0) if rounds else ([], "completed")
        self.executions.append(
            {
                "kind": key[0],
                "step": key[1],
                "prompt": ctx.prompt_blocks[0]["text"] if ctx.prompt_blocks else "",
                "retry": ctx.format_retry_count,
            }
        )
        if ctx.job_id is not None:
            await self.store.update_job(ctx.job_id, status="running", started_at=now_ts())
        request = self.human_requests.get(key)
        if request is not None:
            # 人工请求收尾标记（baton_ws 下发 terminate 决定后写在 job 上下文上）
            ctx.human_request = dict(request)
        if status == "completed":
            for text in texts:
                await self.store.insert_message(
                    turn_id=ctx.turn_id,
                    session_id=ctx.session_id,
                    message_id=f"m_{ctx.job_id}_{self.store and len(text)}_{id(text)}",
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
                ctx.job_id,
                status=status,
                exit_code=0 if status == "completed" else None,
                finished_at=now_ts(),
            )
        return JobOutcome(status=status)

    @staticmethod
    def _kind_of(ctx) -> str:
        # kind 信息在 job 行里；引擎创建后即可查（formatter 的 conversation 带
        # __formatter 后缀，够测试区分）
        return "formatter" if (ctx.conversation or "").endswith("__formatter") else "step"


async def make_turn(store: Store, session_id: str, turn_id: str) -> None:
    await store.insert_session(session_id=session_id, created_at=now_ts())
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "用户输入"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
    )


def make_template(**overrides) -> dict:
    body: dict = {
        "name": "t",
        "version": 1,
        "entry": "a",
        "steps": {
            "a": {"provider": "fake", "config": "做 A"},
            "b": {"provider": "fake", "config": "做 B"},
        },
        "transitions": [
            {"from": "a", "when": {"status": "completed"}, "to": "b"},
            {"from": "b", "when": {"status": "completed"}, "to": None},
        ],
    }
    body.update(overrides)
    # steps / transitions 覆盖时整体替换
    for key in ("steps", "transitions"):
        if key in overrides:
            body[key] = overrides[key]
    return body


async def run_engine(store: Store, template: dict, *, prompt_blocks=None) -> dict:
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    engine = Engine(store=store, bus=Bus(), runner=FakeRunner(store), manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=prompt_blocks or [{"type": "text", "text": "用户输入"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row is not None and row["status"] not in ("pending", "running"), "turn 必达终态"
    return row


def jobs_of(store: Store, turn_id: str):
    return asyncio.get_event_loop().run_until_complete(store.list_jobs_by_turn(turn_id))


# ---- 顺序推进 / 终态 / 审计 ----


@pytest.mark.asyncio
async def test_linear_flow_completes_with_default_response(store) -> None:
    """顺序推进：a → b → 成功收尾；缺省回复 = 最后执行的 step 输出。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["A 的输出"], "completed"))
    runner.script("step", "b", (["B 的输出"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template()
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "用户输入"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert row["response_text"] == "B 的输出"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [(j["step_id"], j["seq"], j["status"]) for j in jobs] == [
        ("a", 1, "completed"),
        ("b", 2, "completed"),
    ]
    # 四段拼接：入口步骤无「上一步骤输出」段；b 步骤该段为 a 的输出
    assert runner.executions[0]["prompt"] == ("# 用户输入\n用户输入\n\n# 你要做的事情\n做 A")
    assert "# 上一步骤输出\nA 的输出" in runner.executions[1]["prompt"]
    # 转移审计：每个 job 终态各一条（直接查审计表）
    async with store._conn.execute(  # noqa: SLF001 - 测试直查审计表
        "SELECT step_id, matched, next_step_id FROM job_transitions WHERE turn_id = ? ORDER BY id",
        (turn_id,),
    ) as cursor:
        rows = await cursor.fetchall()
    assert rows == [("a", 0, "b"), ("b", 0, None)]


@pytest.mark.asyncio
async def test_marker_condition_routes(store) -> None:
    """条件分流：output.verdict 命中不同分支。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "review", (["审阅意见\nVERDICT: 需修改"], "completed"))
    runner.script("step", "fix", (["修复完成\nVERDICT: 通过"], "completed"))
    runner.script("step", "final", (["交付"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = {
        "name": "t",
        "entry": "review",
        "steps": {
            "review": {
                "provider": "fake",
                "config": "审查",
                "output": {"type": "marker", "name": "verdict", "pattern": "通过|需修改"},
            },
            "fix": {
                "provider": "fake",
                "config": "修复",
                "output": {"type": "marker", "name": "verdict", "pattern": "通过|需修改"},
            },
            "final": {"provider": "fake", "config": "收尾"},
        },
        "transitions": [
            {"from": "review", "when": {"output.verdict": "需修改"}, "to": "fix"},
            {"from": "fix", "when": {"output.verdict": "通过"}, "to": "final"},
            {"from": "final", "when": {"status": "completed"}, "to": None},
        ],
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["review", "fix", "final"]
    # 提取值落 output_json；转移条件用 marker 值
    assert json.loads(jobs[0]["output_json"]) == {"verdict": "需修改"}
    assert "# 上一步骤输出\n审阅意见\nVERDICT: 需修改" in runner.executions[1]["prompt"]


@pytest.mark.asyncio
async def test_loop_budget_exhausted_falls_to_otherwise(store) -> None:
    """循环预算：max_loops=1 的返工规则第二轮不再命中，otherwise 兜底转人工。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "review", (["V1\nVERDICT: 需修改"], "completed"))  # 第一轮返工
    runner.script("step", "review", (["V2\nVERDICT: 需修改"], "completed"))  # 预算耗尽
    runner.script("step", "review", (["V3\nVERDICT: 需修改"], "completed"))  # manual 轮
    runner.script("step", "manual", (["人工报告"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = {
        "name": "t",
        "entry": "review",
        "steps": {
            "review": {
                "provider": "fake",
                "config": "审查",
                "output": {"type": "marker", "name": "verdict", "pattern": "通过|需修改"},
            },
            "manual": {"provider": "fake", "config": "人工汇报"},
        },
        "transitions": [
            {
                "from": "review",
                "when": {"output.verdict": "需修改"},
                "to": "review",
                "max_loops": 1,
            },
            {"from": "review", "when": "otherwise", "to": "manual"},
            {"from": "manual", "when": {"status": "completed"}, "to": None},
        ],
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["review", "review", "manual"]
    # 两轮 review 的 iteration 递增（预算耗尽后由 otherwise 转进 manual）
    assert [j["iteration"] for j in jobs] == [1, 2, 1]
    # 审计：第二条记录（review 第二轮）返工规则预算耗尽被跳过
    # （eligible=False），otherwise 命中（index=1）；第三条是 manual 的收尾
    async with store._conn.execute(  # noqa: SLF001
        "SELECT matched, detail_json, next_step_id FROM job_transitions WHERE turn_id = ?"
        " ORDER BY id",
        (turn_id,),
    ) as cursor:
        rows = await cursor.fetchall()
    second_rules = json.loads(rows[1][1])["rules"]
    assert second_rules[0]["eligible"] is False and second_rules[0]["matched"] is False
    assert rows[1][0] == 1 and rows[1][2] == "manual"


@pytest.mark.asyncio
async def test_no_transition_fails(store) -> None:
    """全不命中且无 otherwise → turn failed(no_transition)。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["输出\nVERDICT: 意外值"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = {
        "name": "t",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "output": {"type": "marker", "name": "v", "pattern": "通过|需修改"},
            }
        },
        "transitions": [{"from": "a", "when": {"output.v": "通过"}, "to": None}],
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "no_transition"
    assert row["response_text"] is None  # 失败终态回复恒为空


@pytest.mark.asyncio
async def test_failed_termination_rule(store) -> None:
    """to=failed 命中 → turn failed(terminated)，error_message 取规则 message。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "verify", (["校验不通过\nVERDICT: 不通过"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = {
        "name": "t",
        "entry": "verify",
        "steps": {
            "verify": {
                "provider": "fake",
                "config": "c",
                "output": {"type": "marker", "name": "v", "pattern": "通过|不通过"},
            }
        },
        "transitions": [
            {"from": "verify", "when": {"output.v": "通过"}, "to": None},
            {"from": "verify", "when": "otherwise", "to": "failed", "message": "最终校验未通过"},
        ],
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "terminated"
    assert row["error_message"] == "最终校验未通过"
    assert row["response_text"] is None


@pytest.mark.asyncio
async def test_failed_job_routes_by_status_or_fails(store) -> None:
    """job 失败：有 status 条件路由到失败处理步骤；无规则按同状态收尾。"""
    # 1) 路由：spawn 失败 → manual 汇报步骤
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", ([], "failed"))
    runner.script("step", "manual", (["失败汇报"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = {
        "name": "t",
        "entry": "a",
        "steps": {
            "a": {"provider": "fake", "config": "c"},
            "manual": {"provider": "fake", "config": "汇报"},
        },
        "transitions": [
            {"from": "a", "when": {"status": "failed"}, "to": "manual"},
            {"from": "manual", "when": {"status": "completed"}, "to": None},
        ],
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["a", "manual"]
    assert jobs[0]["status"] == "failed"

    # 2) 失败的终态步骤（无规则）→ turn 按同样状态收尾（error）
    turn_id2 = new_turn_id()
    await make_turn(store, "cs_e2", turn_id2)
    runner2 = FakeRunner(store)
    runner2.script("step", "a", ([], "error"))
    engine2 = Engine(store=store, bus=Bus(), runner=runner2, manager=None)
    await engine2.run_turn(
        turn_id=turn_id2,
        session_id="cs_e2",
        template=make_template(transitions=[]),
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row2 = await store.get_turn(turn_id2)
    assert row2["status"] == "error"
    assert row2["response_text"] is None


# ---- 人工请求收尾（terminate） ----


@pytest.mark.asyncio
async def test_human_request_terminate_closes_turn_with_question(store) -> None:
    """人工请求按 terminate 收尾：turn 终态 = completed + stop_reason=
    human_request（无错误码），回复 = 问题原文，后续步骤不再执行。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    # agent 收到终止错误码后没有任何输出（实测：opencode 的表现）
    runner.script("step", "a", ([], "completed"))
    runner.script("step", "b", (["B 的输出"], "completed"))
    runner.human_request(
        "step",
        "a",
        {
            "request_id": "hr_1",
            "kind": "question",
            "title": "请确认数据库类型",
            "description": "PostgreSQL 还是 MySQL",
            "action": "terminate",
        },
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=make_template(),
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert row["stop_reason"] == "human_request"
    assert row["error_code"] is None
    # 回复 = 问题原文（事件里的标题与正文合成）
    assert row["response_text"] == "请确认数据库类型\nPostgreSQL 还是 MySQL"
    # 流程在提问的步骤收住：后续步骤不执行
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["a"]
    # 异常收尾标记：completed + stop_reason=human_request 也算异常收尾
    assert classify_turn_exit(row) == "human_request"


@pytest.mark.asyncio
async def test_human_request_terminate_reply_prefers_assistant_question(store) -> None:
    """agent 自己把问题写进了最终回复 → 直接用它的回复（不合成）。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        (["我的问题是：PostgreSQL 还是 MySQL，请确认"], "completed"),
    )
    runner.human_request(
        "step",
        "a",
        {
            "request_id": "hr_1",
            "kind": "question",
            "title": "请确认数据库类型",
            "description": "PostgreSQL 还是 MySQL",
            "action": "terminate",
        },
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=make_template(),
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert row["stop_reason"] == "human_request"
    assert row["response_text"] == "我的问题是：PostgreSQL 还是 MySQL，请确认"


@pytest.mark.asyncio
async def test_human_request_terminate_wins_over_failed_job(store) -> None:
    """人工请求收尾优先于 job 的失败状态：agent 收到终止错误码后崩溃
    （job 记 failed）时，问题依然交付给用户——turn 收尾仍是 completed +
    stop_reason=human_request，不按失败收尾。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", ([], "failed"))
    runner.human_request(
        "step",
        "a",
        {
            "request_id": "hr_1",
            "kind": "question",
            "title": "请确认数据库类型",
            "description": "PostgreSQL 还是 MySQL",
            "action": "terminate",
        },
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=make_template(),
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert row["stop_reason"] == "human_request"
    assert row["error_code"] is None
    assert row["response_text"] == "请确认数据库类型\nPostgreSQL 还是 MySQL"
    # job 本身仍是失败（对账如实记录），流程停在提问的步骤
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [(j["step_id"], j["status"]) for j in jobs] == [("a", "failed")]
    # 没有做转移评估（不按「无命中规则」失败收尾）
    async with store._conn.execute(  # noqa: SLF001 - 测试直查审计表
        "SELECT step_id FROM job_transitions WHERE turn_id = ?", (turn_id,)
    ) as cursor:
        assert await cursor.fetchall() == []


@pytest.mark.asyncio
async def test_human_request_terminate_ignores_final_response(store) -> None:
    """配了 final_response 的模板在人工请求收尾时交付的仍是问题原文
    （不是产物）。提问的步骤没达成目标（产出只是问题），不写产物。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["方案正文"], "completed"))
    runner.human_request(
        "step",
        "a",
        {
            "request_id": "hr_1",
            "kind": "question",
            "title": "请确认数据库类型",
            "description": "PostgreSQL 还是 MySQL",
            "action": "terminate",
        },
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "做 A",
                "artifact": {"name": "plan"},
            }
        },
        transitions=[{"from": "a", "when": {"status": "completed"}, "to": None}],
        final_response={"artifact": "plan"},
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert row["stop_reason"] == "human_request"
    # 回复是问题原文，不是产物
    assert row["response_text"] == "请确认数据库类型\nPostgreSQL 还是 MySQL"
    # 提问的步骤没达成目标 → 不写产物（产物不是这次的交付物）
    assert await store.get_artifact(turn_id, "plan") is None


# ---- 契约提取与格式修复重跑 ----


@pytest.mark.asyncio
async def test_format_retry_rerun_then_pass(store) -> None:
    """契约解析失败 → 同 job 重跑（纠正提示增量下发 + prompt_history）→ 通过。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        (["第一轮回复没有标记"], "completed"),
        (["第二轮回复\nVERDICT: 通过"], "completed"),
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "output": {"type": "marker", "name": "v", "pattern": "通过|需修改"},
            },
            "b": {"provider": "fake", "config": "做 B"},
        },
        transitions=[
            {"from": "a", "when": {"output.v": "通过"}, "to": "b"},
            {"from": "b", "when": {"status": "completed"}, "to": None},
        ],
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert jobs[0]["format_retry_count"] == 1
    assert json.loads(jobs[0]["output_json"]) == {"v": "通过"}
    # 重跑是同一 job（不新增行）：jobs 表只有 a、b 两行，a 的 iteration 不变
    assert [(j["step_id"], j["iteration"]) for j in jobs] == [("a", 1), ("b", 1)]
    # 纠正提示增量下发：第二轮 prompt = 纠正提示（非四段重发）
    second = runner.executions[1]
    assert second["prompt"].startswith("你上一次回复的结尾缺少流程调度所需的标记")
    # prompt_history_json 记录纠正提示
    history = json.loads(jobs[0]["prompt_history_json"])
    assert history == [
        "你上一次回复的结尾缺少流程调度所需的标记，不改变你已输出的内容，"
        "请重新给出完整回复，并按系统附加要求在结尾追加标记。"
    ]


@pytest.mark.asyncio
async def test_format_retry_exhausted_output_format_error(store) -> None:
    """预算耗尽（format_retries=0）→ job failed(output_format_error)；无规则 → turn failed。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["没有标记"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "format_retries": 0,
                "output": {"type": "marker", "name": "v", "pattern": "通过"},
            }
        },
        transitions=[],
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert jobs[0]["status"] == "failed"
    assert jobs[0]["error_code"] == "output_format_error"
    assert jobs[0]["format_retry_count"] == 0


@pytest.mark.asyncio
async def test_contract_requirement_appended(store) -> None:
    """声明契约的步骤：拼接结果末尾追加格式要求（追加不改写权威原文）。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["ok\nVERDICT: 通过"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "做 A",
                "output": {"type": "marker", "name": "v", "pattern": "通过|需修改"},
            }
        },
        transitions=[{"from": "a", "when": {"output.v": "通过"}, "to": None}],
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    prompt = runner.executions[0]["prompt"]
    assert prompt.endswith(
        "---（编排系统附加，不改变你的任何输出规范）---\n"
        "请在完成你的全部正常输出之后，于回复最末尾追加单独一行，格式为「VERDICT: 结论」。\n"
        "结论只能从以下取值中选择：通过 / 需修改。此行仅供流程调度使用。"
    )


# ---- 产物 / formatter / final_response ----


@pytest.mark.asyncio
async def test_artifact_overwrite_and_extra_inputs(store) -> None:
    """产物原文写入（overwrite）+ 非相邻步骤经 extra_inputs 读取。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["方案全文 PLAN"], "completed"))
    runner.script("step", "b", (["审阅"], "completed"))
    runner.script("step", "c", (["实现完成"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {"provider": "fake", "config": "方案", "artifact": {"name": "plan"}},
            "b": {"provider": "fake", "config": "审查"},
            "c": {"provider": "fake", "config": "实现", "extra_inputs": ["plan"]},
        },
        transitions=[
            {"from": "a", "when": {"status": "completed"}, "to": "b"},
            {"from": "b", "when": {"status": "completed"}, "to": "c"},
            {"from": "c", "when": {"status": "completed"}, "to": None},
        ],
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    artifact = await store.get_artifact(turn_id, "plan")
    assert artifact["content"] == "方案全文 PLAN"
    assert artifact["formatted"] == 0
    # c 的第四段注入 plan 全文（## plan 子标题 + content 全文）；
    # executions 序列：a、b、c（exec[2] 即 c）
    c_prompt = runner.executions[2]["prompt"]
    assert "# 额外补充的信息\n## plan\n方案全文 PLAN" in c_prompt


@pytest.mark.asyncio
async def test_artifact_append_accumulates(store) -> None:
    """append 模式：权威分隔符累积，读取者拿到全部轮次。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        (["第一轮\nVERDICT: 需修改"], "completed"),
        (["第二轮\nVERDICT: 通过"], "completed"),
    )
    runner.script("step", "b", (["读取"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "artifact": {"name": "log", "update_mode": "append"},
                "output": {"type": "marker", "name": "v", "pattern": "通过|需修改"},
            },
            "b": {"provider": "fake", "config": "读", "extra_inputs": ["log"]},
        },
        transitions=[
            {"from": "a", "when": {"output.v": "需修改"}, "to": "a", "max_loops": 1},
            {"from": "a", "when": {"output.v": "通过"}, "to": "b"},
            {"from": "b", "when": {"status": "completed"}, "to": None},
        ],
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    artifact = await store.get_artifact(turn_id, "log")
    assert artifact["content"] == "第一轮\nVERDICT: 需修改\n\n---\n\n第二轮\nVERDICT: 通过"
    b_prompt = runner.executions[2]["prompt"]
    assert "第一轮\nVERDICT: 需修改\n\n---\n\n第二轮" in b_prompt


@pytest.mark.asyncio
async def test_formatter_formats_artifact(store) -> None:
    """声明 format：formatter job（槽位 <step>__formatter）产出 JSON 文本产物。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["原始输出"], "completed"))
    runner.script("formatter", "a__formatter", (['```json\n"通过"\n```'], "completed"))
    runner.script("step", "b", (["下一步"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        formatter={"provider": "cheap"},
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "artifact": {
                    "name": "out",
                    "format": {"type": "enum", "values": ["通过", "需修改"]},
                },
            },
            "b": {"provider": "fake", "config": "下一步"},
        },
        transitions=[
            {"from": "a", "when": {"status": "completed"}, "to": "b"},
            {"from": "b", "when": {"status": "completed"}, "to": None},
        ],
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [(j["kind"], j["step_id"], j["conversation"], j["provider"]) for j in jobs] == [
        ("step", "a", "a", "fake"),
        ("formatter", "a", "a__formatter", "cheap"),
        ("step", "b", "b", "fake"),
    ]
    artifact = await store.get_artifact(turn_id, "out")
    assert artifact["formatted"] == 1
    assert json.loads(artifact["content"]) == "通过"
    assert json.loads(artifact["format_json"]) == {"type": "enum", "values": ["通过", "需修改"]}


@pytest.mark.asyncio
async def test_formatter_failure_is_format_failed(store) -> None:
    """formatter 耗尽（format_retries=0）→ turn failed(format_failed)，不走转移。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["原始输出"], "completed"))
    runner.script("formatter", "a__formatter", (["不是 json"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "format_retries": 0,
                "artifact": {
                    "name": "out",
                    "format": {"type": "enum", "values": ["通过"]},
                },
            }
        },
        transitions=[{"from": "a", "when": {"status": "completed"}, "to": None}],
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "format_failed"
    assert "out" in row["error_message"]
    # 产物未写入坏值
    assert await store.get_artifact(turn_id, "out") is None


@pytest.mark.asyncio
async def test_artifact_overflow(store) -> None:
    """产物内容超 2 MiB → turn failed(artifact_overflow)。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["字" * (2 * 1024 * 1024 + 1)], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={"a": {"provider": "fake", "config": "c", "artifact": {"name": "big"}}},
        transitions=[{"from": "a", "when": {"status": "completed"}, "to": None}],
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "artifact_overflow"


@pytest.mark.asyncio
async def test_final_response_from_artifact(store) -> None:
    """final_response 引用 key：回复取产物 content 而非最后校验步骤输出。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "report", (["交付报告全文"], "completed"))
    runner.script("step", "verify", (["校验通过"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        entry="report",
        final_response={"artifact": "report"},
        steps={
            "report": {"provider": "fake", "config": "c", "artifact": {"name": "report"}},
            "verify": {"provider": "fake", "config": "校验"},
        },
        transitions=[
            {"from": "report", "when": {"status": "completed"}, "to": "verify"},
            {"from": "verify", "when": {"status": "completed"}, "to": None},
        ],
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert row["response_text"] == "交付报告全文"


@pytest.mark.asyncio
async def test_missing_extra_input_is_defensive_failure(store) -> None:
    """extra_inputs 引用不存在的 key（绕过静态校验的防御路径）→ artifact_missing。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={"a": {"provider": "fake", "config": "c", "extra_inputs": ["ghost"]}},
        transitions=[{"from": "a", "when": {"status": "completed"}, "to": None}],
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "artifact_missing"


@pytest.mark.asyncio
async def test_user_cancel_propagation(store) -> None:
    """用户取消：当前 job 终态后停止推进，turn cancelled，回复为空。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)

    class CancellingRunner(FakeRunner):
        async def _execute_once(self, ctx, key):
            outcome = await super()._execute_once(ctx, key)
            # 模拟 cancel API 在执行中置位用户取消标记
            if ctx.orchestration is not None:
                ctx.orchestration.user_cancel_requested = True
            return outcome

    runner = CancellingRunner(store)
    runner.script("step", "a", (["A"], "completed"))
    runner.script("step", "b", (["B"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=make_template(),
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "cancelled"
    assert row["response_text"] is None
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["a"]  # b 不再执行


@pytest.mark.asyncio
async def test_turn_level_timeout(store) -> None:
    """turn 级超时：总时长上限到点 → 停止推进，turn failed(turn_timeout)。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)

    class SlowRunner(FakeRunner):
        async def _execute_once(self, ctx, key):
            outcome = await super()._execute_once(ctx, key)
            await asyncio.sleep(0.5)  # 模拟慢执行（进程在途）
            return outcome

    runner = SlowRunner(store)
    runner.script("step", "a", (["A"], "completed"))
    runner.script("step", "b", (["B"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(timeout_seconds=0.1)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "turn_timeout"


@pytest.mark.asyncio
async def test_step_level_timeout_routes_cancelled(store) -> None:
    """步骤级超时：job cancelled → 转移条件按 status=cancelled 路由（§4.8）。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)

    class HangRunner(FakeRunner):
        async def _execute_once(self, ctx, key):
            if key[1] != "a":
                return await super()._execute_once(ctx, key)
            self.executions.append({"kind": key[0], "step": key[1], "prompt": "", "retry": 0})
            if ctx.job_id is not None:
                await self.store.update_job(ctx.job_id, status="running", started_at=now_ts())
            # 模拟在途进程：步骤超时（0.1s）到点后引擎终止进程，job 在 0.3s
            # 收口为 cancelled（真实 baton 收 SIGTERM 优雅取消）
            await asyncio.sleep(0.3)
            ctx.stop_reason = "cancelled"
            if ctx.job_id is not None:
                await self.store.update_job(ctx.job_id, status="cancelled", finished_at=now_ts())
            return JobOutcome(status="cancelled")

    runner = HangRunner(store)
    runner.script("step", "a", ())
    runner.script("step", "fallback", (["降级完成"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {"provider": "fake", "config": "c", "timeout_seconds": 0.1},
            "fallback": {"provider": "fake", "config": "降级"},
        },
        transitions=[
            {"from": "a", "when": {"status": "cancelled"}, "to": "fallback"},
            {"from": "fallback", "when": {"status": "completed"}, "to": None},
        ],
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["a", "fallback"]
    assert jobs[0]["status"] == "cancelled"


# ---- 纯函数 ----


def test_merge_usage_accumulates_numbers() -> None:
    """usage 汇总：数值键累加，非数值键后者覆盖（§4.8）。"""
    assert merge_usage({"tokens": 10, "model": "a"}, {"tokens": 5, "model": "b"}) == {
        "tokens": 15,
        "model": "b",
    }
    assert merge_usage(None, None) is None


# ---- C3 审查修复项回归 ----


@pytest.mark.asyncio
async def test_loop_budgets_independent_per_step(store) -> None:
    """预算按 (步骤, 规则下标) 计数：两个步骤各有返工规则，预算互不串账。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script(
        "step",
        "review",
        (["R1\nVERDICT: 需修改"], "completed"),  # 预算内返工
        (["R2\nVERDICT: 通过"], "completed"),
    )
    runner.script(
        "step",
        "recheck",
        (["C1\nVERDICT: 需修改"], "completed"),  # 预算内返工
        (["C2\nVERDICT: 通过"], "completed"),
    )
    runner.script("step", "final", (["交付"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    marker = {"type": "marker", "name": "verdict", "pattern": "通过|需修改"}
    template = {
        "name": "t",
        "entry": "review",
        "steps": {
            "review": {"provider": "fake", "config": "审查", "output": marker},
            "recheck": {"provider": "fake", "config": "复核", "output": marker},
            "final": {"provider": "fake", "config": "收尾"},
        },
        "transitions": [
            {
                "from": "review",
                "when": {"output.verdict": "需修改"},
                "to": "review",
                "max_loops": 1,
            },
            {"from": "review", "when": {"output.verdict": "通过"}, "to": "recheck"},
            {
                "from": "recheck",
                "when": {"output.verdict": "需修改"},
                "to": "recheck",
                "max_loops": 1,
            },
            {"from": "recheck", "when": {"output.verdict": "通过"}, "to": "final"},
            {"from": "final", "when": {"status": "completed"}, "to": None},
        ],
    }
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    # 两个步骤的返工预算各自独立：都完成了一次返工（而非第一步预算串账
    # 导致第二步直接跳过）
    assert [(j["step_id"], j["iteration"]) for j in jobs] == [
        ("review", 1),
        ("review", 2),
        ("recheck", 1),
        ("recheck", 2),
        ("final", 1),
    ]


@pytest.mark.asyncio
async def test_formatter_provider_falls_back_to_default(store) -> None:
    """formatter provider 三级回退：模板未配 / 步骤未声明 → 会话缺省值。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", (["原始输出"], "completed"))
    runner.script("formatter", "a__formatter", (['```json\n"通过"\n```'], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "artifact": {"name": "out", "format": {"type": "enum", "values": ["通过"]}},
            }
        },
        transitions=[{"from": "a", "when": {"status": "completed"}, "to": None}],
    )
    # 步骤与模板都未给 formatter provider → 用 default_provider
    template["steps"]["a"]["provider"] = None
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fallback",
    )
    jobs = await store.list_jobs_by_turn(turn_id)
    formatter = [j for j in jobs if j["kind"] == "formatter"][0]
    assert formatter["provider"] == "fallback"  # 不为 NULL（§4.5 jobs.provider 恒有值）


@pytest.mark.asyncio
async def test_cancel_during_formatter_wins_over_format_failed(store) -> None:
    """formatter 执行期间用户取消 → turn cancelled（而非 format_failed）。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)

    class CancelInFormatter(FakeRunner):
        async def _execute_once(self, ctx, key):
            if key[0] == "formatter" and ctx.orchestration is not None:
                ctx.orchestration.user_cancel_requested = True
            return await super()._execute_once(ctx, key)

    runner = CancelInFormatter(store)
    runner.script("step", "a", (["原始输出"], "completed"))
    runner.script("formatter", "a__formatter", (['```json\n"通过"\n```'], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "artifact": {"name": "out", "format": {"type": "enum", "values": ["通过"]}},
            }
        },
        transitions=[{"from": "a", "when": {"status": "completed"}, "to": None}],
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "cancelled"
    assert row["error_code"] is None


@pytest.mark.asyncio
async def test_turn_timeout_during_formatter_wins(store) -> None:
    """turn 超时打在 formatter 执行上 → failed(turn_timeout)（而非 format_failed）。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)

    class SlowFormatter(FakeRunner):
        async def _execute_once(self, ctx, key):
            outcome = await super()._execute_once(ctx, key)
            if key[0] == "formatter":
                await asyncio.sleep(1.0)  # formatter 在途时 turn 总时长到点
            return outcome

    runner = SlowFormatter(store)
    runner.script("step", "a", (["原始输出"], "completed"))
    runner.script("formatter", "a__formatter", (['```json\n"通过"\n```'], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        timeout_seconds=0.2,
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "artifact": {"name": "out", "format": {"type": "enum", "values": ["通过"]}},
            }
        },
        transitions=[{"from": "a", "when": {"status": "completed"}, "to": None}],
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "turn_timeout"


@pytest.mark.asyncio
async def test_artifact_without_response_fails_artifact_not_found(store) -> None:
    """声明了产物但 job 无 assistant 消息 → turn failed(artifact_not_found)，不写空产物。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    runner.script("step", "a", ([], "completed"))  # 无任何 assistant 消息
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    template = make_template(
        steps={"a": {"provider": "fake", "config": "c", "artifact": {"name": "out"}}},
        transitions=[{"from": "a", "when": {"status": "completed"}, "to": None}],
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "artifact_not_found"
    assert await store.get_artifact(turn_id, "out") is None


@pytest.mark.asyncio
async def test_contract_append_text_counts_into_prompt_budget(store) -> None:
    """契约追加文本纳入 1 MiB 预算：基础拼接在限内、追加后超限 → prompt_assembly_error。"""
    turn_id = new_turn_id()
    await make_turn(store, "cs_e", turn_id)
    runner = FakeRunner(store)
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    # config 本体压在 1 MiB 之内（四段基础拼接 ≤ 上限），追加契约后越界
    config = "字" * ((1024 * 1024 - 200) // 3)
    template = make_template(
        steps={
            "a": {
                "provider": "fake",
                "config": config,
                "output": {"type": "marker", "name": "v", "pattern": "通过|需修改"},
            }
        },
        transitions=[{"from": "a", "when": {"output.v": "通过"}, "to": None}],
    )
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "prompt_assembly_error"
    assert runner.executions == []  # 未 spawn 任何执行


@pytest.mark.asyncio
async def test_attachment_hint_counts_into_prompt_budget(store) -> None:
    """附件附加段纳入 1 MiB 预算（W3 审阅修正）：同一 config 不带附件在限内
    正常执行，带附件后「prompt + 附加段」合计越界 → prompt_assembly_error。"""
    config = "字" * ((1024 * 1024 - 200) // 3)
    template = make_template(
        steps={"a": {"provider": "fake", "config": config}},
        transitions=[{"from": "a", "when": {"status": "completed"}, "to": None}],
    )
    # 对照组：无附件，基础拼接在限内 → 正常完成
    turn_ok = new_turn_id()
    await make_turn(store, "cs_e", turn_ok)
    runner_ok = FakeRunner(store)
    await Engine(store=store, bus=Bus(), runner=runner_ok, manager=None).run_turn(
        turn_id=turn_ok,
        session_id="cs_e",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        default_provider="fake",
    )
    assert (await store.get_turn(turn_ok))["status"] == "completed"
    # 实验组：同一 config + 长 uri 附件，附加段把合计体积推过上限 → 失败
    # （make_turn 会插会话行，同会话插第二次撞主键，换会话 id）
    turn_over = new_turn_id()
    await make_turn(store, "cs_e2", turn_over)
    runner_over = FakeRunner(store)
    await Engine(store=store, bus=Bus(), runner=runner_over, manager=None).run_turn(
        turn_id=turn_over,
        session_id="cs_e2",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[
            {"type": "text", "text": "x"},
            {"type": "resource_link", "uri": "file:///" + "a" * 120},
        ],
        default_provider="fake",
    )
    row = await store.get_turn(turn_over)
    assert row["status"] == "failed"
    assert row["error_code"] == "prompt_assembly_error"
    assert runner_over.executions == []  # 未 spawn 任何执行


def test_orchestration_handle_defaults() -> None:
    """句柄标记初值：未取消、未超时、上下文登记表为空。"""
    handle = OrchestrationHandle()
    assert handle.user_cancel_requested is False
    assert handle.deadline_exceeded is False
    assert handle.contexts == []
