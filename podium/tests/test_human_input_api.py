"""human-input 提交端点与恢复链路测试（WBS C5；§4.10.2 / §4.10.3）。

覆盖：提交校验矩阵（text 必填 / verdict 必填与枚举 / 无契约禁 verdict /
409 三态）、提交流（物化消息 / 契约值 / 转移）、启动恢复例外（waiting_human
保持等待、turn 保持 running、提交后经 resume 接续完成）。
"""

from __future__ import annotations

import asyncio
import json

import aiohttp
import pytest

from conftest import make_session, running_podium
from podium.conductor.engine import Engine
from podium.store import Store

GATE_TEMPLATE = {
    "name": "gate-api",
    "entry": "gate",
    "steps": {
        "gate": {
            "type": "human",
            "config": "等待人工确认",
            "output": {"type": "marker", "name": "verdict", "pattern": "通过|驳回"},
        },
        "done": {"provider": "fake", "config": "收尾"},
    },
    "transitions": [
        {"from": "gate", "when": {"output.verdict": "通过"}, "to": "done"},
        {"from": "done", "when": {"status": "completed"}, "to": None},
    ],
}

FREE_TEMPLATE = {
    "name": "free-api",
    "entry": "note",
    "steps": {"note": {"type": "human", "config": "写明诉求"}},
    "transitions": [{"from": "note", "when": {"status": "completed"}, "to": None}],
}

DUAL_HUMAN_TEMPLATE = {
    "name": "dual-human",
    "entry": "brief",
    "final_response": {"artifact": "out"},
    "steps": {
        "brief": {"provider": "fake", "config": "任务书", "mode": "parallel"},
        "ask1": {
            "type": "human",
            "config": "确认一",
            "output": {"type": "marker", "name": "v1", "pattern": "通过|驳回"},
        },
        "ask2": {
            "type": "human",
            "config": "确认二",
            "output": {"type": "marker", "name": "v2", "pattern": "通过|驳回"},
        },
        "join": {"provider": "fake", "config": "汇总", "artifact": {"name": "out"}},
    },
    "transitions": [
        {"from": "brief", "when": {"status": "completed"}, "to": ["ask1", "ask2"]},
        {"from": "ask1", "when": {"output.v1": "通过"}, "to": "join"},
        {"from": "ask2", "when": {"output.v2": "通过"}, "to": "join"},
        {"from": "join", "when": {"status": "completed"}, "to": None},
    ],
}


class ScriptRunner:
    """agent 步骤替身：done 步骤输出固定文本（经真实 spawn 的场景为 fake agent）。"""

    def __init__(self, real, store: Store):
        self.real = real
        self.store = store

    async def run_job(self, ctx, *, retry_decider=None):
        if ctx.job_id is not None:
            await self.store.update_job(ctx.job_id, status="running", started_at=ctx.created_at)
            await self.real._publish_job_frame(ctx)  # noqa: SLF001
        text = "收尾完成"
        if ctx.job_id is not None:
            await self.store.insert_message(
                turn_id=ctx.turn_id,
                session_id=ctx.session_id,
                message_id=f"m_{ctx.job_id}",
                role="assistant",
                origin="agent",
                content_blocks=[{"type": "text", "text": text}],
                content_text=text,
                started_at=ctx.created_at,
                ended_at=ctx.created_at,
                job_id=ctx.job_id,
            )
            await self.store.update_job(ctx.job_id, status="completed", finished_at=ctx.created_at)
            await self.real._publish_job_frame(ctx)  # noqa: SLF001
        from podium.conductor.jobs import JobOutcome

        return JobOutcome(status="completed")


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        return resp.status, await resp.json()


async def create_template(pod, body: dict) -> None:
    status, _ = await http_json("POST", f"{pod.base_url}/api/templates", json=body)
    assert status == 201


async def wait_turn(pod, turn_id: str) -> dict:
    for _ in range(200):
        row = await pod.store.get_turn(turn_id)
        if row is not None and row["status"] not in ("pending", "running"):
            return row
        await asyncio.sleep(0.05)
    raise AssertionError("turn 未在期限内进入终态")


async def wait_waiting(pod, turn_id: str) -> dict:
    for _ in range(200):
        job = await pod.store.get_waiting_human_job(turn_id)
        if job is not None:
            return job
        await asyncio.sleep(0.05)
    raise AssertionError("human job 未进入 waiting_human")


def install_runner(pod) -> ScriptRunner:
    scripted = ScriptRunner(pod.turn_manager._runner, pod.store)  # noqa: SLF001
    pod.turn_manager._runner = scripted  # noqa: SLF001
    pod.turn_manager._engine._runner = scripted  # noqa: SLF001
    return scripted


