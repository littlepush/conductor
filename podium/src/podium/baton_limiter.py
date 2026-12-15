"""Instance-wide admission control for Baton subprocesses.

Every Podium component that starts Baton shares one limiter. Waiting requests
are FIFO within one owner and owners are selected in round-robin order. A
reservation is counted before process creation and becomes a live process once
``create_subprocess_exec`` returns. The caller releases capacity once the Baton
process has exited and its output has been read.

The limiter handles the Baton process only. It never signals or waits for
processes that Baton started: Baton owns the exit of its provider process.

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
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

DEFAULT_MAX_BATON_PROCESSES = 10
PROCESS_TERMINATE_TIMEOUT_SECONDS = 5.0
OUTPUT_DRAIN_TIMEOUT_SECONDS = 1.0
EXIT_POLL_INTERVAL_SECONDS = 0.05


def _signal(send: Callable[[], None]) -> None:
    """Send one signal to the Baton process; ignore an exit that raced the signal."""
    with contextlib.suppress(ProcessLookupError):
        send()


async def _reaped(process: asyncio.subprocess.Process) -> None:
    """Return once the event loop has collected the exit of the Baton process.

    ``process.wait()`` is not used: on Python 3.11 it returns only after every
    pipe of the process is closed as well, and a pipe can stay open in a
    process that Baton started.
    """
    while process.returncode is None:
        await asyncio.sleep(EXIT_POLL_INTERVAL_SECONDS)


class BatonLimiterClosedError(RuntimeError):
    """Raised when a process request reaches a limiter that is closing."""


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

    def __init__(self, max_processes: int = DEFAULT_MAX_BATON_PROCESSES) -> None:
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
        self._completion_events: dict[asyncio.subprocess.Process, asyncio.Event] = {}
        self._cleanup_tasks: dict[asyncio.subprocess.Process, asyncio.Task[None]] = {}
        self._spawn_tasks: set[asyncio.Task[asyncio.subprocess.Process]] = set()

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
        # Keep Baton out of Podium's own process group so that terminal signals sent to
        # Podium's group do not reach it. The group Baton leads is never signalled here.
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
            self._completion_events[process] = asyncio.Event()
            await self.terminate(process)
            raise cancellation
        except BaseException:
            await lease.release()
            raise
        lease.mark_started()
        self._processes[process] = lease
        self._completion_events[process] = asyncio.Event()
        return process

    async def release(self, process: asyncio.subprocess.Process) -> None:
        """Release a process after it has exited and caller cleanup is complete."""
        lease = self._processes.pop(process, None)
        if lease is None:
            return
        if process.returncode is None:
            self._processes[process] = lease
            raise RuntimeError("cannot release Baton capacity before the process exits")
        completion_event = self._completion_events.pop(process, None)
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
        try:
            if output_complete:
                await self.ensure_exited(process)
            else:
                await self._terminate_and_drain(process)
        finally:
            # Capacity follows Baton liveness only: return it once Baton has exited.
            if process.returncode is not None:
                await self.release(process)

    async def _terminate_and_drain(self, process: asyncio.subprocess.Process) -> None:
        """Drain output while waiting for a requested termination of the Baton process."""
        if process.returncode is None:
            _signal(process.terminate)
        communicate_task = asyncio.create_task(process.communicate())
        exit_task = asyncio.create_task(_reaped(process))
        try:
            done, _pending = await asyncio.wait(
                {communicate_task, exit_task},
                timeout=PROCESS_TERMINATE_TIMEOUT_SECONDS,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if not done:
                _signal(process.kill)
                await exit_task
            # Baton itself has exited, so everything it wrote is already in its pipes. A
            # pipe that stays open is held by a process Baton started and is not waited for.
            await asyncio.wait_for(
                asyncio.shield(communicate_task), timeout=OUTPUT_DRAIN_TIMEOUT_SECONDS
            )
        except TimeoutError:
            communicate_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await communicate_task
            transport = getattr(process, "_transport", None)
            if transport is not None:
                transport.close()  # release Podium's end of the pipes the child still holds
        finally:
            if not exit_task.done():
                exit_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await exit_task

    async def ensure_exited(self, process: asyncio.subprocess.Process) -> None:
        """Terminate and reap the Baton process without releasing its capacity."""
        if process.returncode is not None:
            return
        _signal(process.terminate)
        try:
            await asyncio.wait_for(_reaped(process), timeout=PROCESS_TERMINATE_TIMEOUT_SECONDS)
        except TimeoutError:
            if process.returncode is None:
                _signal(process.kill)
            await _reaped(process)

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
        """Request Baton exit and wait for its caller-owned cleanup sequence."""
        completion_event = self._completion_events.get(process)
        if completion_event is None:
            return
        if process.returncode is None:
            _signal(process.terminate)
        try:
            await asyncio.wait_for(
                asyncio.shield(completion_event.wait()),
                timeout=PROCESS_TERMINATE_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            if process.returncode is None:
                _signal(process.kill)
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
