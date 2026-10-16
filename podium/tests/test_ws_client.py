"""/ws/client 实时订阅测试（设计文档 §6.3 / §8.4 / §10 S4）。

覆盖：
- 生命周期：连接即发 hello；subscribe → sub_ack（sub_id / scope）；ping → pong；
  unsubscribe 停止推送；未知帧 → protocol_error；
- session 订阅收到该会话全部 turn 的 event / message / turn 三类帧
  （turn 帧覆盖 pending → running → 终态全生命周期）；
- turn 订阅只收本 turn；
- 慢消费者：队列灌满 → slow_consumer 错误帧后断开（close 1013）；
- 断线重连「先订阅再拉历史」：按 event_id 合并无重无漏。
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


def fake_config(podium_config):
    return replace(podium_config, baton_exec=str(FAKE_BATON))


async def connect_client(pod):
    """连 /ws/client，返回 (ws, session)，并断言首帧 hello。"""
    session = aiohttp.ClientSession()
    ws = await session.ws_connect(
        f"ws://127.0.0.1:{pod.port}/ws/client", max_msg_size=32 * 1024 * 1024
    )
    hello = await asyncio.wait_for(ws.receive(), timeout=5)
    assert hello.type == aiohttp.WSMsgType.TEXT
    frame = json.loads(hello.data)
    assert frame["frame"] == "hello"
    assert frame["protocol"] == 1
    assert frame["version"].startswith("podium/") or frame["version"]
    return ws, session


async def send(ws, frame: dict) -> None:
    await ws.send_str(json.dumps(frame))


async def recv_frame(ws, timeout: float = 5.0) -> dict:
    msg = await asyncio.wait_for(ws.receive(), timeout=timeout)
    assert msg.type == aiohttp.WSMsgType.TEXT, f"预期文本帧，得到 {msg.type}"
    return json.loads(msg.data)


async def close_client(ws_session) -> None:
    ws, session = ws_session
    await ws.close()
    await session.close()


async def attach_baton(pod, session_id: str, ctx):
    """baton 侧连 /ws/baton 并 attach，返回 (ws, session)。"""
    session = aiohttp.ClientSession()
    ws = await session.ws_connect(
        f"ws://127.0.0.1:{pod.port}/ws/baton",
        headers={"Authorization": f"Bearer {ctx.token}"},
    )
    await ws.send_str(
        json.dumps(
            {
                "frame": "attach",
                "protocol": 1,
                "baton_instance": "baton@test/000001",
                "baton_version": "1.0.0",
                "session_id": session_id,
                "provider": ctx.provider,
            }
        )
    )
    reply = await asyncio.wait_for(ws.receive(), timeout=5)
    assert reply.type == aiohttp.WSMsgType.TEXT, (
        f"attach 被拒：type={reply.type} code={getattr(reply, 'data', None)} "
        f"extra={getattr(reply, 'extra', None)}"
    )
    assert json.loads(reply.data)["cmd"] == "attach_ack"
    return ws, session


def event_frame(event_id: str, event: str, ms: int, **data) -> dict:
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


# ---- 生命周期 ----


@pytest.mark.asyncio
async def test_subscribe_unsubscribe_ping_lifecycle(podium_config) -> None:
    """hello / sub_ack / pong / 退订停止推送 / 未知帧 protocol_error。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        ws_session = await connect_client(pod)
        ws = ws_session[0]
        try:
            # subscribe → sub_ack（sub_id + scope）
            await send(ws, {"frame": "subscribe", "session_id": session_id})
            ack = await recv_frame(ws)
            assert ack["frame"] == "sub_ack"
            assert ack["sub_id"].startswith("sub_")
            assert ack["scope"] == {"session_id": session_id}
            # ping → pong
            await send(ws, {"frame": "ping"})
            pong = await recv_frame(ws)
            assert pong == {"frame": "pong"}
            # 未知帧 → protocol_error
            await send(ws, {"frame": "whatever"})
            err = await recv_frame(ws)
            assert err["frame"] == "error"
            assert err["code"] == "protocol_error"
            # unsubscribe → 停止推送（制造事件无帧）
            await send(ws, {"frame": "unsubscribe", "sub_id": ack["sub_id"]})
            ctx = await pod.turn_manager.open_turn(
                session_id=session_id,
                provider="fake",
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "hi"}],
            )
            await pod.store.insert_event(
                event_id="ev_unsub",
                turn_id=ctx.turn_id,
                session_id=session_id,
                event="notice",
                ts=ts(100),
                payload={"n": 1},
            )
            pod.bus.publish(
                session_id=session_id,
                turn_id=ctx.turn_id,
                frame={"frame": "event", "turn_id": ctx.turn_id, "event": {}},
            )
            with pytest.raises(asyncio.TimeoutError):
                await recv_frame(ws, timeout=0.5)
        finally:
            await close_client(ws_session)


