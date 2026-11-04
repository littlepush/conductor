"""History normalization wiring tests (design doc §7.2 / §10 S3): WS event stream -> aggregation persistence -> history endpoints.

Chain: feed a real event stream over /ws/baton (including message_chunk / message_end / tool_call /
turn_finished) -> the aggregator closes and persists -> the messages / tool_calls endpoints are asserted
verbatim.

Covers:
- the user example verbatim ("现在"+"时间"+"是"+"2026-10-16" -> text == "现在时间是2026-10-16",
  started_at / ended_at correct), the user prompt in the first position;
- user echo: user messages with origin=podium and origin=agent coexist (P5);
- tool_call snapshots overwritten by events (?include=raw switch interlocked with the S2 endpoint);
- exit fallback flush: an unclosed message has ended_at = null.
"""

import asyncio
import json
import os
from dataclasses import replace
from pathlib import Path

import aiohttp
import pytest

from conftest import make_session, running_podium, wait_turn_terminal
from podium.store import _fold_event_rows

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
    """Connect to /ws/baton with the token and complete attach; returns (ws, client_session)."""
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
    """Feed the user-example stream: session_started -> four chunks -> user echo -> message_end ->
    turn_finished (SSE-style chunking + role switching + explicit closing all fire)."""
    ws_session = await open_ws_and_attach(pod, session_id, ctx)
    ws = ws_session[0]
    # after attach_ack the server sends down the prompt at session_started; swallow the prompt frame first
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
    # 写确认引入的 ack 帧可能先到，跳过它等目标命令
    while json.loads(prompt.data).get("cmd") == "ack":
        prompt = await asyncio.wait_for(ws.receive(), timeout=5)
    assert json.loads(prompt.data)["cmd"] == "prompt"
    # the user example: four chunks (SSE style)
    for i, text in enumerate(("现在", "时间", "是", "2026-10-16")):
        await send_event(ws, chunk_event(f"ev_c{i}", "m1", "assistant", text, ms=2000 + i * 100))
    # user echo (baton synthesizes a new message_id when reporting): role=user, origin=agent
    await send_event(ws, chunk_event("ev_echo", "m_echo", "user", "现在时间是什么", ms=2500))
    # close the echo row explicitly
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
    # tool_call snapshot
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
    # turn_finished: flushes m1 (ended_at = its ts)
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
    """The user example verbatim: GET messages returns the concatenated full string + start/end times;
    the user prompt in the first position; user echo coexists; tool_call snapshots and the raw switch."""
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
            # the user prompt in the first position (origin=podium, persisted synchronously at publish time)
            assert items[0]["role"] == "user"
            assert items[0]["origin"] == "podium"
            assert items[0]["text"] == "现在时间是什么"
            assert items[0]["synthetic_message_id"] is False
            assert items[0]["content"] == [{"type": "text", "text": "现在时间是什么"}]
            # agent aggregation row: the user example asserted verbatim
            assistant = items[1]
            assert assistant["message_id"] == "m1"
            assert assistant["role"] == "assistant"
            assert assistant["origin"] == "agent"
            assert assistant["text"] == "现在时间是2026-10-16"
            assert assistant["content"] == [{"type": "text", "text": "现在时间是2026-10-16"}]
            assert assistant["started_at"] == ts(2000)
            # the closing trigger is the echo user chunk (key switch), ended_at = its ts (§7.2)
            assert assistant["ended_at"] == ts(2500)
            # user echo coexists (P5: no delete-dedup, origin distinguishes)
            echo = items[2]
            assert echo["role"] == "user"
            assert echo["origin"] == "agent"
            assert echo["message_id"] == "m_echo"
            assert echo["text"] == "现在时间是什么"
            assert echo["ended_at"] == ts(2600)  # closed by message_end
            # 工具调用只存在于事件流（tool_calls 表已删）：events 端点可重放
            # 出完整快照（含 raw），并带 job / step 归属
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/events"
            ) as resp:
                events = (await resp.json())["items"]
            tool_items = [item for item in events if item["event"] == "tool_call"]
            assert len(tool_items) == 1
            assert tool_items[0]["payload"]["data"]["tool_call_id"] == "t1"
            assert tool_items[0]["payload"]["data"]["action"] == "read_file"
            assert tool_items[0]["payload"]["data"]["status"] == "completed"
            assert tool_items[0]["payload"]["data"]["raw"]["rawInput"] == {
                "file_path": f"{WORKDIR}/README.md"
            }
            assert tool_items[0]["step_id"] == "_main"
            assert tool_items[0]["job_id"] == ctx.job_id
            # podium 自生事件也在流里：user_input 最前
            assert events[0]["event"] == "user_input"
            assert events[0]["payload"]["data"]["text"] == "现在时间是什么"


