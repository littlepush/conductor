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
from uuid import UUID

import aiohttp
import pytest

from conftest import call_mcp_tool, make_event, make_session, running_podium
from podium.deep_json import dumps_deep
from podium.ids import now_ts

FAKE_BATON = __import__("pathlib").Path(__file__).parent / "fake_baton.py"


async def open_active_turn(pod, session_id: str, provider: str = "fake"):
    """Open an in-flight turn (no spawn) and return the context."""
    return await pod.turn_manager.open_turn(
        session_id=session_id,
        provider=provider,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "test prompt"}],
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
    """Receive command."""
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        remaining = deadline - asyncio.get_running_loop().time()
        assert remaining > 0, f"ash fir cedar sand {cmd} timeout when"
        reply = await asyncio.wait_for(ws.receive(), timeout=remaining)
        assert reply.type == aiohttp.WSMsgType.TEXT
        frame = json.loads(reply.data)
        if frame.get("cmd") == "ack":
            continue
        assert frame.get("cmd") == cmd, f"mist frost harbor bay {cmd}, actual {frame.get('cmd')}"
        return frame


async def assert_no_command(ws, timeout: float) -> None:
    """Assert no command."""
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
        assert frame.get("cmd") == "ack", (
            f"blue ridge wave oak with under ocean oak fog rose, actual {frame.get('cmd')}"
        )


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
            assert prompt["prompt"][0] == {"type": "text", "text": "test prompt"}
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


@pytest.mark.asyncio
async def test_managed_fatal_error_is_saved_for_exit_reconciliation(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ctx.spawn_env["CONDUCTOR_MANAGED_AUTH_MODE"] = "token"
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/fatal1")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_event(
                ws,
                make_event(
                    "error",
                    event_id="ev_fatal",
                    session_id=session_id,
                    instance="baton@test/fatal1",
                    code="provider_auth_failed",
                    message="the provider rejected the managed API token",
                    recoverable=False,
                ),
            )
            for _ in range(50):
                if ctx.fatal_error_code is not None:
                    break
                await asyncio.sleep(0.01)
            assert ctx.fatal_error_code == "provider_auth_failed"
            assert ctx.fatal_error_message == "the provider rejected the managed API token"
        finally:
            await close_ws(ws_session)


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
        "title": "please confirm database type",
        "description": "PostgreSQL or MySQL",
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
    """Frame Collector."""

    def __init__(self) -> None:
        self.frames: list[dict] = []

    def enqueue(self, frame: dict) -> bool:
        self.frames.append(frame)
        return True

    def on_overflow(self) -> None:
        return None


@pytest.mark.asyncio
async def test_human_answer_publishes_job_frame(podium_config) -> None:
    """Test that human answer publishes job frame."""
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
        assert UUID(job_row["waiting_revision"])

        collector = FrameCollector()
        pod.bus.subscribe(subscriber=collector, session_id=session_id, sub_id="test_frames")
        async with (
            aiohttp.ClientSession() as http,
            http.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/human-input",
                json={"choice": "PostgreSQL", "text": "select PG"},
            ) as resp,
        ):
            assert resp.status == 202
        job_frames = [f for f in collector.frames if f.get("frame") == "job"]
        assert job_frames, "pine wave sage birch after must broadcast job frame"
        frame_job = job_frames[-1]["job"]
        assert frame_job["status"] == "running"
        assert frame_job["wait_kind"] is None
        assert (await pod.store.get_job(ctx.job_id))["waiting_revision"] is None


