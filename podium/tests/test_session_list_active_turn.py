"""Session-list in-flight summary (W2 / G2) and sessions.updated_at refresh-point tests.

Covers:
- the three active_turn shapes of a list item: null when nothing is in flight / a full serialization
  snapshot when in flight (prompt_json / template_json not returned) / waiting-human (the in-flight turn
  carries a waiting_human job and the snapshot is still given);
- the waiting_human field (2026-11-08): true only on the in-flight session whose turn carries a
  waiting_human step job (list and detail same reading; absent on idle / in-flight-not-waiting /
  terminal sessions);
- a terminal turn does not count as in flight (only pending / running);
- the two updated_at refresh points: turn publish (both the simple and the orchestrated publish paths)
  and turn final-state write (the TurnManager._finalize and Engine._finalize_turn paths); rename not
  refreshing is covered by the existing W1 tests (not repeated here);
- existing list behavior regression: pagination total, descending insertion order, old fields unchanged
  (the list still carries no queued_count).
"""

from __future__ import annotations

import json
import os
from dataclasses import replace

import aiohttp
import pytest

from conftest import make_session, running_podium, wait_turn_terminal
from podium.ids import now_ts

FAKE_BATON = __import__("pathlib").Path(__file__).parent / "fake_baton.py"
WORKDIR = os.getcwd()  # a real existing directory (for the workdir existence validation)
OLD_TS = "2020-01-01T00:00:00.000Z"  # fixed old timestamp (to isolate a single refresh point)

# an orchestration template whose single step finishes immediately (transitions point to None, the turn closes)
TEMPLATE_ONE = {
    "entry": "a",
    "deliverables": [],
    "steps": {"a": {"provider": "fake"}},
    "transitions": [{"from": "a", "when": {"status": "completed"}, "to": None}],
}


def fake_config(podium_config):
    """baton_exec points at the controlled script."""
    return replace(podium_config, baton_exec=str(FAKE_BATON))


async def _set_session_updated_at(store, session_id: str, ts: str) -> None:
    """Set the session updated_at back to a fixed old value (to isolate a single "publish / terminal" refresh point)."""
    await store._conn.execute(  # noqa: SLF001 - the test constructs data directly
        "UPDATE sessions SET updated_at = ? WHERE session_id = ?", (ts, session_id)
    )
    await store._conn.commit()