@pytest.mark.asyncio
async def test_history_events_exclude(podium_config) -> None:
    """events 端点 exclude 过滤（2026-11-04 用户反馈配套）：exclude=message_chunk
    把流式块从翻页里剔掉，其余事件（tool_call / user_input / turn_finished）保留；
    seq 出现空洞是预期，after_seq 游标仍按整页最大 seq 推进。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR, default_provider="fake")
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "现在时间是什么"}],
        )
        # 闭合 chunk 修剪（协议 §6 写确认的存储回收面）之后的现状：已闭合消息
        # 的 chunk 会在 ack 后被删除（正文在聚合消息里），所以 exclude 机制的
        # 断言建立在仍打开的消息上——turn 保持 in-flight，chunk 未闭合、未被
        # 修剪；这也是 exclude 参数的真实使用场景（进行中的 turn 不传 exclude）。
        ws_session = await open_ws_and_attach(pod, session_id, ctx)
        ws = ws_session[0]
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
        for i, text in enumerate(("现在", "时间", "是")):
            await send_event(
                ws, chunk_event(f"ev_c{i}", "m1", "assistant", text, ms=2000 + i * 100)
            )
        await asyncio.sleep(0.2)  # 等批次写库与确认调度
        turn_id = ctx.turn_id
        async with aiohttp.ClientSession() as session:
            # 不带 exclude：流式块全量在列（基线；打开消息的 chunk 未被修剪）
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/events"
            ) as resp:
                assert resp.status == 200
                all_events = (await resp.json())["items"]
            chunk_seqs = [item["seq"] for item in all_events if item["event"] == "message_chunk"]
            assert len(chunk_seqs) == 3

            # 带 exclude=message_chunk：chunk 全部剔除，其余事件一个不少
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/events"
                "?exclude=message_chunk"
            ) as resp:
                assert resp.status == 200
                filtered = (await resp.json())["items"]
            assert all(item["event"] != "message_chunk" for item in filtered)
            expected = [item for item in all_events if item["event"] != "message_chunk"]
            assert [item["event_id"] for item in filtered] == [
                item["event_id"] for item in expected
            ]
            # 其余事件 = user_input / session_started
            assert {item["event"] for item in filtered} >= {"user_input", "session_started"}

            # exclude + after_seq 组合：游标越过首条事件后仍能按整页最大 seq 正常翻页
            first_seq = all_events[0]["seq"]
            last_filtered_seq = filtered[-1]["seq"]
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/events"
                f"?exclude=message_chunk&after_seq={first_seq}"
            ) as resp:
                assert resp.status == 200
                tail = (await resp.json())["items"]
            assert all(item["seq"] > first_seq for item in tail)
            assert [item["event_id"] for item in tail] == [
                item["event_id"] for item in expected if item["seq"] > first_seq
            ]
            assert tail[-1]["seq"] == last_filtered_seq

            # 非法 exclude（超长事件名）→ 400
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/events"
                f"?exclude={'x' * 65}"
            ) as resp:
                assert resp.status == 400
        await close_ws(ws_session)


@pytest.mark.asyncio
async def test_history_events_fold(podium_config) -> None:
    """events 端点 fold=1（2026-11-04 用户反馈）：终态 turn 不逐补丁重放——
    tool_call 折叠为每个调用一条最终快照（首末补丁 ts 合成进 started_at /
    ended_at，真实上报缺这两个字段），usage 的同值连续双发合并；折叠全 turn
    生效后再切页，游标口径与不折叠一致。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR, default_provider="fake")
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "fold test"}],
        )
        turn_id = ctx.turn_id

        async def insert(event_id: str, event: str, data: dict, ts_str: str) -> None:
            await pod.store.insert_event(
                event_id=event_id,
                turn_id=turn_id,
                session_id=session_id,
                event=event,
                ts=ts_str,
                payload={
                    "frame": "event",
                    "protocol": 1,
                    "event": event,
                    "event_id": event_id,
                    "ts": ts_str,
                    "session_id": session_id,
                    "provider": "fake",
                    "data": data,
                },
            )

        # 一个工具调用三次补丁（快照缺 started_at / ended_at，真实上报形态），
        # 两次 usage 双发（used 相同、一条 size=0 一条带窗口大小），穿插一条
        # turn_finished 单发事件：插入 8 行（open_turn 发布另写一条 user_input，
        # 共 9 行），折叠后应为 5 条
        await insert(
            "ev_t1a",
            "tool_call",
            {"tool_call_id": "call_1", "title": "Bash", "status": "pending"},
            ts(1000),
        )
        await insert(
            "ev_t1b",
            "tool_call",
            {"tool_call_id": "call_1", "title": "Bash", "status": "in_progress"},
            ts(1200),
        )
        await insert("ev_u1a", "usage", {"used": 1000, "size": 0, "cost": None}, ts(1300))
        await insert("ev_u1b", "usage", {"used": 1000, "size": 1000000, "cost": None}, ts(1310))
        await insert(
            "ev_t1c",
            "tool_call",
            {
                "tool_call_id": "call_1",
                "title": "Bash",
                "status": "completed",
                "raw": {"rawOutput": "ok"},
            },
            ts(1500),
        )
        await insert("ev_u2a", "usage", {"used": 2200, "size": 0, "cost": None}, ts(2000))
        await insert("ev_u2b", "usage", {"used": 2200, "size": 1000000, "cost": None}, ts(2010))
        await insert("ev_fin", "turn_finished", {"stop_reason": "end_turn"}, ts(3000))

        async with aiohttp.ClientSession() as session:
            # 不带 fold：原始 9 条（user_input + 插入的 8 条；折叠不影响默认口径）
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/events"
            ) as resp:
                assert resp.status == 200
                raw_items = (await resp.json())["items"]
            assert len(raw_items) == 9

            # fold=1：5 条 = user_input 1 + call_1 最终快照 1 + usage 每段末条 2
            # + turn_finished 1
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/events?fold=1"
            ) as resp:
                assert resp.status == 200
                folded = (await resp.json())["items"]
            assert len(folded) == 5
            assert [item["event"] for item in folded] == [
                "user_input",
                "usage",
                "tool_call",
                "usage",
                "turn_finished",
            ]

            # 折叠 tool_call = 最后一个补丁（带 raw）+ 合成时间
            tool = folded[2]
            assert tool["event_id"] == "ev_t1c"
            assert tool["payload"]["data"]["status"] == "completed"
            assert tool["payload"]["data"]["raw"] == {"rawOutput": "ok"}
            assert tool["payload"]["data"]["started_at"] == ts(1000)
            assert tool["payload"]["data"]["ended_at"] == ts(1500)
            assert tool["seq"] == next(i["seq"] for i in raw_items if i["event_id"] == "ev_t1c")

            # 折叠 usage = 每个同值段保留末条（size 取带窗口大小的那条）
            assert folded[1]["event_id"] == "ev_u1b"
            assert folded[1]["payload"]["data"]["used"] == 1000
            assert folded[3]["event_id"] == "ev_u2b"
            assert folded[3]["payload"]["data"]["used"] == 2200

            # 游标口径一致：按首条折叠事件的 seq 翻页，拿到其余 4 条
            first_seq = folded[0]["seq"]
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/events?fold=1&after_seq={first_seq}"
            ) as resp:
                assert resp.status == 200
                tail = (await resp.json())["items"]
            assert [item["event_id"] for item in tail] == ["ev_u1b", "ev_t1c", "ev_u2b", "ev_fin"]

        # 折叠纯函数的异常形态兜底：tool_call 缺 tool_call_id 原样保留
        rows = [
            {
                "seq": 1,
                "event": "tool_call",
                "ts": ts(100),
                "payload_json": json.dumps({"data": {"status": "pending"}}),
            },
            {
                "seq": 2,
                "event": "usage",
                "ts": ts(110),
                "payload_json": json.dumps({"data": {"used": 5}}),
            },
            {
                "seq": 3,
                "event": "usage",
                "ts": ts(120),
                "payload_json": json.dumps({"data": {"used": 5}}),
            },
        ]
        folded_rows = _fold_event_rows(rows)
        assert [row["seq"] for row in folded_rows] == [1, 3]