@pytest.mark.asyncio
async def test_human_answer_materializes_user_message(podium_config) -> None:
    """Test that human answer materializes user message."""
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
                http.post(url, json={"choice": "PostgreSQL", "text": "select PG"}) as resp,
            ):
                assert resp.status == 202
            frame = await receive_command(ws, "human_request_resolve")
            assert frame["action"] == "answer"
        finally:
            await close_ws(ws_session)

        msgs = await pod.store.list_job_messages(
            ctx.turn_id, ctx.job_id, role="user", origin="human"
        )
        assert len(msgs) == 1
        assert (
            msgs[0]["content_text"]
            == 'please confirm database type: chose "PostgreSQL", added "select PG"'
        )

        message_frames = [f for f in collector.frames if f.get("frame") == "message"]
        assert len(message_frames) == 1
        assert message_frames[0]["message"]["origin"] == "human"
        assert message_frames[0]["message"]["job_id"] == ctx.job_id
        assert message_frames[0]["message"]["request_id"] == "hr_1"
        assert message_frames[0]["message"]["text"] == (
            'please confirm database type: chose "PostgreSQL", added "select PG"'
        )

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
                    "text": 'please confirm database type: chose "PostgreSQL", added "select PG"',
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
    """Test that free text answer passes through to baton."""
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
                    json={"text": "do not option, directly leaf lake grove coral"},
                ) as resp,
            ):
                assert resp.status == 202
                body = await resp.json()
            assert body["status"] == "running"
            frame = await receive_command(ws, "human_request_resolve")
            assert frame["action"] == "answer"
            assert frame["request_id"] == "hr_1"
            assert frame["choice"] == ""
            assert frame["text"] == "do not option, directly leaf lake grove coral"
        finally:
            await close_ws(ws_session)
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "running"


@pytest.mark.asyncio
async def test_free_text_answer_rejected_for_permission_and_multi_question(
    podium_config,
) -> None:
    """Test that free text answer rejected for permission and multi question."""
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

            await send_event(ws, human_request_event(session_id, "ev_hr_p", kind="permission"))
            await assert_no_command(ws, 0.5)
            async with (
                aiohttp.ClientSession() as http,
                http.post(url, json={"text": "violet vale shore lake"}) as resp,
            ):
                assert resp.status == 400
                assert "permission requests" in (await resp.json())["error"]["message"]

            async with (
                aiohttp.ClientSession() as http,
                http.post(url, json={"choice": "PostgreSQL"}) as resp,
            ):
                assert resp.status == 202
            frame = await receive_command(ws, "human_request_resolve")
            assert frame["action"] == "answer"
            assert frame["choice"] == "PostgreSQL"

            await send_event(
                ws,
                human_request_event(
                    session_id,
                    "ev_hr_m",
                    request_id="hr_2",
                    questions=[
                        {
                            "header": "one",
                            "question": "wave frost maple rose",
                            "options": ["a1", "a2"],
                        },
                        {
                            "header": "two",
                            "question": "vale hill rain grove",
                            "options": ["b1", "b2"],
                        },
                    ],
                ),
            )
            await assert_no_command(ws, 0.5)
            async with (
                aiohttp.ClientSession() as http,
                http.post(url, json={"text": "stone harbor hill moss"}) as resp,
            ):
                assert resp.status == 400
                assert "one question at a time" in (await resp.json())["error"]["message"]
        finally:
            await close_ws(ws_session)

        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "waiting_human"


@pytest.mark.asyncio
async def test_multi_question_answers_as_per_question_objects(podium_config) -> None:
    """Test that multi question answers as per question objects."""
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
                            "header": "one",
                            "question": "wave frost maple rose",
                            "options": ["a1", "a2"],
                            "multiSelect": True,
                        },
                        {
                            "header": "two",
                            "question": "vale hill rain grove",
                            "options": ["b1", "b2"],
                        },
                    ],
                ),
            )
            await assert_no_command(ws, 0.5)
            async with aiohttp.ClientSession() as http:
                async with http.post(
                    url,
                    json={"answers": [{"choice": ["a1"]}, {"choice": ["b1", "b2"]}]},
                ) as resp:
                    assert resp.status == 400
                    assert "single-select" in (await resp.json())["error"]["message"]

                async with http.post(
                    url, json={"answers": [{"choice": "a1"}, {"text": "  "}]}
                ) as resp:
                    assert resp.status == 400

                async with http.post(
                    url, json={"answers": [{"choice": "a1"}, {"choice": "b3"}]}
                ) as resp:
                    assert resp.status == 400

                async with http.post(
                    url,
                    json={
                        "answers": [
                            {"choice": ["a1", "a2"]},
                            {"choice": "b1", "text": "river pine snow marsh"},
                        ]
                    },
                ) as resp:
                    assert resp.status == 202
            frame = await receive_command(ws, "human_request_resolve")
            assert frame["action"] == "answer"
            assert frame["request_id"] == "hr_obj"
            assert frame["answers"] == [
                {"choice": ["a1", "a2"]},
                {"choice": "b1", "text": "river pine snow marsh"},
            ]
        finally:
            await close_ws(ws_session)
        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "running"


