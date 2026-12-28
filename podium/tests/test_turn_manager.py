"""turn_manager tests: publish mutual exclusion / spawn / the reconciliation matrix /
startup recovery / agent passthrough (§10 S1).

Coverage:
- the reconciliation matrix (§6.4 authoritative table, pure-function exhaustive):
  exit 0 (with/without turn_finished, each stop_reason) / 2 / 3 / 4 / 130 /
  negative signal -> completed / cancelled / error / incomplete /
  failed(startup_check_failed + stderr) / failed(attach_rejected);
- spawn failure (baton_exec does not exist) -> turn failed (error_code=spawn_failed);
- the exit-code matrix with a controlled script playing baton (exit 2 with
  stderr / 3 / 4 / 130 / 0);
- **startup recovery** (D14): preset running / pending turn rows -> after the
  instance starts they are all marked incomplete (error_code=server_restarted)
  and the corresponding session can publish again without a 409;
- **concurrent mutual exclusion** (D13): concurrent calls to the publish entry
  from one process — exactly one wins and one is rejected for the same session;
  different sessions are unaffected in parallel;
- **agent passthrough** (decision 11): publishing with an agent -> spawn argv
  contains --agent and turns.agent is persisted; without -> argv has no such
  parameter and turns.agent is NULL;
- spawn injection observation: BATON_AUTH_TOKEN / BATON_SERVER_URL (loopback +
  the actual port).
"""

import asyncio
import json
import os
from dataclasses import replace

import aiohttp
import pytest

from conftest import make_session, running_podium
from podium.conductor.engine import OrchestrationHandle
from podium.conductor.jobs import ActiveTurn
from podium.ids import new_job_id, new_turn_id, now_ts
from podium.turn_manager import (
    SessionBusy,
    reconcile_exit,
    validate_prompt_blocks,
)

FAKE_BATON = __import__("pathlib").Path(__file__).parent / "fake_baton.py"


def fake_config(podium_config, tmp_path, *, extra_env=None):
    """Config with baton_exec swapped to the controlled script (the observation file lives in the test's tmp directory)."""
    return replace(podium_config, baton_exec=str(FAKE_BATON))


# ---- Reconciliation matrix (pure-function exhaustive, §6.4 authoritative table) ----


@pytest.mark.parametrize(
    ("exit_code", "stop_reason", "expected_status", "expected_error_code"),
    [
        (0, "end_turn", "completed", None),
        (0, "cancelled", "cancelled", None),
        (0, "error", "error", None),
        (0, None, "incomplete", None),  # exit 0 without turn_finished -> incomplete
        (2, None, "failed", "startup_check_failed"),
        (3, None, "failed", "attach_rejected"),
        (4, None, "error", None),
        (130, None, "incomplete", None),  # killed by a signal
        (-9, None, "incomplete", None),  # SIGKILL
        (1, None, "incomplete", None),  # fallback for undefined exit codes
    ],
)
def test_reconcile_exit_matrix(
    exit_code: int, stop_reason, expected_status: str, expected_error_code
) -> None:
    status, error_code, _ = reconcile_exit(exit_code, stop_reason, "")
    assert status == expected_status
    assert error_code == expected_error_code


def test_reconcile_exit_stderr_tail_into_error_message() -> None:
    """exit 2: the stderr tail goes into error_message (truncated to 4KB by the caller)."""
    _, error_code, message = reconcile_exit(
        2, None, "  catalog birch meadow blue wind during:nope  \n"
    )
    assert error_code == "startup_check_failed"
    assert message == "catalog birch meadow blue wind during:nope"


def test_reconcile_exit_startup_check_prefers_stdout_tail() -> None:
    """Test that reconcile exit startup check prefers stdout tail."""
    message = reconcile_exit(2, None, "", "dawn teal moss teal failure: unknown agent YOLO\n")[2]
    assert message == "dawn teal moss teal failure: unknown agent YOLO"


def test_reconcile_exit_startup_check_fixed_message_when_both_empty() -> None:
    """Test that reconcile exit startup check fixed message when both empty."""
    _, error_code, message = reconcile_exit(2, None, "", "")
    assert error_code == "startup_check_failed"
    assert (
        message
        == "baton exited with code 2 and no error output was captured (both stdout and stderr are empty)"
    )


def test_reconcile_exit_turn_error_carries_stderr_tail() -> None:
    """exit 4 (turn error): the stderr tail goes into error_message so the UI no longer shows unknown with an empty reason (Issue #49)."""
    status, error_code, message = reconcile_exit(
        4, None, "agent error response code=-32602: Invalid params\n"
    )
    assert status == "error"
    assert error_code is None
    assert message == "agent error response code=-32602: Invalid params"


def test_reconcile_exit_turn_error_prefers_stdout_tail() -> None:
    """Test that reconcile exit turn error prefers stdout tail."""
    message = reconcile_exit(
        4, None, "", "agent session create failure: grove sage willow ridge\n"
    )[2]
    assert message == "agent session create failure: grove sage willow ridge"


def test_reconcile_exit_turn_error_fallback_when_both_empty() -> None:
    """Test that reconcile exit turn error fallback when both empty."""
    message = reconcile_exit(4, None, "  \n", "")[2]
    assert (
        message
        == "baton exited with code 4 and no error output was captured (both stdout and stderr are empty)"
    )


@pytest.mark.parametrize("error_code", ["model_apply_failed", "provider_auth_failed"])
def test_reconcile_exit_preserves_managed_fatal_error(error_code: str) -> None:
    status, actual_code, message = reconcile_exit(
        2,
        None,
        "startup check failed",
        fatal_error_code=error_code,
        fatal_error_message="managed provider rejected the request",
    )

    assert status == "failed"
    assert actual_code == error_code
    assert message == "managed provider rejected the request"


def test_validate_prompt_blocks() -> None:
    """Block whitelist: text / resource_link pass; empty lists / non-whitelist / non-blocks are rejected."""
    validate_prompt_blocks([{"type": "text", "text": "hi"}])
    validate_prompt_blocks([{"type": "resource_link", "uri": "file:///x"}])
    with pytest.raises(Exception, match="must not be empty"):
        validate_prompt_blocks([])
    with pytest.raises(Exception, match="allowlist"):
        validate_prompt_blocks([{"type": "image"}])
    with pytest.raises(Exception, match="allowlist"):
        validate_prompt_blocks(["text"])


# ---- Spawn failure ----


@pytest.mark.asyncio
async def test_cancel_unstarted_turn_never_runs_process(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )

        await pod.turn_manager.cancel_unstarted_turn(ctx)

        turn = await pod.store.get_turn(ctx.turn_id)
        job = await pod.store.get_job(ctx.job_id)
        assert turn["status"] == "cancelled"
        assert job["status"] == "cancelled"
        assert pod.turn_manager.active_turn_by_id(ctx.turn_id) is None
        assert ctx.task is None


