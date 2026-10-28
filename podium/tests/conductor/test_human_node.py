"""human 人工确认节点引擎矩阵（WBS C5；设计文档 §4.10）。

覆盖：等待态（job waiting_human、turn running、不 spawn）、提交（契约值 =
verdict、物化消息取值、转移路由）、自由文本 + 判断步骤组合、超时 → cancelled
路由、turn 级超时打在等待上、artifact / final_response 从人工输入取值。
"""

from __future__ import annotations

import asyncio
import json

import pytest
import pytest_asyncio

from podium.bus import Bus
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
                "config": "等待人工确认",
                "output": {"type": "marker", "name": "verdict", "pattern": "通过|驳回"},
            }
        },
        "transitions": [{"from": "gate", "when": {"output.verdict": "通过"}, "to": None}],
    }
    template.update(overrides)
    for key in ("steps", "transitions"):
        if key in overrides:
            template[key] = overrides[key]
    return template


async def make_turn(store: Store, turn_id: str, *, status: str = "running") -> None:
    await store.insert_session(session_id="cs_h", created_at=now_ts())
    await store.insert_turn(
        turn_id=turn_id,
        session_id="cs_h",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "用户输入"}],
        status=status,
        created_at=now_ts(),
        mode="orchestrated",
    )


async def wait_for_waiting(store: Store, turn_id: str) -> dict:
    """轮询等待 human job 进入 waiting_human（引擎异步推进）。"""
    for _ in range(200):
        job = await store.get_waiting_human_job(turn_id)
        if job is not None:
            return job
        await asyncio.sleep(0.02)
    raise AssertionError("human job 未进入 waiting_human")


async def run_engine(
    store: Store, template: dict, turn_id: str, *, runner=None, handle=None
) -> tuple[asyncio.Task, Engine]:
    engine = Engine(
        store=store, bus=Bus(), runner=runner if runner is not None else object(), manager=None
    )
    task = asyncio.get_running_loop().create_task(
        engine.run_turn(
            turn_id=turn_id,
            session_id="cs_h",
            template=template,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "用户输入"}],
            default_provider="fake",
            handle=handle,
        )
    )
    return task, engine


async def materialize_submission(
    store: Store, turn_id: str, *, text: str, verdict: str | None, contract: dict | None
) -> str:
    """复刻提交端点的落定动作：job completed + 人工消息物化。返回 job_id。"""
    job = await store.get_waiting_human_job(turn_id)
    assert job is not None, "human job 应处于 waiting_human"
    output_json = None
    if contract is not None and verdict is not None:
        output_json = json.dumps({str(contract["name"]): verdict}, ensure_ascii=False)
    assert await store.complete_human_job(
        job["job_id"], output_json=output_json, finished_at=now_ts()
    )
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
    raise AssertionError("turn 未在期限内进入终态")


# ---- 等待 → 提交 → 完成 ----


@pytest.mark.asyncio
async def test_declared_wait_fills_waiting_request(store) -> None:
    """declared 等待写入 waiting_request_json：title = 步骤 config 摘要、
    options = marker 枚举（api.md §4.2d/§4.2f 契约；U9 缺陷归位）。"""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template()
    task, engine = await run_engine(store, template, turn_id)
    job = await wait_for_waiting(store, turn_id)
    payload = json.loads(job["waiting_request_json"])
    assert payload["kind"] == "verdict"
    assert payload["title"] == "等待人工确认"  # 步骤 config 摘要
    assert payload["description"] == ""
    assert payload["options"] == ["通过", "驳回"]  # marker pattern 枚举
    # 对外呈现（job 帧 / jobs API 同源）：四字段对象，不带 request_id
    from podium.serializers import job_to_api

    api = job_to_api(job)
    assert api["waiting_request"] == {
        "kind": "verdict",
        "title": "等待人工确认",
        "description": "",
        "options": ["通过", "驳回"],
    }
    # 正常提交收尾，不留悬挂任务
    job_id = await materialize_submission(
        store,
        turn_id,
        text="同意发布",
        verdict="通过",
        contract=template["steps"]["gate"]["output"],
    )
    assert engine.resolve_human_input(turn_id, {"text": "同意发布", "verdict": "通过"})
    await asyncio.wait_for(task, timeout=5)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert job_id == job["job_id"]


@pytest.mark.asyncio
async def test_declared_wait_without_contract_is_free_text(store) -> None:
    """未声明 marker 契约的 human 步骤：kind = "input"、options 为空，
    客户端渲染纯文本提交（verdict 仍不允许提交，端点校验不变）。"""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template(
        entry="note",
        steps={"note": {"type": "human", "config": "请写明诉求"}},
        transitions=[{"from": "note", "when": {"status": "completed"}, "to": None}],
    )
    task, engine = await run_engine(store, template, turn_id)
    job = await wait_for_waiting(store, turn_id)
    payload = json.loads(job["waiting_request_json"])
    assert payload["kind"] == "input"
    assert payload["title"] == "请写明诉求"
    assert payload["options"] == []
    await materialize_submission(
        store, turn_id, text="请自动修复登录问题", verdict=None, contract=None
    )
    assert engine.resolve_human_input(turn_id, {"text": "请自动修复登录问题", "verdict": None})
    await asyncio.wait_for(task, timeout=5)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"