@pytest.mark.asyncio
async def test_mcp_agent_question_answer_forms(podium_config) -> None:
    """MCP submits single, multiple, permission, text, and declined agent answers."""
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

            await send_event(
                ws,
                human_request_event(
                    session_id,
                    "ev_mcp_single",
                    request_id="hr_mcp_single",
                ),
            )
            await assert_no_command(ws, 0.5)
            single = await call_mcp_tool(
                pod,
                "submit_human_input",
                {
                    "session_id": session_id,
                    "turn_id": ctx.turn_id,
                    "choice": "PostgreSQL",
                },
            )
            assert single["isError"] is False
            assert single["structuredContent"]["status"] == "running"
            command = await receive_command(ws, "human_request_resolve")
            assert command["request_id"] == "hr_mcp_single"
            assert command["choice"] == "PostgreSQL"

            await send_event(
                ws,
                human_request_event(
                    session_id,
                    "ev_mcp_multiple",
                    request_id="hr_mcp_multiple",
                    questions=[
                        {
                            "header": "services",
                            "question": "Which services?",
                            "options": ["API", "Worker"],
                            "multiSelect": True,
                        },
                        {
                            "header": "region",
                            "question": "Which region?",
                            "options": ["East", "West"],
                        },
                    ],
                ),
            )
            await assert_no_command(ws, 0.5)
            multiple = await call_mcp_tool(
                pod,
                "submit_human_input",
                {
                    "session_id": session_id,
                    "turn_id": ctx.turn_id,
                    "answers": [
                        {"choice": ["API", "Worker"]},
                        {"choice": "West", "text": "nearest data center"},
                    ],
                },
            )
            assert multiple["isError"] is False
            command = await receive_command(ws, "human_request_resolve")
            assert command["request_id"] == "hr_mcp_multiple"
            assert command["answers"] == [
                {"choice": ["API", "Worker"]},
                {"choice": "West", "text": "nearest data center"},
            ]

            await send_event(
                ws,
                human_request_event(
                    session_id,
                    "ev_mcp_permission",
                    request_id="hr_mcp_permission",
                    kind="permission",
                    options=["Allow once", "Deny"],
                ),
            )
            await assert_no_command(ws, 0.5)
            rejected_decline = await call_mcp_tool(
                pod,
                "submit_human_input",
                {
                    "session_id": session_id,
                    "turn_id": ctx.turn_id,
                    "decline": True,
                },
            )
            assert rejected_decline["isError"] is True
            assert rejected_decline["structuredContent"]["status"] == 400
            assert rejected_decline["structuredContent"]["error"]["code"] == "invalid_arguments"

            permission = await call_mcp_tool(
                pod,
                "submit_human_input",
                {
                    "session_id": session_id,
                    "turn_id": ctx.turn_id,
                    "choice": "Deny",
                },
            )
            assert permission["isError"] is False
            command = await receive_command(ws, "human_request_resolve")
            assert command["request_id"] == "hr_mcp_permission"
            assert command["choice"] == "Deny"

            await send_event(
                ws,
                human_request_event(
                    session_id,
                    "ev_mcp_text",
                    request_id="hr_mcp_text",
                ),
            )
            await assert_no_command(ws, 0.5)
            free_text = await call_mcp_tool(
                pod,
                "submit_human_input",
                {
                    "session_id": session_id,
                    "turn_id": ctx.turn_id,
                    "text": "Use the existing database",
                },
            )
            assert free_text["isError"] is False
            command = await receive_command(ws, "human_request_resolve")
            assert command["request_id"] == "hr_mcp_text"
            assert command["choice"] == ""
            assert command["text"] == "Use the existing database"

            await send_event(
                ws,
                human_request_event(
                    session_id,
                    "ev_mcp_decline",
                    request_id="hr_mcp_decline",
                ),
            )
            await assert_no_command(ws, 0.5)
            declined = await call_mcp_tool(
                pod,
                "submit_human_input",
                {
                    "session_id": session_id,
                    "turn_id": ctx.turn_id,
                    "decline": True,
                },
            )
            assert declined["isError"] is False
            command = await receive_command(ws, "human_request_resolve")
            assert command["request_id"] == "hr_mcp_decline"
            assert command["action"] == "decline"
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_stream_user_message_persisted_as_human_origin(podium_config) -> None:
    """Test that stream user message persisted as human origin."""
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
                    content={"type": "text", "text": "lake olive wave teal"},
                    human_input=True,
                ),
            )

            await send_event(
                ws,
                make_event(
                    "message_chunk",
                    event_id="ev_a1",
                    session_id=session_id,
                    message_id="msg_asst",
                    role="assistant",
                    content={"type": "text", "text": "okay"},
                ),
            )
            await _wait_for_message(pod, ctx.turn_id, "msg_user")
        finally:
            await close_ws(ws_session)
        rows, _total = await pod.store.list_messages_by_turn(ctx.turn_id, 100, 0)
        by_message_id = {row["message_id"]: row for row in rows}
        assert by_message_id["msg_user"]["origin"] == "human"
        assert by_message_id["msg_user"]["role"] == "user"
        assert by_message_id["msg_user"]["content_text"] == "lake olive wave teal"