def _chunk_payload(event_id: str, message_id: str) -> dict:
    """A minimal message_chunk event payload (the shape the ingest pipeline writes)."""
    return {
        "frame": "event",
        "protocol": 1,
        "event": "message_chunk",
        "event_id": event_id,
        "ts": now_ts(),
        "data": {"message_id": message_id, "delta_text": "hi"},
    }


@pytest.mark.asyncio
async def test_turn_terminal_state_deletes_chunk_events(podium_config) -> None:
    """Issue #331: the terminal-state write deletes the turn's message_chunk events —
    only that event type of only that turn; other events and the next turn keep theirs."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        turn_id = ctx.turn_id
        await pod.store.insert_event(
            event_id="ev_ck_1",
            turn_id=turn_id,
            session_id=session_id,
            event="message_chunk",
            ts=now_ts(),
            payload=_chunk_payload("ev_ck_1", "m1"),
        )
        await pod.store.insert_event(
            event_id="ev_ck_2",
            turn_id=turn_id,
            session_id=session_id,
            event="message_chunk",
            ts=now_ts(),
            payload=_chunk_payload("ev_ck_2", "m2"),
        )
        await pod.store.insert_event(
            event_id="ev_tool",
            turn_id=turn_id,
            session_id=session_id,
            event="tool_call",
            ts=now_ts(),
            payload={"frame": "event", "event": "tool_call", "event_id": "ev_tool", "data": {}},
        )
        # The aggregated row of a streamed message (its chunk rows are deleted at the terminal state)
        await pod.store.insert_message(
            turn_id=turn_id,
            session_id=session_id,
            message_id="m1",
            role="assistant",
            origin="agent",
            content_blocks=[{"type": "text", "text": "streamed output"}],
            content_text="streamed output",
            started_at=now_ts(),
            ended_at=now_ts(),
            subagent=None,
            synthetic=True,
            job_id=ctx.job_id,
        )

        await pod.turn_manager.cancel_unstarted_turn(ctx)

        assert (await pod.store.get_turn(turn_id))["status"] == "cancelled"
        assert await pod.store.list_recent_message_chunks(turn_id, limit=10) == []
        remaining = await pod.store.get_events(turn_id)
        # the podium-native user_input and the preset tool_call survive; both chunk rows are gone
        assert [row["event"] for row in remaining] == ["user_input", "tool_call"]
        # the identities survive the deletion: a terminal turn derives them from the messages rows
        identities = await pod.store.list_message_chunk_identities(turn_id)
        assert [identity["message_id"] for identity in identities] == ["m1"]
        assert identities[0]["job_id"] == ctx.job_id
        # The session is free again; the follow-up turn's chunks are untouched
        ctx2 = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi again"}],
        )
        await pod.store.insert_event(
            event_id="ev_ck_3",
            turn_id=ctx2.turn_id,
            session_id=session_id,
            event="message_chunk",
            ts=now_ts(),
            payload=_chunk_payload("ev_ck_3", "m3"),
        )
        assert len(await pod.store.list_recent_message_chunks(ctx2.turn_id, limit=10)) == 1


def _tool_payload(event_id: str, tool_call_id: str, status: str, ts: str, **extra: object) -> dict:
    """A minimal tool_call event payload (a state patch with a full data copy)."""
    return {
        "frame": "event",
        "protocol": 1,
        "event": "tool_call",
        "event_id": event_id,
        "ts": ts,
        "data": {"tool_call_id": tool_call_id, "status": status, **extra},
    }


@pytest.mark.asyncio
async def test_turn_terminal_state_prunes_superseded_tool_patches(podium_config) -> None:
    """Issue #331: the terminal-state write deletes a turn's superseded tool_call
    patches (all but the last patch per tool_call_id); the kept last patch inherits
    the first patch's ts as started_at when its report lacks the field, so the
    snapshot fold output is unchanged; patches stay while the turn runs."""
    t1000 = "2026-10-16T08:30:00.000Z"
    t1100 = "2026-10-16T08:30:01.100Z"
    t1200 = "2026-10-16T08:30:01.200Z"
    t1300 = "2026-10-16T08:30:01.300Z"
    t1500 = "2026-10-16T08:30:01.500Z"
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        turn_id = ctx.turn_id

        async def insert_tool(event_id: str, payload: dict, ts: str) -> None:
            await pod.store.insert_event(
                event_id=event_id,
                turn_id=turn_id,
                session_id=session_id,
                event="tool_call",
                ts=ts,
                payload=payload,
                job_id=ctx.job_id,
            )

        async def tool_event_ids() -> list[str]:
            rows = await pod.store.get_events(turn_id)
            return [row["event_id"] for row in rows if row["event"] == "tool_call"]

        await insert_tool("ev_a_p", _tool_payload("ev_a_p", "call_a", "pending", t1000), t1000)
        await insert_tool("ev_a_i", _tool_payload("ev_a_i", "call_a", "in_progress", t1200), t1200)
        await insert_tool(
            "ev_a_c",
            _tool_payload("ev_a_c", "call_a", "completed", t1500, raw={"rawOutput": "ok"}),
            t1500,
        )
        await insert_tool("ev_b_p", _tool_payload("ev_b_p", "call_b", "pending", t1100), t1100)
        await insert_tool("ev_b_i", _tool_payload("ev_b_i", "call_b", "in_progress", t1300), t1300)
        # while the turn runs every patch stays (a resend dedupes by event_id)
        assert await tool_event_ids() == ["ev_a_p", "ev_a_i", "ev_a_c", "ev_b_p", "ev_b_i"]

        await pod.turn_manager.cancel_unstarted_turn(ctx)

        # only the last patch per call survives, with the backfilled started_at
        assert await tool_event_ids() == ["ev_a_c", "ev_b_i"]
        rows = await pod.store.get_events(turn_id)
        assert any(row["event"] == "user_input" for row in rows)
        payload_by_id = {row["event_id"]: json.loads(row["payload_json"])["data"] for row in rows}
        assert payload_by_id["ev_a_c"]["started_at"] == t1000
        assert payload_by_id["ev_b_i"]["started_at"] == t1100
        # the snapshot fold output matches the pre-prune fold
        snapshot_rows = await pod.store.turn_snapshot_rows(turn_id)
        tools = [
            json.loads(row["payload_json"])["data"]
            for row in snapshot_rows
            if row["event"] == "tool_call"
        ]
        assert [(tool["status"], tool["started_at"], tool.get("ended_at")) for tool in tools] == [
            ("completed", t1000, t1500),
            ("in_progress", t1100, None),
        ]


@pytest.mark.asyncio
async def test_spawn_failure_marks_failed(podium_config) -> None:
    """baton_exec does not exist -> turn failed (error_code=spawn_failed) + the active mapping is released."""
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
        assert ctx.task is not None
        await asyncio.wait_for(ctx.task, timeout=10)
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["status"] == "failed"
        assert row["error_code"] == "spawn_failed"
        assert row["error_message"]
        assert row["finished_at"] is not None
        # The active mapping is released: the same session can publish again immediately
        ctx2 = await pod.turn_manager.publish_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        assert ctx2.task is not None
        await asyncio.wait_for(ctx2.task, timeout=10)


# ---- Controlled script exit-code matrix ----


async def _run_fake_exit(pod, session_id: str, exit_code: int, stderr: str = "", stdout: str = ""):
    """Run the controlled baton once with the given exit code; returns the turn row."""
    import os

    observe = pod.config.home / f"observe-{session_id}.json"
    os.environ["FAKE_EXIT_CODE"] = str(exit_code)
    os.environ["FAKE_STDERR"] = stderr
    os.environ["FAKE_STDOUT"] = stdout
    os.environ["FAKE_OBSERVE_FILE"] = str(observe)
    try:
        ctx = await pod.turn_manager.publish_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        assert ctx.task is not None
        await asyncio.wait_for(ctx.task, timeout=15)
        row = await pod.store.get_turn(ctx.turn_id)
        assert observe.exists(), (
            "the fake baton did not write the observation file (did the spawn happen?)"
        )
        observation = json.loads(observe.read_text(encoding="utf-8"))
        return row, ctx, observation
    finally:
        for name in ("FAKE_EXIT_CODE", "FAKE_STDERR", "FAKE_STDOUT", "FAKE_OBSERVE_FILE"):
            os.environ.pop(name, None)


@pytest.mark.asyncio
async def test_exit_2_startup_check_failed_with_stderr(podium_config) -> None:
    """exit 2 -> failed(startup_check_failed), the stderr tail goes into error_message."""
    async with running_podium(fake_config(podium_config, None)) as pod:
        session_id = await make_session(pod.store)
        row, _, _ = await _run_fake_exit(
            pod, session_id, 2, stderr="rose spring pond maple failure:provider not installed\n"
        )
        assert row["status"] == "failed"
        assert row["error_code"] == "startup_check_failed"
        assert "provider not installed" in (row["error_message"] or "")
        assert row["exit_code"] == 2


@pytest.mark.asyncio
async def test_exit_3_attach_rejected(podium_config) -> None:
    """exit 3 -> failed(attach_rejected)."""
    async with running_podium(fake_config(podium_config, None)) as pod:
        session_id = await make_session(pod.store)
        row, _, _ = await _run_fake_exit(pod, session_id, 3)
        assert row["status"] == "failed"
        assert row["error_code"] == "attach_rejected"


@pytest.mark.asyncio
async def test_exit_4_error(podium_config) -> None:
    """Test that exit 4 error."""
    async with running_podium(fake_config(podium_config, None)) as pod:
        session_id = await make_session(pod.store)
        row, _, _ = await _run_fake_exit(pod, session_id, 4)
        assert row["status"] == "error"


# ---- Execution environment hint injection (simple turns) ----


@pytest.mark.asyncio
async def test_simple_turn_prompt_appends_environment_hint(podium_config) -> None:
    """A simple turn's delivered blocks end with the environment hint (no step line);
    the job row records the delivered blocks while the turn row keeps the user's original blocks."""
    async with running_podium(fake_config(podium_config, None)) as pod:
        session_id = await make_session(pod.store)
        _, ctx, _ = await _run_fake_exit(pod, session_id, 2)
        job = await pod.store.get_job(ctx.job_id)
        blocks = json.loads(job["prompt_json"])
        # The user's original block stays the first text block (skill-token translation safety)
        assert blocks[0] == {"type": "text", "text": "hi"}
        assert "Conductor does not monitor background work" in blocks[-2]["text"]
        hint = blocks[-1]
        assert hint["type"] == "text"
        assert f"Current SessionId: {session_id}" in hint["text"]
        assert f"TurnId for this turn: {ctx.turn_id}" in hint["text"]
        assert "Current step" not in hint["text"]
        # The turn row keeps the user's original blocks (no hint, no processing)
        turn_row = await pod.store.get_turn(ctx.turn_id)
        assert json.loads(turn_row["prompt_json"]) == [{"type": "text", "text": "hi"}]


