"""usage 管道验证（W7 / T8）：turn_finished.usage 新键（input_tokens /
output_tokens / used / size / cost）在既有聚合管道里的键级累加正确性。

管道本身无改动（T7 baton 侧只加键），本文件补验证：

- job 行键级累加：同一 job 连续两次 turn_finished（格式修复重跑的形态——
  重跑不新增 job 行，每次执行各上报一次 usage），第二次的数值键并入
  第一次的既有值，第二次没有的键保留第一次的值；
- TURN 面板数据就绪：简单 turn 一次 turn_finished 后，turn 详情与 job
  详情的 usage 直接带新键（无数据时前端隐藏，服务端如实给 null）。
"""

from __future__ import annotations

import asyncio
import json

import aiohttp
import pytest

from conftest import make_event, make_session, running_podium
from test_baton_ws import attach, close_ws, connect_ws, open_active_turn, send_event


async def send_turn_finished(ws, session_id: str, event_id: str, usage: dict | None) -> None:
    await send_event(
        ws,
        make_event(
            "turn_finished",
            event_id=event_id,
            session_id=session_id,
            stop_reason="end_turn",
            duration_ms=100,
            usage=usage,
        ),
    )


@pytest.mark.asyncio
async def test_turn_finished_usage_merges_key_level_into_job_row(podium_config) -> None:
    """同一 job 两次 turn_finished（重跑形态）：job.usage 键级累加。

    首轮 {input 100, output 40, used 1000, size 2000, cost 0.05}，
    次轮 {input 60, output 30, used 500, size 800}（无 cost 键）——
    期望 {input 160, output 70, used 1500, size 2800, cost 0.05}。
    """
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_turn_finished(
                ws,
                session_id,
                "ev_finish_1",
                {
                    "input_tokens": 100,
                    "output_tokens": 40,
                    "used": 1000,
                    "size": 2000,
                    "cost": 0.05,
                },
            )
            await asyncio.sleep(0.3)
            job_row = await pod.store.get_job(ctx.job_id)
            assert json.loads(job_row["usage_json"]) == {
                "input_tokens": 100,
                "output_tokens": 40,
                "used": 1000,
                "size": 2000,
                "cost": 0.05,
            }
            # 重跑（同 job 行）再报一次：数值键并入既有值，缺的键保留
            await send_turn_finished(
                ws,
                session_id,
                "ev_finish_2",
                {"input_tokens": 60, "output_tokens": 30, "used": 500, "size": 800},
            )
            await asyncio.sleep(0.3)
            job_row = await pod.store.get_job(ctx.job_id)
            assert json.loads(job_row["usage_json"]) == {
                "input_tokens": 160,
                "output_tokens": 70,
                "used": 1500,
                "size": 2800,
                "cost": 0.05,
            }
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_simple_turn_usage_exposed_with_new_keys(podium_config) -> None:
    """简单 turn 的 turn_finished.usage 带新键：turn 详情 / job 详情如实暴露。

    TURN 面板的 tokens in / out 直接读 turn.usage——本用例保证键级数据就绪；
    usage 为 null 时两个详情字段如实为 null（前端据此隐藏两行）。
    """
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_turn_finished(
                ws,
                session_id,
                "ev_finish_1",
                {"input_tokens": 1234, "output_tokens": 567},
            )
            await asyncio.sleep(0.3)
        finally:
            await close_ws(ws_session)
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}"
            ) as resp:
                assert resp.status == 200
                detail = await resp.json()
            # turn.usage 带新键（简单 turn = turn_finished 上报值）
            assert detail["usage"] == {"input_tokens": 1234, "output_tokens": 567}
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/jobs"
            ) as resp:
                assert resp.status == 200
                jobs = (await resp.json())["items"]
            assert jobs[0]["usage"] == {"input_tokens": 1234, "output_tokens": 567}


@pytest.mark.asyncio
async def test_turn_and_job_usage_null_without_usage(podium_config) -> None:
    """agent 未上报 usage（事件无 usage 键）：turn / job 的 usage 如实为 null。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_turn_finished(ws, session_id, "ev_finish_1", None)
            await asyncio.sleep(0.3)
        finally:
            await close_ws(ws_session)
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}"
            ) as resp:
                assert resp.status == 200
                detail = await resp.json()
            assert detail["usage"] is None
