"""Tests for the instance-wide Baton process limiter."""

from __future__ import annotations

import asyncio
import sys

import pytest

from podium.baton_limiter import BatonLimiterClosedError, BatonProcessLimiter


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
async def test_process_exit_releases_capacity() -> None:
    """A third child waits until one of two tracked children has exited."""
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
    third = await asyncio.wait_for(third_task, timeout=2)
    snapshot = limiter.snapshot()
    assert snapshot.live_processes == 2
    assert snapshot.spawn_reservations == 0

    second.terminate()
    third.terminate()
    await asyncio.gather(second.wait(), third.wait())
    for _ in range(10):
        if limiter.snapshot().live_processes == 0:
            break
        await asyncio.sleep(0)
    assert limiter.snapshot().live_processes == 0
    await limiter.close()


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