@pytest.mark.asyncio
async def test_exit_4_stdout_tail_into_error_message(podium_config) -> None:
    """Test that exit 4 stdout tail into error message."""
    async with running_podium(fake_config(podium_config, None)) as pod:
        session_id = await make_session(pod.store)
        row, _, _ = await _run_fake_exit(
            pod, session_id, 4, stdout="agent session create failure: grove sage willow ridge\n"
        )
        assert row["status"] == "error"
        assert "agent session create failure: grove sage willow ridge" in (
            row["error_message"] or ""
        )


@pytest.mark.asyncio
async def test_exit_4_no_output_fallback_note(podium_config) -> None:
    """Test that exit 4 no output fallback note."""
    async with running_podium(fake_config(podium_config, None)) as pod:
        session_id = await make_session(pod.store)
        row, _, _ = await _run_fake_exit(pod, session_id, 4)
        assert row["status"] == "error"
        assert (
            row["error_message"]
            == "baton exited with code 4 and no error output was captured (both stdout and stderr are empty)"
        )


@pytest.mark.asyncio
async def test_exit_130_incomplete(podium_config) -> None:
    """exit 130 -> incomplete (the result is unknown, for a human to decide)."""
    async with running_podium(fake_config(podium_config, None)) as pod:
        session_id = await make_session(pod.store)
        row, _, _ = await _run_fake_exit(pod, session_id, 130)
        assert row["status"] == "incomplete"


@pytest.mark.asyncio
async def test_incomplete_turn_gets_backfilled_duration_ms(podium_config) -> None:
    """Test that incomplete turn gets backfilled duration ms."""
    async with running_podium(fake_config(podium_config, None)) as pod:
        session_id = await make_session(pod.store)
        os.environ["FAKE_SLEEP"] = "2"
        try:
            ctx = await pod.turn_manager.publish_turn(
                session_id=session_id,
                provider="fake",
                workdir="/tmp/x",
                prompt_blocks=[{"type": "text", "text": "hi"}],
            )

            await pod.store.update_turn(ctx.turn_id, started_at=now_ts())
            assert ctx.task is not None
            await asyncio.wait_for(ctx.task, timeout=15)
            row = await pod.store.get_turn(ctx.turn_id)
        finally:
            os.environ.pop("FAKE_SLEEP", None)
        assert row["status"] == "incomplete"
        assert row["started_at"] is not None
        assert row["finished_at"] is not None

        assert isinstance(row["duration_ms"], int) and row["duration_ms"] > 0


@pytest.mark.asyncio
async def test_exit_0_without_turn_finished_incomplete(podium_config) -> None:
    """exit 0 without turn_finished -> incomplete (the reconciliation fallback)."""
    async with running_podium(fake_config(podium_config, None)) as pod:
        session_id = await make_session(pod.store)
        row, _, _ = await _run_fake_exit(pod, session_id, 0)
        assert row["status"] == "incomplete"


