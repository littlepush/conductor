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
CGROUP_V2_MOUNT = Path("/sys/fs/cgroup")
CGROUP_MEMBERSHIP = Path("/proc/self/cgroup")
PROCESS_SCOPE_START_TIMEOUT_SECONDS = 5.0
_SCOPE_LAUNCHER = ("/bin/sh", "-c", 'kill -STOP $$; exec "$@"', "podium-scope")


class BatonLimiterClosedError(RuntimeError):
    """Raised when a process request reaches a limiter that is closing."""


class ProcessScopeUnavailableError(RuntimeError):
    """Raised when managed execution cannot create complete process scopes."""


def _current_cgroup_parent() -> Path:
    """Return this process's cgroup v2 directory."""

    try:
        lines = CGROUP_MEMBERSHIP.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ProcessScopeUnavailableError(
            "managed Baton execution requires cgroup v2 membership information"
        ) from exc
    for line in lines:
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        hierarchy, controllers, relative = parts
        if hierarchy == "0" and controllers == "":
            path = Path(relative.lstrip("/"))
            if any(part == ".." for part in path.parts):
                break
            return CGROUP_V2_MOUNT / path
    raise ProcessScopeUnavailableError(
        "managed Baton execution requires a unified cgroup v2 hierarchy"
    )


