"""Startup guard tests (Issue #229): a spawned baton must report session_started within a window.

Background: a live-but-silent baton (its agent never answers during session
setup) leaves the job in running forever — session_started is the only signal
that establishment succeeded and the prompt was delivered. The guard bounds
that wait, terminates the job, and reconciles it to failed(startup_timeout);
a user cancel keeps its own semantics.
"""

from __future__ import annotations

import asyncio
import sys

import pytest
import pytest_asyncio

from podium.bus import Bus
from podium.conductor import jobs as jobs_module
from podium.conductor.jobs import JobRunner
from podium.db import Database
from podium.ids import now_ts
from podium.store import Store
from podium.turn_manager import ActiveTurn


@pytest_asyncio.fixture
async def store(tmp_path):
    """Storage (closed at test end so the aiosqlite worker thread does not hold the process)."""
    db = Database(tmp_path / "startup-guard.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


@pytest_asyncio.fixture
async def runner(store) -> JobRunner:
    """JobRunner wired to the test store (no turn/job rows needed by this group)."""
    return JobRunner(store=store, bus=Bus(), baton_exec=sys.executable)


def make_ctx() -> ActiveTurn:
    """An in-flight context (no DB rows behind it; updates on missing ids are no-ops)."""
    return ActiveTurn(
        turn_id="tn_guard",
        session_id="cs_guard",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[],
        token="tk",
        created_at=now_ts(),
    )


async def spawn_sleeper() -> asyncio.subprocess.Process:
    """A stand-in baton process that never reports anything and sleeps for a long time."""
    return await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        "import time; time.sleep(30)",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )


@pytest.mark.asyncio
async def test_wait_startup_terminates_silent_process(runner, monkeypatch) -> None:
    """No session_started within the window: the process is terminated and marked startup_timeout."""
    monkeypatch.setattr(jobs_module, "STARTUP_TIMEOUT_SECONDS", 0.2)
    ctx = make_ctx()
    ctx.process = (
        proc
    ) = await spawn_sleeper()  # _execute_once wires the process before the guard runs
    try:
        await runner._wait_startup(ctx, proc)  # noqa: SLF001 - unit-test wiring
        await proc.wait()
        assert ctx.stop_cause == "startup_timeout"
        assert proc.returncode is not None  # the guard terminated it
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


@pytest.mark.asyncio
async def test_wait_startup_passes_when_session_started_arrives(runner) -> None:
    """session_started arrives in time: the guard returns immediately, the process is untouched."""
    ctx = make_ctx()
    proc = await spawn_sleeper()
    try:
        setter = asyncio.get_running_loop().create_task(_set_soon(ctx, 0.05))
        await asyncio.wait_for(
            runner._wait_startup(ctx, proc),  # noqa: SLF001 - unit-test wiring
            timeout=2.0,
        )
        await setter
        assert ctx.stop_cause is None
        assert proc.returncode is None  # alive: the guard must not touch it
    finally:
        proc.kill()
        await proc.wait()


async def _set_soon(ctx: ActiveTurn, delay: float) -> None:
    await asyncio.sleep(delay)
    ctx.session_started.set()


@pytest.mark.asyncio
async def test_wait_startup_passes_when_process_exits_first(runner) -> None:
    """The process exits before the window lapses (e.g. its own startup failure): no stop_cause."""
    ctx = make_ctx()
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        "pass",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    await proc.wait()
    await runner._wait_startup(ctx, proc)  # noqa: SLF001 - unit-test wiring
    assert ctx.stop_cause is None


@pytest.mark.asyncio
async def test_wait_startup_defers_to_user_cancel(runner, monkeypatch) -> None:
    """A user cancel already in flight keeps its own outcome: the guard neither terminates nor re-marks."""
    monkeypatch.setattr(jobs_module, "STARTUP_TIMEOUT_SECONDS", 0.1)
    ctx = make_ctx()
    ctx.stop_requested = True
    ctx.stop_cause = "user_cancel"
    proc = await spawn_sleeper()
    try:
        await runner._wait_startup(ctx, proc)  # noqa: SLF001 - unit-test wiring
        assert ctx.stop_cause == "user_cancel"
        assert proc.returncode is None  # the cancel path owns terminating it
    finally:
        proc.kill()
        await proc.wait()


@pytest.mark.asyncio
async def test_run_and_reconcile_lands_failed_startup_timeout(runner, monkeypatch) -> None:
    """Full path: a silent process reconciles to failed(startup_timeout), not incomplete."""
    monkeypatch.setattr(jobs_module, "STARTUP_TIMEOUT_SECONDS", 0.2)
    ctx = make_ctx()
    ctx.process = proc = await spawn_sleeper()
    stdout_task = asyncio.get_running_loop().create_task(jobs_module.drain_stderr(proc.stdout))
    stderr_task = asyncio.get_running_loop().create_task(jobs_module.drain_stderr(proc.stderr))
    try:
        outcome = await runner._run_and_reconcile(  # noqa: SLF001 - unit-test wiring
            ctx, proc, stdout_task, stderr_task
        )
        assert outcome.status == "failed"
        assert outcome.error_code == "startup_timeout"
        assert "session_started" in outcome.error_message
        assert proc.returncode is not None
    finally:
        stdout_task.cancel()
        stderr_task.cancel()
