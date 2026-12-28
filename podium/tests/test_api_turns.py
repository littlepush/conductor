"""Turn API tests (design doc §8.3 / §10 S2).

Coverage: append (404 / 409 / default fallback with defaults fixed and not
refreshed), agent passthrough (with and without), turn detail with all
fields, turn_id ownership checks, /api/turns* not existing, session turn list
in descending order, messages (user prompt visible + cross-turn ordering),
cancel matrix (command / SIGTERM / 409 when terminal, appendable again after
409), events paging, events carrying job_id / step_id.
"""

import asyncio
import json
import os
from dataclasses import replace

import aiohttp
import pytest

from conftest import find_turn_by_prompt, make_session, running_podium, wait_turn_terminal

FAKE_BATON = __import__("pathlib").Path(__file__).parent / "fake_baton.py"
WORKDIR = os.getcwd()


def fake_config(podium_config):
    return replace(podium_config, baton_exec=str(FAKE_BATON))


def observe_path(pod, name: str):
    return pod.config.home / f"observe-{name}.json"


async def create_session_http(pod, **body_overrides) -> dict:
    """Create a session over HTTP and return the response body (202)."""
    body = {"provider": "opencode", "workdir": WORKDIR, "text": "first task"}
    body.update(body_overrides)
    async with (
        aiohttp.ClientSession() as session,
        session.post(f"{pod.base_url}/api/sessions", json=body) as resp,
    ):
        assert resp.status == 202
        return await resp.json()


# ---- Append: 404 / enqueue when busy (§4.9 breaking change: the old 409 became 202 queued) ----


@pytest.mark.asyncio
async def test_append_turn_404_and_queued(podium_config) -> None:
    """Append: 404 when the session is missing; 202 queued when busy (no longer 409); the queued
    task starts automatically after the current one finishes; idle append falls back to the 202 pending form."""
    async with running_podium(fake_config(podium_config)) as pod:
        async with (
            aiohttp.ClientSession() as session,
            session.post(
                f"{pod.base_url}/api/sessions/cs_ghost/turns", json={"text": "hi"}
            ) as resp,
        ):
            assert resp.status == 404
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        os.environ["FAKE_SLEEP"] = "2"
        try:
            ctx = await pod.turn_manager.publish_turn(
                session_id=session_id,
                provider="fake",
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "sage rose olive fog"}],
            )
            # Append while busy: 202 queued form (202 + queue_id, no turn_id)
            async with (
                aiohttp.ClientSession() as session,
                session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns",
                    json={"text": "second"},
                ) as resp,
            ):
                assert resp.status == 202
                body = await resp.json()
                assert body["status"] == "queued"
                assert body["queue_id"].startswith("qu_")
                assert await pod.store.count_queued_tasks(session_id) == 1
            assert ctx.task is not None
            await asyncio.wait_for(ctx.task, timeout=15)
            # The queued task starts automatically after the original turn finishes (terminal-hook drain)
            queued_turn = await find_turn_by_prompt(pod.store, session_id, "second")
            assert queued_turn is not None
            row = await wait_turn_terminal(pod.store, queued_turn["turn_id"])
            # The controlled baton exits without a WS handshake (exit 0, no turn_finished), so
            # reconciliation may land on incomplete — either terminal state counts as a successful
            # handover; timing flakiness is not the concern of this case
            assert row["status"] in ("completed", "incomplete")
            assert await pod.store.count_queued_tasks(session_id) == 0
            # Idle append: back to the pending form (a new turn, different from the initial placeholder turn)
            async with (
                aiohttp.ClientSession() as session,
                session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns",
                    json={"text": "third"},
                ) as resp,
            ):
                assert resp.status == 202
                body = await resp.json()
                assert body["status"] == "pending"
                assert body["turn_id"].startswith("tn_")
                assert body["turn_id"] != ctx.turn_id
        finally:
            os.environ.pop("FAKE_SLEEP", None)


