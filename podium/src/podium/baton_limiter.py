"""Instance-wide admission control for Baton subprocesses.

Every Podium component that starts Baton shares one limiter. Waiting requests
are FIFO within one owner and owners are selected in round-robin order. A
reservation is counted before process creation and becomes a live process once
``create_subprocess_exec`` returns. The caller releases capacity after the
child has exited and its output and cleanup work are complete.

Usage example::

    limiter = BatonProcessLimiter(10)
    process = await limiter.spawn("turn-1", "baton", "--version")
    try:
        await process.communicate()
    finally:
        await limiter.complete(process, output_complete=True)
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import sys
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

DEFAULT_MAX_BATON_PROCESSES = 10
PROCESS_TERMINATE_TIMEOUT_SECONDS = 5.0
_TERMINATE_SIGNAL = signal.SIGTERM
_KILL_SIGNAL = getattr(signal, "SIGKILL", signal.SIGTERM)
PROCESS_SCOPE_ENV = "PODIUM_PROCESS_SCOPE"


class BatonLimiterClosedError(RuntimeError):
    """Raised when a process request reaches a limiter that is closing."""


class ProcessScopeUnavailableError(RuntimeError):
    """Raised when managed execution cannot inspect complete process scopes."""


class _LinuxProcessScope:
    """Find every process that inherited one launch-specific environment value."""

    def __init__(self, proc_root: Path) -> None:
        self.proc_root = proc_root
        self.value = str(uuid4())
        self._marker = f"{PROCESS_SCOPE_ENV}={self.value}".encode()

    def pids(self) -> set[int]:
        result: set[int] = set()
        try:
            entries = tuple(self.proc_root.iterdir())
        except OSError:
            return result
        for entry in entries:
            if not entry.name.isdigit():
                continue
            process_id = int(entry.name)
            if process_id == os.getpid():
                continue
            try:
                with (entry / "environ").open("rb") as source:
                    values = source.read().split(b"\0")
            except OSError:
                continue
            if self._marker in values:
                result.add(process_id)
        return result


def _proc_environment_readable(proc_root: Path) -> bool:
    try:
        with (proc_root / str(os.getpid()) / "environ").open("rb") as source:
            source.read(1)
    except OSError:
        return False
    return True


@dataclass(frozen=True)
class BatonCapacitySnapshot:
    """Current limiter counters used by runtime status reporting."""

    max_processes: int
    live_processes: int
    spawn_reservations: int
    waiting_requests: int


@dataclass
class _Waiter:
    owner: str
    future: asyncio.Future[BatonProcessLease]
    lease: BatonProcessLease | None = None


class BatonProcessLease:
    """One reserved or live Baton capacity unit."""

    def __init__(self, limiter: BatonProcessLimiter) -> None:
        self._limiter = limiter
        self._state = "reserved"

    def mark_started(self) -> None:
        """Convert this reservation to a live-process count."""
        if self._state != "reserved":
            raise RuntimeError("Baton process lease is not reserved")
        self._state = "live"
        self._limiter._mark_started()

    async def release(self) -> None:
        """Release the capacity unit once; repeated calls have no effect."""
        state = self._state
        if state == "released":
            return
        self._state = "released"
        release_task = asyncio.create_task(self._limiter._release(state))
        try:
            await asyncio.shield(release_task)
        except asyncio.CancelledError:
            await release_task
            raise


class BatonProcessLimiter:
    """Limit all Baton child processes started by one Podium instance."""

    def __init__(
        self,
        max_processes: int = DEFAULT_MAX_BATON_PROCESSES,
        *,
        require_complete_process_tree: bool = False,
        process_scope_proc_root: Path = Path("/proc"),
    ) -> None:
        if not isinstance(max_processes, int) or isinstance(max_processes, bool):
            raise TypeError("max_processes must be an integer")
        if max_processes < 1:
            raise ValueError("max_processes must be at least 1")
        self._max_processes = max_processes
        self._live_processes = 0
        self._spawn_reservations = 0
        self._waiting_requests = 0
        self._queues: dict[str, deque[_Waiter]] = {}
        self._owners: deque[str] = deque()
        self._lock = asyncio.Lock()
        self._closed = False
        self._processes: dict[asyncio.subprocess.Process, BatonProcessLease] = {}
        self._process_groups: dict[asyncio.subprocess.Process, int] = {}
        self._completion_events: dict[asyncio.subprocess.Process, asyncio.Event] = {}
        self._cleanup_tasks: dict[asyncio.subprocess.Process, asyncio.Task[None]] = {}
        self._spawn_tasks: set[asyncio.Task[asyncio.subprocess.Process]] = set()
        self._process_scopes: dict[asyncio.subprocess.Process, _LinuxProcessScope] = {}
        self._process_scope_proc_root: Path | None = None
        if sys.platform.startswith("linux") and _proc_environment_readable(
            process_scope_proc_root
        ):
            self._process_scope_proc_root = process_scope_proc_root
        elif require_complete_process_tree:
            raise ProcessScopeUnavailableError(
                "managed Baton execution requires a readable Linux /proc filesystem"
            )

    @property
    def max_processes(self) -> int:
        """Configured process limit."""
        return self._max_processes

    def snapshot(self) -> BatonCapacitySnapshot:
        """Return counters from the current event-loop turn."""
        return BatonCapacitySnapshot(
            max_processes=self._max_processes,
            live_processes=self._live_processes,
            spawn_reservations=self._spawn_reservations,
            waiting_requests=self._waiting_requests,
        )

    async def acquire(self, owner: str) -> BatonProcessLease:
        """Wait for one capacity unit assigned to ``owner``."""
        if not owner:
            raise ValueError("owner must be a non-empty string")
        loop = asyncio.get_running_loop()
        waiter = _Waiter(owner=owner, future=loop.create_future())
        async with self._lock:
            if self._closed:
                raise BatonLimiterClosedError("Baton process limiter is closed")
            queue = self._queues.get(owner)
            if queue is None:
                queue = deque()
                self._queues[owner] = queue
                self._owners.append(owner)
            queue.append(waiter)
            self._waiting_requests += 1
            self._dispatch_locked()
        try:
            return await waiter.future
        except asyncio.CancelledError:
            lease: BatonProcessLease | None
            async with self._lock:
                lease = waiter.lease
                if lease is None:
                    self._remove_waiter_locked(waiter)
                    self._dispatch_locked()
            if lease is not None:
                await lease.release()
            raise

    async def spawn(
        self,
        owner: str,
        *argv: str,
        **kwargs: Any,
    ) -> asyncio.subprocess.Process:
        """Start a limited Baton subprocess and track it through process exit."""
        lease = await self.acquire(owner)
        process_scope = (
            _LinuxProcessScope(self._process_scope_proc_root)
            if self._process_scope_proc_root is not None
            else None
        )
        if process_scope is not None:
            requested_env = kwargs.get("env")
            env = dict(os.environ if requested_env is None else requested_env)
            env[PROCESS_SCOPE_ENV] = process_scope.value
            kwargs["env"] = env
        if os.name == "posix":
            kwargs.setdefault("start_new_session", True)
        spawn_task = asyncio.create_task(asyncio.create_subprocess_exec(*argv, **kwargs))
        self._spawn_tasks.add(spawn_task)
        spawn_task.add_done_callback(self._spawn_tasks.discard)
        try:
            process = await asyncio.shield(spawn_task)
        except asyncio.CancelledError as cancellation:
            try:
                process = await spawn_task
            except BaseException:
                await lease.release()
                raise cancellation from None
            lease.mark_started()
            self._processes[process] = lease
            self._record_process_scope(process, kwargs, process_scope)
            self._completion_events[process] = asyncio.Event()
            await self.terminate(process)
            raise cancellation
        except BaseException:
            await lease.release()
            raise
        lease.mark_started()
        self._processes[process] = lease
        self._record_process_scope(process, kwargs, process_scope)
        self._completion_events[process] = asyncio.Event()
        return process

    def _record_process_scope(
        self,
        process: asyncio.subprocess.Process,
        kwargs: dict[str, Any],
        process_scope: _LinuxProcessScope | None,
    ) -> None:
        process_id = getattr(process, "pid", None)
        if os.name == "posix" and kwargs.get("start_new_session") and isinstance(process_id, int):
            self._process_groups[process] = process_id
        if process_scope is not None:
            self._process_scopes[process] = process_scope

    async def release(self, process: asyncio.subprocess.Process) -> None:
        """Release a process after it has exited and caller cleanup is complete."""
        lease = self._processes.pop(process, None)
        if lease is None:
            return
        if process.returncode is None:
            self._processes[process] = lease
            raise RuntimeError("cannot release Baton capacity before the process exits")
        completion_event = self._completion_events.pop(process, None)
        self._process_groups.pop(process, None)
        self._process_scopes.pop(process, None)
        try:
            await lease.release()
        finally:
            if completion_event is not None:
                completion_event.set()

    async def terminate(self, process: asyncio.subprocess.Process) -> None:
        """Terminate, force-stop when needed, reap, and release one tracked process."""
        await self.complete(process, output_complete=False)

    async def complete(self, process: asyncio.subprocess.Process, *, output_complete: bool) -> None:
        """Ensure exit, finish unread output, and release one tracked process."""
        cleanup_task = self._cleanup_tasks.get(process)
        if cleanup_task is None:
            cleanup_task = asyncio.create_task(
                self._complete_process(process, output_complete=output_complete)
            )
            self._cleanup_tasks[process] = cleanup_task
        try:
            await asyncio.shield(cleanup_task)
        except asyncio.CancelledError:
            await cleanup_task
            raise
        finally:
            if cleanup_task.done() and self._cleanup_tasks.get(process) is cleanup_task:
                del self._cleanup_tasks[process]

    async def _complete_process(
        self, process: asyncio.subprocess.Process, *, output_complete: bool
    ) -> None:
        """Perform the single output and release sequence for one process."""
        if output_complete:
            await self.ensure_exited(process)
        else:
            await self._terminate_and_drain(process)
        if process.returncode is not None:
            await self.release(process)

    async def _terminate_and_drain(self, process: asyncio.subprocess.Process) -> None:
        """Drain output while waiting for a requested process termination."""
        if self._process_tree_exists(process):
            self._signal_process_tree(process, _TERMINATE_SIGNAL)
        communicate_task = asyncio.create_task(process.communicate())
        try:
            await asyncio.wait_for(
                asyncio.shield(communicate_task), timeout=PROCESS_TERMINATE_TIMEOUT_SECONDS
            )
        except TimeoutError:
            if self._process_tree_exists(process):
                self._signal_process_tree(process, _KILL_SIGNAL, force=True)
            await communicate_task
        await self._stop_remaining_process_group(process)

    async def ensure_exited(self, process: asyncio.subprocess.Process) -> None:
        """Terminate and reap one process without releasing its capacity."""
        if self._process_tree_exists(process):
            self._signal_process_tree(process, _TERMINATE_SIGNAL)
            exit_task = asyncio.create_task(process.wait())
            try:
                await asyncio.wait_for(
                    asyncio.shield(exit_task), timeout=PROCESS_TERMINATE_TIMEOUT_SECONDS
                )
            except TimeoutError:
                if process.returncode is None:
                    self._signal_process_tree(process, _KILL_SIGNAL, force=True)
                await exit_task
        await self._stop_remaining_process_group(process)

    def _signal_process_tree(
        self,
        process: asyncio.subprocess.Process,
        sig: int,
        *,
        force: bool = False,
    ) -> None:
        process_group = self._process_groups.get(process)
        sent = False
        if process_group is not None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process_group, sig)
                sent = True
        process_scope = self._process_scopes.get(process)
        if process_scope is not None:
            for process_id in process_scope.pids():
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.kill(process_id, sig)
                    sent = True
        if not sent:
            with contextlib.suppress(ProcessLookupError):
                if force:
                    process.kill()
                elif sig == _TERMINATE_SIGNAL:
                    process.terminate()
                else:
                    process.send_signal(sig)

    def _process_tree_exists(self, process: asyncio.subprocess.Process) -> bool:
        process_scope = self._process_scopes.get(process)
        if process_scope is not None and process_scope.pids():
            return True
        process_group = self._process_groups.get(process)
        if process_group is None:
            return process.returncode is None
        try:
            os.killpg(process_group, 0)
        except ProcessLookupError:
            return False
        return True

    async def _wait_process_tree(
        self, process: asyncio.subprocess.Process, timeout: float
    ) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        empty_checks = 0
        while True:
            if self._process_tree_exists(process):
                empty_checks = 0
            else:
                empty_checks += 1
                if empty_checks >= 2:
                    return True
            remaining = deadline - loop.time()
            if remaining <= 0:
                return False
            await asyncio.sleep(min(0.02, remaining))

    async def _stop_remaining_process_group(self, process: asyncio.subprocess.Process) -> None:
        if not self._process_tree_exists(process) and await self._wait_process_tree(process, 0.05):
            return
        self._signal_process_tree(process, _TERMINATE_SIGNAL)
        if await self._wait_process_tree(process, PROCESS_TERMINATE_TIMEOUT_SECONDS):
            return
        self._signal_process_tree(process, _KILL_SIGNAL, force=True)
        if not await self._wait_process_tree(process, PROCESS_TERMINATE_TIMEOUT_SECONDS):
            raise RuntimeError("Baton process scope did not exit after SIGKILL")

    def _process_group_exists(self, process: asyncio.subprocess.Process) -> bool:
        """Compatibility helper for tests that inspect process-group state."""

        return self._process_tree_exists(process)

    async def _wait_process_group(
        self, process: asyncio.subprocess.Process, timeout: float
    ) -> bool:
        """Compatibility helper for the previous process-group implementation."""

        return await self._wait_process_tree(process, timeout)

    async def close(self) -> None:
        """Reject queued requests and wait for tracked children to exit."""
        async with self._lock:
            if not self._closed:
                self._closed = True
                for queue in self._queues.values():
                    for waiter in queue:
                        if not waiter.future.done():
                            waiter.future.set_exception(
                                BatonLimiterClosedError("Baton process limiter is closed")
                            )
                self._queues.clear()
                self._owners.clear()
                self._waiting_requests = 0
        while self._spawn_tasks:
            await asyncio.gather(*tuple(self._spawn_tasks), return_exceptions=True)
            await asyncio.sleep(0)
        processes = tuple(self._processes)
        if processes:
            await asyncio.gather(*(self._stop_for_close(process) for process in processes))

    async def _stop_for_close(self, process: asyncio.subprocess.Process) -> None:
        """Request process exit and wait for its caller-owned cleanup sequence."""
        completion_event = self._completion_events.get(process)
        if completion_event is None:
            return
        if self._process_tree_exists(process):
            self._signal_process_tree(process, _TERMINATE_SIGNAL)
        try:
            await asyncio.wait_for(
                asyncio.shield(completion_event.wait()),
                timeout=PROCESS_TERMINATE_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            if self._process_tree_exists(process):
                self._signal_process_tree(process, _KILL_SIGNAL, force=True)
            await completion_event.wait()

    def _mark_started(self) -> None:
        self._spawn_reservations -= 1
        self._live_processes += 1
        if self._spawn_reservations < 0:
            raise RuntimeError("Baton spawn reservation count became negative")

    async def _release(self, state: str) -> None:
        async with self._lock:
            if state == "reserved":
                self._spawn_reservations -= 1
            elif state == "live":
                self._live_processes -= 1
            else:
                raise RuntimeError(f"unknown Baton process lease state: {state}")
            if self._spawn_reservations < 0 or self._live_processes < 0:
                raise RuntimeError("Baton process limiter count became negative")
            self._dispatch_locked()

    def _dispatch_locked(self) -> None:
        while (
            not self._closed
            and self._owners
            and self._live_processes + self._spawn_reservations < self._max_processes
        ):
            owner = self._owners.popleft()
            queue = self._queues[owner]
            waiter = queue.popleft()
            if queue:
                self._owners.append(owner)
            else:
                del self._queues[owner]
            self._waiting_requests -= 1
            self._spawn_reservations += 1
            lease = BatonProcessLease(self)
            waiter.lease = lease
            waiter.future.set_result(lease)

    def _remove_waiter_locked(self, waiter: _Waiter) -> None:
        queue = self._queues.get(waiter.owner)
        if queue is None:
            return
        try:
            queue.remove(waiter)
        except ValueError:
            return
        self._waiting_requests -= 1
        if queue:
            return
        del self._queues[waiter.owner]
        self._owners.remove(waiter.owner)