@pytest.mark.asyncio
async def test_human_wait_submit_complete(store) -> None:
    """等待 → 提交 → completed：契约值 = verdict、物化消息、转移放行。"""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template()
    task, engine = await run_engine(store, template, turn_id)
    job = await wait_for_waiting(store, turn_id)
    assert job["status"] == "waiting_human"
    row = await store.get_turn(turn_id)
    assert row["status"] == "running"  # turn 保持 running（会话占用语义）
    job_id = await materialize_submission(
        store,
        turn_id,
        text="同意发布",
        verdict="通过",
        contract=template["steps"]["gate"]["output"],
    )
    assert engine.resolve_human_input(turn_id, {"text": "同意发布", "verdict": "通过"})
    await asyncio.wait_for(task, timeout=5)
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    assert row["response_text"] == "同意发布"  # 缺省回复 = human 物化消息
    jobs = await store.list_jobs_by_turn(turn_id)
    assert jobs[0]["status"] == "completed"
    assert jobs[0]["job_id"] == job_id
    assert json.loads(jobs[0]["output_json"]) == {"verdict": "通过"}
    human_msgs = await store.list_job_messages(turn_id, job_id, role="user", origin="human")
    assert human_msgs and human_msgs[0]["content_text"] == "同意发布"
    async with store._conn.execute(  # noqa: SLF001
        "SELECT matched, next_step_id FROM job_transitions WHERE turn_id = ?", (turn_id,)
    ) as cursor:
        assert await cursor.fetchall() == [(0, None)]


# ---- 自由文本 + 判断步骤组合 ----


@pytest.mark.asyncio
async def test_human_free_text_then_judge_step(store) -> None:
    """自由文本（无契约）→ 判断步骤（marker 契约）→ 分支路由。"""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    scripts = {"judge": (["判断：通过\nVERDICT: 通过"], "completed")}

    class ScriptRunner:
        async def run_job(self, ctx, *, retry_decider=None):
            texts, status = scripts[ctx.conversation]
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

            # 契约提取由 runner 循环触发（与真实 JobRunner 一致）
            if retry_decider is not None:
                await retry_decider(ctx)
            return JobOutcome(status=status)

    template = {
        "name": "free-judge",
        "entry": "note",
        "steps": {
            "note": {"type": "human", "config": "写明诉求"},
            "judge": {
                "provider": "fake",
                "config": "判断诉求是否可自动处理",
                "output": {"type": "marker", "name": "verdict", "pattern": "通过|需修改"},
            },
        },
        "transitions": [
            {"from": "note", "when": {"status": "completed"}, "to": "judge"},
            {"from": "judge", "when": {"output.verdict": "通过"}, "to": None},
        ],
    }
    task, engine = await run_engine(store, template, turn_id, runner=ScriptRunner())
    await wait_for_waiting(store, turn_id)
    await materialize_submission(
        store, turn_id, text="请自动修复登录问题", verdict=None, contract=None
    )
    assert engine.resolve_human_input(turn_id, {"text": "请自动修复登录问题", "verdict": None})
    await asyncio.wait_for(task, timeout=5)
    row = await wait_terminal(store, turn_id)
    assert row["status"] == "completed"
    assert row["response_text"] == "判断：通过\nVERDICT: 通过"
    # 判断步骤的「上一步骤输出」= 人工意见全文
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [(j["step_id"], j["status"]) for j in jobs] == [
        ("note", "completed"),
        ("judge", "completed"),
    ]