@pytest.mark.asyncio
async def test_runner_finalized_turn_deletes_chunk_events(podium_config) -> None:
    """Issue #331: the runner-driven finalize (exit 130 -> incomplete) deletes the
    turn's message_chunk events the same way."""
    async with running_podium(fake_config(podium_config, None)) as pod:
        session_id = await make_session(pod.store)
        os.environ["FAKE_EXIT_CODE"] = "130"
        try:
            ctx = await pod.turn_manager.open_turn(
                session_id=session_id,
                provider="fake",
                workdir="/tmp/x",
                prompt_blocks=[{"type": "text", "text": "hi"}],
            )
            await pod.store.insert_event(
                event_id="ev_ck_run",
                turn_id=ctx.turn_id,
                session_id=session_id,
                event="message_chunk",
                ts=now_ts(),
                payload=_chunk_payload("ev_ck_run", "m1"),
            )
            pod.turn_manager.start_turn(ctx)
            assert ctx.task is not None
            await asyncio.wait_for(ctx.task, timeout=15)
        finally:
            os.environ.pop("FAKE_EXIT_CODE", None)
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["status"] == "incomplete"
        assert await pod.store.list_recent_message_chunks(ctx.turn_id, limit=10) == []


# ---- User-input message frame ----


@pytest.mark.asyncio
async def test_publish_broadcasts_user_message_frame_after_turn_frame(podium_config) -> None:
    """The user input is pushed as a message frame right after the pending turn frame (§8.4):
    payload matches the history endpoint entry exactly, so a live subscriber renders the
    user input without waiting for a reconnect or a page refresh."""
    from podium.bus import Subscriber
    from podium.serializers import message_to_api

    async with running_podium(fake_config(podium_config, None)) as pod:
        session_id = await make_session(pod.store)
        sub: Subscriber = Subscriber(maxsize=500, on_overflow=lambda: None)
        pod.bus.subscribe(subscriber=sub, session_id=session_id, sub_id=f"test-{session_id}")

        ctx = await pod.turn_manager.publish_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        assert ctx.task is not None
        await asyncio.wait_for(ctx.task, timeout=15)

        frames = []
        while not sub.queue.empty():
            frames.append(sub.queue.get_nowait())
        # Frame order: the turn frame (pending) goes first, the user_input event frame
        # follows (the first-class event of the 2026-11-03 event model finalization), and the
        # user-input message frame follows. Reversing the order would drop the message at the
        # client (the turn entry does not exist yet).
        assert frames[0]["frame"] == "turn"
        assert frames[0]["turn_id"] == ctx.turn_id
        assert frames[0]["turn"]["status"] == "pending"
        assert frames[1]["frame"] == "event"
        assert frames[1]["event"]["event"] == "user_input"
        assert frames[1]["event"]["data"]["text"] == "hi"
        assert frames[2]["frame"] == "message"
        message = frames[2]["message"]
        assert message["turn_id"] == ctx.turn_id
        assert message["session_id"] == session_id
        assert message["role"] == "user"
        assert message["origin"] == "podium"
        assert message["message_id"] == f"p_{ctx.turn_id}"
        assert message["text"] == "hi"
        # Same payload shape as the history endpoint entry: built by the same
        # serializer over the row read back from the database
        rows, _total = await pod.store.list_messages_by_turn(ctx.turn_id, limit=10, offset=0)
        assert [message_to_api(rows[0])] == [message]


# ---- Startup recovery (D14) ----


@pytest.mark.asyncio
async def test_startup_recovery_marks_nonterminal_incomplete(podium_config, tmp_path) -> None:
    """Preset running / pending turn rows -> after the instance starts they are all incomplete(server_restarted);
    the corresponding session can publish again without a 409."""
    from podium.ids import new_turn_id, now_ts

    # Preset: write two non-terminal turns directly into the home database (simulating leftovers from the last process death)
    config = podium_config
    config.ensure_dirs()
    from podium.db import Database

    db = Database(config.db_path)
    await db.connect()
    await db.init_schema()
    store = Database_store_wrapper(db)
    session_a = await make_session(store, default_provider="fake")
    session_b = await make_session(store, default_provider="fake")
    for session_id in (session_a, session_b):
        await store.insert_turn(
            turn_id=new_turn_id(),
            session_id=session_id,
            provider="fake",
            agent=None,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "stale"}],
            status="running",
            created_at=now_ts(),
        )
    await store.insert_turn(
        turn_id=new_turn_id(),
        session_id=session_a,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "stale"}],
        status="pending",
        created_at=now_ts(),
    )
    await db.close()

    # The instance starts (recovery happens before the listener comes up)
    async with running_podium(config) as pod:
        for session_id in (session_a, session_b):
            active = await pod.store.get_active_turn(session_id)
            assert active is None, "no in-flight turn should remain after startup recovery"
        # session_a can publish again without a 409
        ctx = await pod.turn_manager.publish_turn(
            session_id=session_a,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        assert ctx.task is not None
        await asyncio.wait_for(ctx.task, timeout=15)
        # The history rows with incomplete + server_restarted are visible in the database
        import aiosqlite

        async with (
            aiosqlite.connect(config.db_path) as conn,
            conn.execute(
                "SELECT COUNT(*) FROM turns WHERE status = 'incomplete'"
                " AND error_code = 'server_restarted'"
            ) as cursor,
        ):
            count = (await cursor.fetchone())[0]
        assert count == 3  # 2 running + 1 pending


@pytest.mark.asyncio
async def test_startup_recovery_deletes_interrupted_turns_chunk_events(podium_config) -> None:
    """Issue #331: the turns the startup recovery marks incomplete just became terminal —
    their message_chunk events are removed. A declared-wait turn stays running and keeps
    its chunk events."""
    from podium.db import Database

    # Auto-continue off: this test reads the preset rows only, nothing republishes
    config = replace(podium_config, auto_continue_restarted=False)
    config.ensure_dirs()
    db = Database(config.db_path)
    await db.connect()
    await db.init_schema()
    store = Database_store_wrapper(db)
    session_a = await make_session(store, default_provider="fake")
    session_b = await make_session(store, default_provider="fake")
    turn_a = new_turn_id()
    await store.insert_turn(
        turn_id=turn_a,
        session_id=session_a,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "stale"}],
        status="running",
        created_at=now_ts(),
    )
    await store.insert_event(
        event_id="ev_ck_a",
        turn_id=turn_a,
        session_id=session_a,
        event="message_chunk",
        ts=now_ts(),
        payload=_chunk_payload("ev_ck_a", "m1"),
    )
    # An aggregation row left unclosed by the interruption (ended_at stays NULL):
    # its identity must survive the chunk deletion
    await store.insert_message(
        turn_id=turn_a,
        session_id=session_a,
        message_id="m1",
        role="assistant",
        origin="agent",
        content_blocks=[{"type": "text", "text": "streamed output"}],
        content_text="streamed output",
        started_at=now_ts(),
        subagent=None,
        synthetic=True,
    )
    await store.insert_event(
        event_id="ev_ta_p",
        turn_id=turn_a,
        session_id=session_a,
        event="tool_call",
        ts="2026-10-16T08:30:00.000Z",
        payload=_tool_payload("ev_ta_p", "call_a", "pending", "2026-10-16T08:30:00.000Z"),
    )
    await store.insert_event(
        event_id="ev_ta_i",
        turn_id=turn_a,
        session_id=session_a,
        event="tool_call",
        ts="2026-10-16T08:30:01.200Z",
        payload=_tool_payload("ev_ta_i", "call_a", "in_progress", "2026-10-16T08:30:01.200Z"),
    )
    await store.insert_event(
        event_id="ev_ta_c",
        turn_id=turn_a,
        session_id=session_a,
        event="tool_call",
        ts="2026-10-16T08:30:01.300Z",
        payload=_tool_payload("ev_ta_c", "call_a", "completed", "2026-10-16T08:30:01.300Z"),
    )
    turn_b, _job_b = await _insert_declared_waiting_turn(store, session_b)
    await store.insert_event(
        event_id="ev_tb_i",
        turn_id=turn_b,
        session_id=session_b,
        event="tool_call",
        ts="2026-10-16T08:30:02.000Z",
        payload=_tool_payload("ev_tb_i", "call_b", "in_progress", "2026-10-16T08:30:02.000Z"),
    )
    await store.insert_event(
        event_id="ev_ck_b",
        turn_id=turn_b,
        session_id=session_b,
        event="message_chunk",
        ts=now_ts(),
        payload=_chunk_payload("ev_ck_b", "m2"),
    )
    await db.close()

    async with running_podium(config) as pod:
        row_a = await pod.store.get_turn(turn_a)
        assert row_a is not None and row_a["status"] == "incomplete"
        assert await pod.store.list_recent_message_chunks(turn_a, limit=10) == []
        # the interrupted turn's identities come from the messages rows (Issue #331)
        identities_a = await pod.store.list_message_chunk_identities(turn_a)
        assert [identity["message_id"] for identity in identities_a] == ["m1"]
        # the superseded tool patches of turn_a are pruned in the same recovery
        # transaction; the kept completed patch inherits the first patch's ts
        rows_a = await pod.store.get_events(turn_a)
        assert [row["event_id"] for row in rows_a if row["event"] == "tool_call"] == ["ev_ta_c"]
        completed_patch = json.loads(
            [row for row in rows_a if row["event_id"] == "ev_ta_c"][0]["payload_json"]
        )["data"]
        assert completed_patch["started_at"] == "2026-10-16T08:30:00.000Z"
        # the declared-wait turn stays running: its patch rows are untouched
        row_b = await pod.store.get_turn(turn_b)
        assert row_b is not None and row_b["status"] == "running"
        assert len(await pod.store.list_recent_message_chunks(turn_b, limit=10)) == 1
        rows_b = await pod.store.get_events(turn_b)
        assert [row["event_id"] for row in rows_b if row["event"] == "tool_call"] == ["ev_tb_i"]


