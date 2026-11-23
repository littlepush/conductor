"""/ws/baton internal channel tests (protocol §1-§3, design doc §10 S1).

Coverage:
- attach: protocol!=1 rejected with 1008 / unknown session rejected with 1008 /
  a different instance while busy rejected with 1008 / reconnect with the same
  instance maps back to the original turn / attach_ack frame fields;
- prompt: delivered after session_started, **the frame carries session_id**,
  one per connection;
- events: duplicate event_id persisted only once, order preserved;
- large frames: a 5 MiB event frame (> aiohttp's default 4 MiB, < the
  protocol's 16 MiB) is received without disconnecting;
- cancel_turn command downlink (the frame carries session_id and cmd_id);
- token lifecycle: the old token stops working after the turn finishes
  (handshake 403).
"""

import asyncio
import json
import secrets
from dataclasses import replace

import aiohttp
import pytest

from conftest import make_event, make_session, running_podium
from podium.deep_json import dumps_deep
from podium.ids import now_ts

FAKE_BATON = __import__("pathlib").Path(__file__).parent / "fake_baton.py"


async def open_active_turn(pod, session_id: str, provider: str = "fake"):
    """Open an in-flight turn (no spawn) and return the context."""
    return await pod.turn_manager.open_turn(
        session_id=session_id,
        provider=provider,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "测试 prompt"}],
    )


async def connect_ws(pod, token: str):
    """Connect to /ws/baton with the given token (loopback + Bearer). Returns (ws, client_session)."""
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
    """Send an attach frame and return the server's first reply frame (attach_ack or close)."""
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


async def receive_command(ws, cmd: str, timeout: float = 5) -> dict:
    """收下一帧指定命令（跳过路径上穿插的 ack 确认帧——写确认引入的常规下行帧）。"""
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        remaining = deadline - asyncio.get_running_loop().time()
        assert remaining > 0, f"等命令 {cmd} 超时"
        reply = await asyncio.wait_for(ws.receive(), timeout=remaining)
        assert reply.type == aiohttp.WSMsgType.TEXT
        frame = json.loads(reply.data)
        if frame.get("cmd") == "ack":
            continue
        assert frame.get("cmd") == cmd, f"期望命令 {cmd}，实际 {frame.get('cmd')}"
        return frame


async def assert_no_command(ws, timeout: float) -> None:
    """断言窗口内除 ack 确认帧外没有任何下行帧。"""
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            return
        try:
            reply = await asyncio.wait_for(ws.receive(), timeout=remaining)
        except TimeoutError:
            return
        frame = json.loads(reply.data)
        assert frame.get("cmd") == "ack", f"不应有下行帧，实际 {frame.get('cmd')}"


@pytest.mark.asyncio
async def test_attach_ack_frame_fields(podium_config) -> None:
    """Normal attach: attach_ack carries server_version and protocol=1."""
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
    """protocol!=1 -> close 1008."""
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
    """An attach declaring a session that was never created -> close 1008 (token ownership consistency recheck)."""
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
    """Active mapping: the first connection claims the instance; a different instance while the same
    session is busy -> 1008; reconnecting with the same instance -> maps back to the original turn
    (attach_ack arrives again)."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        # The first connection claims instance-a
        ws_session = await connect_ws(pod, ctx.token)
        reply = await attach(ws_session[0], ctx, instance="baton@test/instance-a")
        assert reply.type == aiohttp.WSMsgType.TEXT  # attach_ack
        await close_ws(ws_session)  # disconnected but the turn is still in flight
        # A different instance -> 1008
        ws_session = await connect_ws(pod, ctx.token)
        reply = await attach(ws_session[0], ctx, instance="baton@test/instance-b")
        assert reply.type == aiohttp.WSMsgType.CLOSE
        assert reply.data == 1008
        await close_ws(ws_session)
        # Reconnecting with the same instance -> maps back to the original turn
        ws_session = await connect_ws(pod, ctx.token)
        reply = await attach(ws_session[0], ctx, instance="baton@test/instance-a")
        assert reply.type == aiohttp.WSMsgType.TEXT
        assert json.loads(reply.data)["cmd"] == "attach_ack"
        await close_ws(ws_session)
        # The database records baton_instance and baton_version
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["baton_instance"] == "baton@test/instance-a"
        assert row["baton_version"] == "1.0.0"


@pytest.mark.asyncio
async def test_prompt_delivered_after_session_started(podium_config) -> None:
    """Prompt timing: delivered after session_started; the frame carries session_id / cmd_id / the
    delivered blocks; only one per connection (a second session_started does not trigger again)."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            # The connection may register the launch before JobRunner resumes
            # after spawn. The runner's write uses the same launch identifier
            # and must reuse execution index 1 without changing quality.
            assert ctx.launch_id is not None
            assert (
                await pod.store.start_job_execution(
                    turn_id=ctx.turn_id,
                    job_id=ctx.job_id,
                    launch_id=ctx.launch_id,
                    started_at=now_ts(),
                )
                == 1
            )
            # Events unrelated to the prompt do not trigger it (no reply is the proof)
            await send_event(ws, make_event("notice", event_id="ev_notice", session_id=session_id))
            await assert_no_command(ws, 0.3)
            # session_started -> prompt command (the frame carries session_id)
            await send_event(
                ws,
                make_event(
                    "session_started",
                    event_id="ev_start",
                    session_id=session_id,
                    agent_session_id="sess_provider_1",
                ),
            )
            prompt = await receive_command(ws, "prompt")
            assert prompt["session_id"] == session_id
            assert prompt["cmd_id"]
            # The delivered blocks = the user block + the environment hint (no step line for a simple turn)
            assert prompt["prompt"][0] == {"type": "text", "text": "测试 prompt"}
            env_block = prompt["prompt"][-1]
            assert env_block["type"] == "text"
            assert f"Current SessionId: {session_id}" in env_block["text"]
            assert f"TurnId for this turn: {ctx.turn_id}" in env_block["text"]
            assert "Current step" not in env_block["text"]
            # A second session_started (protocol violation) does not deliver the prompt again; turn_finished gets no reply frame either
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
            await assert_no_command(ws, 0.5)
        finally:
            await close_ws(ws_session)
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["started_at"] is not None
        timing_state = json.loads(row["timing_state_json"])
        assert timing_state["quality"] == "complete"
        assert timing_state["reason"] is None
        assert timing_state["instances"][f"{ctx.job_id}:1"]["baton_instance"] == (
            "baton@test/aaaaaa"
        )
        assert row["agent_session_id"] == "sess_provider_1"
        assert row["stop_reason"] == "end_turn"
        assert row["duration_ms"] == 100
        # binding redundancy note (the agent_session_id from session_started)
        assert await pod.store.get_binding(session_id, "fake") == "sess_provider_1"


