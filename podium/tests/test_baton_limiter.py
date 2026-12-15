"""Tests for the instance-wide Baton process limiter."""

from __future__ import annotations

import asyncio
import os
import signal
import sys
import time

import pytest

import podium.baton_limiter as baton_limiter_module
from podium.baton_limiter import BatonLimiterClosedError, BatonProcessLimiter
from podium.bus import Bus
from podium.conductor.jobs import ActiveTurn, JobRunner
from podium.ids import now_ts


class _StubbornProcess:
    """Process test double that exits only after kill."""

    def __init__(self) -> None:
        self.returncode = None
        self.terminate_calls = 0
        self.kill_calls = 0
        self._exited = asyncio.Event()

    def terminate(self) -> None:
        self.terminate_calls += 1

    def kill(self) -> None:
        self.kill_calls += 1
        self.returncode = -9
        self._exited.set()

    async def wait(self) -> int:
        await self._exited.wait()
        return self.returncode

    async def communicate(self) -> tuple[bytes, bytes]:
        await self.wait()
        return b"", b""


class _PipeBlockedProcess:
    """Process test double whose wait completes only while output is read."""

    def __init__(self) -> None:
        self.returncode = None
        self.terminate_calls = 0
        self.kill_calls = 0
        self.communicate_calls = 0
        self._killed = asyncio.Event()
        self._exited = asyncio.Event()

    def terminate(self) -> None:
        self.terminate_calls += 1

    def kill(self) -> None:
        self.kill_calls += 1
        self._killed.set()

    async def wait(self) -> int:
        await self._exited.wait()
        return self.returncode

    async def communicate(self) -> tuple[bytes, bytes]:
        self.communicate_calls += 1
        await self._killed.wait()
        self.returncode = -9
        self._exited.set()
        return b"large output", b""


class _CallerOwnedProcess:
    """Process test double that records concurrent output readers."""

    def __init__(self) -> None:
        self.returncode = None
        self.terminate_calls = 0
        self.kill_calls = 0
        self.communicate_calls = 0
        self.active_readers = 0
        self.max_active_readers = 0
        self.communicate_started = asyncio.Event()
        self.finish_communicate = asyncio.Event()
        self._exited = asyncio.Event()

    def terminate(self) -> None:
        self.terminate_calls += 1

    def kill(self) -> None:
        self.kill_calls += 1
        self.returncode = -9
        self._exited.set()
        self.finish_communicate.set()

    async def wait(self) -> int:
        await self._exited.wait()
        return self.returncode

    async def communicate(self) -> tuple[bytes, bytes]:
        self.communicate_calls += 1
        self.active_readers += 1
        self.max_active_readers = max(self.max_active_readers, self.active_readers)
        self.communicate_started.set()
        try:
            await self.finish_communicate.wait()
            if self.returncode is None:
                self.returncode = 0
                self._exited.set()
            return b"", b""
        finally:
            self.active_readers -= 1


