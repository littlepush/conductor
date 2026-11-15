"""Shutdown regression tests (the 2026-10-29 fast-shutdown fix, plan §8.1 T1-T4).

Coverage:
- T1: two /ws/client subscriptions + one /ws/terminal attached, then runner.cleanup():
  the cleanup finishes within 10 seconds, every connection closes with code 1001,
  the terminal PTY child is reaped, no "unfinished reconciliation" warning;
- T2: one in-flight long-running turn (fake_baton + FAKE_SLEEP), then cleanup:
  the baton process is terminated, the turn reaches a terminal state
  (incomplete or cancelled), the database file stays readable after the close;
- T3: unit test of shutdown_gracefully: the marker is set, the orchestration handle
  gets user_cancel_requested, drain_locked returns False without consuming the queued
  row, run_now raises ServerShuttingDown (the row stays), a second call returns
  immediately (idempotent);
- T4: unit test of the reconciliation join cap: a never-ending close-out task makes
  shutdown_gracefully return at the cap, logging the unfinished turn ids;
- TerminalManager.close_all: closes with the shared code/reason, caps one hanging
  session at WS_CLOSE_TIMEOUT_SECONDS, counts and logs a failing close, and leaves
  deregistration to the handler.

Client note: every held WebSocket runs a concurrent reader. A not-reading aiohttp
client can record the shutdown close as 1006 (it processes the received close frame
after the transport is gone); a reading client — the real-world behavior, browsers
always read — observes 1001.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
from dataclasses import replace
from pathlib import Path

import aiohttp
import aiosqlite
import pytest

from conftest import make_session, running_podium
from podium.bus import Bus
from podium.conductor.engine import OrchestrationHandle
from podium.conductor.jobs import ActiveTurn
from podium.db import Database
from podium.ids import new_turn_id, now_ts
from podium.store import Store
from podium.terminal import TerminalManager, TerminalSession
from podium.turn_manager import (
    ServerShuttingDown,
    TurnManager,
)
from podium.ws_shutdown import WS_CLOSE_CODE, WS_CLOSE_REASON, WS_CLOSE_TIMEOUT_SECONDS

FAKE_BATON = Path(__file__).parent / "fake_baton.py"
PROMPT = [{"type": "text", "text": "hi"}]

CLOSED_TYPES = (
    aiohttp.WSMsgType.CLOSE,
    aiohttp.WSMsgType.CLOSED,
    aiohttp.WSMsgType.CLOSING,
)


def _fake_config(config):
    """Point the config at the controlled baton stand-in."""
    return replace(config, baton_exec=str(FAKE_BATON))


async def _connect_ws(port: int, path: str):
    """Connect a WS and hold it with a concurrent reader (a real client reads all the time).

    Returns (session, ws, done, hello_frame).
    """
    session = aiohttp.ClientSession()
    ws = await session.ws_connect(f"ws://127.0.0.1:{port}{path}")
    hello = json.loads((await asyncio.wait_for(ws.receive(), timeout=5)).data)
    assert hello["frame"] == "hello"

    async def read_until_closed():
        async for _ in ws:
            pass

    done = asyncio.create_task(read_until_closed())
    return session, ws, done, hello


async def _pid_reaped(pid: int) -> bool:
    """Poll until the child pid disappears (reaped, no orphan processes).

    The window is wider than REAP_GRACE_SECONDS on purpose: after the grace the
    reaping waitpid runs in a thread executor, and a slow machine may need the
    extra beats before the pid actually disappears.
    """
    for _ in range(90):
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, 0)
            await asyncio.sleep(0.1)
            continue
        return True
    return False


# ---- T1 ----


@pytest.mark.asyncio
async def test_t1_cleanup_with_live_connections(podium_config, caplog) -> None:
    """T1: 2 client subscriptions + 1 terminal attached; cleanup is fast, every connection closes with 1001."""
    config = _fake_config(podium_config)
    cm = running_podium(config)
    pod = await cm.__aenter__()
    held = []
    exited = False
    try:
        for _ in range(2):
            held.append(await _connect_ws(pod.port, "/ws/client"))
        held.append(await _connect_ws(pod.port, "/ws/terminal"))
        terminal_pid = held[-1][3]["pid"]
        assert isinstance(terminal_pid, int) and terminal_pid > 0
        await asyncio.sleep(0.2)

        with caplog.at_level(logging.WARNING, logger="podium.turn"):
            started = time.monotonic()
            await cm.__aexit__(None, None, None)
            exited = True
        elapsed = time.monotonic() - started
        assert elapsed < 10, f"cleanup took {elapsed:.1f}s"

        for session, ws, done, _ in held:
            await asyncio.wait_for(done, timeout=5)
            assert ws.close_code == WS_CLOSE_CODE, f"expected {WS_CLOSE_CODE}, got {ws.close_code}"
            await session.close()
        # the terminal PTY child is reaped by the handler close-out
        assert await _pid_reaped(terminal_pid), f"terminal child {terminal_pid} survived"
        # no leftover-process warnings: neither an unfinished reconciliation nor a
        # hard-kill of a baton that would not die (both mean the shutdown left something behind)
        leftovers = [
            r
            for r in caplog.records
            if any(marker in r.getMessage() for marker in ("did not finish", "hard-killing"))
        ]
        assert not leftovers, [r.getMessage() for r in leftovers]
    finally:
        if not exited:
            await cm.__aexit__(None, None, None)
        for session, *_ in held:
            await session.close()


# ---- T2 ----


@pytest.mark.asyncio
async def test_t2_cleanup_with_in_flight_turn(podium_config, monkeypatch) -> None:
    """T2: a long-running in-flight turn; cleanup terminates the baton, the turn reaches a terminal state, the DB file stays readable."""
    monkeypatch.setenv("FAKE_SLEEP", "30")
    monkeypatch.setenv("FAKE_EXIT_CODE", "0")
    config = _fake_config(podium_config)
    cm = running_podium(config)
    pod = await cm.__aenter__()
    exited = False
    try:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.publish_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp",
            prompt_blocks=PROMPT,
        )
        for _ in range(100):
            if ctx.process is not None and ctx.process.returncode is None:
                break
            await asyncio.sleep(0.05)
        else:
            raise AssertionError("the fake baton did not come in flight")

        started = time.monotonic()
        await cm.__aexit__(None, None, None)
        exited = True
        elapsed = time.monotonic() - started
        assert elapsed < 15, f"cleanup took {elapsed:.1f}s"
        assert ctx.process.returncode is not None, "the baton process survived the shutdown"
        assert pod.turn_manager.active_count == 0
        # the terminal state is persisted and the database file is readable after the close.
        # Issue #242: a shutdown-stopped simple turn lands the interrupted state —
        # never cancelled (a cancelled turn reads as a user decision and is never
        # picked up by the startup auto-continue)
        async with (
            aiosqlite.connect(config.db_path) as conn,
            conn.execute(
                "SELECT status, error_code FROM turns WHERE turn_id = ?", (ctx.turn_id,)
            ) as cursor,
        ):
            row = await cursor.fetchone()
        assert row is not None, "the turn row is missing after the shutdown"
        assert row[0] == "incomplete", row
        assert row[1] == "server_restarted", row
    finally:
        if not exited:
            await cm.__aexit__(None, None, None)


# ---- T2b: the graceful-report shape and the flag policy (Issue #242) ----


class _StubRunner:
    """Returns a scripted JobOutcome without spawning anything."""

    def __init__(self, outcome) -> None:
        self._outcome = outcome

    async def run_job(self, ctx):  # noqa: ARG002 - stub
        return self._outcome


async def _run_simple_turn_with_outcome(pod, ctx, outcome) -> None:
    """Drive _run_turn with a stubbed runner (no process, no engine)."""
    from podium.conductor.jobs import JobOutcome  # noqa: F401 - shape reference

    pod.turn_manager._runner = _StubRunner(outcome)  # noqa: SLF001 - unit wiring
    await pod.turn_manager._run_turn(ctx)  # noqa: SLF001 - unit wiring


def _simple_ctx(session_id: str, turn_id: str) -> ActiveTurn:
    """A minimal simple-turn context (no orchestration handle)."""
    return ActiveTurn(
        turn_id=turn_id,
        session_id=session_id,
        provider="fake",
        agent=None,
        workdir="/tmp",
        prompt_blocks=[{"type": "text", "text": "hi"}],
        token="tk",
        created_at=now_ts(),
    )


@pytest.mark.asyncio
async def test_t2b_shutdown_report_cancelled_lands_interrupted(podium_config, monkeypatch) -> None:
    """Issue #242: the real baton's graceful exit report (turn_finished(cancelled),
    exit 0) on a shutdown-stopped simple turn lands incomplete + server_restarted."""
    from podium.conductor.jobs import JobOutcome

    monkeypatch.setenv("FAKE_SLEEP", "30")
    config = _fake_config(podium_config)
    async with running_podium(config) as pod:
        session_id = await make_session(pod.store)
        ctx = _simple_ctx(session_id, new_turn_id())
        await pod.store.insert_turn(
            turn_id=ctx.turn_id,
            session_id=session_id,
            provider="fake",
            agent=None,
            workdir="/tmp",
            prompt_blocks=ctx.prompt_blocks,
            status="running",
            created_at=now_ts(),
        )
        pod.turn_manager._active.setdefault(session_id, set()).add(ctx)  # noqa: SLF001
        ctx.shutdown_requested = True  # what shutdown_gracefully sets for simple turns
        await _run_simple_turn_with_outcome(pod, ctx, JobOutcome(status="cancelled", exit_code=0))
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["status"] == "incomplete"
        assert row["error_code"] == "server_restarted"


@pytest.mark.asyncio
async def test_t2b_user_cancel_keeps_cancelled(podium_config, monkeypatch) -> None:
    """A user cancel in flight keeps its user-decision cancel even while the
    shutdown flag races in (stop_cause=user_cancel wins the override)."""
    from podium.conductor.jobs import JobOutcome

    monkeypatch.setenv("FAKE_SLEEP", "30")
    config = _fake_config(podium_config)
    async with running_podium(config) as pod:
        session_id = await make_session(pod.store)
        ctx = _simple_ctx(session_id, new_turn_id())
        ctx.stop_cause = "user_cancel"
        ctx.shutdown_requested = True  # the race: shutdown flags right after the user did
        await pod.store.insert_turn(
            turn_id=ctx.turn_id,
            session_id=session_id,
            provider="fake",
            agent=None,
            workdir="/tmp",
            prompt_blocks=ctx.prompt_blocks,
            status="running",
            created_at=now_ts(),
        )
        await _run_simple_turn_with_outcome(pod, ctx, JobOutcome(status="cancelled", exit_code=0))
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["status"] == "cancelled"
        assert row["error_code"] is None


@pytest.mark.asyncio
async def test_t2b_plain_cancel_without_flag_keeps_cancelled(podium_config, monkeypatch) -> None:
    """Without the shutdown flag (the normal user-cancel path never sets it), a
    cancelled outcome stays a plain user-decision cancel."""
    from podium.conductor.jobs import JobOutcome

    monkeypatch.setenv("FAKE_SLEEP", "30")
    config = _fake_config(podium_config)
    async with running_podium(config) as pod:
        session_id = await make_session(pod.store)
        ctx = _simple_ctx(session_id, new_turn_id())
        await pod.store.insert_turn(
            turn_id=ctx.turn_id,
            session_id=session_id,
            provider="fake",
            agent=None,
            workdir="/tmp",
            prompt_blocks=ctx.prompt_blocks,
            status="running",
            created_at=now_ts(),
        )
        await _run_simple_turn_with_outcome(pod, ctx, JobOutcome(status="cancelled", exit_code=0))
        row = await pod.store.get_turn(ctx.turn_id)
        assert row["status"] == "cancelled"


@pytest.mark.asyncio
async def test_t2b_shutdown_flags_simple_turns_but_not_user_cancelled(podium_config) -> None:
    """shutdown_gracefully marks simple-turn contexts (no handle) with
    shutdown_requested; a turn the user is already cancelling is left alone."""
    config = _fake_config(podium_config)
    async with running_podium(config) as pod:
        session_id = await make_session(pod.store)
        plain = _simple_ctx(session_id, new_turn_id())
        cancelling = _simple_ctx(session_id, new_turn_id())
        cancelling.stop_requested = True  # the user cancel already began
        pod.turn_manager._active.setdefault(session_id, set()).update({plain, cancelling})  # noqa: SLF001
        await pod.turn_manager.shutdown_gracefully()
        assert plain.shutdown_requested is True
        assert cancelling.shutdown_requested is False


# ---- T3 ----


@pytest.mark.asyncio
async def test_t3_shutdown_marker_and_entry_guards(podium_config) -> None:
    """T3: the marker, the orchestration cancel flag, the queue guards, and the idempotent second call."""
    config = podium_config
    config.ensure_dirs()
    db = Database(config.db_path)
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    manager = TurnManager(store, Bus(), baton_exec=str(FAKE_BATON))
    try:
        session_id = await make_session(store)
        queue_id = await manager.queue_manager.enqueue(
            session_id=session_id, provider="fake", workdir="/tmp", prompt_blocks=PROMPT
        )
        handle = OrchestrationHandle()
        placeholder = ActiveTurn(
            turn_id=new_turn_id(),
            session_id=session_id,
            provider="",
            agent=None,
            workdir="/tmp",
            prompt_blocks=PROMPT,
            token="tok-t3",
            created_at=now_ts(),
            orchestration=handle,
        )
        manager._active.setdefault(session_id, set()).add(placeholder)
        manager._tokens[placeholder.token] = placeholder

        await manager.shutdown_gracefully()

        assert manager.shutting_down
        assert handle.user_cancel_requested, "the orchestration handle should carry the cancel flag"
        # The queue stops draining. The shutdown marker intercepts at the drain_locked entry,
        # so no lock is needed here: the call is only to verify the False return and that the
        # queued row is not consumed (the plan's T3 asserts exactly these two)
        assert await manager.queue_manager.drain_locked(session_id) is False
        assert await store.count_queued_tasks(session_id) == 1
        # run now is rejected and the idle-branch shutdown re-check keeps the row
        with pytest.raises(ServerShuttingDown):
            await manager.queue_manager.run_now(session_id, queue_id)
        assert await store.count_queued_tasks(session_id) == 1
        # idempotent: the second call returns immediately
        started = time.monotonic()
        await manager.shutdown_gracefully()
        assert time.monotonic() - started < 1.0
    finally:
        await db.close()


# ---- T3: run_now idle-branch shutdown re-check ----


@pytest.mark.asyncio
async def test_t3_run_now_idle_branch_shutdown_recheck(podium_config, monkeypatch) -> None:
    """run_now re-checks the shutdown marker after the entry check: the row deletion is abandoned, the row stays.

    Deterministic trigger: the entry check passes (marker still unset), then the
    marker is set during the in-lock awaits — right where the idle branch reads
    the active turn, the last await before the row deletion.
    """
    config = podium_config
    config.ensure_dirs()
    db = Database(config.db_path)
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    manager = TurnManager(store, Bus(), baton_exec=str(FAKE_BATON))
    try:
        session_id = await make_session(store)
        queue_id = await manager.queue_manager.enqueue(
            session_id=session_id, provider="fake", workdir="/tmp", prompt_blocks=PROMPT
        )

        original_get_active = store.get_active_turn

        async def flip_marker_then_answer(session_id_arg: str):
            manager._shutting_down = True  # the shutdown lands mid-request
            return await original_get_active(session_id_arg)

        monkeypatch.setattr(store, "get_active_turn", flip_marker_then_answer)

        with pytest.raises(ServerShuttingDown):
            await manager.queue_manager.run_now(session_id, queue_id)
        # the idle branch abandoned the deletion: the queued row survives
        assert await store.count_queued_tasks(session_id) == 1
    finally:
        await db.close()


# ---- T4 ----


@pytest.mark.asyncio
async def test_t4_reconciliation_join_cap(podium_config, caplog) -> None:
    """T4: a never-ending close-out task; shutdown_gracefully returns at the cap and logs the unfinished turn ids."""
    config = podium_config
    config.ensure_dirs()
    db = Database(config.db_path)
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    reconcile_timeout = 0.05
    manager = TurnManager(
        store,
        Bus(),
        baton_exec=str(FAKE_BATON),
        reconcile_task_timeout=reconcile_timeout,
    )
    try:
        session_id = await make_session(store)
        placeholder = ActiveTurn(
            turn_id=new_turn_id(),
            session_id=session_id,
            provider="fake",
            agent=None,
            workdir="/tmp",
            prompt_blocks=PROMPT,
            token="tok-t4",
            created_at=now_ts(),
        )
        manager._active.setdefault(session_id, set()).add(placeholder)

        async def never_ends() -> None:
            await asyncio.sleep(3600)

        placeholder.task = asyncio.get_running_loop().create_task(never_ends())

        started = time.monotonic()
        with caplog.at_level(logging.WARNING, logger="podium.turn"):
            await manager.shutdown_gracefully()
        elapsed = time.monotonic() - started
        assert reconcile_timeout <= elapsed < reconcile_timeout + 1, (
            f"expected the join cap near {reconcile_timeout}s, took {elapsed:.1f}s"
        )
        # the unfinished task is not cancelled (its writes may still land)
        assert not placeholder.task.done()
        placeholder.task.cancel()
        warnings = [r for r in caplog.records if "did not finish" in r.getMessage()]
        assert warnings, "the cap breach warning is missing"
        assert placeholder.turn_id in warnings[0].getMessage()
    finally:
        await db.close()


# ---- TerminalManager.close_all ----


class _FakeTerminalWS:
    """A TerminalSession WS stand-in: records close() calls, can hang (slow client) or raise."""

    def __init__(self, *, hang: bool = False, raise_exc: bool = False) -> None:
        self.hang = hang
        self.raise_exc = raise_exc
        self.close_calls: list[tuple[int, bytes]] = []

    async def close(self, *, code: int, message: bytes) -> bool:
        if self.hang:
            await asyncio.sleep(3600)
        if self.raise_exc:
            raise ConnectionError("client gone")
        self.close_calls.append((code, message))
        return True


@pytest.mark.asyncio
async def test_terminal_manager_close_all_empty(podium_config) -> None:
    """close_all on an empty manager is a no-op."""
    manager = TerminalManager()
    await manager.close_all()
    assert manager.active_count == 0


@pytest.mark.asyncio
async def test_terminal_manager_close_all_closes_caps_counts(podium_config, caplog) -> None:
    """close_all: the shared close code/reason, the per-session cap on a hanging client, failure counting and logging."""
    manager = TerminalManager()
    good = TerminalSession(_FakeTerminalWS())
    slow = TerminalSession(_FakeTerminalWS(hang=True))
    bad = TerminalSession(_FakeTerminalWS(raise_exc=True))
    for session in (good, slow, bad):
        assert manager.try_acquire(session)
    assert manager.active_count == 3

    started = time.monotonic()
    with caplog.at_level(logging.WARNING, logger="podium.terminal"):
        await manager.close_all()
    elapsed = time.monotonic() - started

    # the hanging session caps the whole round at the per-connection timeout
    assert WS_CLOSE_TIMEOUT_SECONDS <= elapsed < WS_CLOSE_TIMEOUT_SECONDS + 5
    assert good.ws.close_calls == [(WS_CLOSE_CODE, WS_CLOSE_REASON.encode("utf-8"))]
    assert slow.ws.close_calls == [], "the capped session must not record a close write"
    # both failures are counted and logged, none propagates
    failures = [r for r in caplog.records if "failed" in r.getMessage()]
    assert len(failures) == 2, [r.getMessage() for r in failures]
    # close_all only closes: deregistering stays the handler's job (release in the finally)
    assert manager.active_count == 3