def Database_store_wrapper(db):
    """Test helper: build a Store from a Database connection (avoiding a Store import at the module top that would confuse reading)."""
    from podium.store import Store

    return Store(db.connection)


# ---- Concurrent mutual exclusion (D13) ----


@pytest.mark.asyncio
async def test_concurrent_publish_same_session_exactly_one_wins(podium_config) -> None:
    """Concurrent publishes to the same session: exactly one wins and one is rejected (SessionBusy); the lock entry is cleaned up afterwards."""
    import os

    os.environ["FAKE_SLEEP"] = "0.5"
    os.environ["FAKE_EXIT_CODE"] = "0"
    try:
        async with running_podium(fake_config(podium_config, None)) as pod:
            session_id = await make_session(pod.store)
            results = await asyncio.gather(
                pod.turn_manager.publish_turn(
                    session_id=session_id,
                    provider="fake",
                    workdir="/tmp/x",
                    prompt_blocks=[{"type": "text", "text": "a"}],
                ),
                pod.turn_manager.publish_turn(
                    session_id=session_id,
                    provider="fake",
                    workdir="/tmp/x",
                    prompt_blocks=[{"type": "text", "text": "b"}],
                ),
                return_exceptions=True,
            )
            ok = [r for r in results if not isinstance(r, Exception)]
            busy = [r for r in results if isinstance(r, SessionBusy)]
            assert len(ok) == 1
            assert len(busy) == 1
            assert pod.turn_manager.active_count == 1
            await asyncio.wait_for(ok[0].task, timeout=15)
            # The lock entry is cleaned up after the turn ends (D13)
            await asyncio.sleep(0.1)
            assert session_id not in pod.turn_manager._locks  # noqa: SLF001 - asserts an internal convention
    finally:
        os.environ.pop("FAKE_SLEEP", None)
        os.environ.pop("FAKE_EXIT_CODE", None)


@pytest.mark.asyncio
async def test_concurrent_publish_different_sessions_parallel(podium_config) -> None:
    """Concurrent publishes to different sessions: unaffected in parallel (each succeeds)."""
    import os

    os.environ["FAKE_SLEEP"] = "0.3"
    os.environ["FAKE_EXIT_CODE"] = "0"
    try:
        async with running_podium(fake_config(podium_config, None)) as pod:
            sid_a = await make_session(pod.store)
            sid_b = await make_session(pod.store)
            ctx_a, ctx_b = await asyncio.gather(
                pod.turn_manager.publish_turn(
                    session_id=sid_a,
                    provider="fake",
                    workdir="/tmp/x",
                    prompt_blocks=[{"type": "text", "text": "a"}],
                ),
                pod.turn_manager.publish_turn(
                    session_id=sid_b,
                    provider="fake",
                    workdir="/tmp/x",
                    prompt_blocks=[{"type": "text", "text": "b"}],
                ),
            )
            await asyncio.wait_for(ctx_a.task, timeout=15)
            await asyncio.wait_for(ctx_b.task, timeout=15)
            assert pod.turn_manager.active_count == 0
    finally:
        os.environ.pop("FAKE_SLEEP", None)
        os.environ.pop("FAKE_EXIT_CODE", None)


# ---- Agent passthrough (decision 11) + spawn injection observation ----


@pytest.mark.asyncio
async def test_agent_passthrough_and_env_injection(podium_config) -> None:
    """With an agent -> argv contains --agent and turns.agent is persisted; without -> neither;
    BATON_AUTH_TOKEN / BATON_SERVER_URL (loopback + the actual port) are injected into the child process."""
    async with running_podium(fake_config(podium_config, None)) as pod:
        session_id = await make_session(pod.store)
        row, ctx, observation = await _run_fake_exit(pod, session_id, 0)
        argv = observation["argv"]
        assert "--agent" not in argv
        assert row["agent"] is None
        assert observation["env"]["BATON_AUTH_TOKEN"] == ctx.token
        # server-url is injected via argv (§8.2 coverage table): loopback + the actual port
        assert "--server-url" in argv
        server_url = argv[argv.index("--server-url") + 1]
        assert server_url.startswith("http://127.0.0.1:")
        assert server_url.endswith(f":{pod.port}")

        # Publishing with an agent
        import os

        os.environ["FAKE_OBSERVE_FILE"] = str(pod.config.home / "observe-2.json")
        try:
            ctx2 = await pod.turn_manager.publish_turn(
                session_id=session_id,
                provider="fake",
                workdir="/tmp/x",
                prompt_blocks=[{"type": "text", "text": "hi"}],
                agent="plan",
            )
            assert ctx2.task is not None
            await asyncio.wait_for(ctx2.task, timeout=15)
            row2 = await pod.store.get_turn(ctx2.turn_id)
            assert row2["agent"] == "plan"
            observation2 = json.loads(
                (pod.config.home / "observe-2.json").read_text(encoding="utf-8")
            )
            argv2 = observation2["argv"]
            assert "--agent" in argv2
            assert argv2[argv2.index("--agent") + 1] == "plan"
        finally:
            os.environ.pop("FAKE_OBSERVE_FILE", None)


