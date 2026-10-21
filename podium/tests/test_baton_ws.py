"""/ws/baton 内部通道测试（协议 §1-§3，设计文档 §10 S1）。

覆盖：
- attach：protocol≠1 拒 1008 / 未知 session 拒 1008 / 在途时不同 instance 拒 1008 /
  同 instance 重连映射回原 turn / attach_ack 帧字段；
- prompt：session_started 后下发、**帧含 session_id**、每连接一条；
- 事件：重复 event_id 只落一条、顺序保持；
- 大帧：5 MiB 事件帧（> aiohttp 默认 4 MiB、< 协议 16 MiB）正常接收不断连；
- cancel_turn 命令下发（帧含 session_id 与 cmd_id）；
- 令牌生命周期：turn 结束后旧 token 失效（握手 403）。
"""

import asyncio
import json
import secrets
from dataclasses import replace

import aiohttp
import pytest

from conftest import make_event, make_session, running_podium

FAKE_BATON = __import__("pathlib").Path(__file__).parent / "fake_baton.py"


async def open_active_turn(pod, session_id: str, provider: str = "fake"):
    """开一个在途 turn（不 spawn），返回上下文。"""
    return await pod.turn_manager.open_turn(
        session_id=session_id,
        provider=provider,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "测试 prompt"}],
    )


async def connect_ws(pod, token: str):
    """以指定令牌连 /ws/baton（回环 + Bearer）。返回 (ws, client_session)。"""
    session = aiohttp.ClientSession()
    ws = await session.ws_connect(
        f"ws://127.0.0.1:{pod.port}/ws/baton",
        headers={"Authorization": f"Bearer {token}"},
        max_msg_size=32 * 1024 * 1024,
    )
    return ws, session


async def close_ws(ws_session) -> None:
    ws, session = ws_session
    await ws.close()
    await session.close()


async def attach(ws, ctx, *, instance: str, **overrides):
    """发 attach 帧，返回 server 应答的首帧（attach_ack 或 close）。"""
    frame = {
        "frame": "attach",
        "protocol": 1,
        "baton_instance": instance,
        "baton_version": "1.0.0",
        "session_id": ctx.session_id,
        "provider": ctx.provider,
    }
    frame.update(overrides)
    await ws.send_str(json.dumps(frame))
    return await asyncio.wait_for(ws.receive(), timeout=5)


async def send_event(ws, event: dict) -> None:
    await ws.send_str(json.dumps(event))


@pytest.mark.asyncio
async def test_attach_ack_frame_fields(podium_config) -> None:
    """正常 attach：attach_ack 含 server_version 与 protocol=1。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        try:
            reply = await attach(ws_session[0], ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            ack = json.loads(reply.data)
            assert ack["cmd"] == "attach_ack"
            assert ack["protocol"] == 1
            assert ack["server_version"]
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_attach_wrong_protocol_close_1008(podium_config) -> None:
    """protocol≠1 → close 1008。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        try:
            reply = await attach(ws_session[0], ctx, instance="baton@test/aaaaaa", protocol=2)
            assert reply.type == aiohttp.WSMsgType.CLOSE
            assert reply.data == 1008
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_attach_unknown_session_close_1008(podium_config) -> None:
    """attach 声明未建过的 session → close 1008（令牌归属一致性复核）。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        try:
            reply = await attach(
                ws_session[0], ctx, instance="baton@test/aaaaaa", session_id="cs_ghost"
            )
            assert reply.type == aiohttp.WSMsgType.CLOSE
            assert reply.data == 1008
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_attach_instance_mapping_and_reconnect(podium_config) -> None:
    """活跃映射：首连认领 instance；同 session 在途时不同 instance → 1008；
    同 instance 重连 → 映射回原 turn（attach_ack 再次到达）。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        # 首连认领 instance-a
        ws_session = await connect_ws(pod, ctx.token)
        reply = await attach(ws_session[0], ctx, instance="baton@test/instance-a")
        assert reply.type == aiohttp.WSMsgType.TEXT  # attach_ack
        await close_ws(ws_session)  # 断连但 turn 仍在途
        # 不同 instance → 1008
        ws_session = await connect_ws(pod, ctx.token)
        reply = await attach(ws_session[0], ctx, instance="baton@test/instance-b")
        assert reply.type == aiohttp.WSMsgType.CLOSE
        assert reply.data == 1008
        await close_ws(ws_session)
        # 同 instance 重连 → 映射回原 turn
        ws_session = await connect_ws(pod, ctx.token)
        reply = await attach(ws_session[0], ctx, instance="baton@test/instance-a")
        assert reply.type == aiohttp.WSMsgType.TEXT
        assert json.loads(reply.data)["cmd"] == "attach_ack"
        await close_ws(ws_session)
        # 库里记录了 baton_instance 与 baton_version
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["baton_instance"] == "baton@test/instance-a"
        assert row["baton_version"] == "1.0.0"


