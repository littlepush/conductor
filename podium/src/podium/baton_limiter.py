"""Instance-wide admission control for Baton subprocesses.

Every Podium component that starts Baton shares one limiter. Waiting requests
are FIFO within one owner and owners are selected in round-robin order. A
reservation is counted before process creation and becomes a live process once
``create_subprocess_exec`` returns. Capacity is released only after the child
has exited.

Usage example::

    limiter = BatonProcessLimiter(10)
    process = await limiter.spawn("turn-1", "baton", "--version")
    await process.wait()
"""

from __future__ import annotations

import asyncio
import contextlib
from collections import deque
from dataclasses import dataclass
from typing import Any

DEFAULT_MAX_BATON_PROCESSES = 10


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
        self._exit_watchers: set[asyncio.Task[None]] = set()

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
        spawn_task = asyncio.create_task(asyncio.create_subprocess_exec(*argv, **kwargs))
        try:
            process = await asyncio.shield(spawn_task)
        except asyncio.CancelledError as cancellation:
            try:
                process = await spawn_task
            except BaseException:
                await lease.release()
                raise cancellation from None
            lease.mark_started()
            self._watch_exit(process, lease)
            if process.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    process.terminate()
            raise cancellation
        except BaseException:
            await lease.release()
            raise
        lease.mark_started()
        self._watch_exit(process, lease)
        return process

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
            watchers = tuple(self._exit_watchers)
        if watchers:
            await asyncio.gather(*watchers)

    def _watch_exit(self, process: asyncio.subprocess.Process, lease: BatonProcessLease) -> None:
        async def release_after_exit() -> None:
            try:
                await process.wait()
            finally:
                await lease.release()

        watcher = asyncio.create_task(release_after_exit())
        self._exit_watchers.add(watcher)
        watcher.add_done_callback(self._exit_watchers.discard)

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
