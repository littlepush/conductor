"""Queue scheduling core tests (design doc §4 / §8.1 Q3).

Coverage: enqueueing when busy (row persisted, no new turn row, enqueue
frame), draining (head dequeues, both terminal-hook paths for single and
orchestrated turns), the FIFO invariant (the race branch of idle + non-empty
queue), preemption (run_now preferred flag / the later click wins / idempotency
/ withdrawing the preferred item falls back to the head / stale flags cleared
automatically), dequeue failure (create_failed_turn constructs explicitly +
the queue advances to the next item), startup drain (including after D14
recovery), cascade delete clearing queued rows and the preferred flag, and
queue frame ordering.

How "session busy" is faked: _open_turn_locked is called directly to register
an in-flight context with no process and no running task — the session is
occupied (get_active_turn hits) but nothing asynchronous happens, and the
terminal state is triggered explicitly by the test calling _finalize: fully
deterministic, no dependence on sleep timing.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace

import aiohttp
import pytest

from conftest import find_turn_by_prompt, make_session, running_podium, wait_turn_terminal
from podium.bus import Subscriber
from podium.ids import new_queue_id, now_ts
from podium.turn_manager import PublishEnqueued, PublishStarted
from test_publish_orchestrated import TEMPLATE, install_runner

FAKE_BATON = __import__("pathlib").Path(__file__).parent / "fake_baton.py"


def fake_config(podium_config):
    """baton_exec points at the controlled script (exits 0 immediately by default)."""
    return replace(podium_config, baton_exec=str(FAKE_BATON))


def subscribe(pod, session_id: str) -> Subscriber:
    """Subscribe at session scope and collect all downlink frames (for queue / turn frame order assertions)."""
    sub: Subscriber = Subscriber(maxsize=500, on_overflow=lambda: None)
    pod.bus.subscribe(subscriber=sub, session_id=session_id, sub_id=f"test-{session_id}")
    return sub


def drain_frames(sub: Subscriber) -> list[dict]:
    frames = []
    while not sub.queue.empty():
        frames.append(sub.queue.get_nowait())
    return frames


async def eventually(check, timeout: float = 10.0):
    """Poll until check() is truthy and return its value (assertion failure on timeout)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        result = await check()
        if result:
            return result
        if loop.time() > deadline:
            raise AssertionError("condition not met within the deadline")
        await asyncio.sleep(0.05)


async def make_busy(pod, session_id: str, text: str = "A"):
    """Fake a busy session: register an in-flight context with no process and no task (the terminal state is triggered explicitly by the test)."""
    return await pod.turn_manager._open_turn_locked(  # noqa: SLF001 - faking an in-flight turn for the test
        session_id=session_id,
        provider="fake",
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": text}],
        single_identity="__single__:fake",
    )


async def insert_queued(pod, session_id: str, text: str, **overrides) -> str:
    """Insert a queued row directly through the store (returns the queue_id)."""
    queue_id = overrides.pop("queue_id", new_queue_id())
    await pod.store.insert_queued_task(
        queue_id=queue_id,
        session_id=session_id,
        workdir=overrides.pop("workdir", "/tmp/x"),
        prompt_blocks=[{"type": "text", "text": text}],
        created_at=overrides.pop("created_at", now_ts()),
        provider=overrides.pop("provider", "fake"),
        **overrides,
    )
    return queue_id


PROMPT = {"type": "text", "text": "hi"}


async def publish_or_enqueue(pod, session_id: str, text: str):
    return await pod.turn_manager.publish_or_enqueue(
        session_id=session_id,
        provider="fake",
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": text}],
    )


# ---- Enqueue when busy ----


