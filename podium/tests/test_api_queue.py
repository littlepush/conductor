"""Queue API and WS frame tests (design doc §4.9 / §4.10 / §8.1 Q4).

Coverage: POST turns returns 202 queued when busy / 202 pending when idle;
GET queue FIFO order, item fields (full prompt blocks, preferred merged) and
full listing without paging; run / DELETE 202 / 204 / 404 branches (including
the failed form of an idle publish failure); session detail queued_count;
the four queue action frames — triggers, fields and order (terminal frame ->
dequeue frame -> new turn pending frame); turn-scoped subscribers receive no
queue frames.
"""

from __future__ import annotations

import os

import aiohttp
import pytest

from conftest import find_turn_by_prompt, make_session, running_podium, wait_turn_terminal
from podium.bus import Subscriber
from test_queue_manager import (
    drain_frames,
    fake_config,
    insert_queued,
    make_busy,
    subscribe,
)

WORKDIR = os.getcwd()  # a real directory (used by the HTTP layer workdir existence check)


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        if resp.status == 204:
            return resp.status, {}
        return resp.status, await resp.json()


async def post_turn(pod, session_id: str, text: str) -> tuple[int, dict]:
    return await http_json(
        "POST",
        f"{pod.base_url}/api/sessions/{session_id}/turns",
        json={"provider": "fake", "workdir": WORKDIR, "text": text},
    )


# ---- Response matrix: GET queue order / item fields / no paging ----


@pytest.mark.asyncio
async def test_queue_list_order_fields_and_no_paging(podium_config) -> None:
    """GET queue: FIFO order (head first), complete item fields (full prompt blocks),
    full listing without paging (total=N; limit/offset are not supported and do not affect it)."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        await make_busy(pod, sid, "A")
        for text in ("taskB", "taskC", "taskD"):
            status, body = await post_turn(pod, sid, text)
            assert status == 202
            assert body["status"] == "queued"

        status, body = await http_json("GET", f"{pod.base_url}/api/sessions/{sid}/queue")
        assert status == 200
        assert body["total"] == 3
        items = body["items"]
        assert [item["prompt"][0]["text"] for item in items] == ["taskB", "taskC", "taskD"]
        item = items[0]
        assert item["queue_id"].startswith("qu_")
        assert item["session_id"] == sid
        assert item["provider"] == "fake"
        assert item["agent"] is None
        assert item["thought_level"] is None
        assert item["model"] is None
        assert item["workdir"] == WORKDIR
        assert item["prompt"] == [{"type": "text", "text": "taskB"}]
        assert item["conductor_template"] is None
        assert item["preferred"] is False
        assert item["created_at"]
        # No paging semantics: limit/offset do not exist (passing them does not affect the full listing)
        status, body = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{sid}/queue?limit=1&offset=1"
        )
        assert body["total"] == 3
        assert len(body["items"]) == 3
        # Missing session -> 404
        status, _ = await http_json("GET", f"{pod.base_url}/api/sessions/cs_ghost/queue")
        assert status == 404


# ---- run / DELETE branches ----


@pytest.mark.asyncio
async def test_run_and_withdraw_http_branches(podium_config) -> None:
    """run: idle -> 202 pending form; busy -> 202 preempting form (GET merges
    preferred); missing / other-session -> 404. DELETE: 204; dequeued / missing -> 404."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        base = f"{pod.base_url}/api/sessions/{sid}/queue"
        # Empty queue: run / DELETE -> 404
        assert (await http_json("POST", f"{base}/qu_missing/run"))[0] == 404
        assert (await http_json("DELETE", f"{base}/qu_missing"))[0] == 404

        # Idle: run -> 202 pending form, the queued task starts immediately
        queue_id = await insert_queued(pod, sid, "empty harbor sand river gladeX")
        status, body = await http_json("POST", f"{base}/{queue_id}/run")
        assert status == 202
        assert body == {
            "queue_id": queue_id,
            "turn_id": body["turn_id"],
            "status": "pending",
        }
        assert body["turn_id"].startswith("tn_")
        await wait_turn_terminal(pod.store, body["turn_id"])
        # Dequeued: running / deleting again -> 404
        assert (await http_json("POST", f"{base}/{queue_id}/run"))[0] == 404
        assert (await http_json("DELETE", f"{base}/{queue_id}"))[0] == 404

        # Busy: run -> 202 preempting form; GET merges preferred
        ctx_a = await make_busy(pod, sid, "A")
        await insert_queued(pod, sid, "taskX")
        queue_y = await insert_queued(pod, sid, "taskY")
        status, body = await http_json("POST", f"{base}/{queue_y}/run")
        assert status == 202
        assert body == {
            "queue_id": queue_y,
            "status": "preempting",
            "preempting_turn_id": ctx_a.turn_id,
        }
        _, listing = await http_json("GET", base)
        preferred_items = [i for i in listing["items"] if i["preferred"]]
        assert [i["queue_id"] for i in preferred_items] == [queue_y]
        # Busy DELETE withdraws the preferred item -> 204, preferred falls back (none left)
        assert (await http_json("DELETE", f"{base}/{queue_y}"))[0] == 204
        _, listing = await http_json("GET", base)
        assert all(not i["preferred"] for i in listing["items"])
        # A terminal -> head X dequeues and runs
        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001
        turn_x = await _head_turn(pod, sid)
        row = await wait_turn_terminal(pod.store, turn_x)
        assert row["prompt_json"] == '[{"type": "text", "text": "taskX"}]'

        # Other session: another session's queue_id cannot be operated on
        other = await make_session(pod.store)
        other_queue = await insert_queued(pod, other, "oak field teal grove session of")
        assert (await http_json("POST", f"{base}/{other_queue}/run"))[0] == 404
        assert (await http_json("DELETE", f"{base}/{other_queue}"))[0] == 404