async def _wait_for_message(pod, turn_id: str, message_id: str) -> None:
    """Wait for message."""
    deadline = asyncio.get_running_loop().time() + 5
    while True:
        assert asyncio.get_running_loop().time() < deadline, (
            f"waiting message {message_id} olive willow moon violet when"
        )
        rows, _total = await pod.store.list_messages_by_turn(turn_id, 100, 0)
        if any(row["message_id"] == message_id for row in rows):
            return
        await asyncio.sleep(0.05)


@pytest.mark.asyncio
async def test_human_request_closed_withdraws_wait(podium_config) -> None:
    """Test that human request closed withdraws wait."""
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

        job_row = await pod.store.get_job(ctx.job_id)
        assert job_row["status"] == "running"
        assert job_row["wait_kind"] is None
        assert job_row["waiting_request_json"] is None

        job_frames = [f for f in collector.frames if f.get("frame") == "job"]
        assert job_frames, "waiting mist glade sage maple after must broadcast job frame"
        frame_job = job_frames[-1]["job"]
        assert frame_job["status"] == "running"
        assert frame_job["wait_kind"] is None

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
    """Test that human decline delivers decline decision."""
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

        async with (
            aiohttp.ClientSession() as http,
            http.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/human-input",
                json={"decline": True},
            ) as resp,
        ):
            assert resp.status == 409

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
    """Test that human decline validation matrix."""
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

            await send_event(ws, human_request_event(session_id, "ev_hr_p", kind="permission"))
            await assert_no_command(ws, 0.5)
            url = f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/human-input"
            async with aiohttp.ClientSession() as http:
                async with http.post(url, json={"decline": "yes"}) as resp:
                    assert resp.status == 400
                async with http.post(url, json={"decline": True, "choice": "PostgreSQL"}) as resp:
                    assert resp.status == 400
                async with http.post(
                    url, json={"decline": True, "text": "teal blue hill gold"}
                ) as resp:
                    assert resp.status == 400

                async with http.post(url, json={"decline": True}) as resp:
                    assert resp.status == 400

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
        assert ctx.human_request["title"] == "please confirm database type"
        assert ctx.human_request["description"] == "PostgreSQL or MySQL"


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
        assert payload["title"] == "please confirm database type"
        assert payload["description"] == "PostgreSQL or MySQL"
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
    """Test that tool call after terminate clears stale mark."""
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
    """Test that message after terminate keeps mark."""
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
                    content="brook moss linden shore decline, without iris violet teal forest continue.",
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
    """Test that tool call event lands in events with step."""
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

        baton_rows = [row for row in rows if row["event"] != "user_input"]
        by_event_id = {row["event_id"]: row for row in baton_rows}
        assert by_event_id["ev_tc_1"]["event"] == "tool_call"

        envelope = json.loads(by_event_id["ev_tc_1"]["payload_json"])
        assert envelope["subagent"] == "explore"

        assert by_event_id["ev_tc_1"]["step_id"] == "_main"
        assert by_event_id["ev_tc_2"]["step_id"] == "_main"