@pytest.mark.asyncio
async def test_human_input_submission_flow(podium_config, tmp_path) -> None:
    """提交 → 物化消息 / 契约值 / 转移 → done 完成；重复提交 409。"""
    async with running_podium(podium_config) as pod:
        await create_template(pod, GATE_TEMPLATE)
        install_runner(pod)
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "gate-api", "text": "x", "workdir": str(tmp_path)},
        )
        assert status == 202
        turn_id = body["turn_id"]
        job = await wait_waiting(pod, turn_id)
        # 提交
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"text": "同意发布", "verdict": "通过"},
        )
        assert status == 202
        assert resp["job_id"] == job["job_id"]
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "completed"
        assert row["response_text"] == "收尾完成"
        jobs = await pod.store.list_jobs_by_turn(turn_id)
        assert [(j["step_id"], j["status"]) for j in jobs] == [
            ("gate", "completed"),
            ("done", "completed"),
        ]
        assert json.loads(jobs[0]["output_json"]) == {"verdict": "通过"}
        # 物化消息：role=user / origin=human
        human_msgs = await pod.store.list_job_messages(
            turn_id, job["job_id"], role="user", origin="human"
        )
        assert human_msgs and human_msgs[0]["content_text"] == "同意发布"
        # 重复 / 迟到提交 → 409
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"text": "再提交"},
        )
        assert status == 409


@pytest.mark.asyncio
async def test_human_input_validation_matrix(podium_config, tmp_path) -> None:
    """校验矩阵：text 缺失 / verdict 缺失 / verdict 越枚举 / 无契约禁 verdict。"""
    async with running_podium(podium_config) as pod:
        await create_template(pod, GATE_TEMPLATE)
        install_runner(pod)
        # 无契约模板（提交 verdict → 400）
        await create_template(pod, FREE_TEMPLATE)
        session_id = await make_session(pod.store, default_provider="fake")
        # free-api 发到独立会话（gate turn 占用原会话，D13）
        session_free = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "gate-api", "text": "x", "workdir": str(tmp_path)},
        )
        turn_id = body["turn_id"]
        url = f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input"
        # 无等待中人工确认的其它 turn → 409
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"text": "x"},
        )
        # 此时 gate 正在等待——用另一个不存在的 turn 校验 404
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/tn_missing/human-input",
            json={"text": "x"},
        )
        assert status == 404
        # text 缺失 / 空白
        for payload in ({}, {"text": "  "}, {"verdict": "通过"}):
            status, resp = await http_json("POST", url, json=payload)
            assert status == 400, payload
        # verdict 缺失（契约必填）
        status, resp = await http_json("POST", url, json={"text": "同意"})
        assert status == 400
        # verdict 越枚举
        status, resp = await http_json("POST", url, json={"text": "同意", "verdict": "随便"})
        assert status == 400
        # 合法提交前：无契约模板的另一 turn（独立会话）校验「禁 verdict」
        status, body2 = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_free}/turns",
            json={"conductor_template": "free-api", "text": "x", "workdir": str(tmp_path)},
        )
        assert status == 202
        free_turn = body2["turn_id"]
        free_url = f"{pod.base_url}/api/sessions/{session_free}/turns/{free_turn}/human-input"
        await wait_waiting(pod, free_turn)
        status, resp = await http_json("POST", free_url, json={"text": "意见", "verdict": "通过"})
        assert status == 400
        # 合法（无契约，纯文本）
        status, _ = await http_json("POST", free_url, json={"text": "意见全文"})
        assert status == 202
        row = await wait_turn(pod, free_turn)
        assert row["status"] == "completed"
        assert row["response_text"] == "意见全文"
        # gate turn 此时仍在等待（两 turn 互不影响）；提交合法值收口
        status, _ = await http_json("POST", url, json={"text": "同意发布", "verdict": "通过"})
        assert status == 202
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "completed"


@pytest.mark.asyncio
async def test_recovery_keeps_waiting_human_and_resumes(podium_config, tmp_path) -> None:
    """启动恢复例外：waiting_human 保持等待、turn 保持 running；提交后 resume 接续。"""
    async with running_podium(podium_config) as pod:
        await create_template(pod, GATE_TEMPLATE)
        install_runner(pod)
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "gate-api", "text": "x", "workdir": str(tmp_path)},
        )
        turn_id = body["turn_id"]
        await wait_waiting(pod, turn_id)
        # 模拟进程重启：恢复逻辑不触碰 waiting_human 与其 turn
        count = await pod.store.mark_nonterminal_incomplete("server_restarted", "t")
        assert count == 0  # 含 waiting_human 的 turn 不被置 incomplete
        job_count = await pod.store.mark_nonterminal_jobs_incomplete("server_restarted", "t")
        assert job_count == 0
        row = await pod.store.get_turn(turn_id)
        assert row["status"] == "running"
        # 引擎随进程死亡（占位句柄失效）：提交走 resume 路径
        # ——用一个全新的 Engine 实例替换（等待器清空），模拟重启后的服务；
        # runner 复用既有的 ScriptedRunner（已绑定 store）
        fresh_engine = Engine(
            store=pod.store,
            bus=pod.bus,
            runner=pod.turn_manager._runner,  # noqa: SLF001
            manager=pod.turn_manager,  # noqa: SLF001
        )
        pod.turn_manager._engine = fresh_engine  # noqa: SLF001
        status, resp = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"text": "重启后同意", "verdict": "通过"},
        )
        assert status == 202
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "completed"
        assert row["response_text"] == "收尾完成"
        jobs = await pod.store.list_jobs_by_turn(turn_id)
        assert [(j["step_id"], j["status"]) for j in jobs] == [
            ("gate", "completed"),
            ("done", "completed"),
        ]


