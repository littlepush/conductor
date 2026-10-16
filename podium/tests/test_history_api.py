"""历史归一化接线测试（设计文档 §7.2 / §10 S3）：WS 事件流 → 聚合落库 → 历史接口。

链路：/ws/baton 喂真实事件流（含 message_chunk / message_end / tool_call /
turn_finished）→ 聚合器闭合落库 → messages / tool_calls 接口逐字断言。

覆盖：
- 用户示例逐字（"现在"+"时间"+"是"+"2026-10-16" → text == "现在时间是2026-10-16"，
  started_at / ended_at 正确），user prompt 在首位；
- user 回显：origin=podium 与 origin=agent 的 user 消息并存（P5）；
- tool_call 快照经事件覆盖写（?include=raw 开关联动 S2 接口）；
- 进程退出兜底冲刷：未闭合消息 ended_at = null。
"""

import asyncio
import json
import os
from dataclasses import replace
from pathlib import Path

import aiohttp
import pytest

from conftest import make_session, running_podium, wait_turn_terminal

FAKE_BATON = Path(__file__).parent / "fake_baton.py"
WORKDIR = os.getcwd()


def ts(ms: int) -> str:
    return f"2026-10-16T08:30:{ms // 1000:02d}.{ms % 1000:03d}Z"


def chunk_event(event_id: str, message_id: str, role: str, text: str, ms: int) -> dict:
    return {
        "frame": "event",
        "protocol": 1,
        "event": "message_chunk",
        "event_id": event_id,
        "ts": ts(ms),
        "baton_instance": "baton@test/000001",
        "session_id": "cs_x",
        "provider": "fake",
        "data": {
            "message_id": message_id,
            "role": role,
            "block_index": 0,
            "content": {"type": "text", "text": text},
            "synthetic_message_id": False,
        },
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


async def send_event(ws, event: dict) -> None:
    await ws.send_str(json.dumps(event))


async def close_ws(ws_session) -> None:
    ws, session = ws_session
    await ws.close()
    await session.close()


async def feed_user_example(pod, session_id: str, ctx):
    """喂用户示例流：session_started → 四分片 → 回显 user → message_end →
    turn_finished（SSE 式分片 + role 切换 + 显式闭合全触发）。"""
    ws_session = await open_ws_and_attach(pod, session_id, ctx)
    ws = ws_session[0]
    # attach_ack 之后 server 会在 session_started 时下发 prompt；先吞掉 prompt 帧
    await send_event(
        ws,
        {
            "frame": "event",
            "protocol": 1,
            "event": "session_started",
            "event_id": "ev_start",
            "ts": ts(1000),
            "session_id": session_id,
            "provider": "fake",
            "data": {"agent_session_id": "sess_p1"},
        },
    )
    prompt = await asyncio.wait_for(ws.receive(), timeout=5)
    assert json.loads(prompt.data)["cmd"] == "prompt"
    # 用户示例：四个分片（SSE 式）
    for i, text in enumerate(("现在", "时间", "是", "2026-10-16")):
        await send_event(ws, chunk_event(f"ev_c{i}", "m1", "assistant", text, ms=2000 + i * 100))
    # user 回显（baton 合成新 message_id 上报）：role=user、origin=agent
    await send_event(ws, chunk_event("ev_echo", "m_echo", "user", "现在时间是什么", ms=2500))
    # 显式闭合回显行
    await send_event(
        ws,
        {
            "frame": "event",
            "protocol": 1,
            "event": "message_end",
            "event_id": "ev_end",
            "ts": ts(2600),
            "session_id": session_id,
            "provider": "fake",
            "data": {},
        },
    )
    # tool_call 快照
    await send_event(
        ws,
        {
            "frame": "event",
            "protocol": 1,
            "event": "tool_call",
            "event_id": "ev_tool",
            "ts": ts(2700),
            "session_id": session_id,
            "provider": "fake",
            "data": {
                "tool_call_id": "t1",
                "title": "读取 README",
                "name": "Read",
                "kind": "read",
                "action": "read_file",
                "targets": [f"{WORKDIR}/README.md"],
                "status": "completed",
                "background": False,
                "content": None,
                "locations": None,
                "raw": {"rawInput": {"file_path": f"{WORKDIR}/README.md"}, "rawOutput": None},
            },
        },
    )
    # turn_finished：冲刷 m1（ended_at = 其 ts）
    await send_event(
        ws,
        {
            "frame": "event",
            "protocol": 1,
            "event": "turn_finished",
            "event_id": "ev_finish",
            "ts": ts(3000),
            "session_id": session_id,
            "provider": "fake",
            "data": {"stop_reason": "end_turn", "duration_ms": 2000, "usage": None},
        },
    )
    await close_ws(ws_session)


@pytest.mark.asyncio
async def test_history_user_example_verbatim(podium_config) -> None:
    """用户示例逐字：GET messages 返回拼接完整字符串 + 开始/结束时间；
    user prompt 在首位；user 回显并存；tool_call 快照与 raw 开关。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR, default_provider="fake")
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "现在时间是什么"}],
        )
        await feed_user_example(pod, session_id, ctx)
        turn_id = ctx.turn_id
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/messages"
            ) as resp:
                assert resp.status == 200
                body = await resp.json()
            items = body["items"]
            assert body["total"] == 3
            # user prompt 在首位（origin=podium，发布时同步落库）
            assert items[0]["role"] == "user"
            assert items[0]["origin"] == "podium"
            assert items[0]["text"] == "现在时间是什么"
            assert items[0]["synthetic_message_id"] is False
            assert items[0]["content"] == [{"type": "text", "text": "现在时间是什么"}]
            # agent 聚合行：用户示例逐字断言
            assistant = items[1]
            assert assistant["message_id"] == "m1"
            assert assistant["role"] == "assistant"
            assert assistant["origin"] == "agent"
            assert assistant["text"] == "现在时间是2026-10-16"
            assert assistant["content"] == [{"type": "text", "text": "现在时间是2026-10-16"}]
            assert assistant["started_at"] == ts(2000)
            # 闭合触发者 = 回显 user chunk（键切换），ended_at = 其 ts（§7.2）
            assert assistant["ended_at"] == ts(2500)
            # user 回显并存（P5：不做删除去重，origin 区分）
            echo = items[2]
            assert echo["role"] == "user"
            assert echo["origin"] == "agent"
            assert echo["message_id"] == "m_echo"
            assert echo["text"] == "现在时间是什么"
            assert echo["ended_at"] == ts(2600)  # message_end 闭合
            # 工具调用快照 + raw 开关
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/tool_calls"
            ) as resp:
                item = (await resp.json())["items"][0]
                assert item["tool_call_id"] == "t1"
                assert item["action"] == "read_file"
                assert item["status"] == "completed"
                assert "raw" not in item
                assert item["targets"] == [f"{WORKDIR}/README.md"]
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/tool_calls?include=raw"
            ) as resp:
                item = (await resp.json())["items"][0]
                assert item["raw"]["rawInput"] == {"file_path": f"{WORKDIR}/README.md"}


@pytest.mark.asyncio
async def test_history_messages_paging(podium_config) -> None:
    """messages 接口分页（clara S2 提示）：limit / offset + total。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        turn_id = ctx.turn_id
        # 造 3 条消息（user 已有 1 条 + 2 条 agent）
        for i in range(2):
            await pod.store.insert_message(
                turn_id=turn_id,
                session_id=session_id,
                message_id=f"m{i}",
                role="assistant",
                origin="agent",
                content_blocks=[{"type": "text", "text": f"回答{i}"}],
                content_text=f"回答{i}",
                started_at=ts(1000 + i),
                ended_at=ts(1000 + i),
            )
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/messages?limit=2"
            ) as resp:
                body = await resp.json()
                assert body["total"] == 3
                assert len(body["items"]) == 2
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/messages"
                "?limit=2&offset=2"
            ) as resp:
                body = await resp.json()
                assert len(body["items"]) == 1
                assert body["items"][0]["message_id"] == "m1"


