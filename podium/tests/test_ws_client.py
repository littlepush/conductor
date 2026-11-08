"""/ws/client realtime subscription tests (design doc §6.3 / §8.4 / §10 S4).

Coverage:
- lifecycle: hello on connect; subscribe -> sub_ack (sub_id / scope); ping -> pong;
  unsubscribe stops pushes; unknown frames -> protocol_error;
- a session subscription receives all three frame kinds (event / message / turn)
  for every turn of that session (turn frames cover the pending -> running ->
  terminal lifecycle);
- a turn subscription receives only that turn;
- slow consumers: once the queue fills -> a slow_consumer error frame, then
  disconnection (close 1013);
- reconnect "subscribe first, then pull history": merged by event_id with no
  duplicates and no gaps.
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
    """Connect to /ws/client, return (ws, session), and assert the first frame is hello."""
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
    assert msg.type == aiohttp.WSMsgType.TEXT, f"expected a text frame, got {msg.type}"
    return json.loads(msg.data)


async def close_client(ws_session) -> None:
    ws, session = ws_session
    await ws.close()
    await session.close()


async def attach_baton(pod, session_id: str, ctx):
    """The baton side connects to /ws/baton and attaches; returns (ws, session)."""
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
        f"attach rejected: type={reply.type} code={getattr(reply, 'data', None)} "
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


# ---- Lifecycle ----


@pytest.mark.asyncio
async def test_subscribe_unsubscribe_ping_lifecycle(podium_config) -> None:
    """hello / sub_ack / pong / unsubscribe stops pushes / unknown frames protocol_error."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        ws_session = await connect_client(pod)
        ws = ws_session[0]
        try:
            # subscribe -> sub_ack (sub_id + scope)
            await send(ws, {"frame": "subscribe", "session_id": session_id})
            ack = await recv_frame(ws)
            assert ack["frame"] == "sub_ack"
            assert ack["sub_id"].startswith("sub_")
            assert ack["scope"] == {"session_id": session_id}
            # ping -> pong
            await send(ws, {"frame": "ping"})
            pong = await recv_frame(ws)
            assert pong == {"frame": "pong"}
            # Unknown frame -> protocol_error
            await send(ws, {"frame": "whatever"})
            err = await recv_frame(ws)
            assert err["frame"] == "error"
            assert err["code"] == "protocol_error"
            # unsubscribe -> pushes stop (an event produces no frame)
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
    """subscribe without a session_id / turn_id -> protocol_error."""
    async with running_podium(podium_config) as pod:
        ws_session = await connect_client(pod)
        try:
            await send(ws_session[0], {"frame": "subscribe"})
            err = await recv_frame(ws_session[0])
            assert err["frame"] == "error"
            assert err["code"] == "protocol_error"
        finally:
            await close_client(ws_session)


# ---- Server scope（api.md §7 服务器作用域通知帧）----


@pytest.mark.asyncio
async def test_server_scope_subscribe_lifecycle(podium_config) -> None:
    """subscribe {scope:"server"} -> sub_ack {scope:{server:true}}；publish_server 帧送达；退订后不再送达。"""
    async with running_podium(podium_config) as pod:
        ws_session = await connect_client(pod)
        ws = ws_session[0]
        try:
            await send(ws, {"frame": "subscribe", "scope": "server"})
            ack = await recv_frame(ws)
            assert ack["frame"] == "sub_ack"
            assert ack["sub_id"].startswith("sub_")
            assert ack["scope"] == {"server": True}

            pod.bus.publish_server(
                frame={"frame": "sessions_changed", "action": "created", "session_id": "cs_x"}
            )
            frame = await recv_frame(ws)
            assert frame == {"frame": "sessions_changed", "action": "created", "session_id": "cs_x"}

            await send(ws, {"frame": "unsubscribe", "sub_id": ack["sub_id"]})
            # ping -> pong 往返确认服务端已处理 unsubscribe（处理顺序与入队一致），
            # 避免「退订还没生效就发布」的测试竞态
            await send(ws, {"frame": "ping"})
            assert await recv_frame(ws) == {"frame": "pong"}
            pod.bus.publish_server(
                frame={
                    "frame": "opened_sessions_changed",
                    "action": "removed",
                    "session_id": "cs_x",
                }
            )
            with pytest.raises(asyncio.TimeoutError):
                await recv_frame(ws, timeout=0.5)
        finally:
            await close_client(ws_session)