@pytest.mark.asyncio
async def test_busy_publish_enqueues(podium_config) -> None:
    """publish_or_enqueue when busy: returns the enqueue result, the row is persisted, no new turn row, enqueue frame."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        sub = subscribe(pod, sid)
        ctx_a = await make_busy(pod, sid, "A")

        result = await publish_or_enqueue(pod, sid, "taskB")
        assert isinstance(result, PublishEnqueued)
        rows = await pod.store.list_queued_tasks(sid)
        assert [row["queue_id"] for row in rows] == [result.queue_id]
        row = rows[0]
        assert row["provider"] == "fake"
        assert row["workdir"] == "/tmp/x"
        assert json.loads(row["prompt_json"]) == [{"type": "text", "text": "taskB"}]
        # A queued row is not a turn: the turns table has only A
        _, total = await pod.store.list_turns(sid, 50, 0)
        assert total == 1
        # The enqueue frame is broadcast (the item carries the full prompt blocks)
        frames = drain_frames(sub)
        enqueue = [f for f in frames if f.get("frame") == "queue" and f["action"] == "enqueue"]
        assert len(enqueue) == 1
        assert enqueue[0]["item"]["prompt"] == [{"type": "text", "text": "taskB"}]
        assert enqueue[0]["queued_count"] == 1

        # A terminal -> the hook drains -> B starts automatically
        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001
        turns, total = await eventually(lambda: _two_turns(pod, sid))
        assert total == 2
        turn_b_row = next(
            t for t in turns if t["prompt_json"] == '[{"type": "text", "text": "taskB"}]'
        )
        row_b = await wait_turn_terminal(pod.store, turn_b_row["turn_id"])
        assert row_b["status"] in (
            "completed",
            "incomplete",
        )  # no handshake from the controlled baton -> possibly incomplete
        # The queue is drained
        assert await pod.store.count_queued_tasks(sid) == 0


async def _two_turns(pod, session_id: str):
    turns, total = await pod.store.list_turns(session_id, 50, 0)
    return (turns, 2) if total == 2 else (None, total)


# ---- Drain: head dequeues, the rest stay in order ----


@pytest.mark.asyncio
async def test_drain_dequeues_head_keeps_rest_in_order(podium_config) -> None:
    """Queue [B, C]: after A goes terminal, B dequeues and runs first, and C waits until B is terminal (FIFO)."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        ctx_a = await make_busy(pod, sid, "A")
        await publish_or_enqueue(pod, sid, "taskB")
        await publish_or_enqueue(pod, sid, "taskC")
        assert await pod.store.count_queued_tasks(sid) == 2

        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001
        # B dequeues first (one row left: C)
        row_b = await eventually(lambda: find_turn_by_prompt(pod.store, sid, "taskB"))
        assert await pod.store.count_queued_tasks(sid) == 1
        await wait_turn_terminal(pod.store, row_b["turn_id"])
        # B terminal -> C dequeues
        row_c = await eventually(lambda: find_turn_by_prompt(pod.store, sid, "taskC"))
        await wait_turn_terminal(pod.store, row_c["turn_id"])
        assert await pod.store.count_queued_tasks(sid) == 0
        # FIFO: B was created before C
        assert row_b["created_at"] <= row_c["created_at"]


# ---- Both terminal paths trigger the hook ----


@pytest.mark.asyncio
async def test_orchestrated_finalize_triggers_drain(podium_config) -> None:
    """An orchestrated turn going terminal (Engine._finalize_turn) also drains the queue: the preset queued
    orchestrated task dequeues automatically after the orchestrated turn ends and executes with its template snapshot."""
    async with running_podium(podium_config) as pod:
        sid = await make_session(pod.store)
        body = dict(TEMPLATE, name="queued-orch")
        await pod.store.insert_template(
            name="queued-orch",
            body_json=json.dumps(body, ensure_ascii=False),
            created_at="t",
            updated_at="t",
        )
        await insert_queued(
            pod,
            sid,
            "dune forest cedar sky task",
            template_name="queued-orch",
            template_json=json.dumps(body, ensure_ascii=False),
        )
        install_runner(pod, {"a": "OUT", "b": "completed"})  # noqa: SLF001 - test wiring
        template_row = await pod.store.get_template("queued-orch")
        ctx = await pod.turn_manager.publish_orchestrated_turn(
            session_id=sid,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "T1"}],
            template_row=template_row,
        )
        await wait_turn_terminal(pod.store, ctx.turn_id)

        queued_turn = await eventually(
            lambda: find_turn_by_prompt(pod.store, sid, "dune forest cedar sky task")
        )
        assert queued_turn["mode"] == "orchestrated"
        assert queued_turn["template_name"] == "queued-orch"
        row = await wait_turn_terminal(pod.store, queued_turn["turn_id"])
        assert row["status"] == "completed"
        # The queue is drained
        assert await pod.store.count_queued_tasks(sid) == 0


