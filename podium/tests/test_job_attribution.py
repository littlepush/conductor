"""隐式 `_main` job 与归因测试（WBS C1 新增行为）。

覆盖：简单 turn 产生一条隐式 `_main` job 行（kind=step、conversation 为
NULL、prompt_json 存原文）；messages（user prompt 与聚合闭合的 agent 消息）
与 events 全部按该 job 的 job_id 归因；启动恢复把非终态 job 置 incomplete；
attach 校验比对当前在途 job 的 provider；格式修复重跑的执行框架（同 job
重跑不新增行、format_retry_count 递增）。
"""

from __future__ import annotations

import asyncio
import json

import aiohttp
import pytest

from conftest import make_session, running_podium
from podium.conductor.jobs import JobOutcome
from podium.internal import baton_ws
from podium.turn_manager import ActiveTurn

FAKE_BATON = __import__("pathlib").Path(__file__).parent / "fake_baton.py"


def fake_config(podium_config):
    from dataclasses import replace as dc_replace

    return dc_replace(podium_config, baton_exec=str(FAKE_BATON))


def ts(ms: int) -> str:
    return f"2026-10-16T08:30:{ms // 1000:02d}.{ms % 1000:03d}Z"


def make_event(event_id: str, event: str, ms: int, data: dict) -> dict:
    return {
        "frame": "event",
        "protocol": 1,
        "event": event,
        "event_id": event_id,
        "ts": ts(ms),
        "baton_instance": "baton@test/000001",
        "session_id": "cs_x",
        "provider": "fake",
        "data": data,
    }


async def open_ws_and_attach(pod, session_id: str, ctx):
    """以令牌连 /ws/baton 并完成 attach，返回 (ws, client_session)。"""
    session = aiohttp.ClientSession()
    ws = await session.ws_connect(
        f"ws://127.0.0.1:{pod.port}/ws/baton",
        headers={"Authorization": f"Bearer {ctx.token}"},
    )
    frame = {
        "frame": "attach",
        "protocol": 1,
        "baton_instance": "baton@test/000001",
        "baton_version": "1.0.0",
        "session_id": session_id,
        "provider": ctx.provider,
    }
    await ws.send_str(json.dumps(frame))
    reply = await asyncio.wait_for(ws.receive(), timeout=5)
    assert reply.type == aiohttp.WSMsgType.TEXT
    assert json.loads(reply.data)["cmd"] == "attach_ack"
    return ws, session


async def feed_message_stream(pod, session_id: str, ctx) -> None:
    """经 /ws/baton 喂一段消息流：session_started → 两个 assistant 分片 →
    message_end → turn_finished（聚合闭合 + 先行置态全触发）。"""
    ws, session = await open_ws_and_attach(pod, session_id, ctx)
    try:
        await ws.send_str(
            json.dumps(
                make_event(
                    "ev_start",
                    "session_started",
                    1000,
                    {"agent_session_id": "sess_p1"},
                )
            )
        )
        prompt = await asyncio.wait_for(ws.receive(), timeout=5)
        assert json.loads(prompt.data)["cmd"] == "prompt"
        for i, text in enumerate(("答案", "全文")):
            await ws.send_str(
                json.dumps(
                    make_event(
                        f"ev_c{i}",
                        "message_chunk",
                        2000 + i * 100,
                        {
                            "message_id": "m1",
                            "role": "assistant",
                            "block_index": 0,
                            "content": {"type": "text", "text": text},
                            "synthetic_message_id": False,
                        },
                    )
                )
            )
        await ws.send_str(
            json.dumps(
                make_event("ev_end", "message_end", 2300, {}),
            )
        )
        await ws.send_str(
            json.dumps(
                make_event(
                    "ev_finish",
                    "turn_finished",
                    2400,
                    {"stop_reason": "end_turn", "duration_ms": 1400, "usage": None},
                )
            )
        )
    finally:
        await ws.close()
        await session.close()