@pytest.mark.asyncio
async def test_server_scope_rejects_invalid_subscribes(podium_config) -> None:
    """scope 与 session_id 同给、scope 值非法 -> protocol_error，连接保持打开。"""
    async with running_podium(podium_config) as pod:
        ws_session = await connect_client(pod)
        ws = ws_session[0]
        try:
            await send(ws, {"frame": "subscribe", "scope": "server", "session_id": "cs_x"})
            err = await recv_frame(ws)
            assert err["frame"] == "error" and err["code"] == "protocol_error"

            await send(ws, {"frame": "subscribe", "scope": "everything"})
            err = await recv_frame(ws)
            assert err["frame"] == "error" and err["code"] == "protocol_error"

            # 连接仍可用：合法订阅照常确认
            await send(ws, {"frame": "subscribe", "scope": "server"})
            ack = await recv_frame(ws)
            assert ack["scope"] == {"server": True}
        finally:
            await close_client(ws_session)


@pytest.mark.asyncio
async def test_server_scope_frames_reach_only_server_subscribers(podium_config) -> None:
    """服务器作用域帧只送达 server 订阅连接；会话订阅连接收不到；反之亦然。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        server_ws_session = await connect_client(pod)
        session_ws_session = await connect_client(pod)
        try:
            await send(server_ws_session[0], {"frame": "subscribe", "scope": "server"})
            assert (await recv_frame(server_ws_session[0]))["scope"] == {"server": True}
            await send(session_ws_session[0], {"frame": "subscribe", "session_id": session_id})
            assert (await recv_frame(session_ws_session[0]))["scope"] == {"session_id": session_id}

            # 服务器作用域帧：server 连接收到，session 连接收不到
            pod.bus.publish_server(
                frame={"frame": "sessions_changed", "action": "created", "session_id": "cs_new"}
            )
            frame = await recv_frame(server_ws_session[0])
            assert frame["frame"] == "sessions_changed"
            with pytest.raises(asyncio.TimeoutError):
                await recv_frame(session_ws_session[0], timeout=0.5)

            # 会话作用域帧：session 连接收到，server 连接收不到
            pod.bus.publish(
                session_id=session_id,
                frame={
                    "frame": "queue",
                    "session_id": session_id,
                    "action": "enqueue",
                    "queued_count": 1,
                },
            )
            frame = await recv_frame(session_ws_session[0])
            assert frame["frame"] == "queue"
            with pytest.raises(asyncio.TimeoutError):
                await recv_frame(server_ws_session[0], timeout=0.5)
        finally:
            await close_client(server_ws_session)
            await close_client(session_ws_session)


# ---- Wiring of the three frame kinds (a session subscription receives every turn) ----


@pytest.mark.asyncio
async def test_session_subscription_receives_all_frame_kinds(podium_config) -> None:
    """Session subscription: turn frames (pending -> running -> terminal) + event frames + message frames all arrive;
    event frames carry the baton envelope as-is."""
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
                # Publish (the pending frame is pushed inside the lock, so the subscription must come first — it does)
                ctx = await pod.turn_manager.publish_turn(
                    session_id=session_id,
                    provider="fake",
                    workdir=WORKDIR,
                    prompt_blocks=[{"type": "text", "text": "hi"}],
                )
                # Baton side attaches and feeds the stream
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
                # session_started triggers the server to send down the prompt (received on the baton connection)
                prompt = await asyncio.wait_for(bws.receive(), timeout=5)
                # 写确认引入的 ack 帧可能先到，跳过它等目标命令
                while json.loads(prompt.data).get("cmd") == "ack":
                    prompt = await asyncio.wait_for(bws.receive(), timeout=5)
                assert json.loads(prompt.data)["cmd"] == "prompt"
                # Collect client frames until the turn reaches a terminal state (with a timeout guard)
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
                assert turn_terminal, "no terminal turn frame received"
                # Turn frames cover the full lifecycle: pending / running / terminal
                turn_statuses = [f["turn"]["status"] for f in frames if f["frame"] == "turn"]
                assert "pending" in turn_statuses
                assert "running" in turn_statuses
                assert turn_statuses[-1] not in ("pending", "running")
                # Event frames are forwarded as-is (the envelope fields are checkable);
                # podium 自生的 user_input 事件在 baton 事件之前（发布时写入）
                ev_frames = [f for f in frames if f["frame"] == "event"]
                ev_ids = [f["event"]["event_id"] for f in ev_frames]
                assert ev_frames[0]["event"]["event"] == "user_input"
                assert {"ev_start", "ev_c0", "ev_end", "ev_finish"} <= set(ev_ids)
                started = next(f for f in ev_frames if f["event"]["event_id"] == "ev_start")
                assert started["event"]["data"]["agent_session_id"] == "s1"
                assert started["turn_id"] == ctx.turn_id
                # Message frames: the user input arrives right after the pending turn frame
                # (role=user / origin=podium); the aggregated agent message is pushed as soon
                # as it closes — both shaped like the history endpoint items
                msg_frames = [f for f in frames if f["frame"] == "message"]
                assert len(msg_frames) == 2
                user_frames = [f for f in msg_frames if f["message"]["origin"] == "podium"]
                agent_frames = [f for f in msg_frames if f["message"]["origin"] == "agent"]
                assert len(user_frames) == 1
                user_payload = user_frames[0]["message"]
                assert user_payload["role"] == "user"
                assert user_payload["origin"] == "podium"
                assert user_payload["message_id"] == f"p_{ctx.turn_id}"
                assert user_payload["text"] == "hi"
                # 帧序：turn 帧 → user_input 事件帧 → 用户输入 message 帧（客户端
                # 先有 turn 条目再渲染消息）；baton 事件帧都在用户输入帧之后
                first_baton_event_index = frames.index(
                    next(
                        f
                        for f in frames
                        if f["frame"] == "event" and f["event"]["event"] != "user_input"
                    )
                )
                assert frames.index(user_frames[0]) < first_baton_event_index
                assert len(agent_frames) == 1
                payload = agent_frames[0]["message"]
                assert payload["message_id"] == "m1"
                assert payload["role"] == "assistant"
                assert payload["origin"] == "agent"
                assert payload["text"] == "聚合"
                assert payload["id"] > 0
                await ctx.task  # process wrap-up
            finally:
                await close_client(bws_session)
                await close_client(ws_session)
    finally:
        os.environ.pop("FAKE_SLEEP", None)


@pytest.mark.asyncio
async def test_turn_scope_filtering(podium_config) -> None:
    """Turn-scope filtering: frames with a session key do not enter a turn subscription queue; frames with a turn key do."""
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
            # Frames of another turn of the same session (scoped session + turn_b) — none should enter turn_a's queue
            pod.bus.publish(
                session_id=session_id,
                turn_id="tn_other",
                frame={"frame": "event", "turn_id": "tn_other", "event": {"event_id": "x"}},
            )
            # A frame of this turn -> received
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


# ---- Slow consumers ----


@pytest.mark.asyncio
async def test_slow_consumer_disconnected_with_error_frame(podium_config) -> None:
    """Slow consumer: once the queue fills -> a slow_consumer error frame is received -> the connection is closed (1013)."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        ws_session = await connect_client(pod)
        ws = ws_session[0]
        try:
            await send(ws, {"frame": "subscribe", "session_id": session_id})
            await recv_frame(ws)  # sub_ack
            # The client does not read; push 1001 frames quickly (the queue cap is 1000):
            # the first 1000 go through the pump into the outbound buffer, the 1001st triggers the overflow callback
            for i in range(1001):
                pod.bus.publish(
                    session_id=session_id,
                    turn_id="tn_x",
                    frame={"frame": "event", "turn_id": "tn_x", "event": {"n": i}},
                )
            # The client reads the events the pump already wrote in TCP order, and eventually the pre-disconnect notice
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
            assert err is not None, (
                f"no slow_consumer error frame received (read {received} frames)"
            )
            assert close_arrived, "the connection was not closed after the slow_consumer frame"
            # The connection is then closed by the server (close code 1013 or already in the CLOSED terminal state)
            close_msg = await asyncio.wait_for(ws.receive(), timeout=10)
            assert close_msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED)
            if close_msg.type == aiohttp.WSMsgType.CLOSE:
                assert close_msg.data == 1013
        finally:
            await close_client(ws_session)