@pytest.mark.asyncio
async def test_attach_ack_carries_last_persisted_event_id_on_reconnect(podium_config) -> None:
    """Test that attach ack carries last persisted event id on reconnect."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        try:
            reply = await attach(ws_session[0], ctx, instance="baton@test/aaaaaa")
            ack = json.loads(reply.data)
            assert ack["cmd"] == "attach_ack"
            assert "last_event_id" not in ack
            event = make_event(
                "notice", event_id="ev_persist_1", session_id=session_id, provider="fake"
            )
            await send_event(ws_session[0], event)
            await asyncio.sleep(0.2)
            assert ctx.last_persisted_event_id == "ev_persist_1"
        finally:
            await close_ws(ws_session)

        ws_session = await connect_ws(pod, ctx.token)
        try:
            reply = await attach(ws_session[0], ctx, instance="baton@test/aaaaaa")
            ack = json.loads(reply.data)
            assert ack["cmd"] == "attach_ack"
            assert ack["last_event_id"] == "ev_persist_1"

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
    """Test that ack command downlink after persist."""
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
                assert asyncio.get_running_loop().time() < deadline, (
                    "willow forest violet maple ack timeout when"
                )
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
    """Test that session title event applies and notifies."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        collector = FrameCollector()
        pod.bus.subscribe(subscriber=collector, session_id=session_id, sub_id="test_title")
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            await attach(ws, ctx, instance="baton@test/aaaaaa")

            await send_event(
                ws,
                make_event(
                    "session_title",
                    event_id="ev_ti_1",
                    session_id=session_id,
                    title="user input original text",
                    source="first_input",
                ),
            )
            await assert_no_command(ws, 0.3)
            row = await pod.store.get_session(session_id)
            assert row["title"] == "test session"
            assert row["title_source"] == "derived"

            await send_event(
                ws,
                make_event(
                    "session_title",
                    event_id="ev_ti_2",
                    session_id=session_id,
                    title="fix login timeout when",
                    source="generated",
                ),
            )
            await assert_no_command(ws, 0.3)
            row = await pod.store.get_session(session_id)
            assert row["title"] == "fix login timeout when"
            assert row["title_source"] == "provider"

            await send_event(
                ws,
                make_event(
                    "session_title",
                    event_id="ev_ti_3",
                    session_id=session_id,
                    title="fix login timeout when",
                    source="generated",
                ),
            )
            await assert_no_command(ws, 0.3)

            assert await pod.store.rename_session(session_id, "shore grove flint thorn")
            await send_event(
                ws,
                make_event(
                    "session_title",
                    event_id="ev_ti_4",
                    session_id=session_id,
                    title="shore spring linden harbor title",
                    source="generated",
                ),
            )
            await assert_no_command(ws, 0.3)
            row = await pod.store.get_session(session_id)
            assert row["title"] == "shore grove flint thorn"
            assert row["title_source"] == "user"
        finally:
            await close_ws(ws_session)

        title_frames = [f for f in collector.frames if f.get("frame") == "session_title"]
        assert title_frames == [
            {
                "frame": "session_title",
                "session_id": session_id,
                "title": "fix login timeout when",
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