@pytest.mark.asyncio
async def test_append_default_fallback_fixed_not_refreshed(podium_config) -> None:
    """Default fallback + defaults fixed and not refreshed (D6 regression):
    first turn opencode -> second turn explicitly claude -> third turn omitted -> still opencode."""
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod, provider="opencode")
        session_id = created["session_id"]
        await wait_turn_terminal(pod.store, created["turn_id"])
        # Second turn switches provider explicitly
        async with (
            aiohttp.ClientSession() as session,
            session.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns",
                json={"provider": "claude", "text": "second"},
            ) as resp,
        ):
            assert resp.status == 202
            second_turn = (await resp.json())["turn_id"]
        await wait_turn_terminal(pod.store, second_turn)
        first_row = await pod.store.get_turn(created["turn_id"])
        second_row = await pod.store.get_turn(second_turn)
        # Third turn omits provider -> falls back to the session default (still opencode, not refreshed by claude)
        async with (
            aiohttp.ClientSession() as session,
            session.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns", json={"text": "third"}
            ) as resp,
        ):
            assert resp.status == 202
            third_turn = (await resp.json())["turn_id"]
        third = await pod.store.get_turn(third_turn)
        assert [r["provider"] for r in (first_row, second_row)] == ["opencode", "claude"]
        assert third["provider"] == "opencode"
        # Session default fixed: the session row was not refreshed by the second turn
        session_row = await pod.store.get_session(session_id)
        assert session_row["default_provider"] == "opencode"


@pytest.mark.asyncio
async def test_append_validation(podium_config) -> None:
    """Append validation: missing workdir 400; text and prompt together 400."""
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod)
        session_id = created["session_id"]
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns",
                json={"workdir": "/nonexistent-dir-xyz", "text": "hi"},
            ) as resp:
                assert resp.status == 400
            async with session.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns",
                json={"text": "hi", "prompt": [{"type": "text", "text": "hi"}]},
            ) as resp:
                assert resp.status == 400


# ---- Agent passthrough (HTTP-layer reflection of decision 11) ----


@pytest.mark.asyncio
async def test_agent_passthrough_via_http(podium_config) -> None:
    """Creation / append with an agent -> spawn argv contains --agent and turns.agent is persisted;
    without -> argv has no such parameter and turns.agent is NULL."""
    async with running_podium(fake_config(podium_config)) as pod:
        observe = observe_path(pod, "create")
        os.environ["FAKE_OBSERVE_FILE"] = str(observe)
        try:
            created = await create_session_http(pod, agent="plan")
        finally:
            os.environ.pop("FAKE_OBSERVE_FILE", None)
        session_id = created["session_id"]
        await wait_turn_terminal(pod.store, created["turn_id"])
        row = await pod.store.get_turn(created["turn_id"])
        assert row["agent"] == "plan"
        assert observe.exists()
        argv = json.loads(observe.read_text(encoding="utf-8"))["argv"]
        assert argv[argv.index("--agent") + 1] == "plan"

        # Append without an agent
        observe2 = observe_path(pod, "append")
        os.environ["FAKE_OBSERVE_FILE"] = str(observe2)
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns",
                    json={"text": "second"},
                ) as resp,
            ):
                assert resp.status == 202
                second = (await resp.json())["turn_id"]
        finally:
            os.environ.pop("FAKE_OBSERVE_FILE", None)
        await wait_turn_terminal(pod.store, second)
        row2 = await pod.store.get_turn(second)
        assert row2["agent"] is None
        assert observe2.exists()
        argv2 = json.loads(observe2.read_text(encoding="utf-8"))["argv"]
        assert "--agent" not in argv2


# ---- Detail / ownership checks / list / /api/turns does not exist ----