# ---- FIFO invariant: idle + non-empty queue -> newcomers enqueue, the head starts ----


@pytest.mark.asyncio
async def test_publish_when_idle_but_queue_nonempty_keeps_fifo(podium_config) -> None:
    """Publishing while idle but with a non-empty queue: the new input goes to the tail and the head starts immediately (race branch)."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        await insert_queued(pod, sid, "queuedB")

        result = await publish_or_enqueue(pod, sid, "after grove brook gold mossC")
        assert isinstance(result, PublishEnqueued)
        # The head B starts immediately
        row_b = await eventually(lambda: find_turn_by_prompt(pod.store, sid, "queuedB"))
        assert row_b["status"] in ("pending", "running")
        # C stays in the queue (the only row)
        rows = await pod.store.list_queued_tasks(sid)
        assert len(rows) == 1
        assert json.loads(rows[0]["prompt_json"]) == [
            {"type": "text", "text": "after grove brook gold mossC"}
        ]
        await wait_turn_terminal(pod.store, row_b["turn_id"])
        # B terminal -> C dequeues and runs
        row_c = await eventually(
            lambda: find_turn_by_prompt(pod.store, sid, "after grove brook gold mossC")
        )
        await wait_turn_terminal(pod.store, row_c["turn_id"])


# ---- Preemption (run_now) ----


@pytest.mark.asyncio
async def test_run_now_preempts_and_preferred_dequeues_first(podium_config) -> None:
    """run_now while busy: the preferred flag is set and the current turn receives a cancel; after the current
    turn ends, the preferred item (not the head) dequeues, and the flag is cleared immediately after dequeuing."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        ctx_a = await make_busy(pod, sid, "A")
        await publish_or_enqueue(pod, sid, "taskX")
        queue_y = await publish_or_enqueue(pod, sid, "taskY")

        result = await pod.turn_manager.queue_manager.run_now(sid, queue_y.queue_id)
        assert result["status"] == "preempting"
        assert result["preempting_turn_id"] == ctx_a.turn_id
        assert pod.turn_manager.queue_manager.preferred_next(sid) == queue_y.queue_id
        # run_now on the same item again: idempotent (the flag is unchanged)
        again = await pod.turn_manager.queue_manager.run_now(sid, queue_y.queue_id)
        assert again["status"] == "preempting"
        assert pod.turn_manager.queue_manager.preferred_next(sid) == queue_y.queue_id

        # A terminal -> the preferred item Y (not the head X) dequeues
        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001
        row_y = await eventually(lambda: find_turn_by_prompt(pod.store, sid, "taskY"))
        # The flag is cleared immediately after dequeuing
        assert pod.turn_manager.queue_manager.preferred_next(sid) is None
        assert await pod.store.count_queued_tasks(sid) == 1  # X is still in the queue
        await wait_turn_terminal(pod.store, row_y["turn_id"])
        # Y terminal -> X dequeues
        row_x = await eventually(lambda: find_turn_by_prompt(pod.store, sid, "taskX"))
        await wait_turn_terminal(pod.store, row_x["turn_id"])
        assert await pod.store.count_queued_tasks(sid) == 0


@pytest.mark.asyncio
async def test_run_now_later_click_wins(podium_config) -> None:
    """Consecutive run_now on different items: the later click wins (the flag is overwritten, the former item falls back to normal queueing)."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        await make_busy(pod, sid, "A")
        queue_x = await publish_or_enqueue(pod, sid, "taskX")
        queue_y = await publish_or_enqueue(pod, sid, "taskY")
        qm = pod.turn_manager.queue_manager
        await qm.run_now(sid, queue_x.queue_id)
        assert qm.preferred_next(sid) == queue_x.queue_id
        await qm.run_now(sid, queue_y.queue_id)
        assert qm.preferred_next(sid) == queue_y.queue_id
        # Both rows are still in the queue (queued rows stay until actually dequeued)
        assert await pod.store.count_queued_tasks(sid) == 2


@pytest.mark.asyncio
async def test_withdraw_preferred_falls_back_to_head(podium_config) -> None:
    """Withdrawing the preferred item: the flag is cleared, and draining falls back to the head."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        ctx_a = await make_busy(pod, sid, "A")
        await publish_or_enqueue(pod, sid, "taskX")
        queue_y = await publish_or_enqueue(pod, sid, "taskY")
        qm = pod.turn_manager.queue_manager
        await qm.run_now(sid, queue_y.queue_id)
        assert qm.preferred_next(sid) == queue_y.queue_id

        assert await qm.withdraw(sid, queue_y.queue_id) is True
        assert qm.preferred_next(sid) is None
        assert await pod.store.count_queued_tasks(sid) == 1

        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001
        row_x = await eventually(lambda: find_turn_by_prompt(pod.store, sid, "taskX"))
        await wait_turn_terminal(pod.store, row_x["turn_id"])
        # No trace of Y anywhere in the queue
        assert await find_turn_by_prompt(pod.store, sid, "taskY") is None