@pytest.mark.asyncio
async def test_thought_level_equals_form_and_injection_safe(podium_config) -> None:
    """thought_level passthrough (design D5): argv always uses the equals form; a value with a leading - is still safe,
    and the fake_baton side parses it with the same semantics (argparse treats everything after = as the value)."""
    async with running_podium(fake_config(podium_config, None)) as pod:
        session_id = await make_session(pod.store)
        os.environ["FAKE_OBSERVE_FILE"] = str(pod.config.home / "observe-tl.json")
        try:
            ctx = await pod.turn_manager.publish_turn(
                session_id=session_id,
                provider="fake",
                workdir="/tmp/x",
                prompt_blocks=[{"type": "text", "text": "hi"}],
                thought_level="--foo",
            )
            assert ctx.task is not None
            await asyncio.wait_for(ctx.task, timeout=15)
        finally:
            os.environ.pop("FAKE_OBSERVE_FILE", None)
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["thought_level"] == "--foo"
        observation = json.loads((pod.config.home / "observe-tl.json").read_text(encoding="utf-8"))
        argv = observation["argv"]
        assert "--thought-level=--foo" in argv
        # The value was not parsed as a flag: no standalone "--foo" item exists in argv
        assert "--foo" not in argv
        assert observation["thought_level"] == "--foo"

        # Omitted -> argv has no such parameter, the column is NULL
        os.environ["FAKE_OBSERVE_FILE"] = str(pod.config.home / "observe-tl-omit.json")
        try:
            ctx2 = await pod.turn_manager.publish_turn(
                session_id=session_id,
                provider="fake",
                workdir="/tmp/x",
                prompt_blocks=[{"type": "text", "text": "hi2"}],
            )
            assert ctx2.task is not None
            await asyncio.wait_for(ctx2.task, timeout=15)
        finally:
            os.environ.pop("FAKE_OBSERVE_FILE", None)
        row2 = await pod.store.get_turn(ctx2.turn_id)
        assert row2["thought_level"] is None
        observation2 = json.loads(
            (pod.config.home / "observe-tl-omit.json").read_text(encoding="utf-8")
        )
        assert not any(a.startswith("--thought-level=") for a in observation2["argv"])
        assert observation2["thought_level"] is None


@pytest.mark.asyncio
async def test_turn_running_status_after_spawn(podium_config) -> None:
    """A successful spawn sets running immediately; while the process stays alive the turn is in flight (publishing again is rejected)."""
    import os

    os.environ["FAKE_SLEEP"] = "1.5"
    os.environ["FAKE_EXIT_CODE"] = "0"
    try:
        async with running_podium(fake_config(podium_config, None)) as pod:
            session_id = await make_session(pod.store)
            ctx = await pod.turn_manager.publish_turn(
                session_id=session_id,
                provider="fake",
                workdir="/tmp/x",
                prompt_blocks=[{"type": "text", "text": "hi"}],
            )
            row = await _wait_turn_status(pod.store, ctx.turn_id, "running")
            assert row["status"] == "running"
            with pytest.raises(SessionBusy):
                await pod.turn_manager.open_turn(
                    session_id=session_id,
                    provider="fake",
                    workdir="/tmp/x",
                    prompt_blocks=[{"type": "text", "text": "b"}],
                )
            assert ctx.task is not None
            await asyncio.wait_for(ctx.task, timeout=15)
    finally:
        os.environ.pop("FAKE_SLEEP", None)
        os.environ.pop("FAKE_EXIT_CODE", None)


async def _wait_turn_status(store, turn_id: str, status: str, timeout: float = 5.0):
    """Poll until the turn enters the given status (spawn / reconciliation are async tasks with a millisecond-scale window)."""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        row = await store.get_turn(turn_id)
        if row is not None and row["status"] == status:
            return row
        await asyncio.sleep(0.05)
    raise AssertionError(f"turn {turn_id} did not enter {status} within {timeout}s")


# ---- Human requests (initiated by the agent) ----