# ---- Reconnect: "subscribe first, then pull history" ----


@pytest.mark.asyncio
async def test_reconnect_subscribe_then_history_no_gap_no_dup(podium_config) -> None:
    """Gap filling after a disconnect (phase-1 final decision): subscribe first, then pull history,
    merging by event_id with no duplicates and no gaps.

    Scenario: turn 1 completes (4 events in the database) -> the client reconnects and subscribes ->
    turn 2's new events arrive in realtime -> pull history and merge event_ids: realtime ∪ history =
    the full set with no duplicates.
    The fake baton sleeps 3 seconds so turn 2 is still in flight at attach time.
    """
    os.environ["FAKE_SLEEP"] = "3"
    try:
        async with running_podium(fake_config(podium_config)) as pod:
            # The session and the turns all go over HTTP (nested ownership: attach / subscribe both use the same session)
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

            # The reconnecting client subscribes first (realtime starts now); turn 2's new events happen afterwards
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

                # Realtime phase: only the new events after the subscription are received
                realtime_ids: set[str] = set()
                deadline = asyncio.get_running_loop().time() + 5
                while "ev_finish_2" not in realtime_ids:
                    remain = deadline - asyncio.get_running_loop().time()
                    assert remain > 0, (
                        "did not collect all of turn 2's realtime events within the timeout"
                    )
                    try:
                        frame = await recv_frame(ws, timeout=0.5)
                    except TimeoutError:
                        continue
                    if frame["frame"] == "event":
                        realtime_ids.add(frame["event"]["event_id"])
                # turn2 发布时 podium 写入的 user_input 事件也在实时帧里
                # （event_id 是 podium 生成的 ULID；从库里取它的 id）
                user_input_id = next(
                    row["event_id"]
                    for row in await pod.store.get_events(turn2)
                    if row["event"] == "user_input"
                )
                assert realtime_ids == {"ev_new_1", "ev_new_2", "ev_finish_2", user_input_id}
                # 两个 turn 发布时 podium 写入的 user_input 事件（全集对账用）
                podium_event_ids = {
                    row["event_id"]
                    for tid in (turn1, turn2)
                    for row in await pod.store.get_events(tid)
                    if row["event"] == "user_input"
                }

                # Pull history (the turn-level events endpoint) and merge: no duplicates, no gaps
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
                # The realtime events are all persisted (no gaps); after the client dedups by event_id each appears exactly once
                assert realtime_ids <= history_ids
                merged = realtime_ids | history_ids
                assert (
                    merged == old_ids | realtime_ids | podium_event_ids
                )  # the full set (the union introduces no extra items)
            finally:
                await close_client(ws_session)
    finally:
        os.environ.pop("FAKE_SLEEP", None)