@pytest.mark.asyncio
async def test_prompt_delivered_after_session_started(podium_config) -> None:
    """prompt 时机：session_started 后下发；帧含 session_id / cmd_id / 下发块；
    每连接只发一条（第二条 session_started 不再触发）。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            # 与 prompt 无关的事件不触发 prompt（无回复即证明）
            await send_event(ws, make_event("notice", event_id="ev_notice", session_id=session_id))
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(ws.receive(), timeout=0.3)
            # session_started → prompt 命令（帧含 session_id）
            await send_event(
                ws,
                make_event(
                    "session_started",
                    event_id="ev_start",
                    session_id=session_id,
                    agent_session_id="sess_provider_1",
                ),
            )
            reply = await asyncio.wait_for(ws.receive(), timeout=5)
            assert reply.type == aiohttp.WSMsgType.TEXT
            prompt = json.loads(reply.data)
            assert prompt["cmd"] == "prompt"
            assert prompt["session_id"] == session_id
            assert prompt["cmd_id"]
            assert prompt["prompt"] == [{"type": "text", "text": "测试 prompt"}]
            # 第二条 session_started（违约流）不再下发 prompt；turn_finished 也不回帧
            await send_event(
                ws, make_event("session_started", event_id="ev_start2", session_id=session_id)
            )
            await send_event(
                ws,
                make_event(
                    "turn_finished",
                    event_id="ev_finish",
                    session_id=session_id,
                    stop_reason="end_turn",
                    duration_ms=100,
                ),
            )
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(ws.receive(), timeout=0.5)
        finally:
            await close_ws(ws_session)
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["started_at"] is not None
        assert row["agent_session_id"] == "sess_provider_1"
        assert row["stop_reason"] == "end_turn"
        assert row["duration_ms"] == 100
        # binding 冗余补记（session_started 的 agent_session_id）
        assert await pod.store.get_binding(session_id, "fake") == "sess_provider_1"


async def open_orchestrated_job_turn(pod, session_id: str, template: dict, step_id: str = "a"):
    """登记一个编排 turn 的在途 job 上下文（WS 通道测试用）。

    编排 turn 的 job 上下文由引擎创建（引擎调 adopt_job_context 登记令牌与
    活跃映射）；这里手工搭一条，等价于「模板快照里的步骤属性可被解析」。
    """
    from podium.conductor.jobs import ActiveTurn
    from podium.ids import new_job_id, new_turn_id, now_ts

    turn_id = new_turn_id()
    job_id = new_job_id()
    now = now_ts()
    await pod.store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        status="running",
        created_at=now,
        mode="orchestrated",
        template_name=template.get("name", "t"),
        template_version=1,
        template_json=json.dumps(template, ensure_ascii=False),
    )
    await pod.store.insert_job(
        job_id=job_id,
        turn_id=turn_id,
        session_id=session_id,
        kind="step",
        step_id=step_id,
        iteration=1,
        seq=1,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        conversation=step_id,
        prompt_json="[]",
        status="running",
        created_at=now,
    )
    ctx = ActiveTurn(
        turn_id=turn_id,
        session_id=session_id,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        token=secrets.token_urlsafe(32),
        created_at=now,
        job_id=job_id,
        job_provider="fake",
        conversation=step_id,
    )
    pod.turn_manager.adopt_job_context(ctx)
    return ctx


def human_request_event(session_id: str, event_id: str, **data) -> dict:
    """人工请求事件帧（协议 §5.2 的载荷形态）。"""
    payload = {
        "request_id": "hr_1",
        "kind": "question",
        "title": "请确认数据库类型",
        "description": "PostgreSQL 还是 MySQL",
        "options": ["PostgreSQL", "MySQL"],
    }
    payload.update(data)
    return make_event("human_request", event_id=event_id, session_id=session_id, **payload)


@pytest.mark.asyncio
async def test_human_request_dispatches_terminate_decision(podium_config) -> None:
    """人工请求事件 → server 下发 human_request_resolve（action=terminate）。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(ws, human_request_event(session_id, "ev_hr_1"))
            reply = await asyncio.wait_for(ws.receive(), timeout=5)
            assert reply.type == aiohttp.WSMsgType.TEXT
            frame = json.loads(reply.data)
            assert frame["cmd"] == "human_request_resolve"
            assert frame["action"] == "terminate"
            assert frame["request_id"] == "hr_1"
            assert frame["session_id"] == session_id
            assert frame["job_id"] == ctx.job_id
            assert frame["cmd_id"]
        finally:
            await close_ws(ws_session)
        # 决定与请求原文记在 job 上下文上（引擎据此写终态与回复）
        assert ctx.human_request["action"] == "terminate"
        assert ctx.human_request["title"] == "请确认数据库类型"
        assert ctx.human_request["description"] == "PostgreSQL 还是 MySQL"