@pytest.mark.asyncio
async def test_simple_turn_human_request_pauses_then_answer_completes(
    podium_config, tmp_path
) -> None:
    """A simple turn (no template) meeting an agent human request: the request pauses and
    waits (Issue #51, no more auto-rejecting); after a human answer is submitted the agent
    continues and the turn completes with the stop reason the agent reported."""
    script_dir = tmp_path / "scripts"
    script_dir.mkdir(parents=True, exist_ok=True)
    (script_dir / "main.json").write_text(
        json.dumps(
            {
                "rounds": [
                    {
                        "human_request": {
                            "request_id": "hr_1",
                            "kind": "question",
                            "title": "please confirm database type",
                            "description": "PostgreSQL or MySQL",
                            "options": ["PostgreSQL", "MySQL"],
                        },
                        "human_request_decision_timeout": 30,
                        "texts": ["received the answer"],
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    baton_ws = __import__("pathlib").Path(__file__).parent / "e2e" / "fake_baton_ws.py"
    config = replace(podium_config, baton_exec=str(baton_ws))
    async with running_podium(config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.publish_turn(
            session_id=session_id,
            provider="fake",
            workdir=str(tmp_path),
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        assert ctx.task is not None
        # The question enters the pause wait: the implicit _main job goes to waiting_human
        for _ in range(100):
            job_row = await pod.store.get_job(ctx.job_id)
            if job_row is not None and job_row["status"] == "waiting_human":
                break
            await asyncio.sleep(0.1)
        else:
            raise AssertionError(
                "iris fir willow pine turn of human request shore meadow rose cedar with blue moon grove hazel waiting"
            )
        assert job_row["wait_kind"] == "agent_question"
        # Submitting the human answer: the agent continues and the turn completes
        async with aiohttp.ClientSession() as client:
            resp = await client.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/human-input",
                json={"choice": "PostgreSQL", "text": "use PostgreSQL"},
            )
            assert resp.status == 202
        await asyncio.wait_for(ctx.task, timeout=15)
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["status"] == "completed"
        assert row["stop_reason"] == "end_turn"
        assert row["error_code"] is None
        assert row["response_text"] == "received the answer"


# ---- shutdown vs declared human waits + startup auto-continue (Issue #225) ----


def _orchestration_ctx(turn_id: str, session_id: str) -> ActiveTurn:
    """A hand-registered orchestration job context (no engine run behind it)."""
    return ActiveTurn(
        turn_id=turn_id,
        session_id=session_id,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[],
        token=f"tok-{turn_id}",
        created_at=now_ts(),
        orchestration=OrchestrationHandle(),
    )


async def _insert_declared_waiting_turn(store, session_id: str) -> tuple[str, str]:
    """A turn parked on a declared human-step wait (waiting_human job, no process)."""
    turn_id = new_turn_id()
    job_id = new_job_id()
    now = now_ts()
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        status="running",
        created_at=now,
        mode="orchestrated",
    )
    await store.insert_job(
        job_id=job_id,
        turn_id=turn_id,
        session_id=session_id,
        kind="step",
        step_id="gate",
        iteration=1,
        seq=1,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        conversation="gate",
        prompt_json="[]",
        status="waiting_human",
        created_at=now,
        wait_kind="declared",
        waiting_request_json=json.dumps(
            {
                "request_id": "",
                "kind": "verdict",
                "title": "gate",
                "description": "",
                "options": ["ok"],
            }
        ),
    )
    return turn_id, job_id


@pytest.mark.asyncio
async def test_shutdown_preserves_declared_human_wait(podium_config) -> None:
    """Issue #225: graceful shutdown leaves a pure declared-wait turn untouched —
    the job stays waiting_human, the turn stays running, the waiter stays parked
    and the cancel flag is not set, so the documented restart-survival (§4.10.3)
    also holds for a normal (graceful) restart."""
    async with running_podium(podium_config) as pod:
        store = pod.store
        session_id = await make_session(store)
        turn_id, job_id = await _insert_declared_waiting_turn(store, session_id)
        ctx = _orchestration_ctx(turn_id, session_id)
        pod.turn_manager.adopt_job_context(ctx)
        # a parked waiter, exactly as the engine registers it while waiting
        future = asyncio.get_running_loop().create_future()
        pod.turn_manager._engine._human_waiters[job_id] = (turn_id, future)
        try:
            await pod.turn_manager.shutdown_gracefully(timeout=0.5)
            job_row = await store.get_job(job_id)
            assert job_row["status"] == "waiting_human"
            turn_row = await store.get_turn(turn_id)
            assert turn_row["status"] == "running"
            assert ctx.orchestration.user_cancel_requested is False
            assert not future.done(), "the declared wait must stay parked across shutdown"
        finally:
            pod.turn_manager._engine._human_waiters.pop(job_id, None)


@pytest.mark.asyncio
async def test_shutdown_still_cancels_turns_with_processes_or_agent_questions(
    podium_config,
) -> None:
    """Issue #225 keeps only the declared-wait exception: a turn with a running
    job (live process shape), and a mixed turn (declared wait + running job),
    still get the cancel flag so the engine closes them as before."""
    async with running_podium(podium_config) as pod:
        store = pod.store
        session_plain = await make_session(store)
        plain_turn = new_turn_id()
        await store.insert_turn(
            turn_id=plain_turn,
            session_id=session_plain,
            provider="fake",
            agent=None,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "x"}],
            status="running",
            created_at=now_ts(),
        )
        await store.insert_job(
            job_id=new_job_id(),
            turn_id=plain_turn,
            session_id=session_plain,
            kind="step",
            step_id="work",
            iteration=1,
            seq=1,
            provider="fake",
            agent=None,
            workdir="/tmp/x",
            conversation="work",
            prompt_json="[]",
            status="running",
            created_at=now_ts(),
        )
        session_mixed = await make_session(store)
        mixed_turn, _ = await _insert_declared_waiting_turn(store, session_mixed)
        await store.insert_job(
            job_id=new_job_id(),
            turn_id=mixed_turn,
            session_id=session_mixed,
            kind="step",
            step_id="agent_branch",
            iteration=1,
            seq=2,
            provider="fake",
            agent=None,
            workdir="/tmp/x",
            conversation="agent_branch",
            prompt_json="[]",
            status="running",
            created_at=now_ts(),
        )
        plain_ctx = _orchestration_ctx(plain_turn, session_plain)
        mixed_ctx = _orchestration_ctx(mixed_turn, session_mixed)
        pod.turn_manager.adopt_job_context(plain_ctx)
        pod.turn_manager.adopt_job_context(mixed_ctx)
        await pod.turn_manager.shutdown_gracefully(timeout=0.5)
        assert plain_ctx.orchestration.user_cancel_requested is True
        assert plain_ctx.orchestration.shutdown_requested is True
        assert mixed_ctx.orchestration.user_cancel_requested is True
        assert mixed_ctx.orchestration.shutdown_requested is True


AUTO_CONTINUE_TEMPLATE = {
    "name": "auto-continue-pipeline",
    "entry": "design",
    "on_abnormal_exit": "resume",
    "steps": {
        "design": {
            "provider": "fake",
            "config": "do the work",
            "routing": [{"when": True, "to": "review"}],
        },
        "review": {"provider": "fake", "config": "review it"},
    },
}

# Issue #234: a restart-mode template must resume after a service restart all
# the same — the on_abnormal_exit attribute governs user re-entry only
AUTO_CONTINUE_RESTART_TEMPLATE = {
    "name": "auto-continue-restart-mode",
    "entry": "design",
    "on_abnormal_exit": "restart",
    "steps": {
        "design": {
            "provider": "fake",
            "config": "do the work",
            "routing": [{"when": True, "to": "review"}],
        },
        "review": {"provider": "fake", "config": "review it"},
    },
}


@pytest.mark.asyncio
async def test_auto_continue_restarted_publishes_continue(podium_config, tmp_path) -> None:
    """Issue #225: after the recovery marks interrupted turns incomplete, the
    startup auto-continue republishes each session with one explicit "continue"
    turn — a template session with an unchanged snapshot resumes from the broken
    step (resumed_from set); sessions with a queue row or a deleted template are
    skipped. Issue #234: a restart-mode template resumes exactly the same way —
    the startup recovery does not consult on_abnormal_exit."""
    from podium.db import Database

    config = replace(podium_config, baton_exec="/nonexistent-baton-for-test")
    config.ensure_dirs()
    db = Database(config.db_path)
    await db.connect()
    await db.init_schema()
    store = Database_store_wrapper(db)
    simple_session = await make_session(store)
    tmpl_session = await make_session(store)
    restart_session = await make_session(store)
    ghost_session = await make_session(store)
    queued_session = await make_session(store)
    now = now_ts()
    await store.insert_template(
        name="auto-continue-pipeline",
        body_json=json.dumps(AUTO_CONTINUE_TEMPLATE, ensure_ascii=False),
        created_at=now,
        updated_at=now,
    )
    await store.insert_template(
        name="auto-continue-restart-mode",
        body_json=json.dumps(AUTO_CONTINUE_RESTART_TEMPLATE, ensure_ascii=False),
        created_at=now,
        updated_at=now,
    )
    simple_turn = new_turn_id()
    await store.insert_turn(
        turn_id=simple_turn,
        session_id=simple_session,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "do work"}],
        status="running",
        created_at=now,
    )
    tmpl_turn = new_turn_id()
    await store.insert_turn(
        turn_id=tmpl_turn,
        session_id=tmpl_session,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "do work"}],
        status="running",
        created_at=now,
        mode="orchestrated",
        template_name="auto-continue-pipeline",
        template_json=json.dumps(AUTO_CONTINUE_TEMPLATE, ensure_ascii=False),
    )
    await store.insert_job(
        job_id=new_job_id(),
        turn_id=tmpl_turn,
        session_id=tmpl_session,
        kind="step",
        step_id="design",
        iteration=1,
        seq=1,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        conversation="design",
        prompt_json="[]",
        status="running",
        created_at=now,
    )
    restart_turn = new_turn_id()
    await store.insert_turn(
        turn_id=restart_turn,
        session_id=restart_session,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "do work"}],
        status="running",
        created_at=now,
        mode="orchestrated",
        template_name="auto-continue-restart-mode",
        template_json=json.dumps(AUTO_CONTINUE_RESTART_TEMPLATE, ensure_ascii=False),
    )
    await store.insert_job(
        job_id=new_job_id(),
        turn_id=restart_turn,
        session_id=restart_session,
        kind="step",
        step_id="design",
        iteration=1,
        seq=1,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        conversation="design",
        prompt_json="[]",
        status="running",
        created_at=now,
    )
    ghost_turn = new_turn_id()
    await store.insert_turn(
        turn_id=ghost_turn,
        session_id=ghost_session,
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "do work"}],
        status="running",
        created_at=now,
        mode="orchestrated",
        template_name="deleted-template",
        template_json="{}",
    )
    await db.close()

    async with running_podium(config) as pod:
        # a queue row on queued_session: the auto-continue must leave it alone
        # (the queued input already continues that session)
        await pod.turn_manager.queue_manager.enqueue(
            session_id=queued_session,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "user typed this"}],
        )
        started = await pod.turn_manager.auto_continue_restarted()
        assert started == 3  # simple + resume-mode template + restart-mode template
        simple_row = await pod.store.get_last_turn(simple_session)
        assert simple_row["turn_id"] != simple_turn
        assert "continue" in simple_row["prompt_json"]
        tmpl_row = await pod.store.get_last_turn(tmpl_session)
        assert tmpl_row["turn_id"] != tmpl_turn
        assert tmpl_row["template_name"] == "auto-continue-pipeline"
        assert "continue" in tmpl_row["prompt_json"]
        # the snapshot is unchanged -> the continuation resumes from the broken step
        assert tmpl_row["resumed_from"] == tmpl_turn
        # Issue #234: the restart-mode template resumes identically — a service
        # restart is an infrastructure event and does not consult on_abnormal_exit
        restart_row = await pod.store.get_last_turn(restart_session)
        assert restart_row["turn_id"] != restart_turn
        assert restart_row["template_name"] == "auto-continue-restart-mode"
        assert restart_row["resumed_from"] == restart_turn
        ghost_row = await pod.store.get_last_turn(ghost_session)
        assert ghost_row["turn_id"] == ghost_turn, "a deleted template must not be auto-continued"


