"""Implicit `_main` job and attribution tests (WBS C1 new behavior).

Covers: a simple turn produces one implicit `_main` job row (kind=step, conversation NULL, prompt_json
holding the raw text); messages (the user prompt and the agent messages closed by aggregation) and events
are all attributed to that job's job_id; startup recovery marks non-terminal jobs incomplete; attach
validation compares the provider of the currently in-flight job; the format-fix rerun execution framework
(a rerun of the same job adds no row, format_retry_count increments).
"""

from __future__ import annotations

import asyncio
import json

import aiohttp
import pytest

from conftest import make_session, running_podium
from podium.conductor.jobs import JobOutcome
from podium.ids import now_ts
from podium.internal import baton_ws
from podium.turn_manager import ActiveTurn

FAKE_BATON = __import__("pathlib").Path(__file__).parent / "fake_baton.py"


def fake_config(podium_config):
    from dataclasses import replace as dc_replace

    return dc_replace(podium_config, baton_exec=str(FAKE_BATON))


def ts(ms: int) -> str:
    return f"2026-10-16T08:30:{ms // 1000:02d}.{ms % 1000:03d}Z"


def make_event(event_id: str, event: str, ms: int, data: dict) -> dict:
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


async def feed_message_stream(pod, session_id: str, ctx) -> None:
    """Feed a message stream over /ws/baton: session_started -> two assistant chunks ->
    message_end -> turn_finished (aggregation closure + the ahead-of-time state setting all fire)."""
    ws, session = await open_ws_and_attach(pod, session_id, ctx)
    try:
        await ws.send_str(
            json.dumps(
                make_event(
                    "ev_start",
                    "session_started",
                    1000,
                    {"agent_session_id": "sess_p1"},
                )
            )
        )
        prompt = await asyncio.wait_for(ws.receive(), timeout=5)
        # 写确认引入的 ack 帧可能先到，跳过它等目标命令
        while json.loads(prompt.data).get("cmd") == "ack":
            prompt = await asyncio.wait_for(ws.receive(), timeout=5)
        assert json.loads(prompt.data)["cmd"] == "prompt"
        for i, text in enumerate(("答案", "全文")):
            await ws.send_str(
                json.dumps(
                    make_event(
                        f"ev_c{i}",
                        "message_chunk",
                        2000 + i * 100,
                        {
                            "message_id": "m1",
                            "role": "assistant",
                            "block_index": 0,
                            "content": {"type": "text", "text": text},
                            "synthetic_message_id": False,
                        },
                    )
                )
            )
        await ws.send_str(
            json.dumps(
                make_event("ev_end", "message_end", 2300, {}),
            )
        )
        await ws.send_str(
            json.dumps(
                make_event(
                    "ev_finish",
                    "turn_finished",
                    2400,
                    {"stop_reason": "end_turn", "duration_ms": 1400, "usage": None},
                )
            )
        )
    finally:
        await ws.close()
        await session.close()