@pytest.mark.asyncio
async def test_list_sessions_active_turn_shapes(podium_config) -> None:
    """List item active_turn: null when nothing in flight / full snapshot when in flight / waiting-human snapshot /
    a terminal turn does not count as in flight; pagination and descending insertion order unchanged."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid_idle = await make_session(pod.store)  # no turn
        sid_running = await make_session(pod.store)  # in flight (pending)
        sid_waiting = await make_session(pod.store)  # in flight + waiting_human job
        sid_terminal = await make_session(pod.store)  # only a terminal turn
        ctx = await pod.turn_manager.open_turn(
            session_id=sid_running,
            provider="fake",
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        # waiting-human: in-flight turn + waiting_human job (a nonempty wait_kind marks the waiting state)
        await pod.store.insert_turn(
            turn_id="tn_wait",
            session_id=sid_waiting,
            provider="fake",
            agent=None,
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "wait"}],
            status="running",
            created_at=now_ts(),
        )
        await pod.store.insert_job(
            job_id="jb_wait",
            turn_id="tn_wait",
            session_id=sid_waiting,
            kind="step",
            step_id="review",
            iteration=1,
            seq=1,
            provider="fake",
            agent=None,
            workdir=WORKDIR,
            prompt_json="[]",
            status="waiting_human",
            created_at=now_ts(),
            wait_kind="declared",
        )
        # terminal turn (completed does not count as in flight)
        await pod.store.insert_turn(
            turn_id="tn_done",
            session_id=sid_terminal,
            provider="fake",
            agent=None,
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "done"}],
            status="completed",
            created_at=now_ts(),
        )
        async with aiohttp.ClientSession() as session:
            async with session.get(f"{pod.base_url}/api/sessions?limit=50") as resp:
                assert resp.status == 200
                body = await resp.json()
            # 详情同口径：等待中的会话详情同样带 waiting_human；在途非等待不带
            async with session.get(f"{pod.base_url}/api/sessions/{sid_waiting}") as resp:
                assert resp.status == 200
                detail = await resp.json()
            assert detail["waiting_human"] is True
            async with session.get(f"{pod.base_url}/api/sessions/{sid_running}") as resp:
                assert resp.status == 200
                detail_running = await resp.json()
            assert "waiting_human" not in detail_running
        assert body["total"] == 4
        # descending insertion order unchanged
        assert [item["session_id"] for item in body["items"]] == [
            sid_terminal,
            sid_waiting,
            sid_running,
            sid_idle,
        ]
        items = {item["session_id"]: item for item in body["items"]}
        # nothing in flight: null; old fields unchanged; the list still carries no queued_count
        assert items[sid_idle]["active_turn"] is None
        assert items[sid_idle]["title"] == "测试会话"
        assert "queued_count" not in items[sid_idle]
        # in flight: full serialization snapshot (prompt_json / template_json not returned)
        active = items[sid_running]["active_turn"]
        assert active["turn_id"] == ctx.turn_id
        assert active["status"] == "pending"
        assert active["provider"] == "fake"
        assert active["created_at"]
        assert "prompt_json" not in active
        assert "template_json" not in active
        # waiting-human: the in-flight turn snapshot is still given (the waiting state is carried by the job's wait_kind)
        assert items[sid_waiting]["active_turn"]["turn_id"] == "tn_wait"
        # waiting_human 字段（侧栏等待圆环的服务端读数）：只有等待中的在途会话为 true，
        # 其余（无在途 / 在途非等待 / 终态）不出现该字段
        assert items[sid_waiting]["waiting_human"] is True
        assert "waiting_human" not in items[sid_running]
        assert "waiting_human" not in items[sid_idle]
        assert "waiting_human" not in items[sid_terminal]
        # a terminal turn does not count as in flight
        assert items[sid_terminal]["active_turn"] is None


@pytest.mark.asyncio
async def test_updated_at_refreshes_on_simple_publish_and_terminal(podium_config) -> None:
    """Simple turn: updated_at refreshes at both publish (pending established) and terminal state."""
    os.environ["FAKE_SLEEP"] = (
        "2"  # stay in flight for 2 seconds, leaving a window for "set back to old value"
    )
    config = fake_config(podium_config)
    try:
        async with running_podium(config) as pod:
            sid = await make_session(pod.store)
            await _set_session_updated_at(pod.store, sid, OLD_TS)
            ctx = await pod.turn_manager.publish_turn(
                session_id=sid,
                provider="fake",
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "hi"}],
            )
            # refresh point one: turn publish
            assert (await pod.store.get_session(sid))["updated_at"] != OLD_TS
            # isolate refresh point two: set the timestamp back to the old value before the turn is written terminal
            await _set_session_updated_at(pod.store, sid, OLD_TS)
            await wait_turn_terminal(pod.store, ctx.turn_id)
            assert (await pod.store.get_session(sid))["updated_at"] != OLD_TS
    finally:
        os.environ.pop("FAKE_SLEEP", None)


@pytest.mark.asyncio
async def test_updated_at_refreshes_on_orchestrated_publish_and_terminal(
    podium_config,
) -> None:
    """Orchestrated turn: both publish (before the Engine drives) and terminal state (Engine._finalize_turn) refresh."""
    os.environ["FAKE_SLEEP"] = (
        "2"  # stay in flight for 2 seconds, leaving a window for "set back to old value"
    )
    config = fake_config(podium_config)
    try:
        async with running_podium(config) as pod:
            sid = await make_session(pod.store)
            await pod.store.insert_template(
                name="t-one",
                version=1,
                body_json=json.dumps(TEMPLATE_ONE, ensure_ascii=False),
                created_at=now_ts(),
                updated_at=now_ts(),
            )
            template_row = await pod.store.get_template("t-one")
            assert template_row is not None
            await _set_session_updated_at(pod.store, sid, OLD_TS)
            placeholder = await pod.turn_manager.publish_orchestrated_turn(
                session_id=sid,
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "hi"}],
                template_row=template_row,
            )
            # refresh point one: turn publish (the orchestrated path also refreshes when pending is established)
            assert (await pod.store.get_session(sid))["updated_at"] != OLD_TS
            # isolate refresh point two: set the timestamp back to the old value before the turn is written terminal
            await _set_session_updated_at(pod.store, sid, OLD_TS)
            await wait_turn_terminal(pod.store, placeholder.turn_id)
            assert (await pod.store.get_session(sid))["updated_at"] != OLD_TS
    finally:
        os.environ.pop("FAKE_SLEEP", None)