async def open_orchestrated_job_turn(
    pod,
    session_id: str,
    template: dict,
    step_id: str = "a",
    auto_choose_enabled: bool = False,
    step_type: str | None = None,
):
    """Register an in-flight job context of an orchestrated turn (for WS channel tests).

    An orchestrated turn's job context is created by the engine (the engine
    calls adopt_job_context to register the token and the active mapping);
    here one is assembled by hand, equivalent to "the step attributes in the
    template snapshot can be resolved".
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
        auto_choose_enabled=auto_choose_enabled,
        template_name=template.get("name", "t"),
        template_json=dumps_deep(template),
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
        step_type=step_type,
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
    """Human-request event frame (the payload shape of protocol §5.2)."""
    payload = {
        "request_id": "hr_1",
        "kind": "question",
        "title": "请确认数据库类型",
        "description": "PostgreSQL 还是 MySQL",
        "options": ["PostgreSQL", "MySQL"],
    }
    payload.update(data)
    return make_event("human_request", event_id=event_id, session_id=session_id, **payload)


def human_request_closed_event(session_id: str, event_id: str, **data) -> dict:
    """Human-request-closed event frame (the agent ended the request itself, §5.2)."""
    payload = {"request_id": "hr_1", "reason": "agent_self_resolved"}
    payload.update(data)
    return make_event("human_request_closed", event_id=event_id, session_id=session_id, **payload)


class FrameCollector:
    """测试订阅器：把广播帧按序收进列表（断言人工应答后的 job 帧用）。"""

    def __init__(self) -> None:
        self.frames: list[dict] = []

    def enqueue(self, frame: dict) -> bool:
        self.frames.append(frame)
        return True

    def on_overflow(self) -> None:
        return None


@pytest.mark.asyncio
async def test_human_answer_publishes_job_frame(podium_config) -> None:
    """pause 等待经 human-input 应答后：立刻向网页客户端广播 job 帧
    （waiting_human → running）——网页端人工请求横幅的显隐挂在该帧上，
    不广播则横幅一直挂着（2026-11-04 用户反馈）。"""
    template = {
        "name": "t",
        "entry": "a",
        "steps": {"a": {"provider": "fake", "config": "c", "on_human_request": "pause"}},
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
            await assert_no_command(ws, 0.5)
        finally:
            await close_ws(ws_session)
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "waiting_human"
        # 订阅会话广播后提交应答
        collector = FrameCollector()
        pod.bus.subscribe(subscriber=collector, session_id=session_id, sub_id="test_frames")
        async with (
            aiohttp.ClientSession() as http,
            http.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/human-input",
                json={"choice": "PostgreSQL", "text": "选 PG"},
            ) as resp,
        ):
            assert resp.status == 202
        job_frames = [f for f in collector.frames if f.get("frame") == "job"]
        assert job_frames, "应答落库后必须广播 job 帧"
        frame_job = job_frames[-1]["job"]
        assert frame_job["status"] == "running"
        assert frame_job["wait_kind"] is None


@pytest.mark.asyncio
async def test_human_answer_materializes_user_message(podium_config) -> None:
    """agent_question 应答留痕（Issue #120）：提交成功即物化 origin=human 消息
    并广播 message 帧；随后的 baton 接续原文 chunk（§7.1.7 human_input 标记）
    不再重复落库，避免同一句话出现两条用户消息。"""
    template = {
        "name": "t",
        "entry": "a",
        "steps": {"a": {"provider": "fake", "config": "c", "on_human_request": "pause"}},
    }
    url = None
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_orchestrated_job_turn(pod, session_id, template)
        url = f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/human-input"
        collector = FrameCollector()
        pod.bus.subscribe(subscriber=collector, session_id=session_id, sub_id="test_frames")
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(ws, human_request_event(session_id, "ev_hr_1"))
            await assert_no_command(ws, 0.5)
            async with (
                aiohttp.ClientSession() as http,
                http.post(url, json={"choice": "PostgreSQL", "text": "选 PG"}) as resp,
            ):
                assert resp.status == 202
            frame = await receive_command(ws, "human_request_resolve")
            assert frame["action"] == "answer"
        finally:
            await close_ws(ws_session)

        # 物化的用户消息：逐问拼装原文归因于等待 job
        msgs = await pod.store.list_job_messages(
            ctx.turn_id, ctx.job_id, role="user", origin="human"
        )
        assert len(msgs) == 1
        assert msgs[0]["content_text"] == '请确认数据库类型: chose "PostgreSQL", added "选 PG"'

        # 即时广播 message 帧（网页端不刷新即可见）
        message_frames = [f for f in collector.frames if f.get("frame") == "message"]
        assert len(message_frames) == 1
        assert message_frames[0]["message"]["origin"] == "human"
        assert message_frames[0]["message"]["job_id"] == ctx.job_id
        assert message_frames[0]["message"]["request_id"] == "hr_1"
        assert message_frames[0]["message"]["text"] == (
            '请确认数据库类型: chose "PostgreSQL", added "选 PG"'
        )

        # baton 的接续原文 chunk（同内容 + human_input 标记）：不再重复落库
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            chunk = make_event(
                "message_chunk",
                event_id="ev_chunk_1",
                session_id=session_id,
                message_id="baton-synth-1",
                role="user",
                block_index=0,
                content={
                    "type": "text",
                    "text": '请确认数据库类型: chose "PostgreSQL", added "选 PG"',
                },
                synthetic_message_id=True,
                human_input=True,
            )
            await send_event(ws, chunk)
            await asyncio.sleep(0.3)
        finally:
            await close_ws(ws_session)
        msgs_after = await pod.store.list_job_messages(
            ctx.turn_id, ctx.job_id, role="user", origin="human"
        )
        assert len(msgs_after) == 1


@pytest.mark.asyncio
async def test_free_text_answer_passes_through_to_baton(podium_config) -> None:
    """自由文本应答（choice 空 + text 非空，Issue #69）：提问类等待放行，
    202 running，决定命令以 action=answer / choice 空串 / text 原样下发——
    送达方式（直达 / 拒绝后接续）由 baton 按请求形态分流，服务端不感知。"""
    template = {
        "name": "t",
        "entry": "a",
        "steps": {"a": {"provider": "fake", "config": "c", "on_human_request": "pause"}},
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
            await assert_no_command(ws, 0.5)
            async with (
                aiohttp.ClientSession() as http,
                http.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/human-input",
                    json={"text": "不用选项，直接按我说的做"},
                ) as resp,
            ):
                assert resp.status == 202
                body = await resp.json()
            assert body["status"] == "running"
            frame = await receive_command(ws, "human_request_resolve")
            assert frame["action"] == "answer"
            assert frame["request_id"] == "hr_1"
            assert frame["choice"] == ""
            assert frame["text"] == "不用选项，直接按我说的做"
        finally:
            await close_ws(ws_session)
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "running"


@pytest.mark.asyncio
async def test_free_text_answer_rejected_for_permission_and_multi_question(
    podium_config,
) -> None:
    """自由文本应答的边界：授权类（应答必须是选项）与多问题请求（逐问选项
    作答）都 400，等待不解除。"""
    template = {
        "name": "t",
        "entry": "a",
        "steps": {"a": {"provider": "fake", "config": "c", "on_human_request": "pause"}},
    }
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_orchestrated_job_turn(pod, session_id, template)
        url = f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/human-input"
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            # 授权类进入等待
            await send_event(ws, human_request_event(session_id, "ev_hr_p", kind="permission"))
            await assert_no_command(ws, 0.5)
            async with (
                aiohttp.ClientSession() as http,
                http.post(url, json={"text": "放行吧"}) as resp,
            ):
                assert resp.status == 400
                assert "permission requests" in (await resp.json())["error"]["message"]
            # 先以选项应答解除授权等待（等待中的载荷不随新事件替换）
            async with (
                aiohttp.ClientSession() as http,
                http.post(url, json={"choice": "PostgreSQL"}) as resp,
            ):
                assert resp.status == 202
            frame = await receive_command(ws, "human_request_resolve")
            assert frame["action"] == "answer"
            assert frame["choice"] == "PostgreSQL"
            # 多问题（questions ≥ 2）进入等待（独立 request_id——seen 登记按它去重）
            await send_event(
                ws,
                human_request_event(
                    session_id,
                    "ev_hr_m",
                    request_id="hr_2",
                    questions=[
                        {"header": "一", "question": "第一问", "options": ["a1", "a2"]},
                        {"header": "二", "question": "第二问", "options": ["b1", "b2"]},
                    ],
                ),
            )
            await assert_no_command(ws, 0.5)
            async with (
                aiohttp.ClientSession() as http,
                http.post(url, json={"text": "整体自由回答"}) as resp,
            ):
                assert resp.status == 400
                assert "one question at a time" in (await resp.json())["error"]["message"]
        finally:
            await close_ws(ws_session)
        # 两次 400 都不解除等待（仍挂在多问题这条上）
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "waiting_human"


@pytest.mark.asyncio
async def test_multi_question_answers_as_per_question_objects(podium_config) -> None:
    """多问题逐问作答（Issue #102 定稿）：每问一个 {choice, text}——choice 是
    该问选项（multiSelect 问题给数组），text 是该问自由输入；决定命令原样
    携带对象数组下发 baton，送达方式由 baton 分流。"""
    template = {
        "name": "t",
        "steps": {"a": {"provider": "fake", "config": "c", "on_human_request": "pause"}},
        "entry": "a",
    }
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_orchestrated_job_turn(pod, session_id, template)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        url = f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/human-input"
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(
                ws,
                human_request_event(
                    session_id,
                    "ev_hr_obj",
                    request_id="hr_obj",
                    questions=[
                        {
                            "header": "一",
                            "question": "第一问",
                            "options": ["a1", "a2"],
                            "multiSelect": True,
                        },
                        {"header": "二", "question": "第二问", "options": ["b1", "b2"]},
                    ],
                ),
            )
            await assert_no_command(ws, 0.5)
            async with aiohttp.ClientSession() as http:
                # 非多选问题给数组 choice → 400
                async with http.post(
                    url,
                    json={"answers": [{"choice": ["a1"]}, {"choice": ["b1", "b2"]}]},
                ) as resp:
                    assert resp.status == 400
                    assert "single-select" in (await resp.json())["error"]["message"]
                # 某问 choice 与 text 全空 → 400
                async with http.post(
                    url, json={"answers": [{"choice": "a1"}, {"text": "  "}]}
                ) as resp:
                    assert resp.status == 400
                # 越界选项 → 400
                async with http.post(
                    url, json={"answers": [{"choice": "a1"}, {"choice": "b3"}]}
                ) as resp:
                    assert resp.status == 400
                # 合法：多选给数组 + 另一问纯自由输入（含补充文本）
                async with http.post(
                    url,
                    json={
                        "answers": [
                            {"choice": ["a1", "a2"]},
                            {"choice": "b1", "text": "再补一句"},
                        ]
                    },
                ) as resp:
                    assert resp.status == 202
            frame = await receive_command(ws, "human_request_resolve")
            assert frame["action"] == "answer"
            assert frame["request_id"] == "hr_obj"
            assert frame["answers"] == [
                {"choice": ["a1", "a2"]},
                {"choice": "b1", "text": "再补一句"},
            ]
        finally:
            await close_ws(ws_session)
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "running"


@pytest.mark.asyncio
async def test_stream_user_message_persisted_as_human_origin(podium_config) -> None:
    """事件流的 role=user 消息（接续原文，baton 协议 §7.1.7）落库为
    origin=human——与 declared 路径物化的人工文本同语义，消费方按 role=user
    统一渲染用户行；assistant 消息维持 origin=agent。"""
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
                    "message_chunk",
                    event_id="ev_u1",
                    session_id=session_id,
                    message_id="msg_user",
                    role="user",
                    content={"type": "text", "text": "我的自由回答"},
                    human_input=True,
                ),
            )
            # 换 message_id 闭合 user 消息并落一条 assistant（自身随后由
            # turn 收尾兜底闭合）
            await send_event(
                ws,
                make_event(
                    "message_chunk",
                    event_id="ev_a1",
                    session_id=session_id,
                    message_id="msg_asst",
                    role="assistant",
                    content={"type": "text", "text": "好的"},
                ),
            )
            await _wait_for_message(pod, ctx.turn_id, "msg_user")
        finally:
            await close_ws(ws_session)
        rows, _total = await pod.store.list_messages_by_turn(ctx.turn_id, 100, 0)
        by_message_id = {row["message_id"]: row for row in rows}
        assert by_message_id["msg_user"]["origin"] == "human"
        assert by_message_id["msg_user"]["role"] == "user"
        assert by_message_id["msg_user"]["content_text"] == "我的自由回答"


async def _wait_for_message(pod, turn_id: str, message_id: str) -> None:
    """等聚合闭合把指定消息写进库（闭合由下一条 chunk 触发，秒级内完成）。"""
    deadline = asyncio.get_running_loop().time() + 5
    while True:
        assert asyncio.get_running_loop().time() < deadline, f"等待消息 {message_id} 落库超时"
        rows, _total = await pod.store.list_messages_by_turn(turn_id, 100, 0)
        if any(row["message_id"] == message_id for row in rows):
            return
        await asyncio.sleep(0.05)


@pytest.mark.asyncio
async def test_human_request_closed_withdraws_wait(podium_config) -> None:
    """agent 自行结束提问（human_request_closed）：撤掉 agent_question 等待态
    （job 回 running、清掉 waiting_request、广播 job 帧），迟到的提交走既有
    409（not_waiting）。对应 baton 对 AskUserQuestion 内置计时器到点自动作答
    的识别上报（Issue #66）。"""
    template = {
        "name": "t",
        "entry": "a",
        "steps": {"a": {"provider": "fake", "config": "c", "on_human_request": "pause"}},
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
            await assert_no_command(ws, 0.5)
            job_row = await pod.store.get_job(ctx.job_id)
            assert job_row["status"] == "waiting_human"
            collector = FrameCollector()
            pod.bus.subscribe(subscriber=collector, session_id=session_id, sub_id="test_frames")
            await send_event(ws, human_request_closed_event(session_id, "ev_hrc_1"))
            await asyncio.sleep(0.2)
        finally:
            await close_ws(ws_session)
        # 等待态撤除：job 回运行态，等待载荷清空
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "running"
        assert job_row["wait_kind"] is None
        assert job_row["waiting_request_json"] is None
        # 广播 job 帧（提问卡片据此显示「agent 已自行继续」）
        job_frames = [f for f in collector.frames if f.get("frame") == "job"]
        assert job_frames, "等待撤除后必须广播 job 帧"
        frame_job = job_frames[-1]["job"]
        assert frame_job["status"] == "running"
        assert frame_job["wait_kind"] is None
        # 迟到的提交走既有 409（not_waiting）
        async with (
            aiohttp.ClientSession() as http,
            http.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/human-input",
                json={"choice": "PostgreSQL"},
            ) as resp,
        ):
            assert resp.status == 409
            body = await resp.json()
            assert body["error"]["code"] == "not_waiting"