@pytest.mark.asyncio
async def test_human_request_uses_step_attribute(podium_config) -> None:
    """步骤属性 on_human_request 决定处理方式：声明 terminate 时下发终止
    决定；声明 pause 时 job 进入等待（不下发决定命令——等人工提交后才
    下发 answer）。"""
    template = {
        "name": "t",
        "entry": "a",
        "steps": {"a": {"provider": "fake", "config": "c", "on_human_request": "terminate"}},
        "transitions": [{"from": "a", "when": {"status": "completed"}, "to": None}],
    }
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_orchestrated_job_turn(pod, session_id, template)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(ws, human_request_event(session_id, "ev_hr_1"))
            reply = await asyncio.wait_for(ws.receive(), timeout=5)
            frame = json.loads(reply.data)
            assert frame["cmd"] == "human_request_resolve"
            assert frame["action"] == "terminate"
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_human_request_pause_enters_waiting(podium_config) -> None:
    """pause：job 从 running 改成 waiting_human（wait_kind=agent_question），
    请求原文写进 waiting_request_json；此时不下发决定命令（等人工提交）。"""
    template = {
        "name": "t",
        "entry": "a",
        "steps": {"a": {"provider": "fake", "config": "c", "on_human_request": "pause"}},
        "transitions": [{"from": "a", "when": {"status": "completed"}, "to": None}],
    }
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_orchestrated_job_turn(pod, session_id, template)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(ws, human_request_event(session_id, "ev_hr_1"))
            # 等待期间不下发决定命令
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(ws.receive(), timeout=0.5)
        finally:
            await close_ws(ws_session)
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "waiting_human"
        assert job_row["wait_kind"] == "agent_question"
        payload = json.loads(job_row["waiting_request_json"])
        assert payload["request_id"] == "hr_1"
        assert payload["kind"] == "question"
        assert payload["title"] == "请确认数据库类型"
        assert payload["description"] == "PostgreSQL 还是 MySQL"
        assert payload["options"] == ["PostgreSQL", "MySQL"]
        # 上下文里记着请求原文（等人工提交后据此下发 answer）
        assert ctx.human_request["action"] == "pause"
        assert ctx.human_request["request_id"] == "hr_1"


@pytest.mark.asyncio
async def test_human_request_pause_over_limit_terminates(podium_config) -> None:
    """pause 的提问次数超限：podium 直接下发终止决定（不再等待）。"""
    template = {
        "name": "t",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "on_human_request": "pause",
                "max_human_requests": 1,
            }
        },
        "transitions": [{"from": "a", "when": {"status": "completed"}, "to": None}],
    }
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_orchestrated_job_turn(pod, session_id, template)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            # 第 1 次提问 → 进入等待
            await send_event(ws, human_request_event(session_id, "ev_hr_1"))
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(ws.receive(), timeout=0.5)
            # 第 2 次提问 → 超过上限 1 次 → 下发终止决定
            await send_event(ws, human_request_event(session_id, "ev_hr_2", request_id="hr_2"))
            reply = await asyncio.wait_for(ws.receive(), timeout=5)
            frame = json.loads(reply.data)
            assert frame["cmd"] == "human_request_resolve"
            assert frame["action"] == "terminate"
            assert frame["request_id"] == "hr_2"
        finally:
            await close_ws(ws_session)
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "running"
        assert ctx.human_request["action"] == "terminate"


@pytest.mark.asyncio
async def test_human_request_resent_does_not_count_twice(podium_config) -> None:
    """断线重连重发的同一条请求：计数不重复，也不重复进入等待。"""
    template = {
        "name": "t",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "on_human_request": "pause",
                "max_human_requests": 1,
            }
        },
        "transitions": [{"from": "a", "when": {"status": "completed"}, "to": None}],
    }
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_orchestrated_job_turn(pod, session_id, template)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(ws, human_request_event(session_id, "ev_hr_1"))
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(ws.receive(), timeout=0.5)
        finally:
            await close_ws(ws_session)
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "waiting_human"
        # 同一条请求重发（断线重连）：仍然是等待，不下发决定
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(ws, human_request_event(session_id, "ev_hr_1"))
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(ws.receive(), timeout=0.5)
        finally:
            await close_ws(ws_session)
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "waiting_human"
        assert job_row["wait_kind"] == "agent_question"