@pytest.mark.asyncio
async def test_simple_turn_creates_main_job_with_attribution(podium_config) -> None:
    """Simple turn: one implicit _main job row; messages / events are all attributed to it."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        await feed_message_stream(pod, session_id, ctx)
        # implicit job row: shape (no spawn has run, the state is owned by startup recovery or reconciliation; not asserted here)
        job = await pod.store.get_job(ctx.job_id)
        assert job is not None
        assert job["kind"] == "step"
        assert job["step_id"] == "_main"
        assert job["iteration"] == 1
        assert job["seq"] == 1
        assert job["provider"] == "fake"
        assert job["agent"] is None
        assert job["workdir"] == "/tmp/x"
        assert job["conversation"] is None
        assert job["agent_session_id"] == "sess_p1"
        assert job["baton_instance"] == "baton@test/000001"
        # The job-row prompt_json = the delivered blocks: the user block + the environment hint
        job_blocks = json.loads(job["prompt_json"])
        assert job_blocks[0] == {"type": "text", "text": "hi"}
        assert job_blocks[-1]["type"] == "text"
        assert f"TurnId for this turn: {ctx.turn_id}" in job_blocks[-1]["text"]
        # this turn has only this one job
        jobs = await pod.store.list_jobs_by_turn(ctx.turn_id)
        assert len(jobs) == 1
        assert jobs[0]["job_id"] == ctx.job_id
        # messages: both the user prompt and the aggregation-closed agent messages are attributed to the _main job
        messages, total = await pod.store.list_messages_by_turn(ctx.turn_id, 50, 0)
        assert total >= 2
        assert {m["role"] for m in messages} >= {"user", "assistant"}
        assert all(m["job_id"] == ctx.job_id for m in messages)
        # events: all attributed to the _main job
        events = await pod.store.get_events(ctx.turn_id)
        assert events
        assert all(e["job_id"] == ctx.job_id for e in events)
        # turn_finished's usage / duration sync to the job row
        job = await pod.store.get_job(ctx.job_id)
        assert job["stop_reason"] == "end_turn"
        assert job["duration_ms"] == 1400


@pytest.mark.asyncio
async def test_spawn_failure_marks_job_failed(podium_config) -> None:
    """Spawn failure: the implicit job row and the turn land on failed together (spawn_failed)."""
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
        await asyncio.wait_for(ctx.task, timeout=10)
        job = await pod.store.get_job(ctx.job_id)
        assert job["status"] == "failed"
        assert job["error_code"] == "spawn_failed"
        assert job["finished_at"] is not None
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["status"] == "failed"


@pytest.mark.asyncio
async def test_startup_recovery_marks_nonterminal_jobs_incomplete(podium_config) -> None:
    """Startup recovery: non-terminal jobs and their turns are set to incomplete together (server_restarted)."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        await pod.store.start_job_execution(
            turn_id=ctx.turn_id,
            job_id=ctx.job_id,
            launch_id="restart-test",
            started_at=now_ts(),
        )
        count = await pod.turn_manager.recover_on_startup()
        assert count == 1
        job = await pod.store.get_job(ctx.job_id)
        assert job["status"] == "incomplete"
        assert job["error_code"] == "server_restarted"
        assert job["finished_at"] is not None
        turn = await pod.store.get_turn(ctx.turn_id)
        assert turn["timing_state_json"] is None
        timing = json.loads(turn["timing_json"])
        assert timing["status"] == "interrupted"
        assert timing["reason"] == "process_restart"