@pytest.mark.asyncio
async def test_stale_preferred_mark_falls_back_to_head(podium_config) -> None:
    """A flag pointing at a row that no longer exists: cleared automatically during draining, falling back to the head."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        ctx_a = await make_busy(pod, sid, "A")
        await publish_or_enqueue(pod, sid, "taskX")
        qm = pod.turn_manager.queue_manager
        qm._preferred_next[sid] = "qu_not_exists"  # noqa: SLF001 - build a stale flag
        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001
        row_x = await eventually(lambda: find_turn_by_prompt(pod.store, sid, "taskX"))
        await wait_turn_terminal(pod.store, row_x["turn_id"])
        assert qm.preferred_next(sid) is None


@pytest.mark.asyncio
async def test_run_now_not_found(podium_config) -> None:
    """A queued row missing / already dequeued -> not_found (the API layer turns it into 404)."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        qm = pod.turn_manager.queue_manager
        assert (await qm.run_now(sid, "qu_missing"))["status"] == "not_found"
        queue_x = await insert_queued(pod, sid, "taskX")
        # Belonging to another session
        other = await make_session(pod.store)
        assert (await qm.run_now(other, queue_x))["status"] == "not_found"
        assert (await qm.withdraw(other, queue_x)) is False
        assert (await qm.withdraw(sid, queue_x)) is True
        assert (
            await qm.withdraw(sid, queue_x)
        ) is False  # already withdrawn, withdrawing again is a no-op


# ---- Dequeue failure ----


@pytest.mark.asyncio
async def test_dequeue_failure_creates_failed_turn_and_continues(
    podium_config, monkeypatch
) -> None:
    """A dequeue publish failure: a failed turn is constructed explicitly via create_failed_turn
    (error_code=dequeue_failed + a materialized user message), the flag is cleared, and the queue advances to the next item."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        sub = subscribe(pod, sid)
        ctx_a = await make_busy(pod, sid, "A")
        queue_b = await publish_or_enqueue(pod, sid, "grove sun sky wood failure ofB")
        await publish_or_enqueue(pod, sid, "taskC")
        qm = pod.turn_manager.queue_manager
        # B is the preferred item: a dequeue failure must still clear the flag
        qm._preferred_next[sid] = queue_b.queue_id  # noqa: SLF001

        orig = qm._publish_dequeued  # noqa: SLF001
        calls = {"n": 0}

        async def flaky(item, *, turn_id):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("workdir shore fir grove frost delete")
            return await orig(item, turn_id=turn_id)

        monkeypatch.setattr(qm, "_publish_dequeued", flaky)

        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001

        # B: failed turn + materialized user message + error code
        failed = await eventually(
            lambda: find_turn_by_prompt(pod.store, sid, "grove sun sky wood failure ofB")
        )
        assert failed["status"] == "failed"
        assert failed["error_code"] == "dequeue_failed"
        assert "workdir shore fir grove frost delete" in failed["error_message"]
        messages, total = await pod.store.list_messages_by_turn(failed["turn_id"], 10, 0)
        assert total == 1
        assert messages[0]["role"] == "user"
        assert messages[0]["content_text"] == "grove sun sky wood failure ofB"
        # The flag is cleared + the queue advances: C dequeues and runs normally
        assert qm.preferred_next(sid) is None
        row_c = await eventually(lambda: find_turn_by_prompt(pod.store, sid, "taskC"))
        await wait_turn_terminal(pod.store, row_c["turn_id"])
        assert await pod.store.count_queued_tasks(sid) == 0
        # Frames: the dequeue (B's turn_id = the failed turn) + the failed turn frame
        frames = drain_frames(sub)
        dequeues = [f for f in frames if f.get("action") == "dequeue"]
        assert dequeues[0]["turn_id"] == failed["turn_id"]


# ---- Startup drain ----


@pytest.mark.asyncio
async def test_startup_drain_runs_head_when_idle(podium_config) -> None:
    """A queued row preset in the database with nothing in flight: startup drain runs the head automatically."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        await insert_queued(pod, sid, "queuedB")
        assert await pod.store.count_queued_tasks(sid) == 1
        started = await pod.turn_manager.drain_startup_queues()
        assert started == 1
        row_b = await eventually(lambda: find_turn_by_prompt(pod.store, sid, "queuedB"))
        await wait_turn_terminal(pod.store, row_b["turn_id"])
        assert await pod.store.count_queued_tasks(sid) == 0


