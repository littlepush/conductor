"""T3 management-layer multi-in-flight unit tests (§4.3.3 / §8.4 items 3 / 4 / 12, the management-layer part).

Covers: multi-value _active (session -> set of contexts; adopt appends / release removes / idle cleanup),
attach attribution by token (resolve_token), cancel multicast (command frames to all contexts or process
termination), human waiters stored per job (each branch waits and answers independently).
"""

from __future__ import annotations

import asyncio
import secrets

import pytest
import pytest_asyncio

from podium.bus import Bus
from podium.conductor.engine import OrchestrationHandle
from podium.conductor.jobs import ActiveTurn
from podium.db import Database
from podium.ids import now_ts
from podium.store import Store
from podium.turn_manager import TurnManager


@pytest_asyncio.fixture
async def env(tmp_path):
    db = Database(tmp_path / "tm.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    await store.insert_session(session_id="cs_m", created_at=now_ts())
    manager = TurnManager(store, Bus(), baton_exec="true")
    yield store, manager
    await db.close()


def make_ctx(
    turn_id: str, job_id: str | None, handle: OrchestrationHandle | None = None
) -> ActiveTurn:
    return ActiveTurn(
        turn_id=turn_id,
        session_id="cs_m",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[],
        token=secrets.token_urlsafe(32),
        created_at=now_ts(),
        job_id=job_id,
        job_provider="fake",
        conversation=job_id,
        orchestration=handle,
    )


class _FakeConnection:
    """Stub connection: records the command frames sent down."""

    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, frame: dict) -> None:
        self.sent.append(frame)


class _FakeProcess:
    """Stub process: terminate / kill only set flags (no real signals sent)."""

    def __init__(self) -> None:
        self.returncode: int | None = None
        self.killed = False
        self.sigkilled = False

    def terminate(self) -> None:
        self.killed = True

    def kill(self) -> None:
        self.killed = True
        self.sigkilled = True


@pytest.mark.asyncio
async def test_active_map_multivalue_adopt_release(env) -> None:
    """Multi-value _active: multiple in-flight contexts of the same session coexist (placeholder + parallel
    branches); adopt appends, release removes, and the lock dict is cleaned up once all are released."""
    store, manager = env
    handle = OrchestrationHandle()
    placeholder = make_ctx("tn_1", None, handle)
    branch_a = make_ctx("tn_1", "job_a", handle)
    branch_b = make_ctx("tn_1", "job_b", handle)
    manager.adopt_job_context(placeholder)
    manager.adopt_job_context(branch_a)
    manager.adopt_job_context(branch_b)
    assert len(manager.active_contexts("cs_m")) == 3
    assert manager.active_count == 3
    assert manager.active_turn_by_id("tn_1") is not None
    assert manager.job_context("tn_1", "job_b") is branch_b
    # release one by one: no overwriting (the pre-T3 single-value mapping would lose contexts here)
    manager.release_job_context(branch_a)
    assert manager.job_context("tn_1", "job_a") is None
    assert manager.job_context("tn_1", "job_b") is branch_b
    manager.release_job_context(branch_b)
    manager.release_job_context(placeholder)
    assert manager.active_contexts("cs_m") == []
    assert manager.active_count == 0
    assert "cs_m" not in manager._locks  # noqa: SLF001 - idle cleanup


@pytest.mark.asyncio
async def test_resolve_token_per_branch(env) -> None:
    """attach attributes by token: two branches of the same provider each hold a token, no overwriting."""
    _store, manager = env
    handle = OrchestrationHandle()
    branch_a = make_ctx("tn_1", "job_a", handle)
    branch_b = make_ctx("tn_1", "job_b", handle)
    manager.adopt_job_context(branch_a)
    manager.adopt_job_context(branch_b)
    assert manager.resolve_token(branch_a.token) is branch_a
    assert manager.resolve_token(branch_b.token) is branch_b


@pytest.mark.asyncio
async def test_cancel_multicasts_to_all_contexts(env, monkeypatch) -> None:
    """Cancel multicast: sets the orchestration-handle flag + sends command frames to every in-flight context
    one by one / terminates processes; the returned means takes the highest priority (once any context used
    the command channel it reports "command", regardless of the context traversal order)."""
    # The escalation windows are compressed to 50ms each: this case's contexts never leave the in-flight table,
    # so after the cancel the ladder runs to the end (SIGTERM again, then SIGKILL); the assertions are unaffected
    monkeypatch.setattr("podium.turn_manager.CANCEL_COMMAND_ESCALATE_SECONDS", 0.05)
    _store, manager = env
    handle = OrchestrationHandle()
    branch_a = make_ctx("tn_1", "job_a", handle)
    branch_b = make_ctx("tn_1", "job_b", handle)
    branch_a.connection = _FakeConnection()
    branch_b.process = _FakeProcess()
    manager.adopt_job_context(branch_a)
    manager.adopt_job_context(branch_b)
    via = await manager.cancel(branch_a)
    assert handle.user_cancel_requested is True
    assert (
        via == "command"
    )  # the branch with a connection takes the command path (highest priority)
    assert branch_a.connection.sent[0]["cmd"] == "cancel_turn"
    assert branch_b.process.killed is True  # the branch without a connection falls back to SIGTERM