@pytest.mark.asyncio
async def test_subscribe_requires_scope(podium_config) -> None:
    """subscribe 缺 session_id / turn_id → protocol_error。"""
    async with running_podium(podium_config) as pod:
        ws_session = await connect_client(pod)
        try:
            await send(ws_session[0], {"frame": "subscribe"})
            err = await recv_frame(ws_session[0])
            assert err["frame"] == "error"
            assert err["code"] == "protocol_error"
        finally:
            await close_client(ws_session)


# ---- 三类帧接线（session 订阅收全部 turn） ----


@pytest.mark.asyncio
async def test_session_subscription_receives_all_frame_kinds(podium_config) -> None:
    """session 订阅：turn 帧（pending→running→终态）+ event 帧 + message 帧全收到；
    event 帧携带 baton envelope 原样。"""
    os.environ["FAKE_SLEEP"] = "2"
    try:
        async with running_podium(fake_config(podium_config)) as pod:
            session_id = await make_session(
                pod.store, default_workdir=WORKDIR, default_provider="fake"
            )
            ws_session = await connect_client(pod)
            ws = ws_session[0]
            try:
                await send(ws, {"frame": "subscribe", "session_id": session_id})
                await recv_frame(ws)  # sub_ack
                # 发布（pending 帧在锁内即推，订阅须先行——这里已先行）
                ctx = await pod.turn_manager.publish_turn(
                    session_id=session_id,
                    provider="fake",
                    workdir=WORKDIR,
                    prompt_blocks=[{"type": "text", "text": "hi"}],
                )
                # baton 侧 attach + 喂流
                bws_session = await attach_baton(pod, session_id, ctx)
                bws = bws_session[0]

                async def feed():
                    await bws.send_str(
                        json.dumps(
                            event_frame("ev_start", "session_started", 100, agent_session_id="s1")
                        )
                    )
                    await bws.send_str(
                        json.dumps(
                            event_frame(
                                "ev_c0",
                                "message_chunk",
                                200,
                                message_id="m1",
                                role="assistant",
                                block_index=0,
                                content={"type": "text", "text": "聚合"},
                                synthetic_message_id=False,
                            )
                        )
                    )
                    await bws.send_str(
                        json.dumps(
                            event_frame(
                                "ev_end",
                                "message_end",
                                300,
                            )
                        )
                    )
                    await bws.send_str(
                        json.dumps(
                            event_frame(
                                "ev_finish",
                                "turn_finished",
                                400,
                                stop_reason="end_turn",
                                duration_ms=300,
                                usage=None,
                            )
                        )
                    )

                await feed()
                # session_started 触发 server 下发 prompt（baton 连接上收）
                prompt = await asyncio.wait_for(bws.receive(), timeout=5)
                assert json.loads(prompt.data)["cmd"] == "prompt"
                # 收集客户端帧直到 turn 终态（带超时保护）
                frames = []
                turn_terminal = False
                deadline = asyncio.get_running_loop().time() + 10
                while asyncio.get_running_loop().time() < deadline and not turn_terminal:
                    try:
                        frame = await recv_frame(ws, timeout=1.0)
                    except TimeoutError:
                        continue
                    frames.append(frame)
                    if frame["frame"] == "turn" and frame["turn"]["status"] not in (
                        "pending",
                        "running",
                    ):
                        turn_terminal = True
                assert turn_terminal, "未收到终态 turn 帧"
                # turn 帧全生命周期：pending / running / 终态
                turn_statuses = [f["turn"]["status"] for f in frames if f["frame"] == "turn"]
                assert "pending" in turn_statuses
                assert "running" in turn_statuses
                assert turn_statuses[-1] not in ("pending", "running")
                # event 帧原样转发（envelope 字段可核对）
                ev_frames = [f for f in frames if f["frame"] == "event"]
                ev_ids = [f["event"]["event_id"] for f in ev_frames]
                assert {"ev_start", "ev_c0", "ev_end", "ev_finish"} <= set(ev_ids)
                started = next(f for f in ev_frames if f["event"]["event_id"] == "ev_start")
                assert started["event"]["data"]["agent_session_id"] == "s1"
                assert started["turn_id"] == ctx.turn_id
                # message 帧：聚合闭合即推，形态同历史接口条目
                msg_frames = [f for f in frames if f["frame"] == "message"]
                assert len(msg_frames) == 1
                payload = msg_frames[0]["message"]
                assert payload["message_id"] == "m1"
                assert payload["role"] == "assistant"
                assert payload["origin"] == "agent"
                assert payload["text"] == "聚合"
                assert payload["id"] > 0
                await ctx.task  # 进程收尾
            finally:
                await close_client(bws_session)
                await close_client(ws_session)
    finally:
        os.environ.pop("FAKE_SLEEP", None)