@pytest.mark.asyncio
async def test_human_request_turn_finished_writes_stop_reason(podium_config) -> None:
    """人工请求收尾：turn 与 job 的 stop_reason 写 human_request（podium 的
    判定值，与 agent 自己上报的取值是两个来源）。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(ws, human_request_event(session_id, "ev_hr_1"))
            await asyncio.wait_for(ws.receive(), timeout=5)  # 决定帧
            await send_event(
                ws,
                make_event(
                    "turn_finished",
                    event_id="ev_finish",
                    session_id=session_id,
                    stop_reason="cancelled",
                    duration_ms=100,
                ),
            )
            await asyncio.sleep(0.3)
        finally:
            await close_ws(ws_session)
        turn_row = await pod.store.get_turn(ctx.turn_id)
        assert turn_row["stop_reason"] == "human_request"
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["stop_reason"] == "human_request"


@pytest.mark.asyncio
async def test_turn_finished_without_human_request_keeps_agent_stop_reason(
    podium_config,
) -> None:
    """没有人工请求时，stop_reason 照 agent 上报的值写（既有行为不变）。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(
                ws,
                make_event(
                    "turn_finished",
                    event_id="ev_finish",
                    session_id=session_id,
                    stop_reason="end_turn",
                    duration_ms=100,
                ),
            )
            await asyncio.sleep(0.3)
        finally:
            await close_ws(ws_session)
        turn_row = await pod.store.get_turn(ctx.turn_id)
        assert turn_row["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_prompt_block_whitelist_rejected_at_publish(podium_config) -> None:
    """块白名单：发布时非 text / resource_link 块 → 拒绝（InvalidPromptBlock）。"""
    from podium.turn_manager import InvalidPromptBlock

    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        with pytest.raises(InvalidPromptBlock):
            await pod.turn_manager.publish_turn(
                session_id=session_id,
                provider="fake",
                workdir="/tmp/x",
                prompt_blocks=[{"type": "image", "url": "x"}],
            )


@pytest.mark.asyncio
async def test_event_dedup_and_order(podium_config) -> None:
    """重复 event_id 只落一条（重发安静丢弃）；落库顺序 = 到达顺序。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            for i, event_id in enumerate(["ev_1", "ev_2", "ev_3", "ev_2"]):  # 末位是重发
                await send_event(
                    ws, make_event("notice", event_id=event_id, session_id=session_id, seq=i)
                )
        finally:
            await close_ws(ws_session)
        events = await pod.store.get_events(ctx.turn_id)
        assert [e["event_id"] for e in events] == ["ev_1", "ev_2", "ev_3"]
        # 顺序保持：payload 里的 seq 递增（重发帧未入库）
        assert [json.loads(e["payload_json"])["data"]["seq"] for e in events] == [0, 1, 2]


@pytest.mark.asyncio
async def test_large_frame_5mib(podium_config) -> None:
    """大帧：5 MiB 事件帧（> aiohttp 默认 4 MiB、< 协议 16 MiB）正常接收不断连。"""
    big_text = "x" * (5 * 1024 * 1024)
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(
                ws,
                make_event(
                    "message_chunk", event_id="ev_big", session_id=session_id, text=big_text
                ),
            )
            # 连接未断：后续小事件照常处理
            await send_event(ws, make_event("notice", event_id="ev_after", session_id=session_id))
        finally:
            await close_ws(ws_session)
        events = await pod.store.get_events(ctx.turn_id)
        assert [e["event_id"] for e in events] == ["ev_big", "ev_after"]
        assert len(json.loads(events[0]["payload_json"])["data"]["text"]) == 5 * 1024 * 1024


@pytest.mark.asyncio
async def test_cancel_turn_command_downlink(podium_config) -> None:
    """cancel_turn 命令下发：经活动连接发送，帧含 session_id 与 cmd_id。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            assert await pod.turn_manager.cancel_turn(ctx) is True
            reply = await asyncio.wait_for(ws.receive(), timeout=5)
            cmd = json.loads(reply.data)
            assert cmd["cmd"] == "cancel_turn"
            assert cmd["session_id"] == session_id
            assert cmd["cmd_id"]
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_token_invalid_after_turn_finish(podium_config, tmp_path, monkeypatch) -> None:
    """令牌生命周期：turn 结束（对账完成）后旧 token 失效（握手 403）。"""
    for name in ("FAKE_EXIT_CODE", "FAKE_SLEEP", "FAKE_STDERR", "FAKE_OBSERVE_FILE"):
        monkeypatch.delenv(name, raising=False)
    config = replace(podium_config, baton_exec=str(FAKE_BATON))
    async with running_podium(config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.publish_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        token = ctx.token
        assert ctx.task is not None
        await asyncio.wait_for(ctx.task, timeout=10)  # 进程退出 → 对账完成 → 令牌作废
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["status"] == "incomplete"  # exit 0 无 turn_finished → incomplete
        async with aiohttp.ClientSession() as session:
            with pytest.raises(aiohttp.WSServerHandshakeError) as exc_info:
                await session.ws_connect(
                    f"ws://127.0.0.1:{pod.port}/ws/baton",
                    headers={"Authorization": f"Bearer {token}"},
                )
            assert exc_info.value.status == 403