@pytest.mark.asyncio
async def test_human_decline_delivers_decline_decision(podium_config) -> None:
    """pause 等待经 human-input 拒绝（{"decline": true}）后：job 回 running、广播 job 帧、
    决定命令以 action=decline 下发（choice / text 恒空）。

    zcode 对 ExitPlanMode 只发一个 Approve 选项，拒绝计划的唯一通路就是这条
    （协议文档 §7.1.3 的拒绝形态）。提交发生在连接断开期间：决定先存在
    上下文里，重连后原样重发（flush 的 action 透传）。"""
    template = {
        "name": "t",
        "entry": "a",
        "steps": {"a": {"provider": "fake", "config": "c", "on_human_request": "pause"}},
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
            await assert_no_command(ws, 0.5)
        finally:
            await close_ws(ws_session)
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "waiting_human"
        # 连接断开期间提交拒绝：落库生效（job 回 running）但命令暂存未送达
        collector = FrameCollector()
        pod.bus.subscribe(subscriber=collector, session_id=session_id, sub_id="test_frames")
        async with (
            aiohttp.ClientSession() as http,
            http.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/human-input",
                json={"decline": True},
            ) as resp,
        ):
            assert resp.status == 202
            body = await resp.json()
        assert body["status"] == "running"
        job_frames = [f for f in collector.frames if f.get("frame") == "job"]
        assert job_frames and job_frames[-1]["job"]["status"] == "running"
        # 重复提交（等待已解除）→ 409
        async with (
            aiohttp.ClientSession() as http,
            http.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/human-input",
                json={"decline": True},
            ) as resp,
        ):
            assert resp.status == 409
        # 重连后重发的决定命令：action=decline，choice / text 恒空
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            frame = await receive_command(ws, "human_request_resolve")
            assert frame["action"] == "decline"
            assert frame["request_id"] == "hr_1"
            assert frame["choice"] == ""
            assert frame["text"] == ""
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_human_decline_validation_matrix(podium_config) -> None:
    """decline 校验矩阵：非布尔 → 400；与 choice / text 互斥 → 400；
    授权类请求不支持 decline → 400（授权类靠选项里的 deny 项拒绝）。"""
    template = {
        "name": "t",
        "entry": "a",
        "steps": {"a": {"provider": "fake", "config": "c", "on_human_request": "pause"}},
    }
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_orchestrated_job_turn(pod, session_id, template)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            # 授权类请求进入等待（kind=permission）
            await send_event(ws, human_request_event(session_id, "ev_hr_p", kind="permission"))
            await assert_no_command(ws, 0.5)
            url = f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/human-input"
            async with aiohttp.ClientSession() as http:
                async with http.post(url, json={"decline": "yes"}) as resp:
                    assert resp.status == 400
                async with http.post(url, json={"decline": True, "choice": "PostgreSQL"}) as resp:
                    assert resp.status == 400
                async with http.post(url, json={"decline": True, "text": "备注"}) as resp:
                    assert resp.status == 400
                # 授权类：拒绝要靠选项里的 deny 项（answer），decline 直接 400
                async with http.post(url, json={"decline": True}) as resp:
                    assert resp.status == 400
            # 校验失败不解除等待
            job_row = await pod.store.get_job(ctx.job_id)
            assert job_row["status"] == "waiting_human"
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_human_request_template_step_defaults_pause(podium_config) -> None:
    """A template step that does not declare on_human_request falls back to the default pause
    (Issue #91 — the old terminate default ended the whole orchestration on the first
    question): the job goes to waiting_human, no decision is sent before a human answers."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        template = {"entry": "a", "steps": {"a": {"provider": "fake", "config": "c"}}}
        ctx = await open_orchestrated_job_turn(pod, session_id, template)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(ws, human_request_event(session_id, "ev_hr_1"))
            # No decision command is sent during the wait
            await assert_no_command(ws, 0.5)
        finally:
            await close_ws(ws_session)
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "waiting_human"
        assert job_row["wait_kind"] == "agent_question"
        request = json.loads(job_row["waiting_request_json"])
        assert request["request_id"] == "hr_1"
        assert ctx.human_request["action"] == "pause"
        assert ctx.human_request["title"] == "请确认数据库类型"
        assert ctx.human_request["description"] == "PostgreSQL 还是 MySQL"


@pytest.mark.asyncio
async def test_auto_choose_answers_question_but_not_permission(podium_config) -> None:
    """A turn with automatic choice answers questions and leaves authorization to a person."""
    template = {"entry": "a", "steps": {"a": {"provider": "fake", "config": "c"}}}
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_orchestrated_job_turn(pod, session_id, template, auto_choose_enabled=True)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            await attach(ws, ctx, instance="baton@test/aaaaaa")
            await send_event(ws, human_request_event(session_id, "ev_auto_q"))
            answer = await receive_command(ws, "human_request_resolve")
            assert answer["action"] == "answer"
            assert answer["choice"] == "PostgreSQL"
            assert (await pod.store.get_job(ctx.job_id))["status"] == "running"
            messages = await pod.store.list_job_messages(ctx.turn_id, ctx.job_id)
            automatic = next(
                m for m in messages if m["role"] == "system" and m["origin"] == "auto_choose"
            )
            assert automatic["request_id"] == "hr_1"

            await send_event(
                ws,
                human_request_event(
                    session_id, "ev_auto_p", request_id="hr_permission", kind="permission"
                ),
            )
            await assert_no_command(ws, 0.2)
            assert (await pod.store.get_job(ctx.job_id))["status"] == "waiting_human"
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_auto_choose_answers_each_question(podium_config) -> None:
    """A multi-question request selects the first option of each question."""
    template = {"entry": "a", "steps": {"a": {"provider": "fake", "config": "c"}}}
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_orchestrated_job_turn(pod, session_id, template, auto_choose_enabled=True)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            await attach(ws, ctx, instance="baton@test/aaaaaa")
            await send_event(
                ws,
                human_request_event(
                    session_id,
                    "ev_auto_multi",
                    questions=[
                        {"question": "A?", "options": ["a1", "a2"]},
                        {"question": "B?", "options": ["b1", "b2"], "multiSelect": True},
                    ],
                ),
            )
            answer = await receive_command(ws, "human_request_resolve")
            assert answer["answers"] == [{"choice": "a1"}, {"choice": ["b1"]}]
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_simple_turn_human_request_enters_waiting(podium_config) -> None:
    """A no-template turn (a simple direct conversation) always handles a human request as
    pause waiting (Issue #51, no more auto-rejecting): the job goes to waiting_human
    (wait_kind=agent_question) and the decision is not sent down before a human answers."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        # open_turn registers the implicit _main job as pending (no spawn); the pause wait
        # guard requires running — align it with the real spawn state here
        await pod.store.update_job(ctx.job_id, status="running")
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(ws, human_request_event(session_id, "ev_hr_1"))
            # No decision command is sent down (the pause wait does not reply to baton)
            await assert_no_command(ws, 0.5)
        finally:
            await close_ws(ws_session)
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "waiting_human"
        assert job_row["wait_kind"] == "agent_question"
        request = json.loads(job_row["waiting_request_json"])
        assert request["request_id"] == "hr_1"
        assert ctx.human_request["action"] == "pause"


@pytest.mark.asyncio
async def test_human_request_uses_step_attribute(podium_config) -> None:
    """The step attribute on_human_request decides the handling: when declared terminate the terminate
    decision is sent; when declared pause the job enters waiting (no decision command is sent — the
    answer goes down only after a human submits it)."""
    template = {
        "name": "t",
        "entry": "a",
        "steps": {"a": {"provider": "fake", "config": "c", "on_human_request": "terminate"}},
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
            frame = await receive_command(ws, "human_request_resolve")
            assert frame["action"] == "terminate"
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_human_request_reads_deep_template_snapshot(podium_config) -> None:
    """Agent questions resolve step policy from snapshots deeper than the call stack."""
    embedded = {
        "name": "leaf",
        "entry": "run",
        "steps": {"run": {"provider": "fake", "config": "run"}},
    }
    for index in range(1200):
        embedded = {
            "name": f"nested_{index}",
            "entry": "child",
            "steps": {
                "child": {
                    "type": "sub_template",
                    "template_ref": embedded["name"],
                    "template": embedded,
                }
            },
        }
    template = {
        "name": "t",
        "entry": "a",
        "steps": {
            "a": {"provider": "fake", "config": "c", "on_human_request": "terminate"},
            "unused_nested_template": {
                "type": "sub_template",
                "template_ref": embedded["name"],
                "template": embedded,
            },
        },
    }
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_orchestrated_job_turn(pod, session_id, template)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/deep")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(ws, human_request_event(session_id, "ev_hr_deep"))
            frame = await receive_command(ws, "human_request_resolve")
            assert frame["action"] == "terminate"
        finally:
            await close_ws(ws_session)


@pytest.mark.parametrize("declare_pause", [True, False], ids=["declared", "default"])
@pytest.mark.asyncio
async def test_sub_template_human_request_uses_child_step_policy(
    podium_config,
    declare_pause: bool,
) -> None:
    """A namespaced child agent pauses for human input using its own step policy."""
    child_step = {"provider": "fake", "config": "ask"}
    if declare_pause:
        child_step["on_human_request"] = "pause"
    template = {
        "name": "root",
        "entry": "call",
        "steps": {
            "call": {
                "type": "sub_template",
                "template_ref": "child",
                "template": {
                    "name": "child",
                    "entry": "ask",
                    "steps": {"ask": child_step},
                },
            }
        },
    }
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_orchestrated_job_turn(
            pod,
            session_id,
            template,
            step_id="call#1#ask",
        )
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance=f"baton@test/sub-{declare_pause}")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(ws, human_request_event(session_id, "ev_hr_sub"))
            await assert_no_command(ws, 0.5)
        finally:
            await close_ws(ws_session)

        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "waiting_human"
        assert job_row["wait_kind"] == "agent_question"
        assert ctx.human_request["action"] == "pause"


@pytest.mark.asyncio
async def test_human_request_pause_enters_waiting(podium_config) -> None:
    """pause: the job changes from running to waiting_human (wait_kind=agent_question),
    the request text is written into waiting_request_json; no decision command is sent at
    this point (waits for a human submission)."""
    template = {
        "name": "t",
        "entry": "a",
        "steps": {"a": {"provider": "fake", "config": "c", "on_human_request": "pause"}},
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
            # No decision command is sent during the wait
            await assert_no_command(ws, 0.5)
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
        # The context records the request text (used to send the answer after a human submits it)
        assert ctx.human_request["action"] == "pause"
        assert ctx.human_request["request_id"] == "hr_1"


@pytest.mark.asyncio
async def test_human_request_resent_does_not_reenter_wait(podium_config) -> None:
    """The same request resent after a reconnect: it does not re-enter waiting (resend guard).

    There is no question count cap anymore: after the resend, a genuinely new
    request still enters the wait normally — the guard must protect only
    against resends, never ration questions.
    """
    template = {
        "name": "t",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "on_human_request": "pause",
            }
        },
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
            await assert_no_command(ws, 0.5)
        finally:
            await close_ws(ws_session)
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "waiting_human"
        # The same request resent (reconnect): still waiting, no decision sent
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(ws, human_request_event(session_id, "ev_hr_1"))
            await assert_no_command(ws, 0.5)
            # Submit the answer: the job goes back to running, the answer decision is delivered on this ws
            async with (
                aiohttp.ClientSession() as http,
                http.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/human-input",
                    json={"choice": "PostgreSQL"},
                ) as resp,
            ):
                assert resp.status == 202
            frame = await receive_command(ws, "human_request_resolve")
            assert frame["action"] == "answer"
            assert frame["request_id"] == "hr_1"
            # A genuinely new request (any ordinal, no count cap): enters waiting again
            await send_event(ws, human_request_event(session_id, "ev_hr_2", request_id="hr_2"))
            await assert_no_command(ws, 0.5)
        finally:
            await close_ws(ws_session)
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "waiting_human"
        assert job_row["wait_kind"] == "agent_question"
        assert json.loads(job_row["waiting_request_json"])["request_id"] == "hr_2"