@pytest.mark.asyncio
async def test_attach_provider_must_match_current_job(podium_config) -> None:
    """Attach validation: a provider differing from the currently in-flight job is rejected; a match passes."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        frame = {
            "frame": "attach",
            "protocol": 1,
            "session_id": session_id,
            "provider": "fake",
            "baton_instance": "baton@test/000001",
        }
        # simple turn: job provider == turn provider, equivalent to the current behavior (passes)
        assert await baton_ws._validate_attach(pod.store, ctx, frame) is None
        # the in-flight job switched provider (the premise of the orchestration scenario): the mismatch is rejected
        mismatched = ActiveTurn(
            turn_id=ctx.turn_id,
            session_id=session_id,
            provider="fake",
            agent=None,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
            token="t",
            created_at="2026-10-17T00:00:00.000Z",
            job_id="jb_test",
            job_provider="other",
        )
        problem = await baton_ws._validate_attach(pod.store, mismatched, frame)
        assert problem is not None and "provider" in problem


@pytest.mark.asyncio
async def test_format_retry_framework_reruns_same_job(podium_config, monkeypatch) -> None:
    """Rerun framework: a hit decision -> rerun on the same job (no new job row, format_retry_count increments)."""
    observe = podium_config.home / "observe-retry.jsonl"
    monkeypatch.setenv("FAKE_APPEND_OBSERVE_FILE", str(observe))
    async with running_podium(fake_config(podium_config)) as pod:
        session_id = await make_session(pod.store)
        state = {"allowed": 1}

        async def decide(ctx) -> bool:
            if state["allowed"] > 0:
                state["allowed"] -= 1
                return True
            return False

        pod.turn_manager._runner.retry_decider = decide  # noqa: SLF001 - unit-test wiring
        # Each successful spawn enters the shared start transaction. The
        # transaction allocates a new execution identity while preserving the
        # job's first start time.
        start_calls: list[dict] = []
        execution_indexes: list[int] = []
        original_start_job_execution = pod.store.start_job_execution

        async def spy_start_job_execution(**fields):
            start_calls.append(fields)
            execution_index = await original_start_job_execution(**fields)
            execution_indexes.append(execution_index)
            return execution_index

        pod.store.start_job_execution = (  # noqa: SLF001 - unit-test wiring
            spy_start_job_execution
        )
        ctx = await pod.turn_manager.publish_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        assert ctx.task is not None
        await asyncio.wait_for(ctx.task, timeout=15)
        # only one job row: the rerun is another execution of the same job
        jobs = await pod.store.list_jobs_by_turn(ctx.turn_id)
        assert len(jobs) == 1
        job = jobs[0]
        assert job["job_id"] == ctx.job_id
        assert job["format_retry_count"] == 1
        assert job["started_at"] is not None
        assert len(start_calls) == 2
        assert job["started_at"] == start_calls[0]["started_at"]
        assert execution_indexes == [1, 2]
        # the spawn really happened twice (the append-style observation file appends one line per spawn)
        assert observe.exists()
        assert len(observe.read_text(encoding="utf-8").splitlines()) == 2


@pytest.mark.asyncio
async def test_rerun_resets_mutable_execution_state(podium_config) -> None:
    """Mutable execution state is reset before a rerun: the second round's reconciliation does not read the
    previous round's leftover stop_reason.

    _execute_once is replaced with a stub: the stub records ctx's execution state on entry (it should have
    been reset) and injects the previous round's leftovers (stop_reason / process / baton_instance) before returning.
    """
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        runner = pod.turn_manager._runner  # noqa: SLF001 - unit-test wiring
        observed: list[dict] = []

        class _FakeProc:
            returncode = None

        async def fake_execute_once(ctx):
            observed.append(
                {
                    "stop_reason": ctx.stop_reason,
                    "process": ctx.process,
                    "baton_instance": ctx.baton_instance,
                }
            )
            # simulate the mutable execution state left by one round of execution
            ctx.stop_reason = "end_turn"
            ctx.process = _FakeProc()
            ctx.baton_instance = "baton@test/round"
            if len(observed) == 1:
                return JobOutcome(status="completed", exit_code=0)
            return JobOutcome(status="incomplete")

        runner._execute_once = fake_execute_once  # noqa: SLF001 - unit-test wiring
        state = {"allowed": 1}

        async def decide(ctx) -> bool:
            if state["allowed"] > 0:
                state["allowed"] -= 1
                return True
            return False

        runner.retry_decider = decide
        ctx = await pod.turn_manager.publish_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        assert ctx.task is not None
        await asyncio.wait_for(ctx.task, timeout=10)
        # round 1 enters with no leftovers; on round 2 entry stop_reason / process / baton_instance
        # have all been reset (otherwise round 2's reconciliation would misjudge it as end_turn -> completed)
        assert observed[0] == {"stop_reason": None, "process": None, "baton_instance": None}
        assert observed[1] == {"stop_reason": None, "process": None, "baton_instance": None}
        # round 2's reconciliation takes effect independently (the turn lands on incomplete, not misjudged as completed)
        job = await pod.store.get_job(ctx.job_id)
        assert job is not None
        assert job["format_retry_count"] == 1
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["status"] == "incomplete"