@pytest.mark.asyncio
async def test_thought_level_passthrough_via_http(podium_config) -> None:
    """thought_level (design D5/D7): create/append -> spawn argv contains the equals-form parameter and it is
    persisted and echoed; without -> argv has no such parameter and turns.thought_level is NULL."""
    async with running_podium(fake_config(podium_config)) as pod:
        observe = observe_path(pod, "tl-create")
        os.environ["FAKE_OBSERVE_FILE"] = str(observe)
        try:
            created = await create_session_http(pod, thought_level="high")
        finally:
            os.environ.pop("FAKE_OBSERVE_FILE", None)
        session_id = created["session_id"]
        await wait_turn_terminal(pod.store, created["turn_id"])
        row = await pod.store.get_turn(created["turn_id"])
        assert row["thought_level"] == "high"
        observation = json.loads(observe.read_text(encoding="utf-8"))
        argv = observation["argv"]
        # The equals form (a hard requirement, design D5)
        assert "--thought-level=high" in argv
        # The fake_baton side parses the equals semantics correctly
        assert observation["thought_level"] == "high"

        # Append with a value -> echoed in the detail; without -> argv has no parameter, column is NULL
        observe2 = observe_path(pod, "tl-append")
        os.environ["FAKE_OBSERVE_FILE"] = str(observe2)
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns",
                    json={"text": "second", "thought_level": "low"},
                ) as resp,
            ):
                assert resp.status == 202
                second = (await resp.json())["turn_id"]
        finally:
            os.environ.pop("FAKE_OBSERVE_FILE", None)
        await wait_turn_terminal(pod.store, second)
        row2 = await pod.store.get_turn(second)
        assert row2["thought_level"] == "low"
        observation2 = json.loads(observe2.read_text(encoding="utf-8"))
        assert "--thought-level=low" in observation2["argv"]

        observe3 = observe_path(pod, "tl-omit")
        os.environ["FAKE_OBSERVE_FILE"] = str(observe3)
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns",
                    json={"text": "third"},
                ) as resp,
            ):
                assert resp.status == 202
                third = (await resp.json())["turn_id"]
        finally:
            os.environ.pop("FAKE_OBSERVE_FILE", None)
        await wait_turn_terminal(pod.store, third)
        row3 = await pod.store.get_turn(third)
        assert row3["thought_level"] is None
        observation3 = json.loads(observe3.read_text(encoding="utf-8"))
        assert not any(a.startswith("--thought-level=") for a in observation3["argv"])


@pytest.mark.asyncio
async def test_model_passthrough_via_http(podium_config) -> None:
    """model (Issue #21): create/append -> spawn argv contains the equals-form parameter and it is persisted
    and echoed; append omitting it falls back to the session default (fixed, not refreshed); an explicit
    value overrides this turn only; orchestration turns ignore it (covered in test_publish_orchestrated.py)."""
    async with running_podium(fake_config(podium_config)) as pod:
        observe = observe_path(pod, "model-create")
        os.environ["FAKE_OBSERVE_FILE"] = str(observe)
        try:
            created = await create_session_http(pod, model="acme/big-one")
        finally:
            os.environ.pop("FAKE_OBSERVE_FILE", None)
        session_id = created["session_id"]
        await wait_turn_terminal(pod.store, created["turn_id"])
        row = await pod.store.get_turn(created["turn_id"])
        assert row["model"] == "acme/big-one"
        # The session default is fixed at creation (same reading as provider / workdir, D6)
        session_row = await pod.store.get_session(session_id)
        assert session_row["default_model"] == "acme/big-one"
        observation = json.loads(observe.read_text(encoding="utf-8"))
        # The equals form (the injection-protection rule, same as --thought-level)
        assert "--model=acme/big-one" in observation["argv"]
        assert observation["model"] == "acme/big-one"

        # Append with an explicit model -> persisted + argv; the session default stays put
        observe2 = observe_path(pod, "model-append")
        os.environ["FAKE_OBSERVE_FILE"] = str(observe2)
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns",
                    json={"text": "second", "model": "acme/small"},
                ) as resp,
            ):
                assert resp.status == 202
                second = (await resp.json())["turn_id"]
        finally:
            os.environ.pop("FAKE_OBSERVE_FILE", None)
        await wait_turn_terminal(pod.store, second)
        row2 = await pod.store.get_turn(second)
        assert row2["model"] == "acme/small"
        observation2 = json.loads(observe2.read_text(encoding="utf-8"))
        assert "--model=acme/small" in observation2["argv"]
        assert (await pod.store.get_session(session_id))["default_model"] == "acme/big-one"

        # Append omitting the model -> falls back to the session default and spawns with it
        observe3 = observe_path(pod, "model-omit")
        os.environ["FAKE_OBSERVE_FILE"] = str(observe3)
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns",
                    json={"text": "third"},
                ) as resp,
            ):
                assert resp.status == 202
                third = (await resp.json())["turn_id"]
        finally:
            os.environ.pop("FAKE_OBSERVE_FILE", None)
        await wait_turn_terminal(pod.store, third)
        row3 = await pod.store.get_turn(third)
        assert row3["model"] == "acme/big-one"
        observation3 = json.loads(observe3.read_text(encoding="utf-8"))
        assert "--model=acme/big-one" in observation3["argv"]