@pytest.mark.asyncio
async def test_simple_turn_creates_main_job_with_attribution(podium_config) -> None:
    """简单 turn：一条隐式 _main job 行；messages / events 全部归因到它。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        await feed_message_stream(pod, session_id, ctx)
        # 隐式 job 行：形态（执行未 spawn，状态由启动恢复或对账负责，此处不断言）
        job = await pod.store.get_job(ctx.job_id)
        assert job is not None
        assert job["kind"] == "step"
        assert job["step_id"] == "_main"
        assert job["iteration"] == 1
        assert job["seq"] == 1
        assert job["provider"] == "fake"
        assert job["agent"] is None
        assert job["workdir"] == "/tmp/x"
        assert job["conversation"] is None
        assert job["agent_session_id"] == "sess_p1"
        assert job["baton_instance"] == "baton@test/000001"
        assert json.loads(job["prompt_json"]) == [{"type": "text", "text": "hi"}]
        # 该 turn 只有这一条 job
        jobs = await pod.store.list_jobs_by_turn(ctx.turn_id)
        assert len(jobs) == 1
        assert jobs[0]["job_id"] == ctx.job_id
        # messages：user prompt 与聚合闭合的 agent 消息都归因到 _main job
        messages, total = await pod.store.list_messages_by_turn(ctx.turn_id, 50, 0)
        assert total >= 2
        assert {m["role"] for m in messages} >= {"user", "assistant"}
        assert all(m["job_id"] == ctx.job_id for m in messages)
        # events：全部归因到 _main job
        events = await pod.store.get_events(ctx.turn_id)
        assert events
        assert all(e["job_id"] == ctx.job_id for e in events)
        # turn_finished 的用量 / 时长同步到 job 行
        job = await pod.store.get_job(ctx.job_id)
        assert job["stop_reason"] == "end_turn"
        assert job["duration_ms"] == 1400


@pytest.mark.asyncio
async def test_spawn_failure_marks_job_failed(podium_config) -> None:
    """spawn 失败：隐式 job 行与 turn 同步落 failed（spawn_failed）。"""
    from dataclasses import replace as dc_replace

    config = dc_replace(podium_config, baton_exec="/nonexistent/baton")
    async with running_podium(config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.publish_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        await asyncio.wait_for(ctx.task, timeout=10)
        job = await pod.store.get_job(ctx.job_id)
        assert job["status"] == "failed"
        assert job["error_code"] == "spawn_failed"
        assert job["finished_at"] is not None
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["status"] == "failed"


@pytest.mark.asyncio
async def test_startup_recovery_marks_nonterminal_jobs_incomplete(podium_config) -> None:
    """启动恢复：非终态 job 与 turn 一并置 incomplete（server_restarted）。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        count = await pod.turn_manager.recover_on_startup()
        assert count == 1
        job = await pod.store.get_job(ctx.job_id)
        assert job["status"] == "incomplete"
        assert job["error_code"] == "server_restarted"
        assert job["finished_at"] is not None


