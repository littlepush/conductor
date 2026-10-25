"""pause 等待的端到端测试（WBS P3；设计文档 §4.4）。

覆盖：等待期的 API 状态断言（turn running、job waiting_human + wait_kind
+ waiting_request 全文）、提交应答（choice 校验、提交返回 status=running、
答案透传给 agent、agent 继续执行）、等待期取消、等待期超时、提交与取消
并发、agent 等待中自行收尾、重启按 wait_kind 分流（declared 保持等待、
agent_question 置 incomplete）。

断言口径与编排 e2e 一致：turn 终态 / jobs 序列一律走 HTTP API。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import aiohttp
import pytest

from conftest import make_session, running_podium

E2E_DIR = Path(__file__).parent
FAKE_BATON_WS = E2E_DIR / "fake_baton_ws.py"

QUESTION_REQUEST = {
    "request_id": "hr_1",
    "kind": "question",
    "title": "请确认数据库类型",
    "description": "PostgreSQL 还是 MySQL",
    "options": ["PostgreSQL", "MySQL"],
}

PAUSE_PIPELINE = {
    "name": "pause-pipeline",
    "entry": "ask",
    "steps": {
        "ask": {
            "provider": "fake",
            "config": "先问再答",
            "on_human_request": "pause",
        },
        "next": {"provider": "fake", "config": "继续做事"},
    },
    "transitions": [
        {"from": "ask", "when": {"status": "completed"}, "to": "next"},
        {"from": "next", "when": {"status": "completed"}, "to": None},
    ],
}

# 步骤级超时的模板：ask 步骤 2 秒到点被取消，转移按 status=cancelled 路由
STEP_TIMEOUT_TEMPLATE = {
    **PAUSE_PIPELINE,
    "steps": {
        **PAUSE_PIPELINE["steps"],
        "ask": {**PAUSE_PIPELINE["steps"]["ask"], "timeout_seconds": 2},
    },
    "transitions": [
        {"from": "ask", "when": {"status": "cancelled"}, "to": "next"},
        {"from": "next", "when": {"status": "completed"}, "to": None},
    ],
}


def orch_config(podium_config):
    from dataclasses import replace

    return replace(podium_config, baton_exec=str(FAKE_BATON_WS))


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        return resp.status, await resp.json()


async def create_template(pod, body: dict) -> None:
    status, resp = await http_json("POST", f"{pod.base_url}/api/templates", json=body)
    assert status == 201, resp


async def publish(pod, session_id: str, workdir: Path, template: str) -> str:
    status, body = await http_json(
        "POST",
        f"{pod.base_url}/api/sessions/{session_id}/turns",
        json={
            "conductor_template": template,
            "text": "请推进本次任务",
            "workdir": str(workdir),
        },
    )
    assert status == 202, body
    return body["turn_id"]


async def get_turn_detail(pod, session_id: str, turn_id: str) -> dict:
    status, detail = await http_json(
        "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}"
    )
    assert status == 200
    return detail


async def get_jobs(pod, session_id: str, turn_id: str) -> list[dict]:
    status, body = await http_json(
        "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs"
    )
    assert status == 200
    return body["items"]


async def wait_job_status(
    pod, session_id: str, turn_id: str, status: str, timeout: float = 20.0
) -> dict:
    """轮询 job 列表直到某个 job 到达指定状态。"""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        jobs = await get_jobs(pod, session_id, turn_id)
        for job in jobs:
            if job["status"] == status:
                return job
        await asyncio.sleep(0.1)
    raise AssertionError(f"turn {turn_id} 的 job 未在 {timeout}s 内进入 {status}")


async def wait_turn_terminal(pod, session_id: str, turn_id: str, timeout: float = 30.0) -> dict:
    """轮询 turn 详情（HTTP API）直到终态，返回详情。"""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        detail = await get_turn_detail(pod, session_id, turn_id)
        if detail["status"] not in ("pending", "running"):
            return detail
        await asyncio.sleep(0.1)
    raise AssertionError(f"turn {turn_id} 未在 {timeout}s 内进入终态")


def write_scripts(script_dir: Path, scripts: dict[str, dict]) -> None:
    script_dir.mkdir(parents=True, exist_ok=True)
    for slot, spec in scripts.items():
        (script_dir / f"{slot}.json").write_text(
            json.dumps({"rounds": spec}, ensure_ascii=False), encoding="utf-8"
        )


@pytest.mark.asyncio
async def test_pause_wait_then_answer_continues(podium_config, tmp_path) -> None:
    """pause 全流程：等待期的 API 状态 → 提交应答 → 答案透传 → agent 继续执行
    → job 完成 → 流程照常推进到下一个步骤。

    等待期断言：turn 保持 running（stop_reason 为空）、job 是 waiting_human
    且带 wait_kind 与 waiting_request 全文、会话被占用（新 turn 入队 202 queued）。
    """
    script_dir = tmp_path / "orch-scripts"
    resolve_dir = tmp_path / "resolves"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["拿到答案了"],
                }
            ],
            "next": [{"texts": ["继续做完了"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(
        podium_config,
        spawn_env={
            "ORCH_SCRIPT_DIR": str(script_dir),
            "ORCH_RESOLVE_DIR": str(resolve_dir),
        },
    ) as pod:
        await create_template(pod, PAUSE_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        # 等待期：job 进入 waiting_human
        job = await wait_job_status(pod, session_id, turn_id, "waiting_human")
        assert job["step_id"] == "ask"
        assert job["wait_kind"] == "agent_question"
        # 问题原文与选项完整（客户端据此渲染提问界面）
        assert job["waiting_request"] == {
            "kind": "question",
            "title": "请确认数据库类型",
            "description": "PostgreSQL 还是 MySQL",
            "options": ["PostgreSQL", "MySQL"],
        }
        # turn 保持 running（等待不算退出）、stop_reason 为空
        detail = await get_turn_detail(pod, session_id, turn_id)
        assert detail["status"] == "running"
        assert detail["stop_reason"] is None
        assert detail["wait_kind"] == "agent_question"
        assert detail["waiting_request"]["title"] == "请确认数据库类型"
        # 会话被占用：发起新 turn 改为入队（202 queued，§4.9 破坏性变更：
        # 原 409）；排队项随后撤销，保持本用例只跟踪原编排 turn
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "pause-pipeline", "text": "x", "workdir": str(tmp_path)},
        )
        assert status == 202
        assert body["status"] == "queued"
        # 撤销（204 无响应体，单独发请求避免 JSON 解码）
        async with (
            aiohttp.ClientSession() as client,
            client.delete(
                f"{pod.base_url}/api/sessions/{session_id}/queue/{body['queue_id']}"
            ) as resp,
        ):
            assert resp.status == 204
        # 提交应答：choice 不在选项里 → 400
        status, _ = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"choice": "SQLite"},
        )
        assert status == 400
        # 提交应答：choice 合法 → 202，job 回到运行中
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"choice": "PostgreSQL", "text": "用 PostgreSQL"},
        )
        assert status == 202
        assert body["job_id"] == job["job_id"]
        assert body["status"] == "running"
        # 答案透传给 agent（baton 记下决定命令）
        resolve_file = resolve_dir / "ask.resolve.json"
        for _ in range(100):
            if resolve_file.exists():
                break
            await asyncio.sleep(0.1)
        else:
            raise AssertionError("回答决定未送达 baton")
        frame = json.loads(resolve_file.read_text(encoding="utf-8"))
        assert frame["cmd"] == "human_request_resolve"
        assert frame["action"] == "answer"
        assert frame["choice"] == "PostgreSQL"
        assert frame["text"] == "用 PostgreSQL"
        assert frame["request_id"] == "hr_1"
        # agent 继续执行 → job 完成 → 流程推进到下一个步骤
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed"
        assert detail["response"] == "继续做完了"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]
        assert [j["status"] for j in jobs] == ["completed", "completed"]
        # 答案不物化成 origin=human 消息（答案只给这个 agent）
        status, msgs = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/messages"
        )
        assert status == 200
        assert [m["origin"] for m in msgs["items"]] == ["podium", "agent", "agent"]


@pytest.mark.asyncio
async def test_pause_wait_choice_validation_matrix(podium_config, tmp_path) -> None:
    """提交校验矩阵：choice 缺失 / 空白 / 不在选项里 → 400；text 可选。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["拿到答案了"],
                }
            ],
            "next": [{"texts": ["继续做完了"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, PAUSE_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        await wait_job_status(pod, session_id, turn_id, "waiting_human")
        url = f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input"
        # choice 缺失 / 空白 / 不在选项里 → 400
        for payload in ({}, {"choice": "  "}, {"choice": "SQLite"}, {"text": "随便写"}):
            status, _ = await http_json("POST", url, json=payload)
            assert status == 400, payload
        # text 可选：只给 choice 也成
        status, body = await http_json("POST", url, json={"choice": "MySQL"})
        assert status == 202
        assert body["status"] == "running"
        # 重复提交 → 409（等待已解除）
        status, _ = await http_json("POST", url, json={"choice": "MySQL"})
        assert status == 409
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed"


@pytest.mark.asyncio
async def test_pause_wait_cancel(podium_config, tmp_path) -> None:
    """等待期取消：cancel → baton 退出、job 与 turn 都结束（不悬挂）。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["不该执行"],
                }
            ],
            "next": [{"texts": ["不该执行"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, PAUSE_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        await wait_job_status(pod, session_id, turn_id, "waiting_human")
        status, _ = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
        )
        assert status == 202
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=20)
        assert detail["status"] == "cancelled"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask"]
        # 等待信息随 job 终态清空
        assert jobs[0]["wait_kind"] is None
        assert jobs[0]["waiting_request"] is None


@pytest.mark.asyncio
async def test_pause_wait_turn_timeout(podium_config, tmp_path) -> None:
    """等待期 turn 级超时：到点停止推进，turn failed(turn_timeout)。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["不该执行"],
                }
            ],
            "next": [{"texts": ["不该执行"]}],
        },
    )
    podium_config = orch_config(podium_config)
    template = {**PAUSE_PIPELINE, "timeout_seconds": 2}
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, template)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        await wait_job_status(pod, session_id, turn_id, "waiting_human")
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=20)
        assert detail["status"] == "failed"
        assert detail["error_code"] == "turn_timeout"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask"]
        assert jobs[0]["wait_kind"] is None


