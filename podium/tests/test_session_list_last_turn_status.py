"""Session list / detail last_turn_status (Issue #12) tests.

Covers:
- the four shapes of the list item's last_turn_status: null when the session
  has no turn / the in-flight turn's status when something is in flight
  (aligned with active_turn, no double reading) / the last terminal state
  when nothing is in flight (failed must not fall back to "no activity");
- the latest turn wins: multiple turns per session, only the newest one's
  status is reported (batch aggregation correctness — one page, many
  sessions, each reading its own latest turn);
- the detail and rename responses carry the same field with the same reading.
"""

from __future__ import annotations

import os
from dataclasses import replace

import aiohttp
import pytest

from conftest import make_session, running_podium
from podium.ids import now_ts

FAKE_BATON = __import__("pathlib").Path(__file__).parent / "fake_baton.py"
WORKDIR = os.getcwd()  # a real existing directory (for the workdir existence validation)


def fake_config(podium_config):
    """baton_exec points at the controlled script."""
    return replace(podium_config, baton_exec=str(FAKE_BATON))


@pytest.mark.asyncio
async def test_list_sessions_last_turn_status_shapes(podium_config) -> None:
    """List item last_turn_status: null (no turn) / in-flight status (aligned with active_turn) /
    last terminal state (failed stays failed instead of falling back to green)."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid_idle = await make_session(pod.store)  # no turn
        sid_running = await make_session(pod.store)  # in flight (pending)
        sid_failed = await make_session(pod.store)  # only a failed terminal turn
        sid_completed = await make_session(pod.store)  # only a completed terminal turn
        ctx = await pod.turn_manager.open_turn(
            session_id=sid_running,
            provider="fake",
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        for sid, turn_id, status in (
            (sid_failed, "tn_failed", "failed"),
            (sid_completed, "tn_done", "completed"),
        ):
            await pod.store.insert_turn(
                turn_id=turn_id,
                session_id=sid,
                provider="fake",
                agent=None,
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "t"}],
                status=status,
                created_at=now_ts(),
            )
        async with (
            aiohttp.ClientSession() as session,
            session.get(f"{pod.base_url}/api/sessions?limit=50") as resp,
        ):
            assert resp.status == 200
            body = await resp.json()
        items = {item["session_id"]: item for item in body["items"]}
        # no turn -> null (the pure-increment field, same as active_turn)
        assert items[sid_idle]["last_turn_status"] is None
        assert items[sid_idle]["active_turn"] is None
        # in flight: the in-flight turn's status, aligned with active_turn (no double reading)
        assert items[sid_running]["last_turn_status"] == "pending"
        assert items[sid_running]["active_turn"]["turn_id"] == ctx.turn_id
        assert items[sid_running]["active_turn"]["status"] == "pending"
        # terminal: the last terminal state is reported (failed must not fall back to green)
        assert items[sid_failed]["last_turn_status"] == "failed"
        assert items[sid_failed]["active_turn"] is None
        assert items[sid_completed]["last_turn_status"] == "completed"
        assert items[sid_completed]["active_turn"] is None


@pytest.mark.asyncio
async def test_list_sessions_last_turn_status_latest_wins(podium_config) -> None:
    """Multiple turns per session: only the newest turn's status is reported (batch aggregation)."""
    async with running_podium(fake_config(podium_config)) as pod:
        # old completed + newer failed: failed wins
        sid_failed_last = await make_session(pod.store)
        # old failed + newer completed: completed wins
        sid_completed_last = await make_session(pod.store)
        base_ts = "2026-10-28T00:00:00.000Z"
        newer_ts = "2026-10-28T00:00:01.000Z"
        for sid, turns in (
            (
                sid_failed_last,
                (("tn_a", "completed", base_ts), ("tn_b", "failed", newer_ts)),
            ),
            (
                sid_completed_last,
                (("tn_c", "failed", base_ts), ("tn_d", "completed", newer_ts)),
            ),
        ):
            for turn_id, status, created_at in turns:
                await pod.store.insert_turn(
                    turn_id=turn_id,
                    session_id=sid,
                    provider="fake",
                    agent=None,
                    workdir=WORKDIR,
                    prompt_blocks=[{"type": "text", "text": "t"}],
                    status=status,
                    created_at=created_at,
                )
        async with (
            aiohttp.ClientSession() as session,
            session.get(f"{pod.base_url}/api/sessions?limit=50") as resp,
        ):
            assert resp.status == 200
            body = await resp.json()
        items = {item["session_id"]: item for item in body["items"]}
        assert items[sid_failed_last]["last_turn_status"] == "failed"
        assert items[sid_completed_last]["last_turn_status"] == "completed"


@pytest.mark.asyncio
async def test_session_detail_and_rename_carry_last_turn_status(podium_config) -> None:
    """Detail and rename responses carry the same last_turn_status with the same reading as the list."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        await pod.store.insert_turn(
            turn_id="tn_detail",
            session_id=sid,
            provider="fake",
            agent=None,
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "t"}],
            status="failed",
            created_at=now_ts(),
        )
        async with aiohttp.ClientSession() as session:
            async with session.get(f"{pod.base_url}/api/sessions/{sid}") as resp:
                assert resp.status == 200
                detail = await resp.json()
            assert detail["last_turn_status"] == "failed"
            assert detail["active_turn"] is None
            async with session.patch(
                f"{pod.base_url}/api/sessions/{sid}", json={"title": "renamed"}
            ) as resp:
                assert resp.status == 200
                renamed = await resp.json()
            assert renamed["last_turn_status"] == "failed"