@pytest.mark.asyncio
async def test_history_flush_on_process_exit(podium_config) -> None:
    """进程退出兜底冲刷：未闭合消息落库且 ended_at = null，消息不丢。"""
    os.environ["FAKE_SLEEP"] = "3"
    config = replace(podium_config, baton_exec=str(FAKE_BATON))
    try:
        async with running_podium(config) as pod:
            session_id = await make_session(
                pod.store, default_workdir=WORKDIR, default_provider="fake"
            )
            ctx = await pod.turn_manager.publish_turn(
                session_id=session_id,
                provider="fake",
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "hi"}],
            )
            turn_id = ctx.turn_id
            ws_session = await open_ws_and_attach(pod, session_id, ctx)
            ws = ws_session[0]
            # 只喂 chunk，不喂 session_started / turn_finished；
            # 随后 fake baton 进程退出（sleep 3s）触发兜底冲刷
            await send_event(ws, chunk_event("ev_c0", "m_lost", "assistant", "写到一半", ms=1500))
            await asyncio.wait_for(ctx.task, timeout=20)
            await close_ws(ws_session)
            row = await wait_turn_terminal(pod.store, turn_id)
            assert row["status"] == "incomplete"  # exit 0 无 turn_finished
            async with (
                aiohttp.ClientSession() as session,
                session.get(
                    f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/messages"
                ) as resp,
            ):
                items = (await resp.json())["items"]
            texts = [item["text"] for item in items if item["origin"] == "agent"]
            assert texts == ["写到一半"]  # 兜底冲刷：消息不丢
            lost = next(item for item in items if item["origin"] == "agent")
            assert lost["ended_at"] is None  # 未闭合
            assert lost["started_at"] == ts(1500)
    finally:
        os.environ.pop("FAKE_SLEEP", None)