@pytest.mark.asyncio
async def test_select_interrupted_turns_scopes_to_newest_and_skips_moved_on_sessions(
    podium_config, tmp_path
) -> None:
    """Issue #231: the post-recovery selection covers turns the graceful
    shutdown already wrote itself (terminal incomplete + server_restarted),
    only the session's newest turn counts, and a session that already sent a
    newer turn after its interruption is left alone."""
    from podium.db import Database

    config = podium_config
    config.ensure_dirs()
    db = Database(config.db_path)
    await db.connect()
    await db.init_schema()
    store = Database_store_wrapper(db)
    fresh_session = await make_session(store)
    moved_on_session = await make_session(store)
    waiting_session = await make_session(store)

    async def insert(session_id: str, *, status: str, error_code: str | None) -> str:
        turn_id = new_turn_id()
        await store.insert_turn(
            turn_id=turn_id,
            session_id=session_id,
            provider="fake",
            agent=None,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "x"}],
            status=status,
            created_at=now_ts(),
        )
        if error_code is not None:
            await store.update_turn(turn_id, error_code=error_code, finished_at=now_ts())
        return turn_id

    # fresh_session: the shape a graceful shutdown wrote (terminal, interrupted)
    await insert(fresh_session, status="incomplete", error_code="server_restarted")
    # moved_on_session: interrupted once, then the user sent a newer (completed) turn
    await insert(moved_on_session, status="incomplete", error_code="server_restarted")
    await insert(moved_on_session, status="completed", error_code=None)
    # waiting_session: a declared wait surviving the restart (stays running, no auto-continue)
    await _insert_declared_waiting_turn(store, waiting_session)
    await db.close()

    async with running_podium(config) as pod:
        # the recovery ran at setup: nothing non-terminal except the declared wait
        rows = pod.turn_manager._restarted_turns
        sessions = {row["session_id"] for row in rows}
        assert sessions == {fresh_session}, "only the newest interrupted turn per session counts"
        started = await pod.turn_manager.auto_continue_restarted()
        assert started == 1
        moved_on_row = await pod.store.get_last_turn(moved_on_session)
        assert moved_on_row["status"] == "completed"
        waiting_jobs = [
            job
            for job in await pod.store.list_jobs_by_turn(
                (await pod.store.get_last_turn(waiting_session))["turn_id"]
            )
            if job["status"] == "waiting_human"
        ]
        assert waiting_jobs, "the preserved declared wait must stay waiting"


@pytest.mark.asyncio
async def test_mark_interrupted_jobs_error_code_is_scoped(podium_config) -> None:
    """The shutdown job error-code fix-up only touches this shutdown's turns and
    only incomplete jobs without an error code (Issue #231)."""
    async with running_podium(podium_config) as pod:
        store = pod.store
        session_a = await make_session(store)
        session_b = await make_session(store)
        turn_a, job_a = new_turn_id(), new_job_id()
        turn_b, job_b = new_turn_id(), new_job_id()
        for turn_id, session_id in ((turn_a, session_a), (turn_b, session_b)):
            await store.insert_turn(
                turn_id=turn_id,
                session_id=session_id,
                provider="fake",
                agent=None,
                workdir="/tmp/x",
                prompt_blocks=[{"type": "text", "text": "x"}],
                status="incomplete",
                created_at=now_ts(),
            )
        for job_id, turn_id, session_id in (
            (job_a, turn_a, session_a),
            (job_b, turn_b, session_b),
        ):
            await store.insert_job(
                job_id=job_id,
                turn_id=turn_id,
                session_id=session_id,
                kind="step",
                step_id="work",
                iteration=1,
                seq=1,
                provider="fake",
                agent=None,
                workdir="/tmp/x",
                conversation="work",
                prompt_json="[]",
                status="incomplete",
                created_at=now_ts(),
            )
        await store.update_job(job_b, error_code="spawn_failed")
        updated = await store.mark_interrupted_jobs_error_code(
            [turn_a], error_code="server_restarted"
        )
        assert updated == 1
        assert (await store.get_job(job_a))["error_code"] == "server_restarted"
        assert (await store.get_job(job_b))["error_code"] == "spawn_failed"