@pytest.mark.asyncio
async def test_model_validation_400(podium_config) -> None:
    """model: empty string / whitespace only / non-string -> 400 (the same non-empty-string validation as thought_level)."""
    async with running_podium(fake_config(podium_config)) as pod:
        async with aiohttp.ClientSession() as session:
            for bad in ("", "   ", 123, ["m"], {"value": "m"}):
                async with session.post(
                    f"{pod.base_url}/api/sessions", json=create_session_http_body(model=bad)
                ) as resp:
                    assert resp.status == 400, f"model={bad!r}"
                    assert (await resp.json())["error"]["code"] == "bad_request"
        _, total = await pod.store.list_sessions(50, 0)
        assert total == 0


def create_session_http_body(**overrides) -> dict:
    body = {"provider": "opencode", "workdir": WORKDIR, "text": "model validate"}
    body.update(overrides)
    return body


@pytest.mark.asyncio
async def test_turn_detail_and_ownership(podium_config) -> None:
    """Turn detail returns all business fields; a tid belonging to another session -> 404; missing session -> 404."""
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod)
        session_id, turn_id = created["session_id"], created["turn_id"]
        other_session = await make_session(pod.store)
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}"
            ) as resp:
                assert resp.status == 200
                detail = await resp.json()
                for key in (
                    "turn_id",
                    "session_id",
                    "provider",
                    "agent",
                    "workdir",
                    "status",
                    "stop_reason",
                    "exit_code",
                    "baton_instance",
                    "agent_session_id",
                    "error_code",
                    "error_message",
                    "created_at",
                    "started_at",
                    "finished_at",
                    "duration_ms",
                    "usage",
                    "prompt_summary",
                ):
                    assert key in detail, f"missing field: {key}"
                assert detail["turn_id"] == turn_id
            # A tid belonging to another session -> 404
            async with session.get(
                f"{pod.base_url}/api/sessions/{other_session}/turns/{turn_id}"
            ) as resp:
                assert resp.status == 404
            # Missing session -> 404
            async with session.get(f"{pod.base_url}/api/sessions/cs_ghost/turns/{turn_id}") as resp:
                assert resp.status == 404