@pytest.mark.asyncio
async def test_human_request_turn_finished_writes_stop_reason(podium_config) -> None:
    """Human-request wrap-up: the turn's and the job's stop_reason is written as human_request
    (podium's own decision value — a different source from the value the agent reports)."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        template = {
            "entry": "a",
            "steps": {"a": {"provider": "fake", "config": "c", "on_human_request": "terminate"}},
        }
        ctx = await open_orchestrated_job_turn(pod, session_id, template)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(ws, human_request_event(session_id, "ev_hr_1"))
            await receive_command(ws, "human_request_resolve")  # the decision frame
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
async def test_tool_call_after_terminate_clears_stale_mark(podium_config) -> None:
    """terminate 决定送达后 agent 又发起了工具调用：说明终止未生效（Issue #91 实测 kimi
    把 -32001 当「用户放弃回答」继续干活），ctx 上的残留 terminate 标记被清除——
    turn_finished 按 agent 自报的 stop_reason 收尾，不再被改写成 human_request。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        template = {
            "entry": "a",
            "steps": {"a": {"provider": "fake", "config": "c", "on_human_request": "terminate"}},
        }
        ctx = await open_orchestrated_job_turn(pod, session_id, template)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(ws, human_request_event(session_id, "ev_hr_1"))
            await receive_command(ws, "human_request_resolve")  # the terminate decision frame
            assert ctx.human_request["action"] == "terminate"
            # The agent goes back to work: a fresh tool call after the delivered terminate
            await send_event(
                ws,
                make_event(
                    "tool_call",
                    event_id="ev_tool_1",
                    session_id=session_id,
                    tool="Bash",
                    cmd_id="c1",
                ),
            )
            await asyncio.sleep(0.3)
            assert ctx.human_request is None
            # The agent later ends by itself: the own stop_reason is kept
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
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_message_after_terminate_keeps_mark(podium_config) -> None:
    """对照：terminate 送达后 agent 只写最终消息（合规收尾形态，不调工具）——
    terminate 标记保留，turn_finished 仍按提问终止关闭写 stop_reason。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        template = {
            "entry": "a",
            "steps": {"a": {"provider": "fake", "config": "c", "on_human_request": "terminate"}},
        }
        ctx = await open_orchestrated_job_turn(pod, session_id, template)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(ws, human_request_event(session_id, "ev_hr_1"))
            await receive_command(ws, "human_request_resolve")  # the terminate decision frame
            # A final assistant message before closing (no tool activity)
            await send_event(
                ws,
                make_event(
                    "message",
                    event_id="ev_msg_1",
                    session_id=session_id,
                    message_id="m1",
                    role="assistant",
                    content="权限被拒绝，无法继续。",
                ),
            )
            await asyncio.sleep(0.3)
            assert ctx.human_request is not None
            assert ctx.human_request["action"] == "terminate"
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


@pytest.mark.asyncio
async def test_turn_finished_without_human_request_keeps_agent_stop_reason(
    podium_config,
) -> None:
    """Without a human request, stop_reason is written as the agent reported (existing behavior unchanged)."""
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
    """Block whitelist: non text / resource_link blocks at publish time -> rejected (InvalidPromptBlock)."""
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
    """Duplicate event_id is persisted only once (resend silently dropped); persistence order = arrival order."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            for i, event_id in enumerate(
                ["ev_1", "ev_2", "ev_3", "ev_2"]
            ):  # the last one is a resend
                await send_event(
                    ws, make_event("notice", event_id=event_id, session_id=session_id, seq=i)
                )
        finally:
            await close_ws(ws_session)
        events = await pod.store.get_events(ctx.turn_id)
        # open_turn 在发布时写入 podium 自生的 user_input 事件（最前），baton
        # 事件按到达顺序跟在后面；重发帧不落库
        assert events[0]["event"] == "user_input"
        baton_events = events[1:]
        assert [e["event_id"] for e in baton_events] == ["ev_1", "ev_2", "ev_3"]
        # Order preserved: the seq in the payload increases (the resent frame was not persisted)
        assert [json.loads(e["payload_json"])["data"]["seq"] for e in baton_events] == [0, 1, 2]