@pytest.mark.asyncio
async def test_turn_scope_filtering(podium_config) -> None:
    """turn 作用域过滤：session 键的帧不进 turn 订阅队列；turn 键的帧进。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        ctx_a = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "a"}],
        )
        ws_session = await connect_client(pod)
        ws = ws_session[0]
        try:
            await send(ws, {"frame": "subscribe", "turn_id": ctx_a.turn_id})
            await recv_frame(ws)  # sub_ack
            # 同 session 另一 turn 的帧（作用域 session + turn_b）——都不该进 turn_a 队列
            pod.bus.publish(
                session_id=session_id,
                turn_id="tn_other",
                frame={"frame": "event", "turn_id": "tn_other", "event": {"event_id": "x"}},
            )
            # 本 turn 的帧 → 收到
            pod.bus.publish(
                session_id=session_id,
                turn_id=ctx_a.turn_id,
                frame={"frame": "event", "turn_id": ctx_a.turn_id, "event": {"event_id": "y"}},
            )
            frame = await recv_frame(ws)
            assert frame["turn_id"] == ctx_a.turn_id
            with pytest.raises(asyncio.TimeoutError):
                await recv_frame(ws, timeout=0.4)
        finally:
            await close_client(ws_session)


# ---- 慢消费者 ----


@pytest.mark.asyncio
async def test_slow_consumer_disconnected_with_error_frame(podium_config) -> None:
    """慢消费者：队列灌满 → 收到 slow_consumer 错误帧 → 连接被断开（1013）。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        ws_session = await connect_client(pod)
        ws = ws_session[0]
        try:
            await send(ws, {"frame": "subscribe", "session_id": session_id})
            await recv_frame(ws)  # sub_ack
            # 客户端不读，快速灌入 1001 条（队列上限 1000）：
            # 前 1000 条经泵写入出站缓冲，第 1001 条触发溢出回调
            for i in range(1001):
                pod.bus.publish(
                    session_id=session_id,
                    turn_id="tn_x",
                    frame={"frame": "event", "turn_id": "tn_x", "event": {"n": i}},
                )
            # 客户端按 TCP 序先读到泵已写出的 event 帧，最终读到断开前告知
            received = 0
            err = None
            close_arrived = False
            deadline = asyncio.get_running_loop().time() + 15
            while asyncio.get_running_loop().time() < deadline:
                msg = await asyncio.wait_for(ws.receive(), timeout=15)
                if msg.type != aiohttp.WSMsgType.TEXT:
                    close_arrived = True
                    break
                received += 1
                frame = json.loads(msg.data)
                if frame.get("frame") == "error" and frame.get("code") == "slow_consumer":
                    err = frame
            assert err is not None, f"未收到 slow_consumer 错误帧（读了 {received} 帧）"
            assert close_arrived, "slow_consumer 帧后连接未关闭"
            # 随后连接被服务端关闭（close code 1013 或已进入 CLOSED 终态）
            close_msg = await asyncio.wait_for(ws.receive(), timeout=10)
            assert close_msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED)
            if close_msg.type == aiohttp.WSMsgType.CLOSE:
                assert close_msg.data == 1013
        finally:
            await close_client(ws_session)


# ---- 断线重连「先订阅再拉历史」 ----