class _LinuxCgroupScope:
    """One kernel-enforced process scope inherited by every descendant."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self, name: str) -> str:
        try:
            return (self.path / name).read_text(encoding="utf-8")
        except OSError as exc:
            raise RuntimeError(f"cannot read process cgroup {name}: {exc}") from exc

    def _write(self, name: str, value: str) -> None:
        try:
            (self.path / name).write_text(value, encoding="utf-8")
        except OSError as exc:
            raise RuntimeError(f"cannot write process cgroup {name}: {exc}") from exc

    def attach(self, process_id: int) -> None:
        self._write("cgroup.procs", str(process_id))
        if process_id not in self.pids():
            raise RuntimeError("Baton process did not enter its cgroup")

    def pids(self) -> set[int]:
        values = self._read("cgroup.procs").splitlines()
        try:
            return {int(value) for value in values if value}
        except ValueError as exc:
            raise RuntimeError("process cgroup contains an invalid process ID") from exc

    def populated(self) -> bool:
        for line in self._read("cgroup.events").splitlines():
            name, _, value = line.partition(" ")
            if name == "populated" and value in ("0", "1"):
                return value == "1"
        raise RuntimeError("process cgroup has no valid populated event")

    def signal_all(self, sig: int) -> None:
        for process_id in self.pids():
            try:
                os.kill(process_id, sig)
            except ProcessLookupError:
                continue
            except PermissionError as exc:
                raise RuntimeError(
                    f"cannot signal process {process_id} in Baton cgroup"
                ) from exc

    def kill_all(self) -> None:
        self._write("cgroup.kill", "1")

    def destroy(self) -> None:
        if self.populated():
            raise RuntimeError("cannot remove a populated Baton cgroup")
        try:
            self.path.rmdir()
        except OSError as exc:
            raise RuntimeError(f"cannot remove process cgroup: {exc}") from exc


class _LinuxCgroupManager:
    """Create an isolated cgroup v2 directory for every Baton launch."""

    def __init__(self, parent: Path | None = None) -> None:
        parent = parent or _current_cgroup_parent()
        if not (parent / "cgroup.controllers").is_file():
            raise ProcessScopeUnavailableError(
                "managed Baton execution requires a delegated cgroup v2 directory"
            )
        self.path = parent / f"podium-{os.getpid()}-{uuid4()}"
        try:
            self.path.mkdir(mode=0o700)
            self._validate_scope_files(self.path)
        except (OSError, RuntimeError) as exc:
            with contextlib.suppress(OSError):
                self.path.rmdir()
            raise ProcessScopeUnavailableError(
                "managed Baton execution requires a writable delegated cgroup v2 directory"
            ) from exc

    @staticmethod
    def _validate_scope_files(path: Path) -> None:
        required = ("cgroup.procs", "cgroup.events", "cgroup.kill")
        missing = [name for name in required if not (path / name).is_file()]
        if missing:
            raise RuntimeError(f"cgroup v2 controls are missing: {', '.join(missing)}")

    def create_scope(self) -> _LinuxCgroupScope:
        path = self.path / str(uuid4())
        try:
            path.mkdir(mode=0o700)
            self._validate_scope_files(path)
        except (OSError, RuntimeError) as exc:
            with contextlib.suppress(OSError):
                path.rmdir()
            raise ProcessScopeUnavailableError(
                "cannot create a Baton cgroup in the delegated directory"
            ) from exc
        return _LinuxCgroupScope(path)

    def close(self) -> None:
        try:
            self.path.rmdir()
        except OSError as exc:
            raise RuntimeError(f"cannot remove Podium process cgroup: {exc}") from exc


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
        process_scope_cgroup_root: Path | None = None,
        process_status_root: Path = Path("/proc"),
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
        self._process_scopes: dict[asyncio.subprocess.Process, _LinuxCgroupScope] = {}
        self._process_scope_manager: _LinuxCgroupManager | None = None
        self._process_status_root = process_status_root
        if require_complete_process_tree and not sys.platform.startswith("linux"):
            raise ProcessScopeUnavailableError(
                "managed Baton execution requires Linux cgroup v2"
            )
        if require_complete_process_tree:
            self._process_scope_manager = _LinuxCgroupManager(process_scope_cgroup_root)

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
        try:
            process_scope = (
                self._process_scope_manager.create_scope()
                if self._process_scope_manager is not None
                else None
            )
        except BaseException:
            await lease.release()
            raise
        if os.name == "posix":
            kwargs.setdefault("start_new_session", True)
        spawn_task = asyncio.create_task(
            self._create_process(argv, kwargs, process_scope)
        )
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

    async def _create_process(
        self,
        argv: tuple[str, ...],
        kwargs: dict[str, Any],
        process_scope: _LinuxCgroupScope | None,
    ) -> asyncio.subprocess.Process:
        """Create a child and attach it before its requested program starts."""

        launch_argv = (*_SCOPE_LAUNCHER, *argv) if process_scope is not None else argv
        process: asyncio.subprocess.Process | None = None
        try:
            process = await asyncio.create_subprocess_exec(*launch_argv, **kwargs)
            if process_scope is not None:
                await self._attach_stopped_process(process, process_scope)
            return process
        except BaseException:
            if process is not None:
                await self._abort_process_creation(process, process_scope)
            elif process_scope is not None:
                with contextlib.suppress(RuntimeError):
                    process_scope.destroy()
            raise

    async def _attach_stopped_process(
        self,
        process: asyncio.subprocess.Process,
        process_scope: _LinuxCgroupScope,
    ) -> None:
        process_id = getattr(process, "pid", None)
        if not isinstance(process_id, int):
            raise RuntimeError("Baton launcher has no process ID")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + PROCESS_SCOPE_START_TIMEOUT_SECONDS
        stat_path = self._process_status_root / str(process_id) / "stat"
        while True:
            if process.returncode is not None:
                raise RuntimeError("Baton launcher exited before cgroup attachment")
            try:
                stat_value = stat_path.read_text(encoding="utf-8")
            except OSError:
                stat_value = ""
            suffix = stat_value.rpartition(") ")[2]
            if suffix.startswith("T "):
                break
            if loop.time() >= deadline:
                raise RuntimeError("Baton launcher did not stop for cgroup attachment")
            await asyncio.sleep(0.01)
        process_scope.attach(process_id)
        os.kill(process_id, signal.SIGCONT)

    async def _abort_process_creation(
        self,
        process: asyncio.subprocess.Process,
        process_scope: _LinuxCgroupScope | None,
    ) -> None:
        if process_scope is not None:
            with contextlib.suppress(RuntimeError):
                process_scope.kill_all()
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        with contextlib.suppress(Exception):
            await process.communicate()
        if process_scope is not None:
            with contextlib.suppress(RuntimeError):
                if not process_scope.populated():
                    process_scope.destroy()

    def _record_process_scope(
        self,
        process: asyncio.subprocess.Process,
        kwargs: dict[str, Any],
        process_scope: _LinuxCgroupScope | None,
    ) -> None:
        process_id = getattr(process, "pid", None)
        if os.name == "posix" and kwargs.get("start_new_session") and isinstance(process_id, int):
            self._process_groups[process] = process_id
        if process_scope is not None:
            self._process_scopes[process] = process_scope

    async def release(self, process: asyncio.subprocess.Process) -> None:
        """Release a process after it has exited and caller cleanup is complete."""
        lease = self._processes.get(process)
        if lease is None:
            return
        if process.returncode is None:
            raise RuntimeError("cannot release Baton capacity before the process exits")
        process_scope = self._process_scopes.get(process)
        if process_scope is not None:
            if process_scope.populated():
                raise RuntimeError("cannot release Baton capacity while its cgroup is populated")
            process_scope.destroy()
        self._processes.pop(process, None)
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
            if force:
                process_scope.kill_all()
            else:
                process_scope.signal_all(sig)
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
        if process_scope is not None:
            return process_scope.populated()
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
        if self._process_scope_manager is not None:
            self._process_scope_manager.close()
            self._process_scope_manager = None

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