@pytest.mark.asyncio
async def test_api_turns_path_does_not_exist(podium_config) -> None:
    """The /api/turns path does not exist (review decision 8): any /api/turns* -> 404."""
    async with (
        running_podium(fake_config(podium_config)) as pod,
        aiohttp.ClientSession() as session,
    ):
        for method, path in (
            ("GET", "/api/turns"),
            ("POST", "/api/turns"),
            ("GET", "/api/turns/tn_x"),
            ("GET", "/api/turns?session_id=cs_x"),
        ):
            async with session.request(
                method, f"{pod.base_url}{path}", json={"text": "hi"}
            ) as resp:
                assert resp.status == 404, f"{method} {path}"
                body = await resp.json()
                assert body["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_session_turns_list_ordered_desc(podium_config) -> None:
    """Session turn list: returns only this session's turns, ordered by creation time descending; missing session -> 404."""
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod)
        session_id, first_turn = created["session_id"], created["turn_id"]
        await wait_turn_terminal(pod.store, first_turn)
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns", json={"text": "second"}
            ) as resp:
                assert resp.status == 202
                second_turn = (await resp.json())["turn_id"]
            # Other sessions' turns must not leak in
            other = await make_session(pod.store)
            await pod.turn_manager.open_turn(
                session_id=other,
                provider="fake",
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "oak field teal grove session"}],
            )
            async with session.get(f"{pod.base_url}/api/sessions/{session_id}/turns") as resp:
                assert resp.status == 200
                body = await resp.json()
                ids = [item["turn_id"] for item in body["items"]]
                assert body["total"] == 2
                assert ids == [second_turn, first_turn]  # descending order
            async with session.get(f"{pod.base_url}/api/sessions/cs_ghost/turns") as resp:
                assert resp.status == 404


# ---- Messages (user prompt visible / cross-turn ordering) ----


@pytest.mark.asyncio
async def test_turn_and_session_messages(podium_config) -> None:
    """Turn history: the first entry is the user prompt (origin=podium); session history orders across turns by id."""
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod, text="first question")
        session_id, first_turn = created["session_id"], created["turn_id"]
        await wait_turn_terminal(pod.store, first_turn)
        # Attach an assistant message (simulating an aggregation result; before S3 it is inserted directly)
        await pod.store.insert_message(
            turn_id=first_turn,
            session_id=session_id,
            message_id="m1",
            role="assistant",
            origin="agent",
            content_blocks=[{"type": "text", "text": "first answer"}],
            content_text="first answer",
            started_at="2026-10-16T00:00:01.000Z",
        )
        # The second turn's user prompt
        async with (
            aiohttp.ClientSession() as session,
            session.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns",
                json={"text": "second question"},
            ) as resp,
        ):
            assert resp.status == 202
            second_turn = (await resp.json())["turn_id"]

        async with aiohttp.ClientSession() as session:
            # Turn history: the user prompt is first, the assistant message after
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{first_turn}/messages"
            ) as resp:
                assert resp.status == 200
                items = (await resp.json())["items"]
                assert [m["role"] for m in items] == ["user", "assistant"]
                assert items[0]["origin"] == "podium"
                assert items[0]["text"] == "first question"
                assert items[0]["content"] == [{"type": "text", "text": "first question"}]
                assert items[0]["synthetic_message_id"] is False
            # Full session history: ordered across turns by message id (user1, assistant1, user2)
            async with session.get(f"{pod.base_url}/api/sessions/{session_id}/messages") as resp:
                assert resp.status == 200
                items = (await resp.json())["items"]
                assert [m["text"] for m in items] == [
                    "first question",
                    "first answer",
                    "second question",
                ]
                assert items[-1]["turn_id"] == second_turn
            # Missing session -> 404
            async with session.get(f"{pod.base_url}/api/sessions/cs_ghost/messages") as resp:
                assert resp.status == 404
            async with session.get(
                f"{pod.base_url}/api/sessions/cs_ghost/turns/{first_turn}/messages"
            ) as resp:
                assert resp.status == 404


# ---- Cancel matrix (command / SIGTERM / 409 when terminal) ----


@pytest.mark.asyncio
async def test_cancel_via_command_with_active_connection(podium_config) -> None:
    """Cancel: with an active baton connection -> goes through the cancel_turn command (202 cancel_via=command)."""
    async with running_podium(fake_config(podium_config)) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        # open_turn directly (no spawn): focuses on verifying the "has connection -> command" segment
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        turn_id = ctx.turn_id

        class _FakeConn:
            sent: list = []

            async def send_json(self, frame: dict) -> None:
                _FakeConn.sent.append(frame)

        pod.turn_manager.attach_connection(ctx, _FakeConn())
        async with (
            aiohttp.ClientSession() as session,
            session.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
            ) as resp,
        ):
            assert resp.status == 202
            body = await resp.json()
            assert body["cancel_via"] == "command"
            assert body["turn_id"] == turn_id
        assert _FakeConn.sent[0]["cmd"] == "cancel_turn"
        assert _FakeConn.sent[0]["session_id"] == session_id