async def _head_turn(pod, session_id: str) -> str:
    """Wait for the head of the queue to dequeue into a turn and return its turn_id (dequeuing is an async process in the terminal hook)."""
    from test_queue_manager import eventually

    async def find():
        turns, _ = await pod.store.list_turns(session_id, 50, 0)
        for row in turns:
            if row["prompt_json"] == '[{"type": "text", "text": "taskX"}]':
                return row["turn_id"]
        return None

    return await eventually(find)


# ---- run idle publish failure: the failed form (not passed through as pending) ----


@pytest.mark.asyncio
async def test_run_idle_publish_failure_returns_failed_form(podium_config, monkeypatch) -> None:
    """Idle run publish failure: 202 but status=failed (with the failed turn's turn_id),
    so the client can show the failure reason from the turn detail."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        queue_id = await insert_queued(pod, sid, "grove sun sky wood failure ofB")
        qm = pod.turn_manager.queue_manager

        async def always_fail(item, *, turn_id):
            raise RuntimeError("workdir shore fir grove frost delete")

        monkeypatch.setattr(qm, "_publish_dequeued", always_fail)
        status, body = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{sid}/queue/{queue_id}/run"
        )
        assert status == 202
        assert body["status"] == "failed"
        failed = await pod.store.get_turn(body["turn_id"])
        assert failed["status"] == "failed"
        assert failed["error_code"] == "dequeue_failed"


@pytest.mark.asyncio
async def test_run_failure_frames_and_queue_continues(podium_config, monkeypatch) -> None:
    """Publish failure (two items preset, the first fails): (1) subscribers receive the dequeue
    frame (with the failed turn's turn_id) and that turn's failed frame; (2) the queue advances
    to the second item."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        session_sub = subscribe(pod, sid)
        queue_b = await insert_queued(pod, sid, "grove sun sky wood failure ofB")
        await insert_queued(pod, sid, "taskC")
        qm = pod.turn_manager.queue_manager

        orig = qm._publish_dequeued  # noqa: SLF001
        calls = {"n": 0}

        async def flaky(item, *, turn_id):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("workdir shore fir grove frost delete")
            return await orig(item, turn_id=turn_id)

        monkeypatch.setattr(qm, "_publish_dequeued", flaky)

        status, body = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{sid}/queue/{queue_b}/run"
        )
        # The first item fails: failed form + failed turn
        assert status == 202
        assert body["status"] == "failed"
        failed = await pod.store.get_turn(body["turn_id"])
        assert failed["status"] == "failed"
        assert failed["error_code"] == "dequeue_failed"

        # (2) The queue advances: the second item C dequeues and runs
        from test_queue_manager import eventually

        async def find_c():
            row = await find_turn_by_prompt(pod.store, sid, "taskC")
            return row["turn_id"] if row else None

        turn_c = await eventually(find_c)
        row_c = await wait_turn_terminal(pod.store, turn_c)
        assert row_c["status"] in ("completed", "incomplete")
        assert await pod.store.count_queued_tasks(sid) == 0

        # (1) Frames: B's dequeue (turn_id = failed turn) -> B's failed frame -> C's dequeue
        frames = drain_frames(session_sub)
        seq = [
            (
                f["frame"],
                f.get("action") or (f["turn"]["status"] if f.get("frame") == "turn" else None),
                f.get("turn_id") or f.get("turn", {}).get("turn_id"),
            )
            for f in frames
        ]
        dequeue_b = seq.index(("queue", "dequeue", body["turn_id"]))
        failed_at = seq.index(("turn", "failed", body["turn_id"]))
        dequeue_c = seq.index(("queue", "dequeue", turn_c))
        assert dequeue_b < failed_at < dequeue_c