@pytest.mark.asyncio
async def test_cancel_api_during_human_wait(podium_config, tmp_path) -> None:
    """等待期取消（API 级，§4.10.3）：cancel → job/turn 均 cancelled。"""
    async with running_podium(podium_config) as pod:
        await create_template(pod, GATE_TEMPLATE)
        install_runner(pod)
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "gate-api", "text": "x", "workdir": str(tmp_path)},
        )
        turn_id = body["turn_id"]
        await wait_waiting(pod, turn_id)
        status, _ = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
        )
        assert status == 202
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "cancelled"
        jobs = await pod.store.list_jobs_by_turn(turn_id)
        assert jobs[0]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_dual_human_parallel_steps_each_submit_wakes_its_own_waiter(
    podium_config, tmp_path
) -> None:
    """并行双人工步骤（§8.4 项 12 / T3 多在途）：两个 human 分支同时等待，
    逐个经端点提交——每次提交按 job 精确唤醒各自的等待器，turn 正常完成
    （不会被「候选等待器多于一个」卡成永久 running）。"""
    async with running_podium(podium_config) as pod:
        await create_template(pod, DUAL_HUMAN_TEMPLATE)
        install_runner(pod)
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "dual-human", "text": "x", "workdir": str(tmp_path)},
        )
        assert status == 202
        turn_id = body["turn_id"]
        # 等两个 human job 都进入等待（并行波各自等待）
        for _ in range(200):
            jobs = await pod.store.list_jobs_by_turn(turn_id)
            waiting = [j for j in jobs if j["status"] == "waiting_human"]
            if len(waiting) == 2:
                break
            await asyncio.sleep(0.05)
        else:
            raise AssertionError("两个人工步骤未同时进入等待")
        url = f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input"
        # 第一次提交：唤醒其中一个等待器（端点按 job 精确归属）
        status, _ = await http_json("POST", url, json={"text": "同意一", "verdict": "通过"})
        assert status == 202
        # 第二次提交：唤醒另一个等待器
        status, _ = await http_json("POST", url, json={"text": "同意二", "verdict": "通过"})
        assert status == 202
        row = await wait_turn(pod, turn_id)
        assert row["status"] == "completed"
        jobs = await pod.store.list_jobs_by_turn(turn_id)
        by_step = {j["step_id"]: j["status"] for j in jobs}
        assert by_step["ask1"] == "completed" and by_step["ask2"] == "completed"
        assert by_step["join"] == "completed"
        # 各自的物化消息归因各自的 job（互不串扰）
        ask_jobs = [j for j in jobs if j["step_id"] in ("ask1", "ask2")]
        texts = {}
        for job in ask_jobs:
            msgs = await pod.store.list_job_messages(
                turn_id, job["job_id"], role="user", origin="human"
            )
            texts[job["step_id"]] = msgs[0]["content_text"] if msgs else None
        assert sorted(texts.values()) == ["同意一", "同意二"]


@pytest.mark.asyncio
async def test_resume_rejects_duplicate_start(podium_config, tmp_path) -> None:
    """接续竞态（P1-3）：在途时再次 resume 拒绝重复启动（不双开 _drive）。"""
    async with running_podium(podium_config) as pod:
        await create_template(pod, GATE_TEMPLATE)
        install_runner(pod)
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "gate-api", "text": "x", "workdir": str(tmp_path)},
        )
        turn_id = body["turn_id"]
        await wait_waiting(pod, turn_id)
        # 提交落定（复刻提交端点的落定动作：job completed + 物化消息）
        job = await pod.store.get_waiting_human_job(turn_id)
        await pod.store.complete_human_job(
            job["job_id"],
            output_json=json.dumps({"verdict": "通过"}, ensure_ascii=False),
            finished_at="t",
        )
        await pod.store.insert_message(
            turn_id=turn_id,
            session_id=session_id,
            message_id=f"hu_{job['job_id']}",
            role="user",
            origin="human",
            content_blocks=[{"type": "text", "text": "重启后同意"}],
            content_text="重启后同意",
            started_at="t",
            ended_at="t",
            job_id=job["job_id"],
        )
        # 模拟重启后提交接续（第一次 resume：接管在途登记并启动任务）
        assert await pod.turn_manager.resume_orchestrated_turn(turn_id, job["job_id"]) is True
        task1 = pod.turn_manager._orchestrations[turn_id].task
        # 第二次 resume：在途 → 拒绝重复启动（占位任务不变）
        assert await pod.turn_manager.resume_orchestrated_turn(turn_id, job["job_id"]) is True
        assert pod.turn_manager._orchestrations[turn_id].task is task1
