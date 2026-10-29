"""Usage pipeline verification (W7 / T8): key-level accumulation correctness of the turn_finished.usage
new keys (input_tokens / output_tokens / used / size / cost) in the existing aggregation pipeline.

The pipeline itself is unchanged (T7 only adds keys on the baton side); this file adds verification:

- key-level accumulation on the job row: two consecutive turn_finished events for the same job (the
  format-fix rerun shape — a rerun does not add a job row and each execution reports usage once); the
  second event's numeric keys merge into the first event's existing values, and keys absent from the
  second event keep the first event's values;
- TURN panel data readiness: after a single turn_finished on a simple turn, the turn detail and the job
  detail expose usage with the new keys directly (the server returns null when there is no data, and
  the frontend hides the rows).
"""

from __future__ import annotations

import asyncio
import json

import aiohttp
import pytest

from conftest import make_event, make_session, running_podium
from test_baton_ws import attach, close_ws, connect_ws, open_active_turn, send_event


async def send_turn_finished(ws, session_id: str, event_id: str, usage: dict | None) -> None:
    await send_event(
        ws,
        make_event(
            "turn_finished",
            event_id=event_id,
            session_id=session_id,
            stop_reason="end_turn",
            duration_ms=100,
            usage=usage,
        ),
    )


@pytest.mark.asyncio
async def test_turn_finished_usage_merges_key_level_into_job_row(podium_config) -> None:
    """Two turn_finished events for the same job (the rerun shape): job.usage accumulates key by key.

    First round {input 100, output 40, used 1000, size 2000, cost 0.05},
    second round {input 60, output 30, used 500, size 800} (no cost key) —
    expected {input 160, output 70, used 1500, size 2800, cost 0.05}.
    """
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_turn_finished(
                ws,
                session_id,
                "ev_finish_1",
                {
                    "input_tokens": 100,
                    "output_tokens": 40,
                    "used": 1000,
                    "size": 2000,
                    "cost": 0.05,
                },
            )
            await asyncio.sleep(0.3)
            job_row = await pod.store.get_job(ctx.job_id)
            assert json.loads(job_row["usage_json"]) == {
                "input_tokens": 100,
                "output_tokens": 40,
                "used": 1000,
                "size": 2000,
                "cost": 0.05,
            }
            # rerun (same job row) reports once more: numeric keys merge into the existing values, missing keys are kept
            await send_turn_finished(
                ws,
                session_id,
                "ev_finish_2",
                {"input_tokens": 60, "output_tokens": 30, "used": 500, "size": 800},
            )
            await asyncio.sleep(0.3)
            job_row = await pod.store.get_job(ctx.job_id)
            assert json.loads(job_row["usage_json"]) == {
                "input_tokens": 160,
                "output_tokens": 70,
                "used": 1500,
                "size": 2800,
                "cost": 0.05,
            }
        finally:
            await close_ws(ws_session)


@pytest.mark.asyncio
async def test_simple_turn_usage_exposed_with_new_keys(podium_config) -> None:
    """A simple turn's turn_finished.usage carries the new keys: turn detail / job detail expose them as-is.

    The TURN panel's tokens in / out read turn.usage directly — this case guarantees the key-level data is
    ready; when usage is null both detail fields are null as-is (the frontend hides the two rows based on that).
    """
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_turn_finished(
                ws,
                session_id,
                "ev_finish_1",
                {"input_tokens": 1234, "output_tokens": 567},
            )
            await asyncio.sleep(0.3)
        finally:
            await close_ws(ws_session)
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}"
            ) as resp:
                assert resp.status == 200
                detail = await resp.json()
            # turn.usage carries the new keys (a simple turn = the turn_finished reported value)
            assert detail["usage"] == {"input_tokens": 1234, "output_tokens": 567}
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}/jobs"
            ) as resp:
                assert resp.status == 200
                jobs = (await resp.json())["items"]
            assert jobs[0]["usage"] == {"input_tokens": 1234, "output_tokens": 567}


@pytest.mark.asyncio
async def test_turn_and_job_usage_null_without_usage(podium_config) -> None:
    """When the agent reports no usage (the event has no usage key), the turn / job usage stays null as-is."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await open_active_turn(pod, session_id)
        ws_session = await connect_ws(pod, ctx.token)
        ws = ws_session[0]
        try:
            reply = await attach(ws, ctx, instance="baton@test/aaaaaa")
            assert reply.type == aiohttp.WSMsgType.TEXT
            await send_turn_finished(ws, session_id, "ev_finish_1", None)
            await asyncio.sleep(0.3)
        finally:
            await close_ws(ws_session)
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{ctx.turn_id}"
            ) as resp:
                assert resp.status == 200
                detail = await resp.json()
            assert detail["usage"] is None