def _alive(pid: int) -> bool:
    """Return whether one process still exists."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


async def _wait_for_exit(pid: int, timeout: float) -> None:
    """Wait until one process no longer exists or the timeout passes."""
    deadline = time.monotonic() + timeout
    while _alive(pid) and time.monotonic() < deadline:
        await asyncio.sleep(0.05)


async def _wait_until_reaped(process: asyncio.subprocess.Process, timeout: float) -> None:
    """Wait until the event loop has collected the exit of one started process.

    ``process.wait()`` is not used: on Python 3.11 it returns only after every
    pipe of the process is closed as well.
    """
    deadline = time.monotonic() + timeout
    while process.returncode is None and time.monotonic() < deadline:
        await asyncio.sleep(0.05)
    assert process.returncode is not None


async def _spawn_with_child(
    limiter: BatonProcessLimiter, script: str
) -> tuple[asyncio.subprocess.Process, int]:
    """Start one script that prints the pid of a child it starts, and return both."""
    process = await limiter.spawn(
        "turn-a",
        sys.executable,
        "-c",
        script,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    assert process.stdout is not None
    line = await asyncio.wait_for(process.stdout.readline(), timeout=5)
    child_pid = int(line.decode().strip())
    assert _alive(child_pid)
    return process, child_pid


@pytest.mark.asyncio
async def test_owner_fifo_and_round_robin_order() -> None:
    """Requests keep owner order while owners alternate when capacity becomes free."""
    limiter = BatonProcessLimiter(1)
    first = await limiter.acquire("turn-a")
    started: list[str] = []

    async def request(owner: str, name: str):
        lease = await limiter.acquire(owner)
        started.append(name)
        return lease

    tasks = {}
    for owner, name in (
        ("turn-a", "a2"),
        ("turn-a", "a3"),
        ("turn-b", "b1"),
        ("turn-b", "b2"),
    ):
        tasks[name] = asyncio.create_task(request(owner, name))
        await asyncio.sleep(0)

    assert limiter.snapshot().waiting_requests == 4
    await first.release()
    for index, expected in enumerate(("a2", "b1", "a3", "b2"), start=1):
        while len(started) < ("a2", "b1", "a3", "b2").index(expected) + 1:
            await asyncio.sleep(0)
        assert started == list(("a2", "b1", "a3", "b2")[:index])
        lease = await tasks[expected]
        await lease.release()

    assert limiter.snapshot().spawn_reservations == 0
    assert limiter.snapshot().waiting_requests == 0
    await limiter.close()


@pytest.mark.asyncio
async def test_cancelled_waiter_does_not_consume_capacity() -> None:
    """Cancelling a queued request removes it without changing active capacity."""
    limiter = BatonProcessLimiter(1)
    active = await limiter.acquire("turn-a")
    waiting = asyncio.create_task(limiter.acquire("turn-b"))
    await asyncio.sleep(0)
    assert limiter.snapshot().waiting_requests == 1

    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    assert limiter.snapshot().waiting_requests == 0
    assert limiter.snapshot().spawn_reservations == 1

    await active.release()
    replacement = await limiter.acquire("turn-c")
    await replacement.release()
    await limiter.close()


@pytest.mark.asyncio
async def test_capacity_stays_held_until_caller_cleanup_finishes() -> None:
    """Process exit alone does not admit another child before explicit release."""
    limiter = BatonProcessLimiter(2)
    argv = (sys.executable, "-c", "import time; time.sleep(60)")
    first, second = await asyncio.gather(
        limiter.spawn("turn-a", *argv),
        limiter.spawn("turn-b", *argv),
    )
    third_task = asyncio.create_task(limiter.spawn("turn-c", *argv))
    await asyncio.sleep(0.05)
    snapshot = limiter.snapshot()
    assert snapshot.live_processes == 2
    assert snapshot.spawn_reservations == 0
    assert snapshot.waiting_requests == 1
    assert not third_task.done()

    first.terminate()
    await first.wait()
    await asyncio.sleep(0)
    assert not third_task.done()
    assert limiter.snapshot().live_processes == 2

    await limiter.release(first)
    third = await asyncio.wait_for(third_task, timeout=2)
    snapshot = limiter.snapshot()
    assert snapshot.live_processes == 2
    assert snapshot.spawn_reservations == 0

    await asyncio.gather(limiter.terminate(second), limiter.terminate(third))
    assert limiter.snapshot().live_processes == 0
    await limiter.close()


@pytest.mark.asyncio
async def test_job_cancel_removes_capacity_waiter() -> None:
    """Cancelling a job waiting for capacity finishes without starting Baton."""
    limiter = BatonProcessLimiter(1)
    active = await limiter.acquire("active-turn")
    runner = JobRunner(
        store=None,
        bus=Bus(),
        baton_exec="unused-baton",
        baton_limiter=limiter,
    )
    ctx = ActiveTurn(
        turn_id="waiting-turn",
        session_id="session-1",
        provider="fake",
        agent=None,
        workdir="/tmp",
        prompt_blocks=[],
        token="token",
        created_at=now_ts(),
    )

    task = asyncio.create_task(runner._execute_once(ctx))  # noqa: SLF001
    for _ in range(100):
        if limiter.snapshot().waiting_requests == 1:
            break
        await asyncio.sleep(0)
    assert limiter.snapshot().waiting_requests == 1

    ctx.request_stop("user_cancel")
    outcome = await asyncio.wait_for(task, timeout=1)
    assert outcome.status == "cancelled"
    assert ctx.process is None
    assert limiter.snapshot().waiting_requests == 0
    assert limiter.snapshot().live_processes == 0

    await active.release()
    await limiter.close()


@pytest.mark.asyncio
async def test_spawn_cancellation_force_stops_unregistered_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cancellation during process creation terminates, kills, reaps, and releases."""
    limiter = BatonProcessLimiter(1)
    create_started = asyncio.Event()
    allow_create = asyncio.Event()
    process = _StubbornProcess()

    async def create_process(*_argv, **_kwargs):
        create_started.set()
        await allow_create.wait()
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create_process)
    monkeypatch.setattr(baton_limiter_module, "PROCESS_TERMINATE_TIMEOUT_SECONDS", 0.01)

    spawn_task = asyncio.create_task(limiter.spawn("turn-a", "baton"))
    await create_started.wait()
    spawn_task.cancel()
    allow_create.set()
    with pytest.raises(asyncio.CancelledError):
        await spawn_task

    assert process.terminate_calls == 1
    assert process.kill_calls == 1
    assert process.returncode == -9
    snapshot = limiter.snapshot()
    assert snapshot.live_processes == 0
    assert snapshot.spawn_reservations == 0
    await asyncio.wait_for(limiter.close(), timeout=0.1)