@pytest.mark.asyncio
async def test_attach_provider_must_match_current_job(podium_config) -> None:
    """attach 校验：provider 与当前在途 job 不一致被拒；一致通过。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        frame = {
            "frame": "attach",
            "protocol": 1,
            "session_id": session_id,
            "provider": "fake",
            "baton_instance": "baton@test/000001",
        }
        # 简单 turn：job provider == turn provider，等价现状（通过）
        assert await baton_ws._validate_attach(pod.store, ctx, frame) is None
        # 在途 job 换了 provider（编排场景的前提）：不一致被拒
        mismatched = ActiveTurn(
            turn_id=ctx.turn_id,
            session_id=session_id,
            provider="fake",
            agent=None,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
            token="t",
            created_at="2026-10-17T00:00:00.000Z",
            job_id="jb_test",
            job_provider="other",
        )
        problem = await baton_ws._validate_attach(pod.store, mismatched, frame)
        assert problem is not None and "provider" in problem


@pytest.mark.asyncio
async def test_format_retry_framework_reruns_same_job(podium_config, monkeypatch) -> None:
    """重跑框架：判定命中 → 同 job 重跑（不新增 job 行，format_retry_count 递增）。"""
    observe = podium_config.home / "observe-retry.jsonl"
    monkeypatch.setenv("FAKE_APPEND_OBSERVE_FILE", str(observe))
    async with running_podium(fake_config(podium_config)) as pod:
        session_id = await make_session(pod.store)
        state = {"allowed": 1}

        async def decide(ctx) -> bool:
            if state["allowed"] > 0:
                state["allowed"] -= 1
                return True
            return False

        pod.turn_manager._runner.retry_decider = decide  # noqa: SLF001 - 单元测试布线
        # 监听 update_job 调用：started_at 只允许写一次（首次开始时间，重跑不覆盖）
        update_calls: list[dict] = []
        original_update_job = pod.store.update_job

        async def spy_update_job(job_id, **fields):
            update_calls.append(fields)
            await original_update_job(job_id, **fields)

        pod.store.update_job = spy_update_job  # noqa: SLF001 - 单元测试布线
        ctx = await pod.turn_manager.publish_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        assert ctx.task is not None
        await asyncio.wait_for(ctx.task, timeout=15)
        # 只有一条 job 行：重跑是同一个 job 的再次执行
        jobs = await pod.store.list_jobs_by_turn(ctx.turn_id)
        assert len(jobs) == 1
        job = jobs[0]
        assert job["job_id"] == ctx.job_id
        assert job["format_retry_count"] == 1
        assert job["started_at"] is not None
        # started_at 只在首轮写入（重跑不覆盖，取首次开始时间）
        assert sum("started_at" in fields for fields in update_calls) == 1
        # spawn 确实发生了两次（追加式观测文件每 spawn 一行）
        assert observe.exists()
        assert len(observe.read_text(encoding="utf-8").splitlines()) == 2


@pytest.mark.asyncio
async def test_rerun_resets_mutable_execution_state(podium_config) -> None:
    """重跑前重置可变执行态：第二轮 reconcile 不读上一轮遗留的 stop_reason。

    用桩替换 _execute_once：桩在进入时记录 ctx 的执行态（应已被重置），
    返回前注入上一轮的执行态残留（stop_reason / process / baton_instance）。
    """
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        runner = pod.turn_manager._runner  # noqa: SLF001 - 单元测试布线
        observed: list[dict] = []

        class _FakeProc:
            returncode = None

        async def fake_execute_once(ctx):
            observed.append(
                {
                    "stop_reason": ctx.stop_reason,
                    "process": ctx.process,
                    "baton_instance": ctx.baton_instance,
                }
            )
            # 模拟一轮执行留下的可变执行态
            ctx.stop_reason = "end_turn"
            ctx.process = _FakeProc()
            ctx.baton_instance = "baton@test/round"
            if len(observed) == 1:
                return JobOutcome(status="completed", exit_code=0)
            return JobOutcome(status="incomplete")

        runner._execute_once = fake_execute_once  # noqa: SLF001 - 单元测试布线
        state = {"allowed": 1}

        async def decide(ctx) -> bool:
            if state["allowed"] > 0:
                state["allowed"] -= 1
                return True
            return False

        runner.retry_decider = decide
        ctx = await pod.turn_manager.publish_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        assert ctx.task is not None
        await asyncio.wait_for(ctx.task, timeout=10)
        # 第一轮进入时无遗留；第二轮进入时 stop_reason / process / baton_instance
        # 均已被重置（否则第二轮 reconcile 会误判为 end_turn → completed）
        assert observed[0] == {"stop_reason": None, "process": None, "baton_instance": None}
        assert observed[1] == {"stop_reason": None, "process": None, "baton_instance": None}
        # 第二轮的对账结果独立生效（turn 落 incomplete，而非误判为 completed）
        job = await pod.store.get_job(ctx.job_id)
        assert job is not None
        assert job["format_retry_count"] == 1
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["status"] == "incomplete"