@pytest.mark.asyncio
async def test_history_messages_paging(podium_config) -> None:
    """messages endpoint pagination (clara S2 hint): limit / offset + total."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        turn_id = ctx.turn_id
        # create 3 messages (1 existing user + 2 agent)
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
    """Exit fallback flush: an unclosed message is persisted with ended_at = null, no message lost."""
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
            # only feed a chunk, no session_started / turn_finished;
            # then the fake baton process exits (sleep 3s), triggering the fallback flush
            await send_event(ws, chunk_event("ev_c0", "m_lost", "assistant", "写到一半", ms=1500))
            await asyncio.wait_for(ctx.task, timeout=20)
            await close_ws(ws_session)
            row = await wait_turn_terminal(pod.store, turn_id)
            assert row["status"] == "incomplete"  # exit 0 without turn_finished
            async with (
                aiohttp.ClientSession() as session,
                session.get(
                    f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/messages"
                ) as resp,
            ):
                items = (await resp.json())["items"]
            texts = [item["text"] for item in items if item["origin"] == "agent"]
            assert texts == ["写到一半"]  # fallback flush: no message lost
            lost = next(item for item in items if item["origin"] == "agent")
            assert lost["ended_at"] is None  # unclosed
            assert lost["started_at"] == ts(1500)
    finally:
        os.environ.pop("FAKE_SLEEP", None)