@pytest.mark.asyncio
async def test_large_frame_5mib(podium_config) -> None:
    """Large frames: a 5 MiB event frame (> aiohttp's default 4 MiB, < the protocol's 16 MiB) is received without disconnecting."""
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
            # The connection stays up: subsequent small events are handled normally
            await send_event(ws, make_event("notice", event_id="ev_after", session_id=session_id))
        finally:
            await close_ws(ws_session)
        events = await pod.store.get_events(ctx.turn_id)
        # user_input（podium 发布时写入）最前，baton 事件按到达顺序跟在后面
        assert events[0]["event"] == "user_input"
        assert [e["event_id"] for e in events[1:]] == ["ev_big", "ev_after"]
        assert len(json.loads(events[1]["payload_json"])["data"]["text"]) == 5 * 1024 * 1024


@pytest.mark.asyncio
async def test_cancel_turn_command_downlink(podium_config) -> None:
    """cancel_turn command downlink: sent over the active connection; the frame carries session_id and cmd_id."""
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
    """Token lifecycle: after the turn finishes (reconciliation complete) the old token stops working (handshake 403)."""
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
        await asyncio.wait_for(
            ctx.task, timeout=10
        )  # process exit -> reconciliation complete -> token invalidated
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["status"] == "incomplete"  # exit 0 without turn_finished -> incomplete
        async with aiohttp.ClientSession() as session:
            with pytest.raises(aiohttp.WSServerHandshakeError) as exc_info:
                await session.ws_connect(
                    f"ws://127.0.0.1:{pod.port}/ws/baton",
                    headers={"Authorization": f"Bearer {token}"},
                )
            assert exc_info.value.status == 403