@pytest.mark.asyncio
async def test_startup_drain_after_d14_recovery(podium_config) -> None:
    """After D14 recovery (non-terminal turns marked incomplete -> nothing in flight), draining works as usual."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        # Preset one "leftover from before the restart" running turn row and one queued row
        await pod.store.insert_turn(
            turn_id="tn_stale",
            session_id=sid,
            provider="fake",
            agent=None,
            workdir="/tmp/x",
            prompt_blocks=[PROMPT],
            status="running",
            created_at="t0",
        )
        await insert_queued(pod, sid, "queuedB")
        await pod.turn_manager.recover_on_startup()
        row = await pod.store.get_turn("tn_stale")
        assert row["status"] == "incomplete"
        started = await pod.turn_manager.drain_startup_queues()
        assert started == 1
        row_b = await eventually(lambda: find_turn_by_prompt(pod.store, sid, "queuedB"))
        await wait_turn_terminal(pod.store, row_b["turn_id"])


# ---- Cascade delete ----


@pytest.mark.asyncio
async def test_delete_session_cascades_queue_and_preferred(podium_config) -> None:
    """Deleting a session: queued rows are cascade-deleted, and the preferred flag is cleared along with them."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        queue_x = await insert_queued(pod, sid, "taskX")
        qm = pod.turn_manager.queue_manager
        qm._preferred_next[sid] = queue_x  # noqa: SLF001
        async with (
            aiohttp.ClientSession() as session,
            session.delete(f"{pod.base_url}/api/sessions/{sid}") as resp,
        ):
            assert resp.status == 204
        assert await pod.store.count_queued_tasks(sid) == 0
        assert qm.preferred_next(sid) is None


# ---- Review fixes: run_now idle-path publish failure / enqueue provider default fallback ----