# ---- Session detail queued_count ----


@pytest.mark.asyncio
async def test_session_detail_queued_count(podium_config) -> None:
    """GET /api/sessions/{sid}: queued_count changes correctly as items enqueue and drain."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        _, detail = await http_json("GET", f"{pod.base_url}/api/sessions/{sid}")
        assert detail["queued_count"] == 0
        # The listing response omits queued_count (avoids fake per-item zeros)
        _, listing = await http_json("GET", f"{pod.base_url}/api/sessions")
        assert listing["items"]
        assert all("queued_count" not in item for item in listing["items"])
        ctx_a = await make_busy(pod, sid, "A")
        await post_turn(pod, sid, "taskB")
        await post_turn(pod, sid, "taskC")
        _, detail = await http_json("GET", f"{pod.base_url}/api/sessions/{sid}")
        assert detail["queued_count"] == 2
        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001

        async def drained():
            _, detail = await http_json("GET", f"{pod.base_url}/api/sessions/{sid}")
            return detail["queued_count"] == 0

        from test_queue_manager import eventually

        await eventually(drained)


# ---- WS: the four action frames, fields, order, scope isolation ----


@pytest.mark.asyncio
async def test_ws_queue_frames_actions_order_and_scope(podium_config) -> None:
    """All four action frames present with correct fields; session-scope order is
    "terminal frame -> dequeue frame -> new turn pending frame"; turn-scoped
    subscribers receive no queue frames."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        session_sub = subscribe(pod, sid)
        turn_sub: Subscriber = Subscriber(maxsize=200, on_overflow=lambda: None)
        ctx_a = await make_busy(pod, sid, "A")
        pod.bus.subscribe(subscriber=turn_sub, turn_id=ctx_a.turn_id, sub_id="turn-scope")
        drain_frames(session_sub)  # drop A's pending frame

        # enqueue (HTTP POST turns enqueues when busy)
        status, body = await post_turn(pod, sid, "taskB")
        queue_id = body["queue_id"]
        # prefer (busy run -> preempt)
        status, run_body = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{sid}/queue/{queue_id}/run"
        )
        assert run_body["status"] == "preempting"
        # withdraw (enqueue another item, then withdraw it)
        _, other = await post_turn(pod, sid, "taskC")
        assert (
            await http_json(
                "DELETE", f"{pod.base_url}/api/sessions/{sid}/queue/{other['queue_id']}"
            )
        )[0] == 204
        # dequeue (drained by A's terminal hook)
        await pod.turn_manager._finalize(ctx_a, status="cancelled")  # noqa: SLF001

        frames = drain_frames(session_sub)
        actions = [f["action"] for f in frames if f.get("frame") == "queue"]
        assert actions == ["enqueue", "prefer", "enqueue", "withdraw", "dequeue"]
        enqueue = frames[[f.get("action") for f in frames].index("enqueue")]
        assert enqueue["frame"] == "queue"
        assert enqueue["session_id"] == sid
        assert enqueue["item"]["prompt"] == [{"type": "text", "text": "taskB"}]
        assert enqueue["queued_count"] == 1
        prefer = frames[[f.get("action") for f in frames].index("prefer")]
        assert prefer["queue_id"] == queue_id
        assert prefer["queued_count"] == 1  # only B is in the queue
        withdraw = frames[[f.get("action") for f in frames].index("withdraw")]
        assert withdraw["queue_id"] == other["queue_id"]
        assert withdraw["queued_count"] == 1
        dequeue = frames[[f.get("action") for f in frames].index("dequeue")]
        assert dequeue["queue_id"] == queue_id
        assert dequeue["turn_id"].startswith("tn_")

        # Order: A's terminal frame -> dequeue frame -> new turn pending frame
        seq = [
            (
                f["frame"],
                f.get("action") or (f["turn"]["status"] if f.get("frame") == "turn" else None),
            )
            for f in frames
        ]
        terminal_at = seq.index(("turn", "cancelled"))
        dequeue_at = seq.index(("queue", "dequeue"))
        pending_at = seq.index(("turn", "pending"))
        assert terminal_at < dequeue_at < pending_at

        # Turn-scoped subscriber: receives A's turn frames, no queue frames at all
        turn_frames = drain_frames(turn_sub)
        assert turn_frames, "the turn scope should receive A's turn frames"
        assert all(f.get("frame") != "queue" for f in turn_frames)
        await wait_turn_terminal(pod.store, dequeue["turn_id"])