@pytest.mark.asyncio
async def test_tool_call_event_lands_in_events_with_step(podium_config) -> None:
    """tool_call 事件写入 events 表（2026-11-03 事件模型定稿：事件是原子记录，
    tool_calls 表已删）；事件帧外层的 subagent 原样保留，step_id 按 job 归属
    推导（简单 turn 的隐式 _main job）。"""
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
                {
                    **make_event(
                        "tool_call",
                        event_id="ev_tc_1",
                        session_id=session_id,
                        tool_call_id="call_1",
                        name="read_file",
                        status="running",
                    ),
                    # subagent 在事件帧外层（与 message 帧同一读法）
                    "subagent": "explore",
                },
            )
            await send_event(
                ws,
                make_event(
                    "tool_call",
                    event_id="ev_tc_2",
                    session_id=session_id,
                    tool_call_id="call_2",
                    name="run_cmd",
                    status="completed",
                ),
            )
            await asyncio.sleep(0.3)
        finally:
            await close_ws(ws_session)
        rows = await pod.store.get_events(ctx.turn_id)
        # open_turn 在发布时写入的 user_input 最前，baton 事件跟在后面
        baton_rows = [row for row in rows if row["event"] != "user_input"]
        by_event_id = {row["event_id"]: row for row in baton_rows}
        assert by_event_id["ev_tc_1"]["event"] == "tool_call"
        # 帧外层 subagent 原样保留在事件帧里（客户端重放的唯一来源）
        envelope = json.loads(by_event_id["ev_tc_1"]["payload_json"])
        assert envelope["subagent"] == "explore"
        # step 归属：两条事件都由隐式 _main job 交付，推导出 _main
        assert by_event_id["ev_tc_1"]["step_id"] == "_main"
        assert by_event_id["ev_tc_2"]["step_id"] == "_main"