@pytest.mark.asyncio
async def test_pause_wait_step_timeout(podium_config, tmp_path) -> None:
    """等待期步骤级超时：到点终止进程，job 结束为 cancelled（转移按状态
    路由），turn 不悬挂。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["不该执行"],
                }
            ],
            "next": [{"texts": ["不该执行"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, STEP_TIMEOUT_TEMPLATE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        await wait_job_status(pod, session_id, turn_id, "waiting_human")
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=20)
        # 步骤超时：job 结束为 cancelled，转移按 status 路由到下一个步骤
        assert detail["status"] == "completed"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]
        assert jobs[0]["status"] == "cancelled"
        # 等待信息随 job 结束清空
        assert jobs[0]["wait_kind"] is None
        assert jobs[0]["waiting_request"] is None


@pytest.mark.asyncio
async def test_pause_wait_step_timeout_with_slow_event_handling(
    podium_config, tmp_path, monkeypatch
) -> None:
    """步骤级超时 + 事件处理被拖慢：job 终态仍是 cancelled，turn 仍是 completed。

    这一条守的是「退出码对账之前要等 baton 的事件流排空」：baton 上报
    turn_finished(cancelled) 之后才退出，进程退出被观测到的时刻，这个事件
    可能还在服务端排队处理。少了等事件排空这一步，stop_reason 会读成空，
    退出码 0 被判成 incomplete，模板里按 cancelled 做的转移不命中，turn
    被记成 failed(no_transition)。

    拖慢的办法是在服务端处理 turn_finished 事件时注入一段可控延迟——真实
    竞态窗口只有十几毫秒，不放大就抓不到。
    """
    from podium.internal import baton_ws

    original_handle_event = baton_ws._handle_event

    async def slow_handle_event(app, conn, ctx, message):
        if message.get("event") == "turn_finished":
            # 模拟机器繁忙时数据库写入变慢
            await asyncio.sleep(0.3)
        return await original_handle_event(app, conn, ctx, message)

    monkeypatch.setattr(baton_ws, "_handle_event", slow_handle_event)

    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["不该执行"],
                }
            ],
            "next": [{"texts": ["不该执行"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, STEP_TIMEOUT_TEMPLATE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        await wait_job_status(pod, session_id, turn_id, "waiting_human")
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=20)
        # 事件处理被拖慢也不影响对账结果：job 仍是 cancelled，转移照常命中
        assert detail["status"] == "completed"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]
        assert jobs[0]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_pause_wait_question_over_limit_terminates(podium_config, tmp_path) -> None:
    """提问次数超限：podium 不再等待，直接下发终止决定——turn 收尾为
    completed + stop_reason=human_request，回复是问题原文。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_repeat": 2,
                    "human_request_decision_timeout": 30,
                    "texts": [],
                    "stop_reason": "cancelled",
                }
            ],
            "next": [{"texts": ["不该执行"]}],
        },
    )
    podium_config = orch_config(podium_config)
    template = {
        **PAUSE_PIPELINE,
        "steps": {
            **PAUSE_PIPELINE["steps"],
            "ask": {**PAUSE_PIPELINE["steps"]["ask"], "max_human_requests": 1},
        },
    }
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, template)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=20)
        assert detail["status"] == "completed"
        assert detail["stop_reason"] == "human_request"
        assert detail["error_code"] is None
        assert detail["response"] == "请确认数据库类型\nPostgreSQL 还是 MySQL"
        # 流程停在提问的步骤（terminate 收尾不做转移评估）
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask"]