@pytest.mark.asyncio
async def test_run_now_idle_publish_failure_returns_failed(podium_config, monkeypatch) -> None:
    """An idle-path run_now publish failure: returns the failed form (not a distorted pending),
    the turn has already wrapped up as dequeue_failed, and the queue advances to the next item."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        qm = pod.turn_manager.queue_manager
        await insert_queued(pod, sid, "grove sun sky wood failure ofB")
        await insert_queued(pod, sid, "taskC")

        async def always_fail(item, *, turn_id):
            raise RuntimeError("workdir shore fir grove frost delete")

        monkeypatch.setattr(qm, "_publish_dequeued", always_fail)
        result = await qm.run_now(sid, (await pod.store.list_queued_tasks(sid))[0]["queue_id"])
        assert result["status"] == "failed"
        failed = await pod.store.get_turn(result["turn_id"])
        assert failed["status"] == "failed"
        assert failed["error_code"] == "dequeue_failed"
        # The queue advances: C dequeues (also wraps up as failed, but the queue is drained and each item gets its own failed turn)
        assert await pod.store.count_queued_tasks(sid) == 0


@pytest.mark.asyncio
async def test_enqueue_resolves_provider_default_and_fails_fast(podium_config) -> None:
    """Enqueue provider default fallback (design §4.2): a single task resolves its provider against
    the session default before enqueueing; missing provider with no session default -> fail-fast at
    enqueue time (no queued row produced). Orchestration tasks are not validated at enqueue — write
    time is the only validation point (Issue #201)."""
    async with running_podium(fake_config(podium_config)) as pod:
        from podium.turn_manager import ProviderMissing

        # A session without a default provider
        sid = await make_session(pod.store, default_provider=None)
        await make_busy(pod, sid, "A")
        with pytest.raises(ProviderMissing):
            await pod.turn_manager.publish_or_enqueue(
                session_id=sid,
                provider=None,
                workdir="/tmp/x",
                prompt_blocks=[{"type": "text", "text": "taskB"}],
            )
        assert await pod.store.count_queued_tasks(sid) == 0  # fail-fast, no queued row

        # The session has a default provider: resolved before enqueueing (the queued row stores the resolved value)
        sid_default = await make_session(pod.store)  # default_provider="fake"
        await make_busy(pod, sid_default, "A")
        result = await pod.turn_manager.publish_or_enqueue(
            session_id=sid_default,
            provider=None,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "taskB"}],
        )
        assert isinstance(result, PublishEnqueued)
        row = await pod.store.get_queued_task(result.queue_id)
        assert row["provider"] == "fake"

        # Orchestrated: no validation at enqueue (write time is the only validation point) — even a
        # legacy template inserted at the store level with a provider-less step enqueues fine; the
        # queue row keeps the unresolved provider (NULL) and the step fails at execution, not here.
        body = {
            "name": "no-provider",
            "entry": "a",
            "steps": {"a": {"config": "do A"}},
        }
        await pod.store.insert_template(
            name="no-provider",
            body_json=json.dumps(body),
            created_at="t",
            updated_at="t",
        )
        template_row = await pod.store.get_template("no-provider")
        result = await pod.turn_manager.publish_or_enqueue(
            session_id=sid,
            provider=None,
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "orchestrationB"}],
            template_row=template_row,
        )
        assert isinstance(result, PublishEnqueued)
        row = await pod.store.get_queued_task(result.queue_id)
        assert row["provider"] is None
        assert await pod.store.count_queued_tasks(sid) == 1


# ---- Frame order: terminal frame -> dequeue frame -> new turn pending frame ----


@pytest.mark.asyncio
async def test_frame_order_terminal_then_dequeue_then_pending(podium_config) -> None:
    """Frame order in the dequeue scenario: the previous turn's terminal frame -> dequeue frame -> new turn pending frame."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        sub = subscribe(pod, sid)
        ctx_a = await make_busy(pod, sid, "A")
        queue_b = await publish_or_enqueue(pod, sid, "taskB")
        drain_frames(sub)  # drop the pending / enqueue frames from before

        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001
        await eventually(lambda: find_turn_by_prompt(pod.store, sid, "taskB"))
        frames = drain_frames(sub)
        # Find the three key frames in order: previous turn terminal -> dequeue -> new turn pending
        seq = [
            (
                f["frame"],
                f.get("action") or (f["turn"]["status"] if f.get("frame") == "turn" else None),
                f.get("turn_id") or f.get("turn", {}).get("turn_id"),
            )
            for f in frames
        ]
        terminal_at = seq.index(("turn", "cancelled", ctx_a.turn_id))
        dequeue_at = next(i for i, f in enumerate(frames) if f.get("action") == "dequeue")
        assert dequeue_at > terminal_at
        dequeue_frame = frames[dequeue_at]
        # The dequeue frame carries the queue_id -> turn_id mapping
        assert dequeue_frame["queue_id"] == queue_b.queue_id
        pending_at = seq.index(("turn", "pending", dequeue_frame["turn_id"]))
        assert pending_at > dequeue_at


# ---- Direct publish result shape regression ----


@pytest.mark.asyncio
async def test_publish_or_enqueue_starts_when_idle(podium_config) -> None:
    """Idle with an empty queue: publish_or_enqueue executes directly (PublishStarted), behavior unchanged."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        result = await publish_or_enqueue(pod, sid, "taskA")
        assert isinstance(result, PublishStarted)
        assert result.ctx.task is not None
        row = await wait_turn_terminal(pod.store, result.ctx.turn_id)
        assert row["status"] in ("completed", "incomplete")
        assert await pod.store.count_queued_tasks(sid) == 0