# ---- 写确认（协议 §6 确认应答）：attach_ack 携带确认位置 + ack 命令下行 ----


@pytest.mark.asyncio
async def test_attach_ack_carries_last_persisted_event_id_on_reconnect(podium_config) -> None:
    """首连的 attach_ack 不带确认位置；发过事件后重连，attach_ack 带上已持久化位置。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        try:
            reply = await attach(ws_session[0], ctx, instance="baton@test/aaaaaa")
            ack = json.loads(reply.data)
            assert ack["cmd"] == "attach_ack"
            assert "last_event_id" not in ack  # 首连无历史，不带该键（老 baton 兼容）
            event = make_event(
                "notice", event_id="ev_persist_1", session_id=session_id, provider="fake"
            )
            await send_event(ws_session[0], event)
            await asyncio.sleep(0.2)  # 等批次写库与确认推进
            assert ctx.last_persisted_event_id == "ev_persist_1"
        finally:
            await close_ws(ws_session)
        # 重连：attach_ack 带上确认位置，baton 只补发该位置之后的帧
        ws_session = await connect_ws(pod, ctx.token)
        try:
            reply = await attach(ws_session[0], ctx, instance="baton@test/aaaaaa")
            ack = json.loads(reply.data)
            assert ack["cmd"] == "attach_ack"
            assert ack["last_event_id"] == "ev_persist_1"
            # 重发已确认的帧 + 新帧：去重后历史完整无洞、无重复
            await send_event(
                ws_session[0],
                make_event(
                    "notice", event_id="ev_persist_1", session_id=session_id, provider="fake"
                ),
            )
            await send_event(
                ws_session[0],
                make_event(
                    "notice", event_id="ev_persist_2", session_id=session_id, provider="fake"
                ),
            )
            await asyncio.sleep(0.2)
            rows = await pod.store.get_events(ctx.turn_id)
            baton_ids = [row["event_id"] for row in rows if row["event"] != "user_input"]
            assert baton_ids == ["ev_persist_1", "ev_persist_2"]
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_ack_command_downlink_after_persist(podium_config) -> None:
    """事件持久化后 ack 命令下行：帧携带 session_id 与 last_event_id，上下文同步推进。"""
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
                make_event("notice", event_id="ev_ack_1", session_id=session_id, provider="fake"),
            )
            reply = await asyncio.wait_for(ws.receive(), timeout=5)
            cmd = json.loads(reply.data)
            assert cmd["cmd"] == "ack"
            assert cmd["session_id"] == session_id
            assert cmd["cmd_id"]
            assert cmd["last_event_id"] == "ev_ack_1"
            assert ctx.last_persisted_event_id == "ev_ack_1"
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_closed_message_chunks_retained_after_ack(podium_config) -> None:
    """Acknowledgement keeps closed chunks available for Visual history."""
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
                    "message_chunk",
                    event_id="ev_k1",
                    session_id=session_id,
                    message_id="msg_a",
                    role="assistant",
                ),
            )
            await send_event(
                ws,
                make_event(
                    "message_chunk",
                    event_id="ev_k2",
                    session_id=session_id,
                    message_id="msg_b",
                    role="assistant",
                ),
            )
            # Skip the first acknowledgement and wait for the message boundary.
            deadline = asyncio.get_running_loop().time() + 5
            while True:
                assert asyncio.get_running_loop().time() < deadline, "等闭合批次 ack 超时"
                reply = await asyncio.wait_for(
                    ws.receive(), timeout=deadline - asyncio.get_running_loop().time()
                )
                assert reply.type == aiohttp.WSMsgType.TEXT
                frame = json.loads(reply.data)
                if frame.get("cmd") == "ack" and frame.get("last_event_id") == "ev_k2":
                    break
            rows = await pod.store.get_events(ctx.turn_id)
            ids = [row["event_id"] for row in rows if row["event"] != "user_input"]
            assert ids == ["ev_k1", "ev_k2"]
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_session_title_event_applies_and_notifies(podium_config) -> None:
    """session_title 事件：generated 落库并广播专用帧；first_input 忽略；
    手动改名（title_source='user'）后不被覆盖；同值幂等不重发。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        collector = FrameCollector()
        pod.bus.subscribe(subscriber=collector, session_id=session_id, sub_id="test_title")
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            await attach(ws, ctx, instance="baton@test/aaaaaa")
            # first_input：与服务端截断派生重复 → 忽略（标题与来源都不动）
            await send_event(
                ws,
                make_event(
                    "session_title",
                    event_id="ev_ti_1",
                    session_id=session_id,
                    title="用户输入的原始文本",
                    source="first_input",
                ),
            )
            await assert_no_command(ws, 0.3)
            row = await pod.store.get_session(session_id)
            assert row["title"] == "测试会话"
            assert row["title_source"] == "derived"
            # generated：应用并置 provider
            await send_event(
                ws,
                make_event(
                    "session_title",
                    event_id="ev_ti_2",
                    session_id=session_id,
                    title="修复登录超时",
                    source="generated",
                ),
            )
            await assert_no_command(ws, 0.3)
            row = await pod.store.get_session(session_id)
            assert row["title"] == "修复登录超时"
            assert row["title_source"] == "provider"
            # 同值幂等：不落库、不重发专用帧（resume 兜底每 turn 重发一次的场景）
            await send_event(
                ws,
                make_event(
                    "session_title",
                    event_id="ev_ti_3",
                    session_id=session_id,
                    title="修复登录超时",
                    source="generated",
                ),
            )
            await assert_no_command(ws, 0.3)
            # 手动改名 → user；之后的 provider 标题不再覆盖
            assert await pod.store.rename_session(session_id, "我的名字")
            await send_event(
                ws,
                make_event(
                    "session_title",
                    event_id="ev_ti_4",
                    session_id=session_id,
                    title="迟到的生成标题",
                    source="generated",
                ),
            )
            await assert_no_command(ws, 0.3)
            row = await pod.store.get_session(session_id)
            assert row["title"] == "我的名字"
            assert row["title_source"] == "user"
        finally:
            await close_ws(ws_session)
        # 专用帧只对「实际应用」的标题发：generated 应用一次，其余（first_input /
        # 幂等重复 / user 保护）都不发；帧体带 session_id 供前端按会话路由
        title_frames = [f for f in collector.frames if f.get("frame") == "session_title"]
        assert title_frames == [
            {
                "frame": "session_title",
                "session_id": session_id,
                "title": "修复登录超时",
                "source": "generated",
            }
        ]