@pytest.mark.asyncio
async def test_termination_drains_output_while_waiting_for_exit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Forced termination reads output concurrently with process exit."""
    limiter = BatonProcessLimiter(1)
    process = _PipeBlockedProcess()

    async def create_process(*_argv, **_kwargs):
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create_process)
    monkeypatch.setattr(baton_limiter_module, "PROCESS_TERMINATE_TIMEOUT_SECONDS", 0.01)

    spawned = await limiter.spawn("turn-a", "baton")
    await asyncio.wait_for(limiter.terminate(spawned), timeout=0.1)

    assert process.communicate_calls == 1
    assert process.kill_calls == 1
    assert process.returncode == -9
    assert limiter.snapshot().live_processes == 0
    await limiter.close()


@pytest.mark.asyncio
async def test_cleanup_error_after_exit_still_returns_capacity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An error raised after Baton exited never keeps its capacity reserved."""

    limiter = BatonProcessLimiter(1)
    process = _CallerOwnedProcess()
    process.finish_communicate.set()

    async def create_process(*_argv, **_kwargs):
        return process

    async def fail_exit_check(_process):
        raise RuntimeError("exit check failed")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create_process)
    spawned = await limiter.spawn("turn-a", "baton")
    monkeypatch.setattr(limiter, "ensure_exited", fail_exit_check)
    await spawned.communicate()

    with pytest.raises(RuntimeError, match="exit check failed"):
        await limiter.complete(spawned, output_complete=True)

    assert limiter.snapshot().live_processes == 0
    await asyncio.wait_for(limiter.close(), timeout=1)