@pytest.mark.asyncio
async def test_reconnect_subscribe_then_history_no_gap_no_dup(podium_config) -> None:
    """断线补洞（第一阶段定案）：先订阅、再拉历史，event_id 合并无重无漏。

    场景：turn 1 完成（4 条事件在库）→ 客户端重连订阅 → turn 2 的新事件实时到 →
    拉 history 合并 event_id：实时 ∪ 历史 = 全集且无重复。
    fake baton 睡 3 秒保证 attach 时 turn 2 仍在途。
    """
    os.environ["FAKE_SLEEP"] = "3"
    try:
        async with running_podium(fake_config(podium_config)) as pod:
            # 会话与 turn 全走 HTTP（嵌套归属：attach / 订阅都用同一会话）
            async with (
                aiohttp.ClientSession() as http,
                http.post(
                    f"{pod.base_url}/api/sessions",
                    json={"provider": "fake", "workdir": WORKDIR, "text": "第一个"},
                ) as resp,
            ):
                assert resp.status == 202
                created = await resp.json()
            session_id = created["session_id"]
            turn1 = created["turn_id"]
            ctx1 = pod.turn_manager.active_turn_by_id(turn1)
            bws1_session = await attach_baton(pod, session_id, ctx1)
            bws1 = bws1_session[0]
            for i, ev in enumerate(("ev_old_1", "ev_old_2", "ev_old_3")):
                await bws1.send_str(json.dumps(event_frame(ev, "notice", 100 + i, n=i)))
            await bws1.send_str(
                json.dumps(event_frame("ev_finish_1", "turn_finished", 400, stop_reason="end_turn"))
            )
            await close_client(bws1_session)
            row1 = await wait_turn_terminal(pod.store, turn1)
            assert row1["status"] == "completed"
            old_ids = {"ev_old_1", "ev_old_2", "ev_old_3", "ev_finish_1"}

            # 重连客户端：先订阅（此刻起实时），turn 2 的新事件随后发生
            ws_session = await connect_client(pod)
            ws = ws_session[0]
            try:
                await send(ws, {"frame": "subscribe", "session_id": session_id})
                await recv_frame(ws)  # sub_ack
                async with (
                    aiohttp.ClientSession() as http,
                    http.post(
                        f"{pod.base_url}/api/sessions/{session_id}/turns",
                        json={"text": "第二个"},
                    ) as resp,
                ):
                    assert resp.status == 202
                    turn2 = (await resp.json())["turn_id"]
                ctx2 = pod.turn_manager.active_turn_by_id(turn2)
                bws2_session = await attach_baton(pod, session_id, ctx2)
                bws2 = bws2_session[0]
                for i, ev in enumerate(("ev_new_1", "ev_new_2")):
                    await bws2.send_str(json.dumps(event_frame(ev, "notice", 500 + i, n=i)))
                await bws2.send_str(
                    json.dumps(
                        event_frame("ev_finish_2", "turn_finished", 600, stop_reason="end_turn")
                    )
                )
                await close_client(bws2_session)
                await wait_turn_terminal(pod.store, turn2)

                # 实时阶段：只收到订阅之后的新事件
                realtime_ids: set[str] = set()
                deadline = asyncio.get_running_loop().time() + 5
                while "ev_finish_2" not in realtime_ids:
                    remain = deadline - asyncio.get_running_loop().time()
                    assert remain > 0, "未在超时内收齐 turn 2 实时事件"
                    try:
                        frame = await recv_frame(ws, timeout=0.5)
                    except TimeoutError:
                        continue
                    if frame["frame"] == "event":
                        realtime_ids.add(frame["event"]["event_id"])
                assert realtime_ids == {"ev_new_1", "ev_new_2", "ev_finish_2"}

                # 拉历史（turn 级 events 接口），合并：无重无漏
                history_ids: set[str] = set()
                async with aiohttp.ClientSession() as http:
                    for tid in (turn1, turn2):
                        async with http.get(
                            f"{pod.base_url}/api/sessions/{session_id}/turns/{tid}/events?limit=100"
                        ) as resp:
                            assert resp.status == 200
                            history_ids |= {
                                item["event_id"] for item in (await resp.json())["items"]
                            }
                assert old_ids <= history_ids
                # 实时事件均已落库（无漏）；客户端按 event_id 去重合并后每条恰一次
                assert realtime_ids <= history_ids
                merged = realtime_ids | history_ids
                assert merged == old_ids | realtime_ids  # 全集（并集不引入额外项）
            finally:
                await close_client(ws_session)
    finally:
        os.environ.pop("FAKE_SLEEP", None)
