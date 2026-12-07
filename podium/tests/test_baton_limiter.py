"""Tests for the instance-wide Baton process limiter."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

import podium.baton_limiter as baton_limiter_module
from podium.baton_limiter import (
    PROCESS_SCOPE_ENV,
    BatonLimiterClosedError,
    BatonProcessLimiter,
    ProcessScopeUnavailableError,
)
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


def test_linux_process_scope_finds_detached_descendants_by_environment(tmp_path: Path) -> None:
    scope = baton_limiter_module._LinuxProcessScope(tmp_path)  # noqa: SLF001
    matching_pid = 424242
    unrelated_pid = 424243
    (tmp_path / str(matching_pid)).mkdir()
    (tmp_path / str(unrelated_pid)).mkdir()
    (tmp_path / str(matching_pid) / "environ").write_bytes(
        f"A=1\0{PROCESS_SCOPE_ENV}={scope.value}\0".encode()
    )
    (tmp_path / str(unrelated_pid) / "environ").write_bytes(b"A=1\0")

    assert scope.pids() == {matching_pid}


def test_managed_process_scope_requires_linux_proc(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")

    with pytest.raises(ProcessScopeUnavailableError, match="readable Linux /proc"):
        BatonProcessLimiter(
            1,
            require_complete_process_tree=True,
            process_scope_proc_root=tmp_path / "missing",
        )


@pytest.mark.asyncio
async def test_linux_process_scope_marker_is_added_to_spawn_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    self_root = tmp_path / str(os.getpid())
    self_root.mkdir()
    (self_root / "environ").write_bytes(b"A=1\0")
    monkeypatch.setattr(sys, "platform", "linux")
    captured: dict = {}
    process = _CallerOwnedProcess()
    process.finish_communicate.set()

    async def create_process(*_argv, **kwargs):
        captured.update(kwargs)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create_process)
    limiter = BatonProcessLimiter(
        1,
        require_complete_process_tree=True,
        process_scope_proc_root=tmp_path,
    )

    spawned = await limiter.spawn("turn-a", "baton", env={})
    await limiter.complete(spawned, output_complete=False)

    assert set(captured["env"]) == {PROCESS_SCOPE_ENV}
    assert captured["env"][PROCESS_SCOPE_ENV]
    await limiter.close()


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
async def test_cleanup_failure_keeps_capacity_reserved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Capacity remains held when a descendant process cannot be confirmed stopped."""

    limiter = BatonProcessLimiter(1)
    process = _CallerOwnedProcess()
    process.finish_communicate.set()

    async def create_process(*_argv, **_kwargs):
        return process

    async def fail_group_cleanup(_process):
        raise RuntimeError("process group remains")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create_process)
    spawned = await limiter.spawn("turn-a", "baton")
    monkeypatch.setattr(limiter, "_stop_remaining_process_group", fail_group_cleanup)

    with pytest.raises(RuntimeError, match="process group remains"):
        await limiter.complete(spawned, output_complete=False)

    assert limiter.snapshot().live_processes == 1
    await limiter.release(spawned)
    await limiter.close()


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


@pytest.mark.skipif(os.name != "posix", reason="process groups require POSIX")
@pytest.mark.asyncio
async def test_terminate_reaps_baton_descendant_process_group() -> None:
    """A provider child cannot survive after its Baton process is complete."""

    limiter = BatonProcessLimiter(1)
    script = (
        "import subprocess,sys,time; "
        "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); "
        "print(child.pid,flush=True); time.sleep(60)"
    )
    process = await limiter.spawn(
        "turn-a",
        sys.executable,
        "-c",
        script,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    assert process.stdout is not None
    child_pid = int((await process.stdout.readline()).decode().strip())

    await asyncio.wait_for(limiter.terminate(process), timeout=2)

    with pytest.raises(ProcessLookupError):
        os.kill(child_pid, 0)
    assert limiter.snapshot().live_processes == 0
    await limiter.close()


@pytest.mark.skipif(
    not sys.platform.startswith("linux") or not Path("/proc").is_dir(),
    reason="detached process scope tracking requires Linux /proc",
)
@pytest.mark.asyncio
async def test_terminate_reaps_descendant_that_creates_a_new_session() -> None:
    """A provider service cannot escape cleanup by creating a new session."""

    limiter = BatonProcessLimiter(1, require_complete_process_tree=True)
    script = (
        "import subprocess,sys,time; "
        "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'],"
        "start_new_session=True); "
        "print(child.pid,flush=True); time.sleep(60)"
    )
    process = await limiter.spawn(
        "turn-a",
        sys.executable,
        "-c",
        script,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    assert process.stdout is not None
    child_pid = int((await process.stdout.readline()).decode().strip())

    await asyncio.wait_for(limiter.terminate(process), timeout=2)

    stat_path = Path("/proc") / str(child_pid) / "stat"
    if stat_path.exists():
        assert stat_path.read_text(encoding="utf-8").split()[2] == "Z"
    assert limiter.snapshot().live_processes == 0
    await limiter.close()