@pytest.mark.asyncio
async def test_cancel_via_sigterm_without_connection(podium_config) -> None:
    """Cancel: without an active connection -> SIGTERM fallback -> the turn ends cancelled; cancelling again after terminal -> 409."""
    os.environ["FAKE_SLEEP"] = "30"
    try:
        async with running_podium(fake_config(podium_config)) as pod:
            created = await create_session_http(pod)
            session_id, turn_id = created["session_id"], created["turn_id"]

            deadline = asyncio.get_running_loop().time() + 5
            row = await pod.store.get_turn(turn_id)
            while row["status"] == "pending" and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(0.02)
                row = await pod.store.get_turn(turn_id)
            assert row["status"] == "running"
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
                ) as resp:
                    assert resp.status == 202
                    assert (await resp.json())["cancel_via"] == "sigterm"
                # Wait for reconciliation: the baton receives SIGTERM and wraps up gracefully ->
                # exit 0 + no turn_finished -> incomplete? — the fake script is killed by SIGTERM ->
                # exit code -15 -> incomplete
                deadline = asyncio.get_running_loop().time() + 15
                status = None
                while asyncio.get_running_loop().time() < deadline:
                    row = await pod.store.get_turn(turn_id)
                    if row["status"] not in ("pending", "running"):
                        status = row["status"]
                        break
                    await asyncio.sleep(0.05)
                assert status in ("cancelled", "incomplete")
                # Cancelling again after the terminal state -> 409 turn_not_cancellable
                async with session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
                ) as resp:
                    assert resp.status == 409
                    assert (await resp.json())["error"]["code"] == "turn_not_cancellable"
    finally:
        os.environ.pop("FAKE_SLEEP", None)


# ---- tool_calls ?include=raw switch / events paging ----


@pytest.mark.asyncio
async def test_events_carry_job_and_step(podium_config) -> None:
    """Test that events carry job and step."""
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod)
        session_id, turn_id = created["session_id"], created["turn_id"]
        job_id = "jb_step_attr"
        await pod.store.insert_job(
            job_id=job_id,
            turn_id=turn_id,
            session_id=session_id,
            kind="step",
            step_id="s1",
            iteration=1,
            seq=1,
            provider="fake",
            agent=None,
            workdir="/tmp/x",
            prompt_json="[]",
            status="completed",
            created_at="2026-11-03T00:00:00.000Z",
        )
        await pod.store.insert_event(
            event_id="ev_step",
            turn_id=turn_id,
            session_id=session_id,
            event="tool_call",
            ts="2026-11-03T00:00:01.000Z",
            payload={"frame": "event"},
            job_id=job_id,
        )
        await pod.store.insert_event(
            event_id="ev_turn",
            turn_id=turn_id,
            session_id=session_id,
            event="user_input",
            ts="2026-11-03T00:00:00.500Z",
            payload={"frame": "event"},
        )
        async with aiohttp.ClientSession() as session:
            # Ownership check: a turn_id that does not belong to this session -> 404
            async with session.get(
                f"{pod.base_url}/api/sessions/cs_ghost/turns/{turn_id}/events"
            ) as resp:
                assert resp.status == 404
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/events"
            ) as resp:
                assert resp.status == 200
                items = (await resp.json())["items"]
        by_id = {item["event_id"]: item for item in items}
        assert by_id["ev_step"]["job_id"] == job_id
        assert by_id["ev_step"]["step_id"] == "s1"
        assert by_id["ev_turn"]["job_id"] is None
        assert by_id["ev_turn"]["step_id"] is None