@pytest.mark.asyncio
async def test_pause_wait_submit_and_cancel_concurrent(podium_config, tmp_path) -> None:
    """提交与取消并发：两种结果都合法——不会双份落定，也不会悬挂。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_decision_timeout": 30,
                    "texts": ["拿到答案了"],
                }
            ],
            "next": [{"texts": ["继续做完了"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, PAUSE_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        await wait_job_status(pod, session_id, turn_id, "waiting_human")
        url = f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input"
        results = await asyncio.gather(
            http_json("POST", url, json={"choice": "PostgreSQL"}),
            http_json("POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"),
            return_exceptions=True,
        )
        statuses = sorted(result[0] for result in results if not isinstance(result, Exception))
        # 提交与取消各有一个明确结果（202 / 202），或一方已被另一方抢先（409）
        assert statuses[0] in (202, 409)
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=20)
        assert detail["status"] in ("completed", "cancelled")


@pytest.mark.asyncio
async def test_pause_wait_agent_finishes_by_itself(podium_config, tmp_path) -> None:
    """agent 等待中自行收尾：turn_finished 先到 → 等待解除、job 正常收尾；
    迟到的提交返回 409（不会再送回答）。"""
    script_dir = tmp_path / "orch-scripts"
    write_scripts(
        script_dir,
        {
            "ask": [
                {
                    "human_request": QUESTION_REQUEST,
                    "human_request_self_finish": True,
                    "texts": ["我自己收尾了"],
                }
            ],
            "next": [{"texts": ["继续做完了"]}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        await create_template(pod, PAUSE_PIPELINE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "pause-pipeline")
        detail = await wait_turn_terminal(pod, session_id, turn_id, timeout=20)
        assert detail["status"] == "completed"
        assert detail["response"] == "继续做完了"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == ["ask", "next"]
        assert jobs[0]["wait_kind"] is None
        assert jobs[0]["waiting_request"] is None
        # 迟到的提交 → 409（等待已解除）
        status, _ = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/human-input",
            json={"choice": "PostgreSQL"},
        )
        assert status == 409
