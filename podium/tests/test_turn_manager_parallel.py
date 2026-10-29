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
    """Stub process: terminate marks it killed."""

    def __init__(self) -> None:
        self.returncode: int | None = None
        self.killed = False

    def terminate(self) -> None:
        self.killed = True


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
async def test_cancel_multicasts_to_all_contexts(env) -> None:
    """Cancel multicast: sets the orchestration-handle flag + sends command frames to every in-flight context
    one by one / terminates processes; the returned means takes the highest priority (once any context used
    the command channel it reports "command", regardless of traversal order)."""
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
async def test_cancel_via_sigterm_when_no_connection(env) -> None:
    """No context has an active connection: multicast SIGTERM fallback, returns "sigterm"."""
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
    assert engine.resolve_human_input("tn_1", {"text": "给 a"}, job_id="job_a")
    assert fut_a.result() == {"text": "给 a"}
    assert not fut_b.done()
    # give-up multicasts by turn (cancel / shutdown path)
    engine.abandon_human_waiters("tn_1")
    assert fut_b.result() is None
    assert not engine.has_human_waiter("tn_1")