# ---- Job detail ?include=prompt_history switch (W10 / G10) ----


@pytest.mark.asyncio
async def test_job_include_prompt_history_switch(podium_config) -> None:
    """Job detail: no prompt_history by default; ?include=prompt_history attaches it.

    When prompt_history_json is NULL in the database (never corrected), the
    with-parameter form returns []; with correction records, a string array in
    order. The list endpoint and the default form are unaffected by the parameter.
    """
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod)
        session_id, turn_id = created["session_id"], created["turn_id"]
        await wait_turn_terminal(pod.store, turn_id)
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs"
            ) as resp:
                assert resp.status == 200
                job_id = (await resp.json())["items"][0]["job_id"]

            # Default: the detail has no prompt_history; list items neither
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}"
            ) as resp:
                assert resp.status == 200
                detail = await resp.json()
                assert "prompt_history" not in detail
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs"
            ) as resp:
                item = (await resp.json())["items"][0]
                assert "prompt_history" not in item

            # Never corrected (NULL) + include -> []
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}"
                "?include=prompt_history"
            ) as resp:
                assert resp.status == 200
                detail = await resp.json()
                assert detail["prompt_history"] == []

            # Simulate two format-retry correction prompts (same shape as engine._append_prompt_history)
            await pod.store.update_job(
                job_id,
                prompt_history_json=json.dumps(["shore pond birch fog", "wave birch moss hill"]),
            )
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}"
                "?include=prompt_history"
            ) as resp:
                detail = await resp.json()
                assert detail["prompt_history"] == ["shore pond birch fog", "wave birch moss hill"]
            # Without the parameter still excluded (regression after writing to the database)
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}"
            ) as resp:
                detail = await resp.json()
                assert "prompt_history" not in detail


@pytest.mark.asyncio
async def test_events_paging_after_seq(podium_config) -> None:
    """events: ?after_seq= sequential paging; ownership check 404."""
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod)
        session_id, turn_id = created["session_id"], created["turn_id"]
        for i in range(3):
            await pod.store.insert_event(
                event_id=f"ev_{i}",
                turn_id=turn_id,
                session_id=session_id,
                event="notice",
                ts="2026-10-16T00:00:00.000Z",
                payload={"n": i},
            )
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/events?limit=2"
            ) as resp:
                body = await resp.json()

                assert body["items"][0]["event"] == "user_input"
                assert [item["payload"]["n"] for item in body["items"][1:]] == [0]
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/events"
                f"?after_seq={body['items'][0]['seq']}&limit=10"
            ) as resp:
                body = await resp.json()
                assert [item["payload"]["n"] for item in body["items"]] == [0, 1, 2]
                assert body["items"][0]["seq"] > 1
            async with session.get(
                f"{pod.base_url}/api/sessions/cs_ghost/turns/{turn_id}/events"
            ) as resp:
                assert resp.status == 404


@pytest.mark.asyncio
async def test_recent_message_chunks_returns_tail_in_event_order(podium_config) -> None:
    """The chunk endpoint skips other events and returns the newest chunk tail."""
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod)
        session_id, turn_id = created["session_id"], created["turn_id"]
        for i in range(5):
            await pod.store.insert_event(
                event_id=f"chunk_{i}",
                turn_id=turn_id,
                session_id=session_id,
                event="message_chunk",
                ts=f"2026-10-16T00:00:0{i}.000Z",
                payload={
                    "frame": "event",
                    "event": "message_chunk",
                    "subagent": None,
                    "data": {
                        "message_id": f"message_{i}",
                        "role": "assistant",
                    },
                },
                job_id="job_1",
            )
            await pod.store.insert_event(
                event_id=f"notice_{i}",
                turn_id=turn_id,
                session_id=session_id,
                event="notice",
                ts=f"2026-10-16T00:00:0{i}.500Z",
                payload={"n": i},
            )
        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/chunks?limit=2"
            ) as resp,
        ):
            assert resp.status == 200
            body = await resp.json()
            assert [item["event_id"] for item in body["items"]] == ["chunk_3", "chunk_4"]
            assert body["identities"] == [
                {
                    "message_id": f"message_{i}",
                    "role": "assistant",
                    "subagent": None,
                    "job_id": "job_1",
                }
                for i in range(5)
            ]