@pytest.mark.asyncio
async def test_cancel_via_sigterm_when_no_connection(env, monkeypatch) -> None:
    """No context has an active connection: multicast SIGTERM fallback, returns "sigterm"."""
    # The escalation windows are compressed to 50ms each: the turn keeps a live process, so the
    # escalation ladder runs to the end (SIGTERM again, then SIGKILL); the assertions are unaffected
    monkeypatch.setattr("podium.turn_manager.CANCEL_COMMAND_ESCALATE_SECONDS", 0.05)
    _store, manager = env
    handle = OrchestrationHandle()
    branch_a = make_ctx("tn_1", "job_a", handle)
    branch_b = make_ctx("tn_1", "job_b", handle)
    branch_a.process = _FakeProcess()
    branch_b.process = _FakeProcess()
    manager.adopt_job_context(branch_a)
    manager.adopt_job_context(branch_b)
    via = await manager.cancel(branch_a)
    assert via == "sigterm"
    assert branch_a.process.killed is True and branch_b.process.killed is True


# ---- Cancel escalation ladder (the cancel action is ignored by the agent -> SIGTERM -> SIGKILL) ----


@pytest.mark.asyncio
async def test_cancel_ignored_ladder_ends_with_sigkill(env, monkeypatch) -> None:
    """cancel_turn is sent but the turn never reaches terminal state: after the two escalation windows elapse,
    the baton process ends up SIGKILLed (the scenario where zcode silently ignores session/stop — SIGTERM is
    also a graceful path inside baton and gets ignored the same way, so SIGKILL is the last resort)."""
    monkeypatch.setattr("podium.turn_manager.CANCEL_COMMAND_ESCALATE_SECONDS", 0.05)
    _store, manager = env
    branch = make_ctx("tn_1", "job_a")
    branch.connection = _FakeConnection()
    branch.process = _FakeProcess()
    manager.adopt_job_context(branch)
    via = await manager.cancel(branch)
    # cancel_via reports the means the cancel was issued through (the command channel); the escalation is a
    # reliability action of this layer, seen in the logs rather than in the return value
    assert via == "command"
    assert branch.connection.sent[0]["cmd"] == "cancel_turn"
    assert branch.process.killed is True
    assert branch.process.sigkilled is True


@pytest.mark.asyncio
async def test_cancel_honored_after_sigterm_no_sigkill(env, monkeypatch) -> None:
    """The turn wraps up within the window after the escalation SIGTERM (baton's graceful path takes effect):
    the ladder stops at SIGTERM and does not fire SIGKILL."""
    monkeypatch.setattr("podium.turn_manager.CANCEL_COMMAND_ESCALATE_SECONDS", 0.05)
    _store, manager = env
    branch = make_ctx("tn_1", "job_a")
    branch.connection = _FakeConnection()
    branch.process = _FakeProcess()
    manager.adopt_job_context(branch)

    async def leave_active_after_first_window() -> None:
        # Simulate SIGTERM taking effect: the process exits (returncode set) and the turn leaves the
        # in-flight table 60ms after cancel — i.e., after the first window and before the second ends
        await asyncio.sleep(0.06)
        branch.process.returncode = -15
        manager.release_job_context(branch)

    asyncio.get_running_loop().create_task(leave_active_after_first_window())
    via = await manager.cancel(branch)
    assert via == "command"
    assert branch.process.killed is True  # the escalation SIGTERM was sent
    assert branch.process.sigkilled is False  # the turn already wrapped up, SIGKILL never fired


@pytest.mark.asyncio
async def test_cancel_command_honored_in_time_does_not_escalate(env) -> None:
    """The turn leaves the in-flight table within the escalation window (the terminal-state write completed):
    the command path took effect, and the processes are not SIGTERMed."""
    _store, manager = env
    branch = make_ctx("tn_1", "job_a")
    branch.connection = _FakeConnection()
    branch.process = _FakeProcess()
    manager.adopt_job_context(branch)

    async def leave_active() -> None:
        # Simulate the timely wrap-up path of _finalize: release the in-flight contexts 20ms after cancel
        await asyncio.sleep(0.02)
        manager.release_job_context(branch)

    asyncio.get_running_loop().create_task(leave_active())
    via = await manager.cancel(branch)
    assert via == "command"
    assert branch.process.killed is False


@pytest.mark.asyncio
async def test_cancel_command_without_live_process_skips_escalation_wait(env) -> None:
    """The turn has no surviving processes (open_turn registered without spawning / the process already exited
    and is reconciling): the escalation wait is skipped directly, and cancel does not stall on the window."""
    _store, manager = env
    branch = make_ctx("tn_1", "job_a")
    branch.connection = _FakeConnection()
    manager.adopt_job_context(branch)
    started = asyncio.get_running_loop().time()
    via = await manager.cancel(branch)
    elapsed = asyncio.get_running_loop().time() - started
    assert via == "command"
    assert elapsed < 0.3  # without the skip, this would wait out the full 1-second window here


@pytest.mark.asyncio
async def test_human_waiters_keyed_by_job(env) -> None:
    """Human waiters stored per job: two branches wait at the same time, each submission wakes only its own,
    no cross-talk; cancel / give-up multicasts by turn."""
    store, manager = env
    _engine = manager._engine  # noqa: SLF001 - the waiters are registered on the engine
    engine = _engine
    loop = asyncio.get_running_loop()
    fut_a: asyncio.Future = loop.create_future()
    fut_b: asyncio.Future = loop.create_future()
    engine._human_waiters["job_a"] = ("tn_1", fut_a)  # noqa: SLF001
    engine._human_waiters["job_b"] = ("tn_1", fut_b)  # noqa: SLF001
    assert engine.has_human_waiter("tn_1")
    # exact submission: wakes only the waiter of the matching job
    assert engine.resolve_human_input("tn_1", {"text": "give a"}, job_id="job_a")
    assert fut_a.result() == {"text": "give a"}
    assert not fut_b.done()
    # give-up multicasts by turn (cancel / shutdown path)
    engine.abandon_human_waiters("tn_1")
    assert fut_b.result() is None
    assert not engine.has_human_waiter("tn_1")