@pytest.mark.asyncio
async def test_prompt_dispatch_recorded_for_template_jobs(podium_config) -> None:
    """The common send entry records the prepared display copy plus the send
    attempt before the prompt frame goes out: the delivered frame keeps the
    raw text while the record's copy hides the known injected server address."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)

        # An orchestrated step job whose ctx carries the injected secret
        template = {"name": "t", "entry": "a", "steps": {"a": {"provider": "fake"}}}
        ctx = await open_orchestrated_job_turn(pod, session_id, template, step_type="agent")
        address = pod.base_url
        ctx.prompt_blocks = [{"type": "text", "text": f"review; the server is {address}"}]
        ctx.prompt_redaction_secrets = [("server_address", address)]
        collector = FrameCollector()
        pod.bus.subscribe(subscriber=collector, session_id=session_id, sub_id="test_exec_frames")
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/bbbbbb")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(
                ws,
                make_event(
                    "session_started",
                    event_id="ev_start_rec",
                    session_id=session_id,
                    agent_session_id="sess_rec_1",
                ),
            )
            prompt = await receive_command(ws, "prompt")
        finally:
            await close_ws(ws_session)
        records = await pod.store.list_execution_records(ctx.job_id)
        assert [(r["record_index"], r["record_type"]) for r in records] == [
            (1, "prompt_prepared"),
            (2, "prompt_dispatch_attempted"),
        ]
        prepared = records[0]["payload"]
        assert prepared["purpose"] == "initial"
        # The delivered frame keeps the raw address; the record copy hides it
        assert address in prompt["prompt"][0]["text"]
        assert address not in prepared["blocks"][0]["text"]
        assert "[redacted]" in prepared["blocks"][0]["text"]
        assert prepared["redactions"] == [{"kind": "server_address", "occurrences": 1}]
        assert records[1]["payload"] == {"prepared_record_index": 1}
        # The dispatch published a job frame carrying the execution fields:
        # the summary moved (prompt state / revision) without a status change
        job_frames = []
        for _ in range(100):
            job_frames = [
                frame
                for frame in collector.frames
                if frame.get("frame") == "job"
                and frame["job"]["job_id"] == ctx.job_id
                and frame["job"].get("execution_revision") == 2
            ]
            if job_frames:
                break
            await asyncio.sleep(0.02)
        assert job_frames, "the summary job frame did not arrive"
        view = job_frames[-1]["job"]
        assert view["step_type"] == "agent"
        assert view["input_availability"] == "recorded"
        assert view["execution_summary"]["prompt_state"] == "dispatch_attempted"
        assert view["execution_summary"]["latest_prompt_record_index"] == 1
        assert view["execution_summary"]["repair_count"] == 0


@pytest.mark.asyncio
async def test_prompt_dispatch_not_recorded_for_simple_turn(podium_config) -> None:
    """The simple turn's _main job stays record-free (its prompt dispatch is
    delivered unchanged and no execution record appears)."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/cccccc")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(
                ws,
                make_event(
                    "session_started",
                    event_id="ev_start_main",
                    session_id=session_id,
                    agent_session_id="sess_main_1",
                ),
            )
            await receive_command(ws, "prompt")
        finally:
            await close_ws(ws_session)
        records = await pod.store.list_execution_records(ctx.job_id)
        assert records == []


@pytest.mark.asyncio
async def test_prompt_dispatch_recorded_for_formatter_job(podium_config) -> None:
    """A formatter job records its dispatch (kind=formatter gates the capture
    together with step_type), and the submit token embedded in its prompt is
    hidden in the record's display copy."""
    from podium.conductor.jobs import ActiveTurn
    from podium.ids import new_turn_id, now_ts

    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        turn_id = new_turn_id()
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
            template_name="t",
            template_json=json.dumps({"name": "t"}),
        )
        job_id = "jb_fmt_ws"
        submit_token = "formatter-submit-token"
        await pod.store.insert_job(
            job_id=job_id,
            turn_id=turn_id,
            session_id=session_id,
            kind="formatter",
            step_id="a",
            iteration=1,
            seq=1,
            provider="fake",
            agent=None,
            workdir="/tmp/x",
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
            prompt_blocks=[
                {
                    "type": "text",
                    "text": f"POST the result to http://127.0.0.1:1/submit?token={submit_token}",
                }
            ],
            token=secrets.token_urlsafe(32),
            created_at=now,
            job_id=job_id,
            job_provider="fake",
            conversation="a__formatter",
            prompt_redaction_secrets=[("submit_token", submit_token)],
        )
        pod.turn_manager.adopt_job_context(ctx)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/dddddd")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(
                ws,
                make_event(
                    "session_started",
                    event_id="ev_start_fmt",
                    session_id=session_id,
                    agent_session_id="sess_fmt_1",
                ),
            )
            prompt = await receive_command(ws, "prompt")
        finally:
            await close_ws(ws_session)
        records = await pod.store.list_execution_records(job_id)
        assert [(r["record_index"], r["record_type"]) for r in records] == [
            (1, "prompt_prepared"),
            (2, "prompt_dispatch_attempted"),
        ]
        copy_text = records[0]["payload"]["blocks"][0]["text"]
        assert submit_token not in copy_text
        assert "[redacted]" in copy_text
        assert records[0]["payload"]["redactions"] == [{"kind": "submit_token", "occurrences": 1}]
        # The delivered prompt frame keeps the raw token (only the record copy hides it)
        assert submit_token in prompt["prompt"][0]["text"]
        # The contract: the display copy equals the delivered prompt with only
        # the marked values replaced — everything else is byte-identical
        delivered_text = prompt["prompt"][0]["text"]
        expected_copy = delivered_text.replace(f"token={submit_token}", "token=[redacted]")
        assert copy_text == expected_copy