@pytest.mark.asyncio
async def test_recent_message_chunk_identities_source_follows_turn_state(podium_config) -> None:
    """Issue #331: a running turn derives chunk identities from its stored chunk rows;
    a terminal turn derives them from the aggregated messages rows — an aggregation row
    without chunk rows gets marked there, and a leftover chunk row without an
    aggregation row does not (direct update_turn keeps the leftover rows, so the
    assertions prove the source switched rather than the rows being gone)."""
    async with running_podium(fake_config(podium_config)) as pod:

        async def insert_chunk(
            session_id: str, turn_id: str, event_id: str, message_id: str
        ) -> None:
            await pod.store.insert_event(
                event_id=event_id,
                turn_id=turn_id,
                session_id=session_id,
                event="message_chunk",
                ts="2026-10-16T00:00:00.000Z",
                payload={
                    "frame": "event",
                    "event": "message_chunk",
                    "subagent": None,
                    "data": {"message_id": message_id, "role": "assistant"},
                },
                job_id="job_1",
            )

        async def insert_agent_message(session_id: str, turn_id: str, message_id: str) -> None:
            await pod.store.insert_message(
                turn_id=turn_id,
                session_id=session_id,
                message_id=message_id,
                role="assistant",
                origin="agent",
                content_blocks=[{"type": "text", "text": "streamed output"}],
                content_text="streamed output",
                started_at="2026-10-16T00:00:00.000Z",
                ended_at="2026-10-16T00:00:01.000Z",
                subagent=None,
                synthetic=True,
                job_id="job_1",
            )

        # The running turn: identities come from the stored chunk rows only —
        # an aggregation row whose chunks have not arrived yet is not marked
        running = await create_session_http(pod)
        run_sid, run_tid = running["session_id"], running["turn_id"]
        await insert_agent_message(run_sid, run_tid, "agg_run")
        await insert_chunk(run_sid, run_tid, "ev_ck_run", "chunk_only_run")
        async with (
            aiohttp.ClientSession() as session,
            session.get(f"{pod.base_url}/api/sessions/{run_sid}/turns/{run_tid}/chunks") as resp,
        ):
            assert resp.status == 200
            body = await resp.json()
        assert body["identities"] == [
            {
                "message_id": "chunk_only_run",
                "role": "assistant",
                "subagent": None,
                "job_id": "job_1",
            }
        ]

        # The terminal turn: identities come from the messages rows only — the
        # user-prompt row is not an output message, and the leftover chunk row of
        # a message without an aggregation row is not marked either
        done = await create_session_http(pod)
        done_sid, done_tid = done["session_id"], done["turn_id"]
        await insert_agent_message(done_sid, done_tid, "agg_done")
        await pod.store.insert_message(
            turn_id=done_tid,
            session_id=done_sid,
            message_id="user_done",
            role="user",
            origin="podium",
            content_blocks=[{"type": "text", "text": "first task"}],
            content_text="first task",
            started_at="2026-10-16T00:00:00.000Z",
        )
        await insert_chunk(done_sid, done_tid, "ev_ck_done", "chunk_only_done")
        await pod.store.update_turn(
            done_tid, status="completed", finished_at="2026-10-16T00:00:02.000Z"
        )
        async with (
            aiohttp.ClientSession() as session,
            session.get(f"{pod.base_url}/api/sessions/{done_sid}/turns/{done_tid}/chunks") as resp,
        ):
            assert resp.status == 200
            body = await resp.json()
        assert body["identities"] == [
            {"message_id": "agg_done", "role": "assistant", "subagent": None, "job_id": "job_1"}
        ]