@pytest.mark.asyncio
async def test_human_step_timeout_routes_cancelled(store) -> None:
    """步骤超时无人提交 → job cancelled → status 条件路由（§4.10.3）。"""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template(
        steps={
            "gate": {
                "type": "human",
                "config": "等待人工确认",
                "timeout_seconds": 0.1,
                "output": {"type": "marker", "name": "verdict", "pattern": "通过|驳回"},
            }
        },
        transitions=[{"from": "gate", "when": {"status": "cancelled"}, "to": None}],
    )
    task, _ = await run_engine(store, template, turn_id)
    await asyncio.wait_for(task, timeout=5)
    row = await wait_terminal(store, turn_id)
    # 超时收口为 cancelled 的 job 经 status 条件路由 to=None：turn 成功收尾
    # （转人工/降级分支的正常形态）
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert jobs[0]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_turn_deadline_covers_human_wait(store) -> None:
    """turn 级超时对 waiting_human 照常生效：failed(turn_timeout)（§4.10.3）。"""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template(timeout_seconds=0.2)
    task, _ = await run_engine(store, template, turn_id)
    await asyncio.wait_for(task, timeout=5)
    row = await wait_terminal(store, turn_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "turn_timeout"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert jobs[0]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_human_artifact_and_final_response(store) -> None:
    """人工输入写入 artifact 并可作 final_response（§4.10.3 取值统一）。"""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template(
        final_response={"artifact": "confirmation"},
        steps={
            "gate": {
                "type": "human",
                "config": "等待人工确认",
                "artifact": {"name": "confirmation"},
                "output": {"type": "marker", "name": "verdict", "pattern": "通过|驳回"},
            }
        },
        transitions=[{"from": "gate", "when": {"output.verdict": "通过"}, "to": None}],
    )
    task, engine = await run_engine(store, template, turn_id)
    await wait_for_waiting(store, turn_id)
    await materialize_submission(
        store,
        turn_id,
        text="确认内容全文",
        verdict="通过",
        contract=template["steps"]["gate"]["output"],
    )
    assert engine.resolve_human_input(turn_id, {"text": "确认内容全文", "verdict": "通过"})
    await asyncio.wait_for(task, timeout=5)
    artifact = await store.get_artifact(turn_id, "confirmation")
    assert artifact["content"] == "确认内容全文"
    row = await store.get_turn(turn_id)
    assert row["response_text"] == "确认内容全文"


# ---- C5 审查修复回归 ----


@pytest.mark.asyncio
async def test_cancel_during_human_wait(store) -> None:
    """等待期取消（§4.10.3）：cancel 哨兵唤醒 → job cancelled → turn cancelled。"""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    handle = OrchestrationHandle()
    template = gate_template()
    task, engine = await run_engine(store, template, turn_id, handle=handle)
    await wait_for_waiting(store, turn_id)
    # 模拟 TurnManager.cancel 的两步：置位标记 + 哨兵唤醒
    handle.user_cancel_requested = True
    assert engine.cancel_human_wait(turn_id) is True
    await asyncio.wait_for(task, timeout=5)
    row = await wait_terminal(store, turn_id)
    assert row["status"] == "cancelled"
    assert row["response_text"] is None
    jobs = await store.list_jobs_by_turn(turn_id)
    assert jobs[0]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_submit_wins_race_over_timeout(store) -> None:
    """超时与提交并发竞态：提交已落定（completed）时守卫式取消不生效，
    job 保持 completed、引擎按提交结果继续（忽略超时标记）。"""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template(
        steps={
            "gate": {
                "type": "human",
                "config": "等待人工确认",
                "timeout_seconds": 0.15,
                "output": {"type": "marker", "name": "verdict", "pattern": "通过|驳回"},
            }
        },
        transitions=[{"from": "gate", "when": {"output.verdict": "通过"}, "to": None}],
    )
    task, engine = await run_engine(store, template, turn_id)
    job = await wait_for_waiting(store, turn_id)
    # 提交先落定（complete），resolve 刻意延后到超时触发之后——
    # 复刻「超时与提交并发」：超时分支的守卫式取消必须不生效
    await store.complete_human_job(
        job["job_id"],
        output_json=json.dumps({"verdict": "通过"}, ensure_ascii=False),
        finished_at=now_ts(),
    )
    await asyncio.sleep(0.3)  # 越过 0.15s 超时点
    await store.insert_message(
        turn_id=turn_id,
        session_id="cs_h",
        message_id=f"hu_{job['job_id']}",
        role="user",
        origin="human",
        content_blocks=[{"type": "text", "text": "同意发布"}],
        content_text="同意发布",
        started_at=now_ts(),
        ended_at=now_ts(),
        job_id=job["job_id"],
    )
    assert engine.resolve_human_input(turn_id, {"text": "同意发布", "verdict": "通过"})
    await asyncio.wait_for(task, timeout=5)
    row = await wait_terminal(store, turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert jobs[0]["status"] == "completed"  # 未被超时覆盖回 cancelled
    assert json.loads(jobs[0]["output_json"]) == {"verdict": "通过"}


@pytest.mark.asyncio
async def test_cancel_after_submission_completed_wins(store) -> None:
    """取消哨兵唤醒时提交已落定：守卫不生效，按 completed 继续。"""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    template = gate_template()
    task, engine = await run_engine(store, template, turn_id)
    job = await wait_for_waiting(store, turn_id)
    # 提交落定（completed）+ 物化消息，但不 resolve——模拟取消与提交竞态中
    # 取消侧先唤醒（None 哨兵）
    await store.complete_human_job(
        job["job_id"],
        output_json=json.dumps({"verdict": "通过"}, ensure_ascii=False),
        finished_at=now_ts(),
    )
    await store.insert_message(
        turn_id=turn_id,
        session_id="cs_h",
        message_id=f"hu_{job['job_id']}",
        role="user",
        origin="human",
        content_blocks=[{"type": "text", "text": "同意发布"}],
        content_text="同意发布",
        started_at=now_ts(),
        ended_at=now_ts(),
        job_id=job["job_id"],
    )
    assert engine.cancel_human_wait(turn_id) is True  # None 哨兵唤醒
    await asyncio.wait_for(task, timeout=5)
    row = await wait_terminal(store, turn_id)
    # 提交已落定：守卫不生效 → 按 completed 继续（转移放行）
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert jobs[0]["status"] == "completed"