@pytest.mark.asyncio
async def test_close_waits_for_caller_owned_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Shutdown requests exit without adding a second output reader."""
    limiter = BatonProcessLimiter(1)
    process = _CallerOwnedProcess()

    async def create_process(*_argv, **_kwargs):
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create_process)
    monkeypatch.setattr(baton_limiter_module, "PROCESS_TERMINATE_TIMEOUT_SECONDS", 1.0)

    spawned = await limiter.spawn("turn-a", "baton")
    cleanup_task = asyncio.create_task(limiter.complete(spawned, output_complete=False))
    await process.communicate_started.wait()
    close_task = asyncio.create_task(limiter.close())
    await asyncio.sleep(0)

    assert process.communicate_calls == 1
    assert process.max_active_readers == 1
    process.finish_communicate.set()
    await asyncio.gather(cleanup_task, close_task)

    assert process.communicate_calls == 1
    assert process.max_active_readers == 1
    assert limiter.snapshot().live_processes == 0


@pytest.mark.asyncio
async def test_spawn_failure_releases_reservation() -> None:
    """A failed process creation returns its reservation to the limiter."""
    limiter = BatonProcessLimiter(1)
    with pytest.raises(OSError):
        await limiter.spawn("turn-a", "/path/that/does/not/exist/baton")
    snapshot = limiter.snapshot()
    assert snapshot.live_processes == 0
    assert snapshot.spawn_reservations == 0

    lease = await limiter.acquire("turn-b")
    await lease.release()
    await limiter.close()


@pytest.mark.asyncio
async def test_close_rejects_queued_and_future_requests() -> None:
    """Closing rejects queued requests and prevents new reservations."""
    limiter = BatonProcessLimiter(1)
    active = await limiter.acquire("turn-a")
    waiting = asyncio.create_task(limiter.acquire("turn-b"))
    await asyncio.sleep(0)

    await limiter.close()
    with pytest.raises(BatonLimiterClosedError):
        await waiting
    with pytest.raises(BatonLimiterClosedError):
        await limiter.acquire("turn-c")
    await active.release()


@pytest.mark.skipif(os.name != "posix", reason="process signals require POSIX")
@pytest.mark.asyncio
async def test_terminate_ends_baton_itself_and_returns_capacity() -> None:
    """Capacity returns once the Baton process itself has been reaped."""

    limiter = BatonProcessLimiter(1)
    process = await limiter.spawn(
        "turn-a",
        sys.executable,
        "-c",
        "import time; time.sleep(60)",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    await asyncio.wait_for(limiter.terminate(process), timeout=5)

    assert process.returncode is not None
    assert not _alive(process.pid)
    assert limiter.snapshot().live_processes == 0
    await asyncio.wait_for(limiter.close(), timeout=1)


@pytest.mark.skipif(os.name != "posix", reason="process groups require POSIX")
@pytest.mark.asyncio
async def test_limiter_never_signals_a_process_group(monkeypatch: pytest.MonkeyPatch) -> None:
    """Signals reach the Baton process only, never the process group it leads."""

    def forbidden(pgid: int, sig: int) -> None:
        raise AssertionError(f"the limiter must not signal process group {pgid} with {sig}")

    monkeypatch.setattr(baton_limiter_module.os, "killpg", forbidden)
    limiter = BatonProcessLimiter(1)
    script = "print('started', flush=True); import time; time.sleep(60)"
    terminated = await limiter.spawn(
        "turn-a",
        sys.executable,
        "-c",
        script,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    assert terminated.stdout is not None
    assert await asyncio.wait_for(terminated.stdout.readline(), timeout=5) == b"started\n"

    await asyncio.wait_for(limiter.terminate(terminated), timeout=5)

    completed = await limiter.spawn(
        "turn-b",
        sys.executable,
        "-c",
        "print('done', flush=True)",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    await asyncio.wait_for(completed.communicate(), timeout=5)
    await limiter.complete(completed, output_complete=True)

    assert terminated.returncode is not None
    assert completed.returncode == 0
    assert limiter.snapshot().live_processes == 0
    await asyncio.wait_for(limiter.close(), timeout=1)


@pytest.mark.skipif(os.name != "posix", reason="process signals require POSIX")
@pytest.mark.asyncio
async def test_baton_exit_returns_capacity_without_touching_its_children() -> None:
    """A process started by Baton is left to Baton and never holds capacity."""

    script = (
        "import subprocess,sys; "
        "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(2)']); "
        "print(child.pid,flush=True)"
    )
    limiter = BatonProcessLimiter(1)
    process, child_pid = await _spawn_with_child(limiter, script)
    await _wait_until_reaped(process, timeout=5)

    started = time.monotonic()
    await limiter.complete(process, output_complete=True)

    assert time.monotonic() - started < 1.0
    assert limiter.snapshot().live_processes == 0
    assert _alive(child_pid)
    await _wait_for_exit(child_pid, timeout=6)  # it ends by itself; leave no process behind
    assert not _alive(child_pid)
    await asyncio.wait_for(process.communicate(), timeout=5)
    await asyncio.wait_for(limiter.close(), timeout=1)


@pytest.mark.skipif(os.name != "posix", reason="process signals require POSIX")
@pytest.mark.asyncio
async def test_terminate_does_not_wait_for_a_child_holding_baton_pipes() -> None:
    """A Baton child that keeps the output pipes open is not waited for."""

    script = (
        "import subprocess,sys,time; "
        "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)']); "
        "print(child.pid,flush=True); time.sleep(60)"
    )
    limiter = BatonProcessLimiter(1)
    process, child_pid = await _spawn_with_child(limiter, script)

    await asyncio.wait_for(limiter.terminate(process), timeout=4)

    assert process.returncode is not None
    assert limiter.snapshot().live_processes == 0
    assert _alive(child_pid)
    os.kill(child_pid, signal.SIGKILL)  # the child belongs to this test; remove it
    await _wait_for_exit(child_pid, timeout=5)
    assert not _alive(child_pid)
    await asyncio.wait_for(limiter.close(), timeout=1)
